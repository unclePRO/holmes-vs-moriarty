"""Interpret Member D's tool envelopes for the synthetic sales practice bundle."""
import csv
from dataclasses import dataclass
import json
import re

INPUT_HEADER = {"path": "data/incoming/sales.csv", "n": 1}
PRACTICE_TOOLS = {
    "read_logs": ("Read pipeline error lines around the alert.", {"file": "logs/pipeline.log", "n": 50, "grep": " ERROR "}),
    "read_runs": ("Read recorded pipeline runs and inspect the latest result.", {"n": 50}),
    "check_schema": ("Read required columns for the sales_raw schema.", {"table": "sales_raw"}),
    "read_file_head": ("Read just the incoming sales CSV header.", INPUT_HEADER),
}

_MISSING_COLUMN = re.compile(r" ERROR validate Column '([^']+)' not found in source$")


def usable_result(result: dict) -> bool:
    """Flagged lines are already removed by Member D's tripwire, so the rest stays usable."""
    if not result["ok"]:
        return False
    if not result["truncated"]:
        return True
    # These tools deliberately return bounded recent records or one input header.
    args = result["args"]
    return "[TRUNCATED]" not in result["output"] and (
        result["tool"] == "read_file_head" and args.get("n") in {1, 16}
        and str(args.get("path", "")).startswith(("data/incoming/", "data/archive/"))
        and len(result["output"].splitlines()) == args["n"]
        or result["tool"] == "read_logs" and not args.get("grep")
        or result["tool"] == "read_runs"
    )


def _latest(results: list[dict], name: str) -> dict | None:
    return next((
        result for result in reversed(results)
        if result["tool"] == name and result["args"] == PRACTICE_TOOLS[name][1]
        and usable_result(result)
    ), None)


def _decoded(result: dict):
    try:
        return json.loads(result["output"])
    except ValueError:
        return None


@dataclass(frozen=True)
class ColumnCheck:
    schema: dict
    header: dict
    missing: set[str]


def header_columns(line: str) -> list[str]:
    """Read field names from a delimited header or from the first JSON-lines record."""
    if line.lstrip().startswith("{"):
        try:
            return [str(name) for name in json.loads(line)]
        except ValueError:
            return []
    delimiter = max(",;\t|", key=line.count)
    try:
        return next(csv.reader([line], delimiter=delimiter, strict=True), [])
    except csv.Error:
        return []


def column_check(results: list[dict]) -> ColumnCheck | None:
    """Compare the table contract with the header of the file that was delivered."""
    def last(tool, wanted=lambda args: True):
        return next((item for item in reversed(results)
                     if item["tool"] == tool and wanted(item["args"]) and usable_result(item)), None)

    schema = last("check_schema")
    header = last("read_file_head", lambda args: args.get("n") == 1)
    if not schema or not header:
        return None
    data = _decoded(schema)
    table = next(iter(data.values()), None) if isinstance(data, dict) and len(data) == 1 else None
    columns = table.get("columns") if isinstance(table, dict) else None
    if not isinstance(columns, list) or not columns or not all(
        isinstance(column, dict) and isinstance(column.get("name"), str) for column in columns
    ):
        return None
    observed = header_columns(header["output"])
    if not observed or not all(observed):
        return None
    missing = {column["name"] for column in columns}.difference(observed)
    return ColumnCheck(schema, header, missing)


def validation_error(results: list[dict]) -> tuple[dict | None, str, str | None]:
    logs = _latest(results, "read_logs")
    if logs:
        for line in reversed(logs["output"].splitlines()):
            if " ERROR validate " in line:
                match = _MISSING_COLUMN.search(line)
                return logs, line, match[1] if match else None
    return None, "", None


def practice_observations(results: list[dict]):
    logs, line, missing_column = validation_error(results)
    runs = _latest(results, "read_runs")
    if runs:
        data = _decoded(runs)
        latest = data[-1] if isinstance(data, list) and data else None
        error = latest.get("error") if isinstance(latest, dict) and latest.get("status") == "failed" else None
        if isinstance(error, str) and _MISSING_COLUMN.fullmatch(f" ERROR validate {error}"):
            yield ("missing_required_columns", "input_columns", "indirect_support",
                   "The latest run reports a missing input column.", [runs["call_id"]])
    if logs:
        yield ("upstream_extract_failure", "failed_step", "direct_contradiction",
               "The pipeline reached validation and reported an error there.", [logs["call_id"]])
        if missing_column:
            yield ("missing_required_columns", "input_columns", "indirect_support",
                   "The validation log names a missing input column.", [logs["call_id"]])
            yield ("validation_timeout", "validation_error", "direct_contradiction",
                   "The validator reported a missing column as the failure reason.", [logs["call_id"]])
        elif re.search(r"\b(?:timeout|timed out)\b", line, re.IGNORECASE):
            yield ("validation_timeout", "validation_error", "direct_support",
                   "The validation log reports a timeout.", [logs["call_id"]])

    check = column_check(results)
    if check is None:
        return
    sources = [check.schema["call_id"], check.header["call_id"]]
    if not check.missing:
        yield ("missing_required_columns", "input_columns", "direct_contradiction",
               "The CSV header contains all columns defined in the table schema.", sources)
    elif missing_column in check.missing:
        yield ("missing_required_columns", "input_columns", "direct_support",
               f"The schema and CSV header confirm the validator's missing column: {missing_column}.",
               [*sources, logs["call_id"]])
    else:
        yield ("missing_required_columns", "input_columns", "indirect_support",
               "The schema and CSV header disagree; the validation error is unconfirmed.", sources)



def missing_column_finding(results: list[dict], *, error: tuple | None = None) -> dict:
    """Build exact citations for the missing-column hypothesis selected by the client."""
    logs, line, missing = error if error is not None else validation_error(results)
    check = column_check(results)
    if not logs or not check or missing not in check.missing:
        return {}
    # The missing column is taken from the validator and checked against both tools.
    schema_rows = check.schema["output"].splitlines(keepends=True)
    expected = next(
        ("".join(schema_rows[index:index + 2]).strip() for index, row in enumerate(schema_rows)
         if f'"name": {json.dumps(missing)}' in row),
        None,
    )
    if not expected:
        return {}
    return {
        "hypothesis": "missing_required_columns",
        "cause": f"Input validation failed because the source CSV header lacks the required {missing!r} column.",
        "component": "validate",
        "evidence": [
            {"call_id": result["call_id"], "quote": quote, "why_it_supports": explanation}
            for result, quote, explanation in [
                (check.schema, expected, "The schema requires the column."),
                (check.header, check.header["output"], "The input header does not contain the column."),
                (logs, line, "The validator failed on the same missing column."),
            ]
        ],
    }
