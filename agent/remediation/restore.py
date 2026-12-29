"""Return something to its last known good state, when the bundle itself proves what that state was.

Three general repairs, each checked with read-only calls and never applied:
undo the one commit that broke a file, put back one setting, or correct the name of a delivered file or column.
"""
from __future__ import annotations

import ast
from datetime import datetime
from pathlib import PurePosixPath
import re

import yaml

from agent.core.diagnostic_evidence import time_of
from agent.core.practice_evidence import header_columns
from agent.safety.masking import mask_value
from agent.remediation.change import Change, _apply_candidate, _payload, _read, _ref, _trace_calls, resolve_target

_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
_AGGREGATE = re.compile(r"\b(SUM|AVG|MIN|MAX|ABS|ROUND)\(\s*(?!CASE\b|DISTINCT\b)([A-Za-z_][\w.]*)(?![\w.]*\()", re.I)


def _peek(registry, calls, path, n):
    """The first rows of a file. Being cut short is expected here."""
    call = mask_value(registry.call("read_file_head", path=path, n=n))
    calls.append(call)
    return call if call["ok"] and not call["flags"] else None


class History:
    """The failing run, and the successful runs before it."""

    def __init__(self, registry, calls, alert_time) -> None:
        self.call = _read(registry, calls, "read_runs", n=50)
        records = _payload(self.call) if self.call else None
        cutoff = time_of(alert_time)
        dated = sorted(((start, row) for row in records or [] if isinstance(row, dict) and (start := time_of(row.get("started_at")))
                        and (cutoff is None or start <= cutoff)), key=lambda item: item[0])
        self.active = dated[-1][1] if dated else {}
        self.started = dated[-1][0] if dated else None
        self.good = [row for _, row in dated[:-1] if row.get("status") == "success" and row.get("pipeline") == self.active.get("pipeline")]
        self.last_good = time_of(self.good[-1].get("finished_at")) if self.good else None

    def refs(self):
        return [_ref(self.call, f'"run_id": "{self.good[-1]["run_id"]}"')] if self.good and self.good[-1].get("run_id") else []

    def is_good(self, day) -> bool:
        return any(str(row.get("started_at", ""))[:10] == day for row in self.good)


# ------------------------------------------------------------------ undo one commit

def _single_file(diff):
    """The path and hunks of a commit that edits exactly one file, or None."""
    paths = re.findall(r"^diff --git a/(\S+) b/(\S+)$", diff, re.M)
    if len(paths) != 1 or paths[0][0] != paths[0][1] or re.search(r"^(?:new|deleted) file mode|^Binary files", diff, re.M):
        return None
    hunks, rows = [], None
    for row in diff.splitlines():
        if start := _HUNK.match(row):
            rows = []
            hunks.append((int(start[3]), rows))
        elif rows is not None and row[:1] in {" ", "+", "-", ""} and not row.startswith("-- "):
            rows.append(row or " ")
    return (paths[0][0], hunks) if hunks else None


def _commit_time(diff):
    """When the commit was made, in the clock time that the run records use."""
    stamp = re.search(r"^CommitDate:\s+\w{3} (\w{3} +\d+ [\d:]+ \d{4})", diff, re.M)
    try:
        return datetime.strptime(stamp[1], "%b %d %H:%M:%S %Y") if stamp else None
    except ValueError:
        return None


def _undo(text, hunks):
    """The file before the commit. Every line the commit left behind must still be in place."""
    rows = text.splitlines()
    for start, changes in reversed(hunks):
        old = [row[1:] for row in changes if row[0] in " -"]
        new = [row[1:] for row in changes if row[0] in " +"]
        while new and old and start - 1 + len(new) > len(rows) and not new[-1] and not old[-1]:
            new.pop()
            old.pop()
        if rows[start - 1:start - 1 + len(new)] != new:
            return None
        rows[start - 1:start - 1 + len(new)] = old
    return "\n".join(rows) + "\n"


def _query(source, path):
    """The one SELECT held in a file, without running the file."""
    if path.endswith(".sql"):
        found = [source]
    else:
        try:
            tree = ast.parse(source)
        except (SyntaxError, ValueError):
            return None
        found = [node.value for node in ast.walk(tree) if isinstance(node, ast.Constant) and isinstance(node.value, str)
                 and re.search(r"\bSELECT\b.*\bFROM\b.*\bGROUP BY\b", node.value, re.I | re.S)]
    return found[0] if len(found) == 1 else None


