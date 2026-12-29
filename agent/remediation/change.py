"""Resolve narrow edits and check their effects using registry evidence."""

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from difflib import unified_diff
import json
from pathlib import PurePosixPath
import re

import yaml

from agent.core.diagnostic_evidence import time_of
from agent.core.practice_evidence import header_columns
from agent.safety.masking import mask_text, mask_value
from agent.tools.base import ToolError


_REDACTIONS = re.compile(r"\[(?:REDACTED|AWS_ACCESS_KEY|API_KEY|PRIVATE_KEY|SLACK_WEBHOOK|CONNECTION_STRING|EMAIL|PHONE|QUARANTINED)\]")
_HEADER = re.compile(r"^diff --git a/(\S+) b/(\S+)$")
_IDENT = r"[A-Za-z_][A-Za-z_0-9]*"
_NUMBER = r"-?\d{1,18}(?:\.\d{1,12})?"
_FILTER = re.compile(
    rf"(?i)WHERE\s+({_IDENT})::date\s*=\s*%s"
    rf"(?:\s+AND\s+({_IDENT})\s*(<=|>=|<>|!=|=|<|>)\s*({_NUMBER}))?\s+GROUP BY\s+1"
)
_SELECT = re.compile(
    rf"(?i)SELECT\s+({_IDENT})::date\s*,\s*SUM\(\s*({_IDENT})\s*\)"
    rf"\s*,\s*COUNT\(\*\)\s+FROM\s+({_IDENT})\s*$"
)
_SETTING = re.compile(r"^\s*([A-Za-z_][\w-]*):[ \t]+(\S.*)$")
_MAPPING = re.compile(rf"""\s*["']({_IDENT})["']\s*:\s*["']({_IDENT})["']\s*,?\s*""")


@dataclass
class Change:
    target: dict | None = None
    patch: str | None = None
    patch_applies: str = "not_applicable"
    proof: str = "not_provable"
    method: str | None = None
    detail: str = "Retrieved evidence does not establish a local correction."
    suggestion: str | None = None
    evidence: tuple = ()
    comparison: dict | None = None  # The published figure now and after the fix, when both could be computed.


def resolve_target(registry, path, setting=None):
    """Check canonical bundle-relative paths without opening the target."""
    if not isinstance(path, str) or mask_text(path) != path or not re.fullmatch(r"[\w./-]+", path, re.ASCII):
        return None
    if setting is not None and mask_text(setting) != setting:
        return None
    parts = path.split("/")
    if any(part in {"", ".", "..", ".git"} or part.lower().startswith(".env") for part in parts):
        return None
    try:
        resolved = registry.adapter.resolve(path)
        canonical = resolved.relative_to(registry.adapter.root).as_posix()
    except (ToolError, OSError, ValueError, RuntimeError):
        return None
    if canonical != path:
        return None
    repo = parts[0] == "repo"
    return {"repository": parts[0] if repo else None,
            "file": "/".join(parts[1:]) if repo else path, "setting": setting}


def make_patch(path, before, after):
    for context in (2, 1):  # A protected line further away must not hide a safe edit.
        rows = unified_diff(before.splitlines(keepends=True), after.splitlines(keepends=True),
                            fromfile=f"a/{path}", tofile=f"b/{path}", n=context)
        patch = "".join(row if row.endswith("\n") else row + "\n\\ No newline at end of file\n" for row in rows)
        if not patch:
            return None
        if mask_text(patch) == patch and not _REDACTIONS.search(patch):
            return patch
    return "[REDACTED] Patch display withheld because its context contains protected content."


def check_patch(registry, path, patch):
    """Role 3 supplies check_patch(path=..., patch=...) and returns a verdict only."""
    if not patch:
        return "not_applicable"
    if _REDACTIONS.search(patch) or mask_text(patch) != patch:
        return "skipped_redacted"
    check = getattr(registry, "check_patch", None)
    if not callable(check):
        return "not_applicable"
    try:
        verdict = check(path=path, patch=patch)
    except (ToolError, OSError, ValueError):
        return "failed"
    return verdict if verdict in ("passed", "failed") else "failed"


def _read(registry, calls, name, **args):
    call = mask_value(registry.call(name, **args))
    calls.append(call)
    return call if call["ok"] and not call["truncated"] and not call["flags"] else None


