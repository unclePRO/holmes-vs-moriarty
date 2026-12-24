"""Conservative reasoning over the Phase 1 inventory of approved evidence."""

import csv
from datetime import date, datetime
import json
from pathlib import PurePosixPath
import re

from agent.core.diagnostic_evidence import Cause, citation, time_of
from agent.core.grounding import source_identity


def _reference(item):
    ref = item["evidence"]
    return {**ref, "why_it_supports": "This approved artifact directly records the observation."}


def _run_reference(reads, run):
    result = reads.get("runs")
    if not result or not result["ok"]:
        return None
    text = result["output"]
    try:
        records = json.loads(text)
    except ValueError:
        return None
    if not isinstance(records, list):
        return None
    if sum(isinstance(row, dict) and row.get("run_id") == run.get("run_id") for row in records) != 1:
        return None
    marker = json.dumps(run.get("run_id"))
    position = text.find(marker)
    start, end = text.rfind("{", 0, position), text.find("}", position)
    if start >= 0 and end > start and end - start < 1600:
        return citation(result, text[start:end + 1], "The run record links this input to the failed execution.")
    return None


def _table_for_sample(source, definitions):
    """Use explicit linkage or a unique table/file name. Never guess by position."""
    matches = []
    stem = PurePosixPath(source).stem.casefold()
    for table, definition in definitions.items():
        if not isinstance(definition, dict):
            continue
        path = definition.get("source_path")
        if path == source or (not path and stem == table.casefold()):
            matches.append((table, definition))
    return matches[0] if len(matches) == 1 else None


def _sample_rows(text, source):
    lines = text.splitlines()
    if not lines:
        return None
    if source.endswith(".jsonl"):
        try:
            rows = [(line, json.loads(line)) for line in lines]
        except ValueError:
            return None
        if not all(isinstance(row, dict) for _, row in rows):
            return None
        return set(rows[0][1]), rows, None
    if not source.endswith((".csv", ".tsv")):
        return None
    delimiter = "\t" if source.endswith(".tsv") else ","
    try:
        header = next(csv.reader([lines[0]], delimiter=delimiter, strict=True))
        rows = [(line, next(csv.reader([line], delimiter=delimiter, strict=True))) for line in lines[1:17]]
    except (csv.Error, StopIteration):
        return None
    if not header or len(set(header)) != len(header):
        return None
    return set(header), [(line, dict(zip(header, values))) if len(values) == len(header) else (line, None)
                         for line, values in rows], header


def _invalid(value, column):
    if value is None or value == "":
        return column.get("nullable") is False
    kind = str(column.get("type", "")).upper()
    if kind in {"INT", "INTEGER", "BIGINT", "SMALLINT"}:
        return not bool(re.fullmatch(r"[+-]?\d+", str(value)))
    if kind in {"NUMERIC", "DECIMAL", "FLOAT", "REAL", "DOUBLE"}:
        try:
            from math import isfinite
            return not isfinite(float(value))
        except (TypeError, ValueError):
            return True
    if kind in {"DATE", "TIMESTAMP", "DATETIME"}:
        try:
            (date.fromisoformat if kind == "DATE" else datetime.fromisoformat)(str(value))
            return False
        except ValueError:
            return True
    if kind in {"BOOL", "BOOLEAN"}:
        return str(value).casefold() not in {"true", "false"}
    return False


def reason_from_inventory(reads, report, run, alert, observations):
    """Interpret current, complete evidence without promoting symptoms to causes."""
    current = [item for item in report["observations"] if item["scope"] == "current"
               and item["completeness"] == "complete"]
    for item in current:
        row = item["value"]
        if not isinstance(row, dict):
            continue
        status = str(row.get("status", row.get("outcome", ""))).casefold()
        if status in {"failed", "violated", "violation"} and (
            item["source"].startswith("metrics/") or item["source"].startswith("quality/")
        ):
            name = str(row.get("check", row.get("name", "unnamed")))
            observations.record("quality_report", name, [_reference(item)], "reported_failure")

    schema_result = reads.get("tables")
    if not schema_result or not schema_result["ok"] or schema_result["truncated"]:
        return
    try:
        schema = json.loads(schema_result["output"])
    except ValueError:
        return
    definitions = schema.get("tables") if isinstance(schema, dict) else None
    if not isinstance(definitions, dict) or len(schema_result["output"]) > 1600:
        return
    for slot, result in reads.items():
        if not slot.startswith("sample-") or not result["ok"] or set(result["flags"]) - {"sample_only"}:
            continue
        source = source_identity(result)
        linked = _table_for_sample(source, definitions)
        if not linked:
            continue
        table, definition = linked
        parsed = _sample_rows(result["output"], source)
        columns = definition.get("columns")
        if not parsed or not isinstance(columns, list):
            continue
        header, rows, ordered = parsed
        problem = None
        for column in columns:
            if isinstance(column, dict) and isinstance(column.get("name"), str) and column["name"] not in header:
                problem = (column["name"], result["output"].splitlines()[0])
                break
        if not problem:
            for line, row in rows:
                if row is None:
                    problem = ("row width", line)
                    break
                for column in columns:
                    if isinstance(column, dict) and isinstance(column.get("name"), str) and _invalid(row.get(column["name"]), column):
                        problem = (column["name"], line)
                        break
                if problem:
                    break
        if not problem:
            continue
        name, quote = problem
        refs = [citation(schema_result, schema_result["output"], "The declared table schema defines the required structure."),
                citation(result, quote, "The delivered sample differs from that structure.")]
        observations.record("schema", f"{table}.{name}", refs, "violated")
        # A linked sample proves an inconsistency. A causal diagnosis also needs the
        # current run to identify this input/component as the failure point.
        linked_failure = run.get("status") in {"failed", "partial"} and (
            run.get("failed_input") == source or run.get("failed_component") == table
        )
        if linked_failure and (run_ref := _run_reference(reads, run)):
            observations.candidates.append(Cause(
                "schema_contract", table, f"The current run failed on a structural violation in {table}.{name}.",
                [*refs, run_ref], time_of(run.get("started_at")), mechanism=f"schema:{source}:{name}"))