def _portable(query, day):
    """The same query for the read-only SQLite copy of the tables, or None when it uses something we cannot translate."""
    found = re.search(r"\bSELECT\b", query, re.I)
    if not found or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(day)):
        return None
    text = re.split(r"\bON\s+CONFLICT\b|;", query[found.start():], maxsplit=1, flags=re.I)[0]
    # Only used when the result equals the loaded total, so a wrong reading of the time zone cannot pass.
    text = re.sub(r"\(\s*([A-Za-z_][\w.]*)\s+AT TIME ZONE\s+'[^']*'\s*\)::date\b", r"substr(\1, 1, 10)", text, flags=re.I)
    text = re.sub(r"([A-Za-z_][\w.]*)::date\b", r"substr(\1, 1, 10)", text)
    text = re.sub(r"\bDATE\(\s*([A-Za-z_][\w.]*)\s*\)", r"substr(\1, 1, 10)", text, flags=re.I)
    text = re.sub(r"%s|%\(\w+\)s|\$1|(?<!:):[a-z_]\w*", f"'{day}'", text)
    text = _AGGREGATE.sub(r"\1(CAST(\2 AS REAL)", text).replace("::numeric", "").replace("::float", "")
    text = re.sub(r"(?<![\w.'(])([A-Za-z_][\w.]*)\s*(<=|>=|<>|!=|=|<|>)\s*(-?\d+(?:\.\d+)?)(?![\w'-])", r"CAST(\1 AS REAL) \2 \3", text)
    return None if "::" in text or re.search(r"\binterval\b|\bdate_trunc\b", text, re.I) else text


def _result(registry, calls, query, day):
    """(count, total, call) for the day, (0, 0, call) when the query returns nothing for it."""
    query = _portable(query, day) if query else None
    call = _read(registry, calls, "run_sql", query=query) if query else None
    rows = _payload(call) if call else None
    if not isinstance(rows, list) or len(rows) > 1:
        return None
    if not rows:
        return 0, 0.0, call
    numbers = [value for value in list(rows[0].values())[1:] if isinstance(value, (int, float))]
    counts, totals = [value for value in numbers if isinstance(value, int)], [value for value in numbers if isinstance(value, float)]
    return (counts[-1], totals[0], call) if len(counts) == 1 and len(totals) == 1 else None


def _reported(trace):
    """The loaded and published figures that the diagnosis already compared."""
    for call in _trace_calls(trace, "run_sql"):
        rows = _payload(call)
        if isinstance(rows, list) and len(rows) == 1 and isinstance(rows[0], dict) and {"day", "raw_count", "raw_total"} <= rows[0].keys():
            return rows[0]
    return None


def _commits(registry, calls, trace, evidence, history):
    """Commits the diagnosis blames. Without one, the only commit since the last good run, if the error names its file."""
    cited = {ref["call_id"] for ref in evidence}
    named = [str((call.get("args") or {}).get("commit", "")) for call in _trace_calls(trace, "git_show") if call["call_id"] in cited]
    said = " ".join(ref["quote"] for ref in evidence)
    named += re.findall(r"\bcommit ([0-9a-f]{7,40})\b", said)
    if named:
        return list(dict.fromkeys(name[:40] for name in named if name)), None
    log = _read(registry, calls, "git_log", n=10)
    recent = re.findall(r"^([0-9a-f]{40})\b", log["output"], re.M)[:3] if log else []
    return recent, said


