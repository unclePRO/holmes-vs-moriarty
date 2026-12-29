"""Interpret causal relationships in current-run text telemetry."""
import csv
from math import isfinite, log10
from pathlib import PurePosixPath
import re
from statistics import mean, median

from agent.core.diagnostic_evidence import (
    Cause, active_pipeline, citation, entry, event_time, json_fields, lines,
    run_evidence, time_of, totals, totals_match,
)
from agent.core.layout import phase
from agent.core.observations import _value


def _settings(result):
    """Yield unambiguous scalar setting keys with exact deployment citations."""
    value = _value(result)
    if not isinstance(value, dict):
        return {}
    entries = {}

    def visit(obj, prefix=""):
        for key, item in obj.items():
            if not isinstance(key, str):
                continue
            name = prefix + key
            if isinstance(item, dict):
                visit(item, name + ".")
            elif type(item) in (str, int, bool, float):
                row = next((line.strip() for line in lines(result)
                            if re.match(rf'^\s*["\']?{re.escape(key)}["\']?\s*:', line)), None)
                if row and sum(bool(re.match(rf'^\s*["\']?{re.escape(key)}["\']?\s*:', line))
                               for line in lines(result)) == 1:
                    for alias in {key, name}:
                        entries[alias] = (item, row)
    visit(value)
    return entries


def _setting_cause(reads, run, row, stage, message, settings, when):
    run_ref = run_evidence(reads, run)
    if not run_ref:
        return None
    settings_ref = reads.get("config")
    run_failed = run.get("status") in {"failed", "skipped"}
    for key, (deployed, quote) in settings.items():
        assignment = rf"(?<![\w.]){re.escape(key)}\s*=\s*([^\"'\s,;]+)"
        paired = re.search(rf"\bexpected\s+{assignment}.*?\b(?:configured|effective|observed)\s+{assignment}", message, re.I)
        if (run_failed and paired and paired[2] == str(deployed) and paired[1] != paired[2]):
            return Cause("infra_config", reads.layout.step, f"The deployed setting {key}={deployed} violates "
                         f"the requirement reported by {stage}. {message}.",
                         [citation(reads["pipeline"], row, "Runtime reports the required and effective values."),
                          citation(settings_ref, quote, "The deployed configuration agrees with the effective value.")], when)
        runtime = re.search(rf"(?<![\w.]){re.escape(key)}\s*=\s*[\"']?{re.escape(str(deployed))}[\"']?(?=\s|[;,]|$)", message, re.I)
        if not runtime:
            continue
        if (phase(stage) == "load" and run.get("status") == "success" and run.get("rows_out") == 0
                and type(run.get("rows_in")) is int and run["rows_in"] > 0 and re.search(r"\b(?:wrote 0 rows|skipped writ\w*)\b", message, re.I)):
            return Cause("infra_config", reads.layout.step, f"The effective {key}={deployed} setting skipped the write. "
                         f"The execution recorded zero output rows from {run['rows_in']} input rows.",
                         [citation(reads["pipeline"], row, "The load names the effective setting and empty write."),
                          citation(settings_ref, quote, "Configuration independently records that setting.")], when)
        if (run_failed and phase(stage) == "validate" and isinstance(deployed, str) and len(deployed) == 1
                and (width := re.search(r"\bparsed (\d+) columns?.*?expected (\d+) columns?", message, re.I))
                and (head := lines(reads.get("header")))):
            observed, expected = map(int, width.groups())
            try:
                parsed = len(next(csv.reader(head[:1], delimiter=deployed, strict=True)))
                alternatives = {token for token in ",;\t|" if token != deployed
                                and len(next(csv.reader(head[:1], delimiter=token, strict=True))) == expected}
            except csv.Error:
                continue
            if parsed == observed < expected and len(alternatives) == 1:
                return Cause("infra_config", reads.layout.step,
                             f"The delimiter {deployed!r} in {reads.layout.config} parsed {parsed} column instead of {expected}. "
                             f"The delivered header uses {next(iter(alternatives))!r}.",
                             [citation(reads["pipeline"], row, "Validation records the effective parser and field counts."),
                              citation(settings_ref, quote, "Configuration independently records the delimiter."),
                              citation(reads["header"], head[0], "Reparsing the delivered header confirms the mismatch.")], when)
    return None


