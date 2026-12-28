"""Recognize causal evidence in a bundle's tool outputs."""
import csv
from dataclasses import dataclass
from datetime import datetime, timedelta
import json
import os
import re
from zoneinfo import ZoneInfo

from agent.core.layout import Layout, phase
from agent.core.playbooks import classify_error
from agent.core.practice_evidence import column_check, missing_column_finding, usable_result


class Reads(dict):
    """Tool results by evidence slot, plus the names this bundle uses."""
    layout = Layout()


_STAMP = re.compile(r"^\[?(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?(?:Z|[+-]\d{2}:?\d{2})?)\]?")
_ENTRY = re.compile(_STAMP.pattern + r"\s+\[?(INFO|WARN|WARNING|ERROR|CRITICAL|FATAL)\]?\s+\[?(\w+)\]?:?\s+(.+)$")
_SQL_ORIGIN = re.compile(r"\bSQLSTATE\W{0,3}[0-9A-Z]{5}\b|\b(?:DatabaseError|SQLException|SQLSyntaxErrorException)\b", re.I)
_APP_ORIGIN = re.compile(r"\b\w+(?:Error|Exception):.*\.(?:py|rb|js|ts|java)\b")
_INCOMPLETE_DELIVERY = re.compile(
    r"\b(?:unexpected EOF|(?:premature|unexpected) end[- ]of[- ](?:file|stream)|partial transfer)\b"
    r"|\b(?:compressed|gzip|zlib|deflate|file|stream|delivery|transfer)\b.*\b(?:truncated|ended before)\b",
    re.I,
)
_DELIVERY_SIZE = re.compile(
    r"\b(?:read|received|downloaded)\s+(\d{1,18})\s+bytes?\b.*"
    r"\b(?:expected|declared)\s+(\d{1,18})\s+bytes?\b", re.I,
)


def payload(result):
    if not result or not usable_result(result):
        return None
    try:
        return json.loads(result["output"].removeprefix("# quality_checks.json\n"))
    except ValueError:
        return None


def lines(result):
    return result["output"].splitlines() if result and usable_result(result) else []


def citation(result, quote, why):
    return {"call_id": result["call_id"], "quote": quote, "why_it_supports": why}


def time_of(value):
    """Parse a timestamp to the bundle's local clock. Naive times are already local."""
    try:
        stamp = datetime.fromisoformat(value.replace(",", "."))
        if stamp.tzinfo:
            stamp = stamp.astimezone(ZoneInfo(os.getenv("HOLMES_LOCAL_TZ", "Asia/Kolkata")))
        return stamp.replace(tzinfo=None)
    except (AttributeError, TypeError, ValueError, KeyError):
        return None


def event_time(line):
    match = _STAMP.match(line) if line else None
    return time_of(match[1]) if match else None


def entry(line):
    """Split a log line into level, step and message."""
    match = _ENTRY.match(line)
    if not match:
        return None
    level = {"WARNING": "WARN", "CRITICAL": "ERROR", "FATAL": "ERROR"}.get(match[2], match[2])
    return level, match[3], match[4]


def anchor_day(reads, alert):
    """The day under investigation: the alert's own day, or the day before if nothing ran yet."""
    stamp = time_of(alert["time"])
    if not stamp:
        return None
    records = payload(reads.get("runs"))
    seen = [time_of(item.get("started_at")) for item in records if isinstance(item, dict)] if isinstance(records, list) else []
    seen += [event_time(line) for slot in ("pipeline", "dashboard") for line in lines(reads.get(slot))]
    seen = [when for when in seen if when and when <= stamp]
    if seen and max(seen).date() == stamp.date() - timedelta(days=1) and stamp - max(seen) <= timedelta(hours=36):
        return max(seen).date()
    return stamp.date()


