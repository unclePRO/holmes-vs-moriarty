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
    if re.search(r'authentication failed|permission denied|access denied|\b(?:401|403)\b|credentials.+(?:invalid|rejected)|unauthorized', message, re.I):
        component = "cloud_sql_sales" if step == "load" else "email_verify_api" if step == "enrich" else "source_csv"
        return "auth_connectivity", component
    if re.search(r'configured.+does not match|batch[_ ]size.+(?:invalid|positive|(?:[=:]|is)\s*0)|misconfigur', message, re.I):
        return "infra_config", "ingest_sales"
    if re.search(r'cloud storage unavailable|google\.api_core|\bgcs.+quota|\bquota.+cloud storage', message, re.I):
        return "gcp_service", "source_csv" if step == "extract" else "cloud_sql_sales"
    if step == "enrich" and re.search(r'bad gateway|\b50[234]\b|name resolution|failed to resolve|\bDNS\b', message, re.I):
        return "api_dependency", "email_verify_api"
    if step == "extract" and re.search(r'(?:source (?:object|file).*(?:not found|empty)|no (?:input|data) rows|header.only)', message, re.I):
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
        parsed = re.match(r"\S+ ERROR (\w+) (.+)", row)
        when = event_time(row)
        if not parsed or (started and when and when < started):
            continue
        signature = classify_error(*parsed.groups())
        if not signature:
            continue
        domain, component = signature
        if domain == "schema_contract":
            column = re.search(r"Column '([^']+)' not found in source", parsed[2], re.I)
            finding = missing_column_finding(list(reads.values()), error=(result, row, column[1] if column else None))
            if not finding:
                continue
            yield Cause(domain, component, finding["cause"], finding["evidence"], when)
        else:
            if domain == "app_code":
                diff = reads.get("diff")
                added = [line for line in lines(diff) if line.startswith("+") and not line.startswith("+++")]
                tokens = re.findall(r"'([^']+)'", parsed[2])
                correlated = next((line for line in added if any(token in line for token in tokens)
                                   or ("ZeroDivisionError" in parsed[2] and "/" in line)), None)
                if not correlated:
                    continue
                evidence = [citation(diff, correlated, "The added code contains the operation implicated by the exception.")]
            else:
                evidence = []
            yield Cause(domain, component, f"The {parsed[1]} step reported {parsed[2]}.",
                        [citation(result, row, "The failing step records this mechanism."), *evidence], when)


def totals(reads):
    values = payload(reads.get("totals"))
    return values[0] if isinstance(values, list) and len(values) == 1 and isinstance(values[0], dict) else {}


def totals_match(values):
    raw, summary = values.get("raw_total"), values.get("summary_total")
    return (
        isinstance(raw, (int, float)) and isinstance(summary, (int, float))
        and abs(raw - summary) <= 0.01 and values.get("raw_count") == values.get("summary_count")
    )


def data_candidates(reads, alert):
    log = active_pipeline(reads, alert)
    run = latest_run(reads, alert)
    quality = payload(reads.get("quality"))
    warning = next((row for row in reversed(log) if " WARN " in row and re.search(r'duplicate|null', row, re.I)), None)
    if warning and isinstance(quality, dict) and quality.get("status") == "failed":
        counts = {key: value for key, value in quality.items() if type(value) is int and value > 0
                  and re.search(r'duplicate|null', key)}
        if counts and run.get("rows_out") == quality.get("row_count"):
            detail = ", ".join(f"{key.replace('_', ' ')}: {value}" for key, value in counts.items())
            quote = json_fields(reads["quality"], counts)
            if quote:
                yield Cause("data_quality", quality.get("table") or "sales_raw",
                            f"Loaded records failed measured duplicate or null checks ({detail}).",
                            [citation(reads["pipeline"], warning, "The load recorded data-quality anomalies."),
                             citation(reads["quality"], quote, "The quality metrics quantify the anomalies.")],
                            event_time(warning))

    values = totals(reads)
    summary_row = next((row for row in reversed(log) if " INFO summarize " in row), None)
    if (run.get("status") != "success" or not summary_row or not values or totals_match(values)
            or values.get("summary_total") is None or values.get("raw_count") != run.get("rows_out")):
        return
    diff = reads.get("diff")
    delta = [line for line in lines(diff) if re.match(r"^[+-][^+-]", line) and re.search(
        r"\b(?:SELECT|WHERE|GROUP BY|SUM\(|AVG\()", line, re.I)]
    changed_sql = next((line for line in delta if line.startswith("+")), None)
    if changed_sql and any(line.startswith("-") for line in delta):
        quote = json_fields(reads["totals"], ("raw_total", "summary_total", "raw_count", "summary_count"))
        if quote:
            yield Cause("sql_transform", "sales_summary",
                        f"A changed SQL transform produced summary total {values['summary_total']} "
                        f"while the underlying rows total {values['raw_total']}. SQL change: {changed_sql[1:].strip()}",
                        [citation(diff, changed_sql, "The code change modifies the aggregation or row selection."),
                         citation(reads["totals"], quote, "Independent aggregation disagrees with the materialized summary.")],
                        event_time(summary_row))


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
    if run.get("status") != "success" or not re.search(r'\b(?:fresh|refresh|update|partition|stale)', alert["signal"], re.I):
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
    return [run_ref,
            citation(reads["dashboard"], dash, "The dashboard refreshed after the successful run and before the alert."),
            citation(reads["totals"], json_fields(reads["totals"], ("raw_total", "summary_total", "summary_count")),
                     "The visible total and count reconcile with the source rows.")]