def undo_commit(registry, calls, trace, evidence, history):
    if not history.good or history.started is None:
        return None
    commits, must_name = _commits(registry, calls, trace, evidence, history)
    options = []
    for commit in commits[:3]:
        shown = _read(registry, calls, "git_show", commit=commit)
        parsed = _single_file(shown["output"]) if shown else None
        when = _commit_time(shown["output"]) if shown else None
        if not parsed or when is None or when > history.started:
            continue
        if must_name is not None and parsed[0] not in must_name:
            continue
        # The old version worked in the last good run and the new one never did.
        options.append((commit, shown, *parsed, history.last_good <= when))
    if must_name is not None:
        options = [option for option in options if option[4]]
    if len(options) != 1:
        return None
    commit, shown, name, hunks, proven = options[0]
    path = f"repo/{name}"
    target = resolve_target(registry, path)
    source = _read(registry, calls, "read_file_head", path=path, n=500) if target else None
    before = source["output"].rstrip("\n") + "\n" if source else ""
    after = _undo(before, hunks) if source else None
    if not after or after == before:
        return None
    change = Change(target=target, proof="passed", method="last_known_good_version",
                    suggestion=f"Undo commit {commit[:7]} in {name}. This brings back the version that earlier runs used.",
                    detail=(f"{len(history.good)} earlier runs succeeded with the previous version of {name}. "
                            f"Commit {commit[:7]} came after the last of them, and the next run went wrong."))
    marker = next((row for row in shown["output"].splitlines() if row[:1] in "+-" and row[:3] not in {"+++", "---"} and row[1:].strip()), "")
    change.evidence = tuple([*([_ref(shown, marker)] if marker else []), *history.refs()])

    report = _reported(trace)
    if report and report.get("raw_total") is not None:
        now, then = _query(before, name), _query(after, name)
        good = _result(registry, calls, then, report["day"])
        if good and good[0] == report["raw_count"] and abs(good[1] - float(report["raw_total"])) < 0.01:
            bad = _result(registry, calls, now, report["day"])
            published = float(report.get("summary_total") or 0)
            reproduced = bool(bad and abs(bad[1] - published) < 0.01 and bad[:2] != good[:2])
            # A commit that may have been deployed later needs both queries to reproduce what was observed.
            proven = proven or reproduced
            day = report["day"]
            change.detail = (f"The previous query was rerun read-only on the loaded rows for {day}. It gives {good[1]:.2f}, "
                             "which equals the loaded total.")
            if reproduced:
                change.method = "counterfactual_query"
                change.detail += f" The current query gives {bad[1]:.2f}, the wrong figure that was published."
            else:
                change.detail += (f" The current query's fault does not show in the local copy, so this also relies on {len(history.good)} "
                                  "earlier runs that succeeded with the previous version.")
            change.comparison = {"label": f"Published total for {day}", "now": round(published, 2), "after": round(good[1], 2),
                                 "expected": round(float(report["raw_total"]), 2)}
            change.evidence += tuple(_ref(item[2], item[2]["output"]) for item in (bad, good) if item and item[2]["output"].strip() not in {"", "[]"})
    return _apply_candidate(registry, calls, path, change, before, after) if proven else None


# ------------------------------------------------------------------ put back one setting

def _settings(text):
    """Every scalar setting as (path, line number, text after the colon), keeping repeated keys."""
    try:
        root = yaml.compose(text, Loader=yaml.SafeLoader)
    except yaml.YAMLError:
        return []

    def walk(node, path=()):
        if isinstance(node, yaml.MappingNode) and len(path) < 12:
            for key, value in node.value:
                if isinstance(value, yaml.ScalarNode):
                    yield (*path, str(key.value)), key.start_mark.line, value.value
                else:
                    yield from walk(value, (*path, str(key.value)))
    return list(walk(root))


def _similar(value):
    """Other values of the same kind: the same separators and at least 60% of the same words."""
    words = re.findall(r"[A-Za-z0-9]+", value)
    if len(words) < 3:
        return None
    pattern = re.sub(r"[A-Za-z0-9]+", r"([A-Za-z0-9]+)", re.sub(r"([^A-Za-z0-9])", r"\\\1", value))
    return words, re.compile(rf"(?<![A-Za-z0-9]){pattern}")


def _earlier_value(registry, calls, trace, history, key, value):
    """What this setting was while the pipeline worked, and where that is written. None unless there is one answer."""
    found, similar = {}, _similar(value)
    names = sorted({str((call.get("args") or {}).get("file")) for call in _trace_calls(trace, "read_logs")})
    exact = re.compile(rf"(?<!\w){re.escape(key)}\s*[=:]\s*['\"]?([^\s,;'\")]+)")

    def look(call, row):
        hits = [hit for hit in exact.findall(row)]
        if similar:
            for hit in similar[1].finditer(row):
                same = sum(old == new for old, new in zip(hit.groups(), similar[0]))
                if len(similar[0]) * 0.6 <= same < len(similar[0]):
                    hits.append(hit[0])
        for hit in hits:
            if hit != value:
                found.setdefault(hit, []).append(_ref(call, row))

    for name in names:
        call = _read(registry, calls, "read_logs", file=name, n=500)
        for row in call["output"].splitlines() if call else []:
            if history.is_good(row[:10]) and not re.search(r"\b(?:WARN|ERROR)\b", row):
                look(call, row)
    lineage = _read(registry, calls, "lineage")
    for row in lineage["output"].splitlines() if lineage else []:
        look(lineage, row.strip())
    folder = _read(registry, calls, "list_files", dir="changes")
    for path in re.findall(r"^(?:changes/)?[\w./-]+\.(?:json|md|txt|log)$", folder["output"], re.M)[:3] if folder else []:
        call = _read(registry, calls, "read_file_head", path=path if path.startswith("changes/") else f"changes/{path}", n=500)
        for row in call["output"].splitlines() if call else []:
            moved = re.search(rf"\bfrom\s+['\"]?(\S+?)['\"]?\s+to\s+['\"]?{re.escape(value)}(?![\w/])", row)
            if moved and re.search(rf"(?<!\w){re.escape(key)}(?!\w)", row):
                found.setdefault(moved[1], []).append(_ref(call, row.strip()))
    return next(iter(found.items())) if len(found) == 1 else None


