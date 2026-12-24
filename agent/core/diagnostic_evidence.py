"""Recognize causal evidence in the synthetic sales bundle's tool outputs."""
from dataclasses import dataclass
from datetime import datetime
import json
import re

from agent.core.practice_evidence import missing_column_finding, usable_result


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
    try:
        return datetime.fromisoformat(value).replace(tzinfo=None)  # Practice clocks use the same local time.
    except (TypeError, ValueError):
        return None


def event_time(line):
    return time_of(line.split(" ", 1)[0]) if line else None


def latest_run(reads, alert):
    records = payload(reads.get("runs"))
    if not isinstance(records, list):
        return {}
    stamp = time_of(alert["time"])
    for record in reversed(records):
        started = time_of(record.get("started_at")) if isinstance(record, dict) else None
        if started and stamp and started.date() == stamp.date() and started <= stamp:
            return record
    return {}


def recent_log(reads, slot, alert):
    stamp = time_of(alert["time"])
    return [line for line in lines(reads.get(slot))
            if stamp and event_time(line) and event_time(line).date() == stamp.date()]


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


def classify_error(step, message):
    """Classify explicit mechanisms. Generic failures and bare error codes stay unresolved."""
    if re.search(r'no space left|volume full', message, re.I):
        managed_sql = step == "load" and re.search(r"cloud[_ ]sql", message, re.I)
        return ("gcp_service", "cloud_sql_sales") if managed_sql else ("infra_config", "ingest_sales")
    if re.search(r'lock file.+already exists|skipped.+lock', message, re.I):
        return "data_pipeline", "ingest_sales"
    if re.search(r"""\bKeyError:\s*['"][A-Z_]+(?:KEY|TOKEN|PASSWORD)['"]""", message):
        return "infra_config", "email_verify_api" if step == "enrich" else "ingest_sales"
    if re.search(r'certificate verify failed|(?:leading|trailing) whitespace in Authorization', message, re.I):
        return "auth_connectivity", "email_verify_api" if step == "enrich" else "ingest_sales"
    if re.search(r'expected string .+got bool|missing in .+config section|batch_size\s*[:=]\s*0', message, re.I):
        return "infra_config", "ingest_sales"
    if step == "enrich" and re.search(r'content.type=text/html|method not allowed|redirect converted', message, re.I):
        return "api_dependency", "email_verify_api"
    if step == "summarize" and re.search(r'column .+ does not exist', message, re.I):
        return "sql_transform", "sales_summary"
    if re.search(r"\bSyntaxError:", message):
        return "app_code", "ingest_sales"
    if re.search(r'authentication failed|permission denied|access denied|\b(?:401|403)\b|credentials.+(?:invalid|rejected)|unauthorized', message, re.I):
        component = "cloud_sql_sales" if step == "load" else "email_verify_api" if step == "enrich" else "source_csv"
        return "auth_connectivity", component
    if re.search(r'configured.+does not match|batch[_ ]size.+(?:invalid|positive|(?:[=:]|is)\s*0)|misconfigur', message, re.I):
        return "infra_config", "ingest_sales"
    if re.search(r'cloud storage unavailable|google\.api_core|\bgcs.+quota|\bquota.+cloud storage', message, re.I):
        return "gcp_service", "source_csv" if step == "extract" else "cloud_sql_sales"
    if step == "enrich" and re.search(r'bad gateway|\b50[234]\b|name resolution|failed to resolve|\bDNS\b', message, re.I):
        return "api_dependency", "email_verify_api"
    if re.search(r"invalid input syntax for type|UnicodeDecodeError|ParserError|invalid compression|compressed.+(?:csv|input)|gzip.+(?:csv|input)", message, re.I):
        return "data_quality", "source_csv"
    if step == "extract" and re.search(r'(?:source (?:object|file).*(?:not found|empty)|no (?:input|data) rows|header.only|FileNotFoundError|No such file or directory)', message, re.I):
        return "data_pipeline", "source_csv"
    if step == "validate" and re.search(r'column .+ not found in source', message, re.I):
        return "schema_contract", "source_csv"
    if step in {"validate", "enrich", "summarize"} and re.search(r'\b(?:KeyError|ZeroDivisionError|AttributeError|TypeError):', message):
        return "app_code", "ingest_sales"
    if re.search(r'\btimed out\b|\btimeout\b', message, re.I):
        return "other", "ingest_sales"
    return None