def terminal_operation(reads, step, message):
    """Map concrete failed operations to their lineage roles."""
    names = reads.layout
    stage = phase(step)
    if stage == "enrich" and names.api != "unknown" and re.search(
            r"\b(?:vendor|server)\b.*\bcertificat\w*.*\bexpir", message, re.I):
        return "api_dependency", names.api
    if stage == "load" and re.search(r"\b(?:NXDOMAIN|name resolution|could not translate host)\b", message, re.I):
        return "auth_connectivity", names.database
    if stage == "load" and re.search(r"\bdeadlock\b", message, re.I) and re.search(r"\bexhausted\b.*\bretr", message, re.I):
        return "data_pipeline", names.step
    if stage == "extract" and re.search(r"overlap\w*.*\bpartition\b|\bpartition\b.*overlap", message, re.I):
        return "data_pipeline", names.source
    if stage == "extract" and re.search(r"(?:ENOSPC|no space left on device).*\bstag", message, re.I):
        return "data_pipeline", names.step
    return None


def _transform(reads, run, row, message, when):
    """Require partition-aligned reconciliation and a change to the implicated SQL expression."""
    values = totals(reads)
    if (not values or totals_match(values) or run.get("rows_out") not in (values.get("raw_count"), values.get("summary_count"))
            or values.get("day") != run.get("summary_day")
            or run.get("status") != "success" or reads.layout.summary == "unknown"
            or not all(isinstance(values.get(key), (int, float))
                       for key in ("raw_count", "summary_count", "raw_total", "summary_total"))):
        return None
    raw_count, summary_count = values["raw_count"], values["summary_count"]
    if reads.layout.summary not in message or reads.layout.raw not in message:
        return None
    for slot, diff in reads.items():
        if not slot.startswith("diff-"):
            continue
        changes = lines(diff)
        for fragment in changes:
            if not fragment.startswith("+") or fragment.startswith("+++"):
                continue
            if (0 < raw_count < summary_count and re.search(r"\bJOIN\b.+\bON\b", fragment, re.I)
                    and not any(line.startswith("-") and re.search(r"\bJOIN\b", line, re.I) for line in changes)
                    and values["raw_total"] != 0
                    and abs(values["summary_total"] - values["raw_total"] * summary_count / raw_count) <= 0.02
                    and re.search(r"\b(?:fanout|multiplic\w*|duplicat\w*)\b|\b\d+(?:\.\d+)?x\b", message, re.I)):
                detail = f"The SQL join introduced fan-out. The summary counted {summary_count} records from {raw_count} input records."
            elif (summary_count < raw_count and re.search(r"\bAT TIME ZONE\b", fragment, re.I)
                  and re.search(r"\b(?:midnight|day.boundary|timezone|time zone)\b", message, re.I)
                  and any(line.startswith("-") and "AT TIME ZONE" in line.upper() for line in changes)):
                detail = f"The changed SQL timezone expression shifted records across the day boundary. The summary counted {summary_count} of {raw_count} records."
            else:
                continue
            quote = json_fields(reads["totals"], ("raw_total", "summary_total", "raw_count", "summary_count"))
            if quote:
                return Cause("sql_transform", reads.layout.summary, f"{detail} Changed SQL: {fragment[1:].strip()}",
                             [citation(diff, fragment, "The pre-run code change added the cited SQL expression."),
                              citation(reads["totals"], quote, "Independent reconciliation measures the output anomaly."),
                              citation(reads["pipeline"], row, "The current transformation records the anomaly.")],
                             when, mechanism="transform:reconciliation")
    return None