def latest_run(reads, alert):
    records = payload(reads.get("runs"))
    if not isinstance(records, list) or reads.layout.ambiguous_scope:
        return {}
    stamp, day = time_of(alert["time"]), anchor_day(reads, alert)
    eligible = [
        (started, record) for record in records if isinstance(record, dict)
        and (started := time_of(record.get("started_at"))) and stamp and started.date() == day and started <= stamp
    ]
    matched = [(t, item) for t, item in eligible if item.get("pipeline") in reads.layout.step_names]
    names = {str(item.get("pipeline")) for _, item in eligible}
    if not matched and len(names) > 1:
        return {}  # No run attribution when several pipelines are equally plausible.
    return max(matched or eligible, key=lambda pair: pair[0], default=(None, {}))[1]


def recent_log(reads, slot, alert):
    day = anchor_day(reads, alert)
    return [line for line in lines(reads.get(slot)) if day and event_time(line) and event_time(line).date() == day]


def active_pipeline(reads, alert):
    log = recent_log(reads, "pipeline", alert)
    starts = [index for index, line in enumerate(log) if " INFO run start " in line]
    return log[starts[-1]:] if starts else log


@dataclass(frozen=True)
class Cause:
    domain: str
    component: str
    statement: str
    evidence: list[dict]
    time: datetime | None
    strength: str = "direct_support"
    mechanism: str | None = None


def missing_from_header(reads, message):
    """A required column that the message names and the delivered header lacks."""
    check = column_check(list(reads.values()))
    if not check:
        return None
    return next((name for name in sorted(check.missing) if re.search(rf"(?<!\w){re.escape(name)}(?!\w)", message)), None)


def classify_row(reads, step, message):
    if phase(step) != "summarize" and missing_from_header(reads, message):
        return "schema_contract", reads.layout.source  # The files prove it, whatever the wording is.
    names = reads.layout
    from agent.core.runtime_observations import terminal_operation
    if operation := terminal_operation(reads, step, message):
        return operation
    if phase(step) in {"extract", "validate"}:
        size = _DELIVERY_SIZE.search(message)
        if _INCOMPLETE_DELIVERY.search(message) or size and int(size[1]) < int(size[2]):
            return "data_pipeline", names.source
    if phase(step) == "summarize" and _SQL_ORIGIN.search(message):
        return "sql_transform", names.summary
    if phase(step) == "summarize" and _APP_ORIGIN.search(message):
        return "app_code", names.step
    if names.platform and names.database in message:
        message += f" ({names.platform})"  # Say what kind of database the component is.
    classified = classify_error(step, message, names)
    if classified == ("gcp_service", "unknown") and names.database != "unknown" and phase(step) == "load":
        return "gcp_service", names.database
    return classified


def recovered(reads, alert, row, step):
    """Require subsequent success for the same operation."""
    run = latest_run(reads, alert)
    log = active_pipeline(reads, alert)
    cutoff = min(filter(None, (time_of(run.get("finished_at")), time_of(alert["time"]))), default=None)
    for line in log[log.index(row) + 1:]:
        stamp = event_time(line)
        item = entry(line)
        if not item or item[0] != "INFO" or not stamp or cutoff and stamp > cutoff:
            continue
        if item[1] == step and re.search(r"\bretry\b.*\b(?:succeeded|successful|status=success)\b", item[2], re.I):
            return True
        if run.get("status") == "success" and phase(item[1]) == phase(step):
            return True
    return False


def unexplained_errors(reads, alert):
    """Error lines that no playbook wording recognises."""
    found = []
    for row in active_pipeline(reads, alert):
        parsed = entry(row)
        if (parsed and parsed[0] == "ERROR" and parsed[1] != "run" and not classify_row(reads, *parsed[1:])
                and not recovered(reads, alert, row, parsed[1])):
            found.append((row, *parsed[1:]))
    return found


def _changed(diff):
    return [line for line in lines(diff) if line.startswith("+") and not line.startswith("+++")]