def error_candidates(reads, alert):
    result = reads.get("pipeline")
    log = active_pipeline(reads, alert)
    started = time_of(latest_run(reads, alert).get("started_at"))
    for row in log:
        parsed = re.match(r"\S+ (ERROR|WARN) (\w+) (.+)", row)
        when = event_time(row)
        if not parsed or (started and when and when < started):
            continue
        level, step, message = parsed.groups()
        if level == "WARN" and not re.search(r"skipped.+lock file", message, re.I):
            continue
        signature = classify_error(step, message)
        if not signature:
            continue
        domain, component = signature
        if domain == "schema_contract":
            column = re.search(r"Column '([^']+)' not found in source", message, re.I)
            finding = missing_column_finding(list(reads.values()), error=(result, row, column[1] if column else None))
            if not finding:
                continue
            yield Cause(domain, component, finding["cause"], finding["evidence"], when)
        else:
            evidence = [citation(result, row, "The failing step records this mechanism.")]
            statement = f"The {step} step reported {message}."
            if domain in {"app_code", "sql_transform"}:
                tokens = re.findall(r'''['"]([^'"]+)['"]''', message)
                for diff in _diffs(reads):
                    added = [line for line in lines(diff) if line.startswith("+") and not line.startswith("+++")]
                    match = next((line for line in added if any(token in line for token in tokens)
                                  or ("ZeroDivisionError" in message and "/" in line)
                                  or ("SyntaxError" in message and re.match(r"\+(?:<{7}|>{7}|={7})", line))), None)
                    if not match and re.search(r"required positional argument.*Loader", message, re.I):
                        match = next((line for line in added if re.match(r"\+[A-Za-z0-9_-]*yaml[A-Za-z0-9_-]*==[0-9]", line, re.I)), None)
                        if match:
                            statement += f" The dependency change ({match[1:].strip()}) corroborates a YAML loader API mismatch."
                    if match:
                        evidence.append(citation(diff, match, "The added artifact corroborates the failing code or dependency change."))
                        break
                if len(evidence) == 1:
                    continue
            if domain == "infra_config":
                config = reads.get("config")
                clue = next((line.strip() for line in lines(config) if
                             ("host" in message and re.search(r"^\s*#\s*host:", line))
                             or ("got bool" in message and re.search(r":\s*(?:yes|no|on|off)\s*$", line, re.I))
                             or ("batch_size" in message and re.search(r"batch_size:\s*0\b", line))
                             or ("configured bucket" in message and "bucket:" in line)), None)
                env_name = re.search(r"""KeyError:\s*['"]([A-Z_]+)['"]""", message)
                config_rows = lines(config)
                if env_name:
                    clue = next((line.strip() for line in config_rows if re.search(
                        rf"\b[a-z_]+_env:\s*{re.escape(env_name[1])}\s*$", line
                    )), clue)
                    if clue:
                        statement += f" The required environment binding {env_name[1]} was not available to the process."
                if "batch_size" in message:
                    indices = [i for i, line in enumerate(config_rows) if re.match(r"\s+batch_size:", line)]
                    if len(indices) > 1 and len({len(config_rows[i]) - len(config_rows[i].lstrip()) for i in indices}) == 1:
                        clue = "\n".join(config_rows[indices[0]:indices[-1] + 1]).strip()
                        statement += " The deployed YAML repeats that key, and the final override sets it to zero."
                if clue:
                    evidence.append(citation(config, clue, "The deployed configuration corroborates the reported setting."))
            yield Cause(domain, component, statement, evidence, when)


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
            yield Cause("infra_config", "ingest_sales",
                        f"The deployed dry_run setting was true, so the load skipped its commit and "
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
        yield Cause("infra_config", "cloud_sql_sales",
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
    warning = next((row for row in reversed(log) if " WARN " in row and re.search(
        r'duplicate|null|scientific notation|sentinel', row, re.I
    )), None)
    if isinstance(quality, dict) and quality.get("status") == "failed":
        counts = {key: value for key, value in quality.items() if type(value) is int and value > 0
                  and re.search(r'duplicate|null|scientific_notation|sentinel', key)}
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
                if "trimmed_duplicate_order_ids" in counts and trimmed_duplicates > 0:
                    statement += " Whitespace-padded keys passed exact deduplication, but trimming exposes duplicates."
                yield Cause("data_quality", quality.get("table") or "sales_raw",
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
        yield Cause("api_dependency", "email_verify_api",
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
        if not any(row.startswith("diff --git ") and "summarize" in row for row in rows):
            continue
        delta = [line for line in rows if re.match(r"^[+-][^+-]", line) and re.search(
            r"\b(?:SELECT|WHERE|GROUP BY|SUM\(|AVG\()", line, re.I)]
        removed = {" ".join(line[1:].split()) for line in delta if line.startswith("-")}
        changed_sql = next((line for line in delta if line.startswith("+") and " ".join(line[1:].split()) not in removed), None)
        if changed_sql and removed:
            quote = json_fields(reads["totals"], ("raw_total", "summary_total", "raw_count", "summary_count"))
            if quote:
                yield Cause("sql_transform", "sales_summary",
                            f"A changed SQL transform produced summary total {values['summary_total']} "
                            f"while the underlying rows total {values['raw_total']}. SQL change: {changed_sql[1:].strip()}",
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


def positive_health(reads, alert, run):
    """Only dismiss freshness-style alerts with timely, corroborated positive health."""
    signal = alert["signal"]
    zero_notice = re.search(r"(\d+)\s+zero.amount", signal, re.I)
    if run.get("status") != "success" or not (zero_notice or re.search(r'\b(?:fresh|refresh|update|partition|stale)', signal, re.I)):
        return []
    if any(" ERROR " in row or (" WARN " in row and re.search(r'null|duplicate|failed|error', row, re.I))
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
    target = next((item.get("sla", {}).get("freshness_minutes") for item in lineage.get("components", [])
                   if item.get("id") == "sales_summary"), None)
    if type(target) not in (int, float) or not 0 <= (time_of(alert["time"]) - refresh).total_seconds() <= target * 60:
        return []
    run_ref = run_evidence(reads, run)
    if not run_ref:
        return []
    refs = [run_ref,
            citation(reads["dashboard"], dash, "The dashboard refreshed after the successful run and before the alert."),
            citation(reads["totals"], json_fields(reads["totals"], ("raw_total", "summary_total", "summary_count", "zero_amount_rows")),
                     "The visible total and count reconcile with the source rows.")]
    if zero_notice:
        count = int(zero_notice[1])
        if values.get("zero_amount_rows") != count:
            return []
        for slot, ticket in reads.items():
            if not slot.startswith("ticket-"):
                continue
            note = "\n".join(lines(ticket))
            if re.search(r"^Status: approved$", note, re.M | re.I) and re.search(
                rf"\b{count}\b.*(?:complimentary|free.gift).*amount=0(?:\.00)?\b", note, re.I,
            ):
                refs.append(citation(ticket, note, "The approved business note accounts for the measured zero-amount orders."))
                return refs
        return []
    return refs