def _payload(call):
    try:
        return json.loads(call["output"])
    except (TypeError, ValueError):
        return None


def _ref(call, quote):
    return {"stage": "remediation", "call_id": call["call_id"], "quote": quote}


def _trace_calls(calls, name):
    return [call for call in calls if call.get("tool") == name and call.get("ok") is True
            and not call.get("flags") and isinstance(call.get("output"), str)]


def _apply_candidate(registry, calls, path, change, before, after):
    change.patch = make_patch(PurePosixPath(path).relative_to("repo").as_posix() if path.startswith("repo/") else path,
                              before, after)
    change.patch_applies = check_patch(registry, path, change.patch)
    if change.patch is None:
        change.proof = "failed"
    return change


def _cited_edits(trace, evidence):
    for call in _trace_calls(trace, "git_show"):
        quotes = {item["quote"] for item in evidence if item["call_id"] == call["call_id"]}
        path = None
        rows = call["output"].splitlines()
        for index, row in enumerate(rows[:-1]):
            header = _HEADER.fullmatch(row)
            if row.startswith("diff --git "):
                path = f"repo/{header[1]}" if header and header[1] == header[2] else None
            added = rows[index + 1]
            if path and row.startswith("-") and not row.startswith("---") and added.startswith("+") and added in quotes:
                yield path, row[1:], added[1:]


def _source_sql(line):
    return re.sub(r'''^[\s"']+|[\s"']+$''', "", line)


def _match_filter(previous, current, source_lines, index):
    old = _FILTER.fullmatch(_source_sql(previous))
    new = _FILTER.fullmatch(_source_sql(current))
    select = _SELECT.fullmatch(_source_sql(source_lines[index - 1])) if index else None
    if old and new and select and old[1] == new[1] == select[1] and not old[2] and new[2]:
        return select, new
    return None


def _totals(trace, evidence, table):
    cited = {item["call_id"] for item in evidence}
    source = re.compile(rf'\bFROM\s+(?:"{re.escape(table)}"|{re.escape(table)})(?=\s|[);]|$)', re.I)
    for row in _trace_calls(trace, "run_sql"):
        args = row.get("args")
        query = args.get("query") if isinstance(args, dict) else None
        if row["call_id"] not in cited or not isinstance(query, str) or not source.search(query):
            continue
        data = _payload(row)
        if isinstance(data, list) and len(data) == 1 and isinstance(data[0], dict):
            report = data[0]
            if {"day", "raw_count", "raw_total", "summary_count", "summary_total"} <= report.keys():
                yield report


def _amounts(payload):
    try:
        return int(payload["count"]), Decimal(str(payload["total"] or 0)).quantize(Decimal(".01"))
    except (KeyError, TypeError, ValueError, InvalidOperation):
        return None