def _code_change(reads, message):
    """Find the recent change that matches the exception, or None."""
    tokens = re.findall(r"""['"]([^'"]+)['"]""", message)
    location = re.search(r"\b([\w./-]+\.py):(\d+)\b", message)
    for diff in _diffs(reads):
        target = _changed_line(lines(diff), location[1].removeprefix("repo/"), int(location[2])) if location else None
        if target:
            return diff, target, " The pre-run change modified the exact line named by the exception."
        if location:
            continue
        match = next((line for line in _changed(diff) if any(token in line for token in tokens)
                      or ("ZeroDivisionError" in message and "/" in line)
                      or ("SyntaxError" in message and re.match(r"\+(?:<{7}|>{7}|={7})", line))), None)
        if match:
            return diff, match, ""
        # A library that changed version is the usual reason a call that worked before no longer exists.
        if re.search(r"\b(?:AttributeError|TypeError|ImportError|ModuleNotFoundError)\b", message):
            pinned = r"\+[A-Za-z0-9_.-]+\s*==\s*[0-9]"
            files = [line for line in lines(diff) if line.startswith("+++ ")]
            only_dependencies = files and all(re.search(r"requirements|constraints|\.lock$", line) for line in files)
            match = next((line for line in _changed(diff) if re.match(pinned, line)), None) if only_dependencies else None
            if match:
                return diff, match, (f" The dependency upgrade in {files[0][6:].strip()} "
                                     f"({match[1:].strip()}) corroborates a library API mismatch.")
    return None



def _changed_line(rows, target, number):
    """Locate added code at the exception's source path and line in a unified diff."""
    path, current = "", 0
    for row in rows:
        if row.startswith("+++ "):
            path, current = row[4:].removeprefix("b/"), 0
        elif path != target:
            continue
        elif matched := re.match(r"^@@ .* \+(\d+)(?:,\d+)? @@", row):
            current = int(matched[1])
        elif current and row.startswith(("+", " ")):
            if current == number and row.startswith("+"):
                return row
            current += 1
    return None


def _config_clue(config_rows, message):
    """Find the deployed setting the error talks about, with an optional explanation."""
    env_name = re.search(r"""(?:KeyError:\s*|environment variable )['"]?([A-Z][A-Z0-9_]+)""", message)
    if env_name:
        clue = next((line.strip() for line in config_rows
                     if re.search(rf"\b[a-z_]+_env:\s*{re.escape(env_name[1])}\s*$", line)), None)
        if clue:
            return clue, f" The required environment binding {env_name[1]} was not available to the process."
    if "batch_size" in message:
        found = [i for i, line in enumerate(config_rows) if re.match(r"\s+batch_size:", line)]
        if len(found) > 1 and len({len(config_rows[i]) - len(config_rows[i].lstrip()) for i in found}) == 1:
            return ("\n".join(config_rows[found[0]:found[-1] + 1]).strip(),
                    " The deployed YAML repeats that key, and the final override sets it to zero.")
    return next((line.strip() for line in config_rows if
                 ("host" in message and re.search(r"^\s*#\s*host:", line))
                 or ("got bool" in message and re.search(r":\s*(?:yes|no|on|off)\s*$", line, re.I))
                 or ("batch_size" in message and re.search(r"batch_size:\s*0\b", line))
                 or ("configured bucket" in message and "bucket:" in line)), None), ""