def _sample_values(result, field):
    rows = lines(result)
    if not rows:
        return (), []
    try:
        delimiter = "\t" if result["args"]["path"].endswith(".tsv") else ","
        reader = csv.DictReader(rows, delimiter=delimiter, strict=True)
        header = tuple(reader.fieldnames or ())
        data = [(line, float(row[field])) for line, row in zip(rows[1:], reader, strict=True)
                if field in row and None not in row and row[field]]
    except (TypeError, ValueError, csv.Error):
        return (), []
    return header, [(line, value) for line, value in data if isfinite(value)]


def _unit_scale(reads, run, row, message, when):
    anomaly = re.search(r"\b([A-Za-z_]\w*)\s+(mean|median)\s+is\s+(\d+(?:\.\d+)?)x\b", message, re.I)
    units = re.search(r"\bdenominated in (\w+) rather than (\w+)\b", message, re.I)
    prior = re.search(r"\b(?:prior|archive|baseline)(?:\s+\w+){0,3} (\d{4}-\d{2}-\d{2})\b", message, re.I)
    if (not anomaly or not units or not prior or run.get("status") != "success"
            or not isinstance(run.get("summary_day"), str) or not prior[1] < run["summary_day"]
            or reads.layout.raw == "unknown" or not reads.layout.input_file):
        return None
    sample = next((result for slot, result in reads.items() if slot.startswith("sample-")
                   and result["args"].get("path") == reads.layout.input_file), None)
    stem = PurePosixPath(reads.layout.input_file).stem
    baseline = next((result for slot, result in reads.items() if slot.startswith("baseline-")
                     and PurePosixPath(result["args"]["path"]).stem.startswith(stem)
                     and prior[1] in PurePosixPath(result["args"]["path"]).stem), None)
    if not sample or not baseline:
        return None
    field, statistic, factor = anomaly[1], anomaly[2], float(anomaly[3])
    current_header, current = _sample_values(sample, field)
    prior_header, historical = _sample_values(baseline, field)
    if current_header != prior_header or min(len(current), len(historical)) < 8:
        return None
    current_values = [value for _, value in current]
    baseline_values = [value for _, value in historical]
    summarize = mean if statistic == "mean" else median
    now, before = summarize(current_values), summarize(baseline_values)
    if (not isfinite(factor) or factor < 10 or before <= 0 or now / before < 10
            or min(current_values) <= max(baseline_values)
            or abs(log10(now / before) - log10(factor)) > 0.5):
        return None
    return Cause("data_quality", reads.layout.raw,
                 f"The delivered {field} values exhibit a unit-scale anomaly. The current sample {statistic} is "
                 f"{now / before:.1f}x the earlier delivery. Runtime reported an approximately {factor:g}x change "
                 f"and suspected {units[1]} in place of {units[2]}.",
                 [citation(reads["pipeline"], row, "The current run identifies the affected field and suspected unit difference."),
                  citation(sample, sample["output"].strip(), "The delivered sample independently shows the elevated values."),
                  citation(baseline, baseline["output"].strip(), "The earlier delivery supplies only a comparative baseline.")],
                 when, mechanism=f"input:scale:{field}")


def runtime_candidates(reads, alert, run):
    start, cutoff = time_of(run.get("started_at")), time_of(alert["time"])
    if not start or not cutoff:
        return
    settings = _settings(reads.get("config"))
    for row in active_pipeline(reads, alert):
        event, parsed = event_time(row), entry(row)
        if not parsed or not event or not start <= event <= cutoff:
            continue
        level, step, message = parsed
        if settings and level in ("ERROR", "INFO") and (cause := _setting_cause(reads, run, row, step, message, settings, event)):
            yield cause
        if level == "WARN":
            if phase(step) == "summarize" and (cause := _transform(reads, run, row, message, event)):
                yield cause
            if cause := _unit_scale(reads, run, row, message, event):
                yield cause