def _sql_change(registry, calls, trace, evidence):
    candidates = list(dict.fromkeys(_cited_edits(trace, evidence)))
    if len(candidates) != 1:
        return Change()
    path, previous, current = candidates[0]
    target = resolve_target(registry, path)
    change = Change(target=target)
    if not target:
        return change
    change.suggestion = "Review reversal of the evidenced transform edit."
    source = _read(registry, calls, "read_file_head", path=path, n=500)
    if not source:
        change.proof = "failed"
        change.detail = "The identified transform file could not be safely read."
        return change
    before = source["output"].splitlines()
    if before.count(current) != 1:
        change.proof = "failed"
        change.detail = "The current file does not contain exactly one copy of the cited change."
        return change
    index = before.index(current)
    match = _match_filter(previous, current, before, index)
    if not match:
        return change
    select, condition = match
    date_column, value_column, table = select.groups()
    reports = list(_totals(trace, evidence, table))
    if len(reports) != 1:
        return change
    report = reports[0]
    day = report["day"]
    if not isinstance(day, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
        return change
    column, operator, threshold = condition.group(2, 3, 4)
    base = (f'SELECT COUNT(*) AS count, SUM(CAST("{value_column}" AS REAL)) AS total '
            f'FROM "{table}" WHERE substr("{date_column}", 1, 10) = \'{day}\'')
    measured = []
    references = []
    for query in (base + f' AND CAST("{column}" AS REAL) {operator} {threshold}', base):
        call = _read(registry, calls, "run_sql", query=query)
        data = _payload(call) if call else None
        if not isinstance(data, list) or len(data) != 1 or not isinstance(data[0], dict):
            change.proof, change.method = "failed", "counterfactual_query"
            change.detail = "A counterfactual read did not complete."
            return change
        measured.append(_amounts(data[0]))
        references.append(_ref(call, call["output"]))
    expected = [_amounts({"count": report[f"{kind}_count"], "total": report[f"{kind}_total"]})
                for kind in ("summary", "raw")]
    passed = all(measured) and measured == expected and measured[0] != measured[1]
    change.proof, change.method = ("passed" if passed else "failed"), "counterfactual_query"
    change.detail = ("Current and corrected aggregates reproduce the observed summary and raw totals."
                     if passed else "The counterfactual did not reconcile the summary and raw totals.")
    change.evidence = (_ref(source, current), *references)
    if passed:
        after = before.copy()
        after[index] = previous
        # The registry preview normalizes line endings. Only the independent patch
        # check can confirm that this candidate applies to the original bytes.
        return _apply_candidate(registry, calls, path, change, "\n".join(before) + "\n", "\n".join(after) + "\n")
    return change


def _yaml_setting(text, quote):
    matched = _SETTING.fullmatch(quote)
    if not matched:
        return None
    try:
        root = yaml.compose(text, Loader=yaml.SafeLoader)
    except yaml.YAMLError:
        return None
    lines = text.splitlines()

    def find(node, path=(), active=frozenset()):
        if not isinstance(node, yaml.MappingNode) or id(node) in active or len(path) > 12:
            return
        for key, value in node.value:
            if not isinstance(key, yaml.ScalarNode) or not re.fullmatch(r"[A-Za-z_][\w-]*", key.value):
                continue
            names = (*path, key.value)
            line = key.start_mark.line
            if isinstance(value, yaml.ScalarNode) and key.value == matched[1] and lines[line].strip() == quote.strip():
                yield names, line
            elif isinstance(value, yaml.MappingNode):
                yield from find(value, names, active | {id(node)})

    candidates = list(find(root))
    return candidates[0] if len(candidates) == 1 else None


def _baseline(trace, setting, alert_time):
    cutoff = time_of(alert_time)
    if cutoff is None:
        return None, None
    for call in reversed(_trace_calls(trace, "read_runs")):
        if mask_text(call["output"]) != call["output"]:
            continue
        records = _payload(call)
        if not isinstance(records, list):
            continue
        by_start = sorted(((started, row) for row in records if isinstance(row, dict)
                           and (started := time_of(row.get("started_at"))) and started <= cutoff),
                          key=lambda item: item[0], reverse=True)
        if len(by_start) < 2 or by_start[0][0] == by_start[1][0]:
            continue
        active_time, active = by_start[0]
        pipeline = active.get("pipeline")
        if (not isinstance(pipeline, str) or not pipeline
                or any(row.get("pipeline") != pipeline for started, row in by_start if started.date() == active_time.date())):
            continue
        previous = next((row for _, row in by_start[1:]
                         if row.get("pipeline") == pipeline and row.get("status") == "success"
                         and (finished := time_of(row.get("finished_at"))) and finished <= active_time), None)
        if previous:
            value = previous.get("settings")
            for key in setting:
                value = value.get(key) if isinstance(value, dict) else None
            return value, call
    return None, None


def _config_change(registry, calls, trace, evidence, alert_time):
    for seen in _trace_calls(trace, "read_config"):
        args = seen.get("args")
        path = args.get("path") if isinstance(args, dict) else None
        if not resolve_target(registry, path):
            continue
        for ref in evidence:
            if ref["call_id"] != seen["call_id"]:
                continue
            setting = _yaml_setting(seen["output"], ref["quote"])
            if not setting:
                continue
            names, position = setting
            label = ".".join(names)
            target = resolve_target(registry, path, label)
            if target is None:
                continue
            change = Change(target=target, suggestion=f"Review the evidenced configuration setting {label}.")
            old, baseline = _baseline(trace, names, alert_time)
            if type(old) not in (bool, int, float, str):
                return change
            current = _read(registry, calls, "read_config", path=path)
            if not current or _yaml_setting(current["output"], ref["quote"]) != setting:
                change.proof, change.method = "failed", "successful_run_settings"
                change.detail = "The current configuration could not be matched to the cited setting."
                return change
            lines = current["output"].splitlines(keepends=True)
            line = lines[position]
            prefix, _, existing = line.partition(":")
            encoded = json.dumps(old, allow_nan=False) if type(old) is not float or abs(old) < float("inf") else None
            if encoded is None or encoded == existing.strip() or _REDACTIONS.search(encoded) or mask_text(encoded) != encoded:
                return change
            lines[position] = f"{prefix}: {encoded}" + ("\n" if line.endswith("\n") else "")
            change.proof, change.method = "passed", "successful_run_settings"
            change.detail = "The previous successful run recorded this setting value."
            change.evidence = (
                _ref(current, ref["quote"]),
                {"stage": "diagnosis", "call_id": baseline["call_id"], "quote": baseline["output"]},
            )
            return _apply_candidate(registry, calls, path, change, current["output"], "".join(lines))
    return Change()


def _mapping_change(registry, calls, trace, evidence):
    edits = list(dict.fromkeys(_cited_edits(trace, evidence)))
    path, previous, current = edits[0] if len(edits) == 1 else (None, "", "")
    target = resolve_target(registry, path)
    change = Change(target=target, suggestion="Review the evidenced input column mapping." if target else None)
    cited = {ref["call_id"] for ref in evidence}
    schemas = [call for call in _trace_calls(trace, "check_schema") if call["call_id"] in cited]
    headers = [call for call in _trace_calls(trace, "read_file_head")
               if call["call_id"] in cited and len(call["output"].splitlines()) == 1]
    if len(schemas) != 1 or len(headers) != 1:
        return change
    schema = _payload(schemas[0])
    table = next(iter(schema.values())) if isinstance(schema, dict) and len(schema) == 1 else None
    columns = table.get("columns") if isinstance(table, dict) else None
    if not isinstance(columns, list) or not all(
        isinstance(column, dict) and isinstance(column.get("name"), str) for column in columns
    ):
        return change
    observed = header_columns(headers[0]["output"])
    expected = [column["name"] for column in columns]
    header_args = headers[0].get("args")
    input_path = header_args.get("path") if isinstance(header_args, dict) else None
    if observed and expected and observed != expected and resolve_target(registry, input_path):
        change.suggestion = "Ask the source owner to confirm and align the column mapping with the declared contract."
        change.detail = "The cited header differs from the contract. The evidence does not establish the intended mapping."

    old_map, new_map = _MAPPING.fullmatch(previous), _MAPPING.fullmatch(current)
    if not target or not old_map or not new_map or old_map[1] != new_map[1] or old_map[2] == new_map[2]:
        return change
    if observed.count(old_map[1]) != 1 or len(observed) != len(set(observed)):
        return change
    corrected = [old_map[2] if column == old_map[1] else column for column in observed]
    deployed = [new_map[2] if column == new_map[1] else column for column in observed]
    source = _read(registry, calls, "read_file_head", path=path, n=500)
    before = source["output"].splitlines() if source else []
    passed = corrected == expected and deployed != expected and before.count(current) == 1
    change.proof, change.method = ("passed" if passed else "failed"), "header_mapping"
    change.detail = ("The corrected mapping matches the header to the declared column order."
                     if passed else "The corrected mapping or its source did not match the retrieved evidence.")
    if not passed:
        return change
    change.suggestion = "Review reversal of the evidenced input column mapping edit."
    change.evidence = (_ref(source, current),)
    after = before.copy()
    after[before.index(current)] = previous
    return _apply_candidate(registry, calls, path, change, "\n".join(before) + "\n", "\n".join(after) + "\n")


def find_change(registry, calls, trace, evidence, action, domain, alert_time=None):
    if action == "config_change":
        return _config_change(registry, calls, trace, evidence, alert_time)
    if action == "code_change":
        if domain == "schema_contract":
            return _mapping_change(registry, calls, trace, evidence)
        if domain == "sql_transform":
            return _sql_change(registry, calls, trace, evidence)
    return Change()