def error_candidates(reads, alert):
    result = reads.get("pipeline")
    run = latest_run(reads, alert)
    started = time_of(run.get("started_at"))
    finished = time_of(run.get("finished_at"))
    alert_time = time_of(alert["time"])
    for row in active_pipeline(reads, alert):
        parsed = entry(row)
        when = event_time(row)
        if not parsed or (started and when and when < started):
            continue
        level, step, message = parsed
        if level not in {"ERROR", "WARN"} or (level == "WARN" and not re.search(r"skipped.+lock file", message, re.I)):
            continue
        if when and (alert_time and when > alert_time or finished and when > finished and run.get("error") != message):
            continue
        signature = classify_row(reads, step, message)
        if not signature or recovered(reads, alert, row, step):
            continue
        domain, component = signature
        if domain == "schema_contract":
            check = column_check(list(reads.values()))
            column = missing_from_header(reads, message) or next(iter(sorted(check.missing)), None) if check else None
            finding = missing_column_finding(list(reads.values()), error=(result, row, column))
            if finding:
                yield Cause(domain, component, finding["cause"], finding["evidence"], when)
            continue
        evidence = [citation(result, row, "The failing step records this mechanism.")]
        statement = f"The {step} step reported {message}."
        strength = "direct_support"
        if domain == "other" and run.get("error") != message:
            strength = "indirect_support"
        if domain in {"app_code", "sql_transform"}:
            change = _code_change(reads, message)
            if change:
                evidence.append(citation(*change[:2], "The added artifact corroborates the failing code or dependency change."))
                statement += change[2]
            elif (run.get("status") == "failed" and run.get("error") == message
                  and (domain == "sql_transform" and _SQL_ORIGIN.search(message)
                       or domain == "app_code" and _APP_ORIGIN.search(message))):
                # A recorded error origin and the matching terminal run can
                # establish the class without proving a particular code edit.
                pass
            else:
                strength = "indirect_support"  # Keep the competing mechanism until it is resolved.
        if domain == "infra_config":
            clue, note = _config_clue(lines(reads.get("config")), message)
            if clue:
                statement += note
                evidence.append(citation(reads["config"], clue, "The deployed configuration corroborates the reported setting."))
        yield Cause(domain, component, statement, evidence, when, strength)


def _diffs(reads):
    return [result for slot, result in reads.items() if slot.startswith("diff-")]


def totals(reads):
    values = payload(reads.get("totals"))
    return values[0] if isinstance(values, list) and len(values) == 1 and isinstance(values[0], dict) else {}


def totals_match(values):
    raw, summary = values.get("raw_total"), values.get("summary_total")
    return (
        isinstance(raw, (int, float)) and isinstance(summary, (int, float))
        and abs(raw - summary) <= 0.01 and values.get("raw_count") == values.get("summary_count")
    )


