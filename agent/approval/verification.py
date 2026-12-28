"""Check a remediation proposal against the evidence, the bundle and the fix gate, without trusting its own claims."""
from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess
import tempfile

from agent.approval.safety_scan import scan
from agent.safety.masking import mask_text
from agent.tools import BundleAdapter, ToolError

ROOT = Path(__file__).resolve().parents[2]
PLAYBOOKS = ROOT / "playbooks" / "remediation"
CHANGE_ACTIONS = frozenset({"code_change", "config_change", "infra_change", "permission_change", "data_correction"})
ADVICE_ACTIONS = frozenset({"wait", "escalate"})
# Records of what happened. A fix never edits them.
EVIDENCE_ONLY = frozenset({"logs", "runs", "metrics", "past_incidents", "tickets", "changes", "incident.json", "lineage.json"})
_REDACTED = re.compile(r"\[(?:REDACTED|API_KEY|CONNECTION_STRING|SLACK_WEBHOOK|PRIVATE_KEY|AWS_ACCESS_KEY|EMAIL|PHONE)\]")
LEVELS = {"low": 0, "medium": 1, "high": 2}


def _call_id(value) -> int | None:
    return value if type(value) is int else None


def _index(calls, stage, issues):
    found = {}
    for call in calls:
        number = _call_id(call.get("call_id")) if isinstance(call, dict) else None
        if number is None:
            continue
        if number in found:
            issues.append(f"duplicate_call_id:{stage}:{number}")
        found[number] = call
    return found


def locate(call, quote, adapter) -> tuple[str, int | None]:
    """The bundle file behind a tool call, and the line that holds the quote when it can be found."""
    tool, args, output = call.get("tool", ""), call.get("args") or {}, str(call.get("output", ""))
    if tool == "git_show":
        current = ""
        first = quote.splitlines()[0] if quote.splitlines() else ""
        for row in output.splitlines():
            if row.startswith("+++ "):
                current = row[4:].removeprefix("b/").strip()
            if first and first in row and current and current != "/dev/null":
                return f"repo/{current}", None
        return f"repo (commit {str(args.get('commit', ''))[:10]})", None
    if tool == "read_metrics":
        name = args.get("name")
        listed = re.findall(r"^# (\S+)$", output, re.M)
        path = f"metrics/{listed[0]}" if len(listed) == 1 else f"metrics/{name or ''}"
    else:
        path = args.get("file") or args.get("path") or {
            "read_runs": "runs/pipeline_runs.json", "lineage": "lineage.json", "check_schema": "tables/schema.json",
            "run_sql": "tables (read-only query)", "git_log": "repo (commit history)", "list_files": "bundle file list",
            "search_past_incidents": "past_incidents"}.get(tool, tool)
    path = str(path)
    try:
        rows = mask_text(adapter.text(path)).splitlines()
    except ToolError:
        return path, None
    wanted = next((row.strip() for row in quote.splitlines() if row.strip()), "")
    hits = [number for number, row in enumerate(rows, 1) if wanted and wanted in row]
    return path, hits[0] if len(hits) == 1 else None


def _link(stage, item, call, adapter, used_by):
    quote = item.get("quote")
    good = bool(call and call.get("ok") is True and isinstance(quote, str) and quote.strip()
                and quote in str(call.get("output", "")))
    place, line = locate(call, quote, adapter) if good else (str(((call or {}).get("args") or {}).get("path", "")), None)
    return {"stage": stage, "call_id": _call_id(item.get("call_id")), "tool": str((call or {}).get("tool", "")),
            "location": place, "line": line, "quote": quote if isinstance(quote, str) else "", "used_by": used_by, "verified": good}