def restore_setting(registry, calls, trace, evidence, history):
    if not history.good:
        return None
    seen = {call["call_id"]: call for call in _trace_calls(trace, "read_config")}
    ref = next((item for item in evidence if item["call_id"] in seen), None)
    path = (seen[ref["call_id"]].get("args") or {}).get("path") if ref else None
    if not ref or not resolve_target(registry, path):
        return None
    current = _read(registry, calls, "read_config", path=path)
    text = current["output"].rstrip("\n") + "\n" if current else ""
    if text.count(ref["quote"]) != 1:
        return None
    rows, first = text.splitlines(), text[:text.index(ref["quote"])].count("\n")
    last = first + ref["quote"].count("\n")
    said = " ".join(item["quote"] for item in evidence if item is not ref)
    settings, worked = _settings(text), f"{len(history.good)} earlier runs succeeded"
    inside = [item for item in settings if first <= item[1] <= last]
    extra, after = [], None

    disabled = re.fullmatch(r"(\s*)#\s*([A-Za-z_][\w-]*:\s+\S.*)", rows[first])
    if disabled and first == last:
        key = disabled[2].split(":")[0]
        if re.search(rf"\b(?:missing|required|KeyError|not set|undefined)\b", said) and re.search(rf"(?<!\w){re.escape(key)}(?!\w)", said):
            after = [*rows[:first], disabled[1] + disabled[2], *rows[first + 1:]]
            label, method = key, "setting_was_disabled"
            suggestion = f"Turn the setting {key} back on in {path}. It was commented out."
            detail = f"The value is still in the file, only commented out. {worked}, and this one failed because {key} was missing."
    elif inside:
        names, line, value = inside[-1]
        label = ".".join(names)
        repeats = [item for item in settings if item[0] == names]
        raw = rows[line].partition(":")[2].strip()
        if len(repeats) == 2 and repeats[1][1] == line and repeats[0][2] != value:
            start = line
            while start - 1 > repeats[0][1] and rows[start - 1].strip().startswith("#"):
                start -= 1
            after = [*rows[:start], *rows[line + 1:]]
            method = "repeated_setting"
            suggestion = f"Remove the second {label} from {path}, so that {repeats[0][2]} applies again."
            detail = f"{label} is set twice and the later value {value} wins. {worked}, and this run failed on {value}."
        elif raw.lower() in {"no", "yes", "on", "off", "y", "n"} and re.search(r"\bbool(?:ean)?\b", said):
            after = [*rows[:line], rows[line].replace(raw, f'"{raw}"'), *rows[line + 1:]]
            method = "setting_type"
            suggestion = f'Put quotes around {raw} for {label} in {path}. YAML reads the bare word as true or false.'
            detail = f"Without quotes {raw} loads as {yaml.safe_load(raw)}. With quotes it loads as the text the step expects."
        elif raw == "true" and re.search(rf"(?<!\w){re.escape(names[-1])}\s*=\s*true\b", said, re.I):
            after = [*rows[:line], rows[line].replace("true", "false"), *rows[line + 1:]]
            method = "switch_was_turned_on"
            suggestion = f"Set {label} back to false in {path}."
            detail = f"The run says that {names[-1]}=true stopped it from doing its normal work. {worked} and wrote their rows."
        elif len(repeats) == 1 and (earlier := _earlier_value(registry, calls, trace, history, names[-1], value)):
            old, extra = earlier
            after = [*rows[:line], rows[line].replace(value, old), *rows[line + 1:]]
            method = "earlier_value"
            suggestion = f"Set {label} back to {old} in {path}."
            detail = f"The records from when the pipeline worked show only one other value: {old}. The failing run used {value}."
    if not after:
        return None
    fixed = "\n".join(after) + "\n"
    loaded = _settings(fixed)
    if not loaded:
        return None
    known = [item for item in loaded if ".".join(item[0]) == label]
    change = Change(target=resolve_target(registry, path, label if known else None), proof="passed", method=method, detail=detail,
                    suggestion=suggestion, evidence=tuple([_ref(current, ref["quote"]), *extra[:1], *history.refs()]))
    return _apply_candidate(registry, calls, path, change, text, fixed) if change.target else None