def publication_for_run(line, run):
    day = run.get("summary_day")
    logged_day = re.search(r"\bday=(\d{4}-\d{2}-\d{2})\b", line)
    if logged_day and isinstance(day, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
        return logged_day[1] == day
    return True


def missing_publication(line, run=None):
    return bool(
        " WARN dashboard " in line and publication_for_run(line, run or {})
        and re.search(r"\b(?:missing\b|no (?:fresh row|partition)\b|stale\b|still showing\b)", line, re.I)
        and not re.search(r"\b(?:not stale|no stale|no missing)\b", line, re.I)
    )


def configuration_candidates(reads, alert):
    """Reconcile a nominal success with write and publication evidence."""
    run = latest_run(reads, alert)
    if run.get("status") != "success":
        return
    pipeline = active_pipeline(reads, alert)
    dashboard = recent_log(reads, "dashboard", alert)
    dash = dashboard[-1] if dashboard else ""
    config_rows = lines(reads.get("config"))
    run_ref = run_evidence(reads, run)
    if not run_ref:
        return
    if type(run.get("rows_in")) is int and run["rows_in"] > 0 and run.get("rows_out") == 0:
        dry = next((line for line in pipeline if re.search(
            r"\bdry.run\b.*\b(?:skipping|skipped|did not)\b.*\bcommit", line, re.I,
        )), None)
        setting = next((line.strip() for line in config_rows if re.fullmatch(r"\s*dry_run:\s*true\s*", line, re.I)), None)
        if dry and setting:
            yield Cause("infra_config", reads.layout.step,
                        f"The deployed dry_run setting in {reads.layout.config} was true, so the load skipped its commit and "
                        f"wrote 0 of {run['rows_in']} rows to the destination.",
                        [citation(reads["pipeline"], dry, "The load log records the skipped commit."),
                         citation(reads["config"], setting, "The deployed configuration confirms dry-run mode.")],
                        event_time(dry))

    if not missing_publication(dash, run) or not run.get("rows_out"):
        return
    target = next((match[1] for line in config_rows
                   if (match := re.match(r"\s*instance:\s*([\w-]+:[\w-]+:[\w-]+)\s*$", line))), None)
    if not target or not re.search(r"(?:^|[-_])(?:dev|test|staging|sandbox)(?:[-_]|$)", target.split(":")[0], re.I):
        return
    connected = next((line for line in pipeline if " INFO load connected to " in line and target in line), None)
    if connected:
        config_line = next(line.strip() for line in config_rows if re.match(r"\s*instance:", line) and target in line)
        yield Cause("infra_config", reads.layout.database,
                    f"The database instance connection routed the successful load to non-production project {target.split(':')[0]}; "
                    "the dashboard reported the expected summary partition missing.",
                    [citation(reads["config"], config_line, "The deployed database connection points to this project."),
                     citation(reads["pipeline"], connected, "The current load used the configured instance."),
                     run_ref], event_time(connected))


def data_candidates(reads, alert):
    log = active_pipeline(reads, alert)
    run = latest_run(reads, alert)
    quality = payload(reads.get("quality"))
    values = totals(reads)
    if (isinstance(quality, dict) and quality.get("status") == "failed"
            and quality.get("run_id", run.get("run_id")) == run.get("run_id")
            and quality.get("summary_day", run.get("summary_day")) == run.get("summary_day")
            and quality.get("table", reads.layout.raw) == reads.layout.raw):
        counts = {key: value for key, value in quality.items() if type(value) is int and value > 0
                  and key not in {"row_count", "rows_checked", "sample_count", "total_count"}
                  and re.search(r"_(?:rows|ids|records|counts?)$|^(?:violations|failures)$", key)}
        labels = {
            key.rsplit("_", 1)[0].replace("_", " ") for key in counts
        }
        warning = next((row for row in reversed(log) if " WARN " in row and any(
            re.search(rf"\b{re.escape(label)}\b", row, re.I)
            or re.search(rf"\b{re.escape(label.split()[0])}\w*\b", row, re.I)
            for label in labels
        )), None)
        count_check = quality.get("row_count") in (None, run.get("rows_out"))
        trimmed_duplicates = (
            values.get("raw_count", 0) - values["unique_trimmed_keys"]
            if type(values.get("unique_trimmed_keys")) is int else 0
        )
        corroborating = warning or next((row for row in reversed(log) if 'dedup' in row), None)
        if counts and count_check and (warning or trimmed_duplicates > 0 and corroborating):
            detail = ", ".join(f"{key.replace('_', ' ')}: {value}" for key, value in counts.items())
            quote = json_fields(reads["quality"], counts)
            if quote:
                refs = [
                    citation(reads["pipeline"], corroborating, "The run log records the affected validation or load."),
                    citation(reads["quality"], quote, "The quality metrics quantify the anomalies."),
                ]
                if not warning:
                    refs.append(citation(reads["totals"], json_fields(reads["totals"], ("raw_count", "unique_trimmed_keys")),
                                         "Normalizing key whitespace yields fewer unique keys than records."))
                statement = f"Measured data-quality violations in the loaded data ({detail})."
                if any("trim" in key and "duplicate" in key for key in counts) and trimmed_duplicates > 0:
                    statement += " Whitespace-padded keys passed exact deduplication, but trimming exposes duplicates."
                yield Cause("data_quality", quality.get("table") or reads.layout.raw,
                            statement,
                            refs, event_time(corroborating))

    pages = [row for row in log if " INFO enrich " in row and re.search(r"\bpage=\d+", row)]
    last_page = pages[-1] if pages else ""
    loaded = run.get("rows_out")
    incoming = run.get("rows_in")
    page_count = re.search(r"returned (\d+) items", last_page)
    run_ref = run_evidence(reads, run)
    if (run_ref and run.get("status") == "success" and "has_more=true" in last_page
            and type(loaded) is int and type(incoming) is int and loaded < incoming
            and page_count and int(page_count[1]) == loaded):
        metadata = ", ".join(re.findall(r"\b(?:page|has_more|next_page)=[A-Za-z0-9_-]+", last_page))
        yield Cause("api_dependency", reads.layout.api,
                    f"API pagination truncated the result after a partial page ({metadata}). "
                    f"The enrichment run loaded {loaded} of {incoming} input rows.",
                    [citation(reads["pipeline"], last_page, "The last observed API page advertised a continuation."),
                     run_ref], event_time(last_page))

    summary_row = next((row for row in reversed(log) if " INFO summarize " in row), None)
    if (run.get("status") != "success" or not summary_row or not values or totals_match(values)
            or values.get("summary_total") is None or values.get("raw_count") != run.get("rows_out")):
        return
    for diff in _diffs(reads):
        rows = lines(diff)
        delta = [line for line in rows if re.match(r"^[+-][^+-]", line) and re.search(
            r"\b(?:SELECT|WHERE|GROUP BY|SUM\(|AVG\()", line, re.I)]
        removed = {" ".join(line[1:].split()) for line in delta if line.startswith("-")}
        changed_sql = next((line for line in delta if line.startswith("+") and " ".join(line[1:].split()) not in removed), None)
        if changed_sql and removed:
            quote = json_fields(reads["totals"], ("raw_total", "summary_total", "raw_count", "summary_count"))
            if quote:
                from agent.core.general_reasoning import describe_change
                where, old, new = describe_change(diff)
                yield Cause("sql_transform", reads.layout.summary,
                            f"A changed SQL transform produced summary total {values['summary_total']} "
                            f"while the underlying rows total {values['raw_total']}. {where} changed from: {old} to: {new}",
                            [citation(diff, changed_sql, "The code change modifies the aggregation or row selection."),
                             citation(reads["totals"], quote, "Independent aggregation disagrees with the materialized summary.")],
                            event_time(summary_row))
                break


def json_fields(result, names):
    rows = lines(result)
    matches = [i for i, row in enumerate(rows) if any(f'"{name}":' in row for name in names)]
    return "\n".join(rows[min(matches):max(matches) + 1]).strip() if matches else ""


def run_evidence(reads, run):
    result = reads.get("runs")
    rows = lines(result)
    key = f'"run_id": {json.dumps(run.get("run_id"))}'
    start = next((i for i, line in enumerate(rows) if key in line), None)
    if start is None:
        return None
    end = next((i for i in range(start, len(rows)) if rows[i].strip().startswith("}")), len(rows))
    quote = "\n".join(rows[start:end]).strip()
    return citation(result, quote, "This run record describes the execution outcome and row counts.")


def freshness_target(lineage):
    """The tightest freshness promise recorded in the dependency map."""
    found = [(item.get("sla") or {}).get("freshness_minutes") for item in lineage.get("components", []) if isinstance(item, dict)]
    found = [value for value in found if type(value) in (int, float) and value > 0]
    return min(found) if found else None


def normal_duration(reads, run):
    """Cite the run's own timings when they sit inside the recent range."""
    rows = lines(reads.get("metrics"))
    if len(rows) < 3:
        return None
    table = list(csv.DictReader(rows[1:]))
    index = next((i for i, item in enumerate(table) if item.get("run_id") == run.get("run_id")), None)
    if index is None or index < 3:
        return None
    timed = [name for name in table[index] if name and re.search(r"seconds|latency|_ms$", name)]
    try:
        within = all(float(table[index][name]) <= 1.5 * max(float(item[name]) for item in table[:index]) for name in timed)
    except (TypeError, ValueError):
        return None
    return citation(reads["metrics"], rows[index + 2],
                    "Durations for this healthy run are within the normal range of earlier runs.") if timed and within else None


def _asks_for_a_checkup(signal):
    """The alert asks whether something is affected and does not claim that a value is wrong."""
    return bool(re.search(r"\b(?:verify|confirm|check|whether|probe|canary|heads.up|fyi|informational)\b", signal, re.I)) and not re.search(
        r"\b(?:duplicat\w*|identical|mismatch\w*|wrong|incorrect|doubled|tripled|jumped|inflated|spik\w*|negative|corrupt\w*|missing|zero|failed|0(?:\.0+)?)\b",
        signal, re.I)


def _settled_warning(reads, alert):
    """The warning this alert is about, when it reports no lost work and a later step of the same run went on normally."""
    signal = alert["signal"]
    if re.search(r"\b(?:missing|stale|failed|wrong|drop\w*|lost|vanish\w*|collaps\w*|spik\w*|jump\w*|fell|empty|blank|zero|negative|breach\w*|"
                 r"exceed\w*|duplicat\w*|mismatch\w*|corrupt\w*|incorrect|unavailable|rejected|despite)\b", signal, re.I):
        return None
    log = active_pipeline(reads, alert)
    said = set(re.findall(r"[a-z]{5,}", signal.lower())) - {"during", "warning", "pipeline"}
    for index, row in enumerate(log):
        parsed = entry(row)
        if not parsed or parsed[0] != "WARN" or not said & set(re.findall(r"[a-z]{5,}", re.sub(r"\w*_\w*", " ", parsed[2].lower()))):
            continue
        if re.search(r"\b(?:rows?|records?|values?|HTTP [45]\d\d|fail\w*|error|abort\w*|skipp\w+)\b", parsed[2], re.I):
            continue
        if any((item := entry(line)) and item[0] == "INFO" and phase(item[1]) in {"load", "summarize"} for line in log[index + 1:]):
            return row
    return None


def _usual_volume(reads, run):
    """The run handled every row it read, and about as many rows as recent runs."""
    rows = lines(reads.get("metrics"))
    try:
        earlier = [float(item["rows_out"]) for item in csv.DictReader(rows[1:]) if item.get("run_id") != run.get("run_id")]
    except (KeyError, TypeError, ValueError):
        return False
    count = run.get("rows_out")
    return (len(earlier) >= 3 and type(count) is int and count == run.get("rows_in")
            and 0.6 * min(earlier) <= count <= 1.5 * max(earlier))


def positive_health(reads, alert, run):
    """Only dismiss freshness or latency alerts with timely, corroborated positive health."""
    signal = alert["signal"]
    zero_notice = re.search(r"(\d+)\s+zero[- ]\w+", signal, re.I)
    slow = re.search(r"\b(?:latency|slow\w*|duration|response time)\b", signal, re.I)
    if run.get("status") != "success":
        return []
    active = active_pipeline(reads, alert)
    recovered_warning = None
    warning_pattern = r"\b(?:retry|fall(?:ing)? back|fallback|cache miss)\b"
    for index, row in enumerate(active):
        parsed = entry(row)
        if not parsed or parsed[0] != "WARN":
            continue
        _, step, message = parsed
        if (re.search(warning_pattern, message, re.I)
                and phase(step) == "enrich"
                and re.search(r"\b(?:HTTP\s+[45]\d\d|cache[ _]miss)\b", message, re.I)
                and re.search(r"\b(?:HTTP\s+[45]\d\d|cache[ _](?:hit|miss))", signal, re.I)):
            later = next((line for line in active[index + 1:] if (event := entry(line))
                          and event[0] == "INFO" and event[1] == step
                          and re.search(r"\bstatus=2\d\d\b", event[2])), None)
            if later:
                recovered_warning = later
    historical_backfill = next((line for line in lines(reads.get("pipeline"))
                                if (historical := re.search(r"\bbackfill\w*.*\bhistorical partition (\d{4}-\d{2}-\d{2})\b", line, re.I))
                                and re.search(r"\b(?:status=success|re.verified|completed)\b", line, re.I)
                                and isinstance(run.get("summary_day"), str) and historical[1] < run["summary_day"]
                                and event_time(line) and time_of(alert["time"])
                                and event_time(line) <= time_of(alert["time"])), None)
    backfill_alert = historical_backfill and re.search(r"\bbackfill\b", signal, re.I)
    checkup = _asks_for_a_checkup(signal) and _usual_volume(reads, run)
    settled = _settled_warning(reads, alert) if _usual_volume(reads, run) else None
    if not (zero_notice or slow or recovered_warning or backfill_alert or checkup or settled
            or re.search(r"\b(?:fresh|refresh|update|partition|stale)", signal, re.I)):
        return []
    if any((" ERROR " in row and not ((item := entry(row)) and recovered(reads, alert, row, item[1]))) or (" WARN " in row and re.search(r'\bnulls?\b|duplicate|failed|error|anomal|mismatch|violat', row, re.I))
           for row in active_pipeline(reads, alert)):
        return []
    quality = payload(reads.get("quality"))
    if isinstance(quality, dict) and quality.get("status") == "failed":
        return []
    values = totals(reads)
    if not totals_match(values) or not values.get("raw_count") or values["raw_count"] != run.get("rows_out"):
        return []
    finish = time_of(run.get("finished_at"))
    if not finish:
        # Role D can mask time-like strings in JSON; a timed completion log can corroborate it.
        finish = next((event_time(row) for row in reversed(active_pipeline(reads, alert))
                       if " INFO run complete status=success" in row), None)
    dash = next((row for row in reversed(recent_log(reads, "dashboard", alert))
                 if " INFO dashboard " in row and " refreshed " in row), None)
    refresh = event_time(dash)
    shown = re.search(r"\btotal=([\d.]+)", dash or "")
    if (not finish or not refresh or not finish <= refresh <= time_of(alert["time"])
            or not shown or abs(float(shown[1]) - values["summary_total"]) > 0.01):
        return []
    lineage = payload(reads.get("lineage")) or {}
    target = freshness_target(lineage)
    if not target or not 0 <= (time_of(alert["time"]) - refresh).total_seconds() <= target * 60:
        return []
    run_ref = run_evidence(reads, run)
    if not run_ref:
        return []
    refs = [run_ref,
            citation(reads["dashboard"], dash, "The dashboard refreshed after the successful run and before the alert."),
            citation(reads["totals"], json_fields(reads["totals"], ("raw_total", "summary_total", "summary_count", "zero_amount_rows")),
                     "The visible total and count reconcile with the source rows.")]
    if recovered_warning:
        refs.append(citation(reads["pipeline"], recovered_warning, "The same stage observed a successful dependency response after the warning."))
    if backfill_alert:
        refs.append(citation(reads["pipeline"], historical_backfill, "The completed backfill concerns an older partition than the current run."))
    if settled:
        refs.append(citation(reads["pipeline"], settled, "The run logged this warning and then finished its load and summary normally."))
    if slow and not (checkup and re.search(r"\b(?:SLA|freshness)\b", signal, re.I)):  # A slow run may still meet the target it asks about.
        timing = normal_duration(reads, run)
        return [*refs, timing] if timing else []
    if zero_notice:
        count = int(zero_notice[1])
        if values.get("zero_amount_rows") != count:
            return []
        for slot, ticket in reads.items():
            if not slot.startswith("ticket-"):
                continue
            note = "\n".join(lines(ticket))
            if re.search(r"^Status: approved$", note, re.M | re.I) and re.search(
                rf"\b{count}\b.*(?:complimentary|free.gift).*\b\w+=0(?:\.00)?\b", note, re.I,
            ):
                refs.append(citation(ticket, note, "The approved business note accounts for the measured zero-amount orders."))
                return refs
        return []
    return refs