def _evidence(diagnosis, trace, proposal, adapter, issues):
    """Resolve every quote in the stage it names. Returns the links and whether the proposal's own evidence holds."""
    before = len(issues)
    calls = [trace["alert_read"]] if isinstance(trace.get("alert_read"), dict) else []
    recorded = {"diagnosis": _index([*calls, *(trace.get("tool_calls") or [])], "diagnosis", issues),
                "remediation": _index(proposal["remediation_calls"], "remediation", issues)}
    links = []
    for item in proposal["evidence"]:
        stage, number = item.get("stage"), item.get("call_id")
        if stage not in recorded:
            issues.append(f"invalid_evidence_stage:{str(stage)[:40]}")
            continue
        call = recorded[stage].get(_call_id(number))
        links.append(_link(stage, item, call, adapter, "proposal"))
        if call is None and stage == "remediation":
            issues.append(f"missing_remediation_envelope:{number}")
        elif not links[-1]["verified"]:
            issues.append(f"unverified_quote:{stage}:{number}")
    if proposal["actionable"] and not proposal["evidence"]:
        issues.append("no_evidence_cited")

    causes = set()
    for claim in diagnosis.get("claims") or []:
        for item in claim.get("evidence") or []:
            link = _link("diagnosis", item, recorded["diagnosis"].get(_call_id(item.get("call_id"))), adapter, str(claim.get("id")))
            links.append(link)
            if not link["verified"]:
                issues.append(f"unverified_quote:diagnosis_claim:{claim.get('id')}")
            if claim.get("type") == "cause":
                causes.add(link["call_id"])
    if proposal["actionable"] and causes and not any(
            link["used_by"] == "proposal" and (link["stage"] == "remediation" or link["call_id"] in causes) for link in links):
        issues.append("evidence_not_linked_to_diagnosed_cause")
    return links, len(issues) == before


def target_path(proposal) -> str | None:
    target = proposal.get("target")
    if not isinstance(target, dict) or not target.get("file"):
        return None
    return f"{target['repository']}/{target['file']}" if target.get("repository") else str(target["file"])


def _target(proposal, adapter, issues) -> bool:
    """The named file and setting must exist inside the bundle and be something a fix may edit."""
    path = target_path(proposal)
    if path is None:
        if proposal["action_type"] in CHANGE_ACTIONS and proposal["actionable"]:
            issues.append("target_missing")
        return proposal["action_type"] not in CHANGE_ACTIONS
    top = path.split("/", 1)[0]
    if top in EVIDENCE_ONLY or "/.git/" in f"/{path}/":
        issues.append(f"target_is_not_editable:{path}")
        return False
    try:
        text = adapter.text(path)
    except ToolError:
        issues.append(f"target_not_found:{path}")
        return False
    setting = proposal["target"].get("setting")
    if setting:
        key = re.escape(str(setting).rsplit(".", 1)[-1])
        if not re.search(rf"^\s*(?:export\s+|-\s+)?[\"']?{key}[\"']?\s*[:=]", text, re.M):
            issues.append(f"target_setting_not_found:{setting}")
            return False
    return True


def _patch_files(patch):
    names = re.findall(r"^(?:---|\+\+\+) (\S+)", patch, re.M)
    return {re.sub(r"^[ab]/", "", name) for name in names if name != "/dev/null"}


def patch_applies(proposal, adapter) -> bool:
    """Try the diff on a throwaway copy of the one target file. Nothing in the bundle is touched or run."""
    path, patch = target_path(proposal), proposal["patch"]
    files = _patch_files(patch)
    if not path or len(files) != 1:
        return False
    name = next(iter(files))
    if Path(name).is_absolute() or ".." in Path(name).parts:
        return False
    try:
        content = adapter.resolve(path).read_bytes()
        with tempfile.TemporaryDirectory(prefix="holmes-patch-") as folder:
            copy = Path(folder) / name
            copy.parent.mkdir(parents=True, exist_ok=True)
            copy.write_bytes(content)
            done = subprocess.run(["git", "apply", "--check", "-"], input=patch.encode("utf-8"), cwd=folder, capture_output=True,
                                  timeout=10, check=False, env={**os.environ, "GIT_CEILING_DIRECTORIES": str(Path(folder).parent)})
            return done.returncode == 0
    except (ToolError, OSError, subprocess.TimeoutExpired):
        return False


