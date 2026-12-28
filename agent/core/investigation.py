"""Rank bounded evidence operations against the current diagnostic questions."""
import json
from pathlib import PurePosixPath
import re

from agent.core.diagnostic_evidence import active_pipeline, entry, lines, missing_publication, recent_log, time_of, totals, totals_match
from agent.core.layout import phase
from agent.core.practice_evidence import usable_result


GAP_SLOTS = {
    "logs": ("pipeline", "dashboard", "log-"), "runs": ("runs",),
    "metrics": ("quality", "metrics", "measure-", "metrics-file-", "totals"),
    "configuration": ("config", "settings-"), "lineage": ("lineage",),
    "samples": ("header", "schema", "sample-", "table-file-"),
    "changes": ("changes", "revision", "state-", "diff-"),
    "baseline": ("baseline-",),
}


def category_matches(slot, category):
    return any(slot == prefix or prefix.endswith("-") and slot.startswith(prefix)
               for prefix in GAP_SLOTS.get(category, ()))


def request_key(tool, args):
    return tool, json.dumps(args, sort_keys=True)


def operations(reads, approved, alert, run):
    """Expose only available approved slots and revisions observed before the run."""
    listing = reads.get("listing")
    paths = set(lines(listing)) if listing and usable_result(listing) else None
    used = {request_key(item["tool"], item["args"]) for item in reads.values()}
    for slot, (tool, args) in approved.items():
        path = args.get("path") or args.get("file")
        if slot in reads or request_key(tool, args) in used:
            continue
        if paths is not None and (path and path not in paths or slot == "revision" and "repo/" not in paths):
            continue
        yield slot, tool, args, path or args.get("name", tool)
    cutoff = time_of(run.get("started_at")) or time_of(alert["time"])
    index = 0
    for line in lines(reads.get("revision")):
        match = re.match(r"^([0-9a-f]{40}) (\S+)", line)
        if match and cutoff and (when := time_of(match[2])) and when <= cutoff:
            args = {"commit": match[1]}
            if request_key("git_show", args) not in used:
                yield f"diff-{index}", "git_show", args, "pre-run code change"
            index += 1


def next_read(reads, approved, alert, run, domain, candidates, unexplained, hints=(), *, structured_gap=False):
    """Return the highest-value remaining operation, with its reason for the trace."""
    entries = [parsed for row in active_pipeline(reads, alert) if (parsed := entry(row))]
    text = " ".join(msg for level, _, msg in entries if level != "INFO")
    warnings = any(level == "WARN" for level, _, _ in entries)
    scale_warning = bool(re.search(r"\b(?:scale|mean|median|baseline)\b|\bunit_scale\w*", text, re.I))
    validation = any(level == "ERROR" and phase(step) == "validate" for level, step, _ in entries)
    dashboard = recent_log(reads, "dashboard", alert)
    successful = run.get("status") == "success"
    values = totals(reads)
    disputed_totals = bool(values and not totals_match(values))
    alerted = f"{alert['signal']} {text}".lower()
    words = set(re.findall(r"[a-z][a-z0-9]{3,}", alerted))
    priority = {}

    def want(score, reason, *slots):
        for slot in slots:
            if score > priority.get(slot, (0, ""))[0]:
                priority[slot] = (score, reason)

    for index, slot in enumerate(("runs", "pipeline", "dashboard")):
        want(120 - index, "Establish the current execution and downstream outcome", slot)
    if successful:
        want(97, "Measure the current output against its input", "tables", "totals")
        want(83, "Check independent data-quality evidence before declaring recovery", "quality")
        want(74, "Check current counts and performance against historical runs", "metrics")
        if run.get("rows_out") == 0 or dashboard and missing_publication(dashboard[-1], run):
            want(100, "Explain a successful execution with missing output", "config")
    if warnings:
        want(91, "Corroborate warnings against a quality report", "quality")
    if run.get("failed_input"):
        want(98, "Read the declared structure of the input named by the run", "tables")
    if validation or domain == "schema_contract":
        want(94, "Compare the declared contract and the delivered input", "schema", "header")
    if structured_gap:
        want(96, "Find the declarations for the active run’s structured measurements", "config")
    if domain in {"infra_config", "auth_connectivity"} or re.search(r"\b(?:config\w*|expected|flag|override|codec|encoding)\b", alerted):
        want(99, "Compare deployed settings and runtime behavior", "config")
    code_error = bool(re.search(r"\.(?:py|sql|js|java):\d+\b", text))
    if domain in {"sql_transform", "app_code"} or disputed_totals or code_error:
        want(110 if disputed_totals else 90, "Find a pre-run change that explains the failing transform", "revision")
    if any(re.search(r"\sERROR\s", ref["quote"]) for item in candidates for ref in item.evidence[:1]):
        want(80, "Check whether a deployed setting explains the terminal error", "config")
    if successful and any(reads.layout.config in message or re.search(r"\bconfigured\b", message) for _, _, message in entries):
        want(101, "The run names a deployed setting, so compare it with the configuration", "config")
        want(98, "Check whether that setting was changed before the run", "changes")
    if unexplained or candidates:
        want(76, "Look for a change associated with the failing operation", "changes")
    hints = tuple(hints)
    for slot, tool, args, source in operations(reads, approved, alert, run):
        basename = PurePosixPath(source).stem.lower()
        match = len(set(re.findall(r"[a-z0-9]+", basename)) & words)
        if slot.startswith(("measure-", "state-", "settings-", "log-", "metrics-file-", "table-file-")):
            redundant_table = slot.startswith("table-file-") and values and source in {
                f"tables/{reads.layout.raw}.csv", f"tables/{reads.layout.summary}.csv",
            }
            if not redundant_table:
                want(81 + min(match, 4) * 6, "Look for independent scoped observations", slot)
        if slot.startswith("sample-") and args.get("path") == run.get("failed_input"):
            want(97, "Sample the input explicitly named in the failed run", slot)
        if slot.startswith("history-"):
            want(30, "Check historical context after current evidence routes", slot)
        if (slot.startswith("baseline-") and scale_warning and reads.layout.input_file
                and basename.startswith(PurePosixPath(reads.layout.input_file).stem.lower())
                and not any(name.startswith("baseline-") for name in reads)):
            want(92, "Measure the identified field against an earlier delivery", slot)
        if slot.startswith("sample-") and args.get("path") == reads.layout.input_file:
            want(93 if validation or scale_warning else 72, "Inspect a bounded sample of the delivered input", slot)
        if slot.startswith("diff-") and (domain in {"sql_transform", "app_code"} or disputed_totals or unexplained or code_error):
            change_rank = 112 if disputed_totals else 95
            want(max(50, change_rank - int(slot[5:]) * 8), "Inspect the nearest relevant pre-run change", slot)
        if slot.startswith("ticket-") and re.search(r"\bzero[- ]\w+", alerted):
            want(82, "Check approved business context for reported zero values", slot)
        if slot == "config" and unexplained:
            want(74, "Check for a runtime configuration mismatch", slot)
        if slot == "revision" and unexplained:
            want(64, "Check for a relevant deployment before the run", slot)
        if slot == "metrics":
            want(68, "Look for independent run measurements", slot)
        for hint in hints:
            if slot == hint or category_matches(slot, hint):
                want(103 + min(match, 4), "Resolve a validated model evidence gap", slot)
        if slot in priority:
            score, reason = priority[slot]
            yield score, slot, (tool, args), reason
