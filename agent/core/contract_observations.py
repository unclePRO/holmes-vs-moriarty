"""Connect scoped check failures to their recorded observations and contracts."""
import csv
import re

from agent.core.diagnostic_evidence import (
    Cause, active_pipeline, citation, entry, event_time, lines, payload, time_of,
)
from agent.core.layout import phase
from agent.core.observations import _bad_type
from agent.core.runtime_observations import _settings


def inspect_contract_failures(reads, run, alert, observations):
    start = time_of(run.get("started_at"))
    cutoff = time_of(alert["time"])
    if not start or not cutoff:
        return
    for row in active_pipeline(reads, alert):
        parsed = entry(row)
        when = event_time(row)
        if not parsed or not when or not start <= when <= cutoff:
            continue
        level, step, message = parsed
        if level not in {"WARN", "ERROR"}:
            continue
        if cause := _quality(reads, run, row, message, when, observations):
            observations.candidates.append(cause)
        if level == "ERROR" and phase(step) == "validate" and run.get("status") == "failed":
            if cause := _input_type(reads, row, message, when) or _encoding(reads, row, message, when):
                observations.candidates.append(cause)


def _quality(reads, run, row, message, when, observations):
    result = reads.get("quality")
    report = payload(result)
    if (not isinstance(report, dict) or not run.get("run_id") or report.get("run_id") != run["run_id"]
            or reads.layout.raw == "unknown" or report.get("table", report.get("component")) != reads.layout.raw):
        return None
    match = re.match(r"([\w.-]+)\s+(?:failed|violated)\s*:\s*(\S.*)", message, re.I)
    checks = report.get("checks")
    if not isinstance(checks, list):
        return None

    def matches(check):
        if not isinstance(check, dict) or not isinstance(check.get("name"), str):
            return False
        if check.get("run_id", run["run_id"]) != run["run_id"]:
            return False
        if check.get("component", check.get("table", reads.layout.raw)) != reads.layout.raw:
            return False
        if match:
            return check["name"] == match[1]
        # An unnamed warning needs a positive measured count and the same
        # property in the report, not just a failure on the same table.
        for key, count in check.items():
            label = key.removesuffix("_count").removesuffix("_rows")
            if (label != key and type(count) is int and count > 0
                    and re.search(rf"\b{count}\s+{re.escape(label)}\b", message, re.I)):
                return check.get("rows_checked", run.get("rows_out")) == run.get("rows_out")
        return False

    joined = [check for check in checks if matches(check)]
    names = {check["name"] for check in joined}
    if len(names) != 1:
        return None
    name = next(iter(names))
    outcomes = {str(check.get("status")).lower() for check in checks if isinstance(check, dict)
                and check.get("name") == name and check.get("run_id", run["run_id"]) == run["run_id"]
                and check.get("component", check.get("table", reads.layout.raw)) == reads.layout.raw}
    refs = [
        citation(reads["pipeline"], row, "The active run reports what the check found."),
        citation(result, result["output"].strip(), "The independent check report identifies the same run and table."),
    ]
    if outcomes & {"passed", "success", "ok"}:
        observations.conflicting = True
        observations.record("quality", name, refs, "contradictory")
    elif outcomes == {"failed"}:
        return Cause("data_quality", reads.layout.raw, f"Data quality check {name} failed: {match[2] if match else message}.",
                     refs, when, mechanism=f"quality:{name}")
    return None


def _input_type(reads, row, message, when):
    schema = reads.get("schema")
    document = payload(schema)
    table = document.get(reads.layout.raw) if isinstance(document, dict) else None
    if not isinstance(table, dict) or not isinstance(table.get("columns"), list):
        return None
    sample = next((result for slot, result in reads.items() if slot.startswith("sample-")
                   and result["args"].get("path") == reads.layout.input_file and lines(result)), None)
    if not sample:
        return None
    declaration = re.search(r"""['"]([^'"]+)['"]\s+expect(?:s|ed)?\s+([A-Z]+)\b""", message, re.I)
    required = re.search(r"""\b(?:not null|primary[_ ]key)\b.*?\bcolumn\s+['"]([^'"]+)['"]""", message, re.I)
    if declaration:
        name, kind = declaration.groups()
        kind = kind.upper()
        if not any(isinstance(col, dict) and col.get("name") == name
                   and str(col.get("type")).upper() == kind for col in table["columns"]):
            return None
    elif required:
        name, kind = required[1], "NOT NULL"
        if not any(isinstance(col, dict) and col.get("name") == name
                   and (col.get("nullable") is False or col.get("primary_key") is True) for col in table["columns"]):
            return None
    else:
        return None
    rows = lines(sample)
    try:
        delimiter = max(",;\t|", key=rows[0].count)
        records = csv.DictReader(rows, delimiter=delimiter, strict=True)
        invalid = next((record for record in records if None not in record
                        and None not in record.values() and name in record
                        and (not record[name].strip() if kind == "NOT NULL" else _bad_type(record[name], kind))), None)
    except csv.Error:
        return None
    if invalid is None:
        return None
    return Cause(
        "schema_contract", reads.layout.source, f"The input violates its field type contract. {message}.",
        [citation(reads["pipeline"], row, "Validation identified the field and incompatible values."),
         citation(schema, schema["output"].strip(), "The current schema declares the expected field type."),
         citation(sample, sample["output"].strip(), "The delivered sample contains values incompatible with that type.")],
        when, mechanism=f"input-type:{name}",
    )


def _encoding(reads, row, message, when):
    setting = _settings(reads.get("config")).get("encoding")
    codec = re.search(r"""['"]([\w-]+)['"]\s+codec can(?:not|'t) decode\b""", message, re.I)
    if not setting or not codec or not isinstance(setting[0], str):
        return None
    if codec[1].replace("-", "").lower() != setting[0].replace("-", "").lower():
        return None
    return Cause("schema_contract", reads.layout.source,
                 f"The delivered input failed its configured {setting[0]} encoding contract. {message}.",
                 [citation(reads["pipeline"], row, "The active decoder reports bytes incompatible with the configured codec."),
                  citation(reads["config"], setting[1], "The deployed parser declares this encoding.")],
                 when, mechanism="input:encoding")