def _patch(proposal, adapter, issues) -> bool:
    patch, before = proposal["patch"], len(issues)
    if patch is None:
        if proposal["patch_applies"] == "passed":
            issues.append("patch_claim_without_patch")
        return len(issues) == before
    path = target_path(proposal) or ""
    if any(path != name and not path.endswith(f"/{name}") for name in _patch_files(patch)):
        issues.append("patch_edits_another_file")
    if proposal["patch_applies"] == "skipped_redacted":
        if not _REDACTED.search(patch):
            issues.append("redaction_claim_without_redaction")
    elif proposal["patch_applies"] != "passed" or not patch_applies(proposal, adapter):
        issues.append("patch_does_not_apply")
    return len(issues) == before


def allowed_confidence(diagnosis, proposal, links) -> str:
    """The highest level the written rules permit for this proposal. The first matching rule wins."""
    action = proposal["action_type"]
    if diagnosis.get("status") != "diagnosed" or action not in CHANGE_ACTIONS | ADVICE_ACTIONS:
        return "low"
    if action in ADVICE_ACTIONS:
        return "medium" if any(link["verified"] for link in links) else "low"
    if proposal["fix_proof"]["result"] != "passed" or proposal["patch_applies"] == "failed" or not target_path(proposal):
        return "low"
    intent = any(link["verified"] and link["used_by"] == "proposal" and link["location"].startswith(("tickets/", "changes/"))
                 for link in links)
    return "high" if proposal["patch_applies"] == "passed" and intent else "medium"


def _gate(diagnosis, proposal, links, target_ok, issues) -> bool:
    """Repeat the seven conditions of the fix gate from the source records."""
    failed = []
    confidence = proposal["remediation_confidence"]["level"]
    if proposal["incident_id"] != diagnosis.get("incident_id"):
        failed.append("proposal_is_for_another_incident")
    if diagnosis.get("status") != "diagnosed":
        failed.append("not_diagnosed")
    if (diagnosis.get("confidence") or {}).get("level") not in ("medium", "high"):
        failed.append("diagnostic_confidence_too_low")
    if confidence not in ("medium", "high"):
        failed.append("remediation_confidence_too_low")
    if LEVELS[confidence] > LEVELS[allowed_confidence(diagnosis, proposal, links)]:
        failed.append("remediation_confidence_overstated")
    if (diagnosis.get("verifier") or {}).get("dropped") != 0:
        failed.append("diagnosis_has_dropped_claims")
    if not (PLAYBOOKS / f"{diagnosis.get('failure_domain')}.yaml").is_file():
        failed.append("no_remediation_playbook")
    if proposal["action_type"] not in CHANGE_ACTIONS | ADVICE_ACTIONS:
        failed.append("action_cannot_be_approved")
    if proposal["action_type"] in CHANGE_ACTIONS and not target_ok:
        failed.append("no_valid_target")
    if proposal["gate"]["passed"] is not True:
        failed.append("proposal_did_not_pass_its_own_gate")
    if proposal["applied"] is not False:
        failed.append("marked_applied")
    issues.extend(f"fix_gate_failed:{reason}" for reason in failed)
    return not failed


def verify_proposal(diagnosis: dict, trace: dict, proposal: dict, bundle_path) -> dict:
    """Every result is recomputed here. The proposal's own statements are only compared with it."""
    adapter = BundleAdapter(bundle_path)
    issues: list[str] = []
    links, evidence_ok = _evidence(diagnosis, trace, proposal, adapter, issues)
    target_ok = _target(proposal, adapter, issues)
    patch_ok = _patch(proposal, adapter, issues)
    unsafe = scan(proposal)
    if proposal["applied"] is not False:
        unsafe.append("proposal_marked_applied")
    issues.extend(unsafe)
    # The gate decides whether a fix may be offered. A package that offers none has nothing to pass.
    gate_ok = _gate(diagnosis, proposal, links, target_ok, issues) if proposal["actionable"] else True
    named = proposal.get("target") is None or target_ok
    return {"evidence_ok": evidence_ok and patch_ok and named, "safety_ok": not unsafe, "target_exists": target_ok,
            "gate_rechecked": gate_ok, "evidence_links": links, "issues": list(dict.fromkeys(issues))}