# ------------------------------------------------------------------ correct a delivered name

def rename_delivery(registry, calls, trace, evidence, history):
    """A file or column that arrived complete, under a slightly different name than every earlier delivery."""
    said = " ".join(item["quote"] for item in evidence)
    missing = re.search(r"\b(data/[\w./-]+\.\w+)", said) if re.search(r"\b(?:No such file|not found|missing|not present)\b", said, re.I) else None
    if missing:
        wanted = PurePosixPath(missing[1])
        listing = _read(registry, calls, "list_files", dir=str(wanted.parent))
        names = [PurePosixPath(row).name for row in listing["output"].splitlines()] if listing else []
        close = [name for name in names if name.lower() == wanted.name.lower() and name != wanted.name]
        target = resolve_target(registry, f"{wanted.parent}/{close[0]}") if len(close) == 1 and wanted.name not in names else None
        head = _peek(registry, calls, f"{wanted.parent}/{close[0]}", 5) if target else None
        if not head or len(head["output"].splitlines()) < 2:
            return None
        return Change(target=target, proof="passed", method="file_name",
                      suggestion=f"Rename {close[0]} to {wanted.name} in {wanted.parent}, then rerun. Ask the sender to keep the old name.",
                      detail=f"The file is there with a header and rows, but its name uses different capital letters than {wanted.name}.",
                      evidence=(_ref(listing, next(row for row in listing["output"].splitlines() if row.endswith(close[0]))),))
    cited = {item["call_id"] for item in evidence}
    heads = [call for call in _trace_calls(trace, "read_file_head") if call["call_id"] in cited and (call.get("args") or {}).get("path")]
    schemas = [call for call in _trace_calls(trace, "check_schema") if call["call_id"] in cited]
    if len(heads) != 1:
        return None
    path, observed = heads[0]["args"]["path"], header_columns(heads[0]["output"])
    schema = _payload(schemas[0]) if len(schemas) == 1 else None
    table = next(iter(schema.values())) if isinstance(schema, dict) and len(schema) == 1 else {}
    expected = [column.get("name") for column in table.get("columns") or [] if isinstance(column, dict)] if isinstance(table, dict) else []
    moved = [(old, new) for old, new in zip(expected, observed) if old != new]
    if (len(observed) != len(expected) or len(moved) != 1 or moved[0][0] in observed or moved[0][1] in expected
            or not (target := resolve_target(registry, path))):
        return None
    old, new = moved[0]
    kinds = {str(column.get("name")): str(column.get("type", "")).lower() for column in table["columns"]}
    if re.search(r"num|dec|int|float|real|double", kinds.get(old, "")):
        head = _peek(registry, calls, path, 20)
        rows = [row.split(",") for row in head["output"].splitlines()[1:]] if head else []
        values = [row[observed.index(new)] for row in rows if len(row) == len(observed)]
        if not values or not all(re.fullmatch(r"-?\d+(?:\.\d+)?", value.strip()) for value in values):
            return None
    return Change(target=target, proof="passed", method="header_mapping",
                  suggestion=f"Rename the column {new} back to {old} in {path}, then rerun. Ask the sender to keep the agreed name.",
                  detail=f"With {new} read as {old}, all {len(expected)} columns match the agreed names and order.",
                  evidence=({"stage": "diagnosis", "call_id": heads[0]["call_id"], "quote": heads[0]["output"].splitlines()[0]},))


def restore(registry, calls, trace, evidence, domain, alert_time):
    """(kind of action, change) for the one repair the bundle proves, or None."""
    history = History(registry, calls, alert_time)
    if not history.call:
        return None
    if domain in {"sql_transform", "app_code"}:
        options = [("code_change", undo_commit)]
    elif domain == "infra_config":
        options = [("config_change", restore_setting)]
    elif domain in {"schema_contract", "data_pipeline"}:
        options = [("data_correction", rename_delivery)]
    else:
        return None
    for action, repair in options:
        change = repair(registry, calls, trace, evidence, history)
        if change and change.proof == "passed" and change.patch_applies != "failed":
            return action, change
    return None
