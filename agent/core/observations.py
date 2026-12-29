"""Deterministic diagnostic checks over scoped, sanitized bundle observations."""
import csv
from dataclasses import dataclass, field
import json
import math
import operator
import re

import yaml

from agent.core.diagnostic_evidence import Cause, citation, lines, run_evidence, time_of
from agent.core.practice_evidence import header_columns

_OPERATORS = {"eq": operator.eq, "lte": operator.le, "gte": operator.ge}
_DOMAINS = {
    "configuration": "infra_config", "watermark": "data_pipeline", "checkpoint": "data_pipeline",
    "quality": "data_quality", "schema": "schema_contract", "datatype": "schema_contract",
}


@dataclass
class Observations:
    candidates: list[Cause] = field(default_factory=list)
    records: list[dict] = field(default_factory=list)
    conflicting: bool = False

    def record(self, kind, subject, refs, status):
        self.records.append({"kind": kind, "subject": subject, "status": status, "evidence": refs})


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Ambiguous duplicate key")
        result[key] = value
    return result


class _UniqueYaml(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        return _unique_pairs(self.construct_pairs(node, deep=deep))



def _value(result):
    rows = lines(result)
    if not rows:
        return None
    text = "\n".join(rows[1:] if rows[0].startswith("# ") and result["tool"] == "read_metrics" else rows)
    try:
        return json.loads(text, object_pairs_hook=_unique_pairs)
    except ValueError:
        if result["tool"] != "read_config":
            return None
        try:
            return yaml.load(text, Loader=_UniqueYaml)
        except (ValueError, TypeError, yaml.YAMLError, RecursionError):
            return None


def _records(result, keys):
    obj = _value(result)
    if isinstance(obj, dict):
        for key in keys:
            if isinstance(obj.get(key), list):
                obj = obj[key]
                break
        else:
            obj = [obj]
    if not isinstance(obj, list) and result and result["tool"] == "read_metrics":
        rows = lines(result)
        if len(rows) > 2 and "," in rows[1]:
            obj = list(csv.DictReader(rows[1:]))
    return [item for item in obj if isinstance(item, dict)] if isinstance(obj, list) else []


def _ref(result, why):
    # Quote the parsed artifact. A nearby line from a different record is not a substitute.
    text = result["output"]
    return citation(result, text, why) if 0 < len(text) <= 1600 else None


def _scalar(value):
    if type(value) is bool or type(value) in (int, float) and math.isfinite(value):
        return value
    if not isinstance(value, str) or len(value) > 160 or "[REDACTED]" in value:
        return None
    try:
        numeric = float(value)
        return numeric if math.isfinite(numeric) else value
    except ValueError:
        return value


def _in_scope(row, run, alert_time):
    # A subject name alone does not identify a run. Prefer a run id, then a bounded timestamp.
    run_id = row.get("run_id")
    if run_id is not None:
        if run_id != run.get("run_id"):
            return False
    raw_stamp = row.get("time") or row.get("timestamp")
    stamp = time_of(raw_stamp)
    start = time_of(run.get("started_at"))
    if raw_stamp is not None and stamp is None:
        return False
    if stamp and (stamp > alert_time or start and stamp < start):
        return False
    return bool(run_id is not None or stamp and start)


def _thresholds(reads, run, stamp, observations):
    measurements = []
    policies = {}
    for slot, result in reads.items():
        if result["tool"] == "read_config":
            for row in _records(result, ("checks", "policies")):
                key = (row.get("component"), row.get("check", row.get("name")))
                if not all(isinstance(item, str) and item for item in key):
                    continue
                kind, operator_name, threshold = row.get("kind"), row.get("operator"), _scalar(row.get("expected", row.get("limit")))
                unit = row.get("unit")
                if (kind in ("timeout", *_DOMAINS) and isinstance(operator_name, str) and operator_name in _OPERATORS
                        and threshold is not None and (unit is None or isinstance(unit, str))):
                    policies.setdefault(key, []).append((kind, operator_name, threshold, unit, result))
        elif result["tool"] == "read_metrics" or slot.startswith(("state-", "log-")):
            rows = _records(result, ("observations", "measurements", "checks"))
            if not rows and slot.startswith("log-"):
                for line in lines(result):
                    try:
                        item = json.loads(line, object_pairs_hook=_unique_pairs)
                    except ValueError:
                        continue
                    if isinstance(item, dict):
                        rows.append(item)
            for row in rows:
                if _in_scope(row, run, stamp):
                    measurements.append((result, row))
                    state = row.get("status", row.get("outcome"))
                    if isinstance(state, str) and state.casefold() in {"failed", "violated", "violation"}:
                        ref = _ref(result, "Current-run telemetry reports a failed check; its cause is undetermined.")
                        if ref:
                            observations.record("check", str(row.get("check") or row.get("name") or "unnamed"),
                                                [ref], "reported_failure")

    for key, definitions in policies.items():
        subject, name = key
        rows = [(result, row) for result, row in measurements
                if row.get("component") == subject and row.get("check", row.get("name")) == name]
        if not rows:
            continue
        if len({definition[:4] for definition in definitions}) > 1:
            observations.conflicting = True
            observations.record("policy", name, [], "contradictory")
            continue
        kind, op, bound, unit, config = definitions[0]
        checked = []
        for result, row in rows:
            actual = _scalar(row.get("observed", row.get("value")))
            if actual is None or row.get("unit") != unit:
                continue
            value, limit = actual, bound
            if kind in {"checkpoint", "watermark"} and isinstance(actual, str) and isinstance(bound, str):
                value, limit = time_of(actual), time_of(bound)
                if value is None or limit is None:
                    continue
            elif (isinstance(value, str) != isinstance(limit, str)
                  or isinstance(value, bool) != isinstance(limit, bool)
                  or op != "eq" and isinstance(value, (str, bool))):
                continue
            reference = _ref(result, "The current execution recorded this measurement.")
            if reference:
                checked.append((actual, _OPERATORS[op](value, limit), reference))
        config_ref = _ref(config, "The deployed policy specifies the acceptance condition.")
        if not checked or not config_ref:
            continue
        outcomes = {passed for _, passed, _ in checked}
        statuses = "contradictory" if len(outcomes) > 1 else "passed" if True in outcomes else "violated"
        observations.record(kind, f"{subject}.{name}", [config_ref, *[item[2] for item in checked]], statuses)
        if len(outcomes) > 1:
            observations.conflicting = True
            continue
        if statuses != "violated":
            continue
        # Numeric thresholds establish a degraded outcome. A timeout/configuration/checkpoint
        # claim also needs a terminal run outcome, not just an unrelated dashboard warning.
        if kind not in {"quality", "schema", "datatype"}:
            failed = run.get("failed_checks")
            if (run.get("status") not in {"failed", "skipped", "partial"} or not isinstance(failed, list)
                    or name not in failed):
                continue
            run_ref = run_evidence(reads, run)
            if not run_ref:
                continue
            observations.record("causal_link", f"{subject}.{name}", [run_ref], "blocked")
        actual, _, reference = checked[0]
        domain = (_DOMAINS.get(kind) or
                  ("api_dependency" if subject == reads.layout.api else "other"))
        observations.candidates.append(Cause(
            domain, subject, f"The {kind} check {name!r} on {subject!r} recorded {actual!r}; "
            f"its deployed condition is {op} {bound!r}{f' {unit}' if isinstance(unit, str) else ''}.",
            [config_ref, reference], time_of(run.get("started_at")),
        ))


def _bad_type(value, kind):
    if value is None:
        return False
    if kind in {"INT", "INTEGER", "BIGINT", "SMALLINT"}:
        return not (type(value) is int or isinstance(value, str) and re.fullmatch(r"[+-]?\d+", value))
    if kind in {"NUMERIC", "DECIMAL", "FLOAT", "REAL", "DOUBLE"}:
        return type(_scalar(value)) not in (int, float)
    if kind in {"TIMESTAMP", "DATETIME"}:
        return not (isinstance(value, str) and ("T" in value or " " in value) and time_of(value))
    if kind in {"BOOL", "BOOLEAN"}:
        return not (type(value) is bool or isinstance(value, str) and value.lower() in {"true", "false"})
    return False


def _schema_samples(reads, run, observations):
    schema = reads.get("tables")
    document = _value(schema)
    if not isinstance(document, dict) or not isinstance(document.get("tables"), dict):
        return
    samples = {result["args"].get("path"): result for slot, result in reads.items()
               if slot.startswith("sample-") and lines(result)}
    for table, definition in document["tables"].items():
        if not isinstance(definition, dict):
            continue
        path = definition.get("source_path")
        sample = samples.get(path) if isinstance(path, str) else None
        if not sample or table not in reads.layout.names:
            continue  # Never compare a sample to a table based only on ordering.
        columns = definition.get("columns")
        if not isinstance(columns, list):
            continue
        rows = lines(sample)
        try:
            if rows[0].lstrip().startswith("{"):
                records = [json.loads(line) for line in rows]
                header = set(records[0]) if isinstance(records[0], dict) else set()
                pairing = zip(rows, records)
            else:
                header = set(header_columns(rows[0]))
                delimiter = max(",;\t|", key=rows[0].count)
                pairing = zip(rows[1:], csv.DictReader(rows, delimiter=delimiter, strict=True))
            # Make validation eager so malformed samples can be dropped conservatively.
            records = list(pairing)
        except (ValueError, TypeError, csv.Error):
            continue
        if not header:
            continue
        for column in columns:
            if not isinstance(column, dict) or not isinstance(column.get("name"), str):
                continue
            name = column["name"]
            bad = (rows[0] if name not in header else next((line for line, record in records
                   if isinstance(record, dict) and (_bad_type(record.get(name), str(column.get("type", "")).upper())
                       or record.get(name) in (None, "") and column.get("nullable") is False)), None))
            if bad is None:
                continue
            schema_ref = _ref(schema, "The linked table schema declares this field and its type.")
            if not schema_ref:
                continue
            refs = [schema_ref, citation(sample, bad, "The bounded sample violates the linked schema.")]
            observations.record("schema", f"{table}.{name}", refs, "violated")
            if run.get("status") in {"failed", "partial"} and (
                run.get("failed_input") == path or run.get("failed_component") == table
            ):
                observations.candidates.append(Cause(
                    "schema_contract", table, f"The delivered sample violates the schema for {table}.{name}.",
                    refs, time_of(run.get("started_at")), mechanism=f"schema:{path}:{name}",
                ))
            break


def inspect_observations(reads, run, alert):
    evidence = Observations()
    stamp = time_of(alert["time"])
    if not stamp or not run:
        return evidence
    _thresholds(reads, run, stamp, evidence)
    _schema_samples(reads, run, evidence)
    return evidence
