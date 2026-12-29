"""Produce evidence-backed remediation proposals without applying a change."""

import json
from pathlib import Path
import re

import yaml

from agent.remediation.change import Change, find_change
from agent.remediation.restore import restore
from agent.safety.masking import mask_text
from agent.tools import BundleAdapter, ToolRegistry
from agent.tools.base import ToolError


_PLAYBOOKS = Path(__file__).resolve().parents[2] / "playbooks" / "remediation"
_CHANGES = {"code_change", "config_change", "infra_change", "permission_change", "data_correction"}
_ADVISORIES = {"wait", "escalate"}
_ELIGIBLE_LEVELS = {"medium", "high"}


def remediation_confidence(status, action, *, verified=False, reviewed=False, target=False,
                           proof="not_provable", patch="not_applicable", intent=False):
    """Apply §3.10 in order. Scores are fixed labels."""
    if status != "diagnosed":
        level, score, reason = "low", 0.0, "A diagnosed incident is required."
    elif action in _ADVISORIES and verified and reviewed:
        level, score, reason = "medium", 0.65, "Verified evidence supports the playbook advisory."
    elif action in _CHANGES and (proof != "passed" or patch == "failed" or not target):
        level, score, reason = "low", 0.3, "The change lacks a verified target or a successful local check."
    elif action in _CHANGES and (not intent or patch != "passed"):
        level, score, reason = "medium", 0.65, "Local proof passed. Business intent or patch applicability needs confirmation."
    elif action in _CHANGES:
        level, score, reason = "high", 0.9, "Local proof, patch applicability, and retrieved business intent agree."
    else:
        level, score, reason = "low", 0.3, "The evidence does not support an actionable response."
    return {"level": level, "score": score, "reasons": [reason]}


def fix_gate(diagnosis, action, *, level, reviewed, target, applied):
    """Evaluate the seven conditions without I/O."""
    confidence = diagnosis.get("confidence")
    verifier = diagnosis.get("verifier")
    dropped = verifier.get("dropped") if isinstance(verifier, dict) else None
    conditions = (
        (diagnosis.get("status") == "diagnosed", "Diagnosis is unresolved.", "Confirm the cause with independent current evidence."),
        (isinstance(confidence, dict) and confidence.get("level") in ("medium", "high"),
         "Diagnostic confidence is below medium.", "Corroborate the diagnosis with an independent observation."),
        (level in _ELIGIBLE_LEVELS, "Remediation confidence is below medium.", "Collect evidence that establishes a safe response."),
        (type(dropped) is int and dropped == 0,
         "Diagnosis verification dropped claims or is incomplete.", "Rerun verification on the diagnosis and trace."),
        (reviewed, "No reviewed remediation playbook exists.", "Review a remediation playbook for the diagnosed domain."),
        (target or action in _ADVISORIES, "No verified change target exists.", "Read the affected setting or source file through the registry."),
        (applied is False, "The proposal must be unapplied.", "Rebuild the proposal without applying any change."),
    )
    failures = [(reason, read) for passed, reason, read in conditions if not passed]
    return {"passed": not failures,
            "reasons": [reason for reason, _ in failures],
            "next_evidence": [read for _, read in failures]}


def _book(domain):
    if not isinstance(domain, str) or not re.fullmatch(r"[a-z][a-z0-9_]*", domain):
        return None
    try:
        with (_PLAYBOOKS / f"{domain}.yaml").open(encoding="utf-8") as source:
            book = yaml.safe_load(source)
    except (OSError, UnicodeError, yaml.YAMLError):
        return None
    if not isinstance(book, dict) or book.get("action") not in (*_ADVISORIES, *_CHANGES, "investigate"):
        return None
    required = {"summary", "expected_impact", "prerequisites", "risks", "validation", "rollback", "ladder"}
    return book if required <= book.keys() else None


def _diagnosis_evidence(diagnosis, calls):
    if not isinstance(calls, list) or not calls:
        return None
    indexed = {}
    for call in calls:
        if not isinstance(call, dict) or type(call.get("call_id")) is not int or call["call_id"] in indexed:
            return None
        indexed[call["call_id"]] = call
    evidence = []
    claims = diagnosis.get("claims")
    if not isinstance(claims, list):
        return None
    for claim in claims:
        if not isinstance(claim, dict) or not isinstance(claim.get("evidence"), list):
            return None
        for citation in claim["evidence"]:
            if not isinstance(citation, dict) or type(citation.get("call_id")) is not int:
                return None
            call_id = citation["call_id"]
            call = indexed.get(call_id, {})
            quote = citation.get("quote")
            output = call.get("output")
            if (call.get("ok") is not True or not isinstance(output, str) or not isinstance(quote, str)
                    or not quote.strip() or quote not in output or quote not in mask_text(output)
                    or mask_text(quote) != quote):
                return None
            if diagnosis.get("status") != "diagnosed" or claim.get("type") == "cause":
                ref = {"stage": "diagnosis", "call_id": call_id, "quote": quote}
                if ref not in evidence:
                    evidence.append(ref)
    return evidence


def _alert_time(trace, incident_id):
    envelope = trace.get("alert_read")
    if not isinstance(envelope, dict) or envelope.get("ok") is not True or envelope.get("truncated"):
        return None
    try:
        document = json.loads(envelope.get("output"))
    except (TypeError, ValueError):
        return None
    if isinstance(document, dict):
        document = document.get("alerts", [document])
    if not isinstance(document, list):
        return None
    matches = [item.get("time") for item in document if isinstance(item, dict)
               and item.get("alert_id") == incident_id]
    return matches[0] if len(matches) == 1 else None


def _specific_steps(action, change):
    """How to check and undo this one fix, ahead of the playbook's general advice."""
    if change.proof != "passed" or action not in _CHANGES or not change.target:
        return [], []
    total = change.comparison
    checks = [{"check": "Rerun the failed day after a person applies the fix",
               "expected": f"The run succeeds and the published total is {total['after']:.2f}" if total else "The run succeeds and the published total equals the loaded rows"}]
    name = change.target["file"]
    undo = [f"Apply the same patch in reverse (git apply -R) to return {name} to how it is now." if change.patch and change.patch_applies == "passed"
            else f"Change {name} back to the name or content it has now."]
    return checks, undo


def propose(diagnosis, trace, bundle_path):
    """Return a complete proposal even when a diagnosis or its evidence is incomplete."""
    diagnosis = diagnosis if isinstance(diagnosis, dict) else {}
    trace = trace if isinstance(trace, dict) else {}
    status = diagnosis.get("status")
    book = _book(diagnosis.get("failure_domain"))
    reviewed = book is not None and diagnosis.get("failure_domain") != "generic"
    evidence = _diagnosis_evidence(diagnosis, trace.get("tool_calls"))
    component = diagnosis.get("first_affected_component")
    incident_id = diagnosis.get("incident_id")
    verifier = diagnosis.get("verifier")
    dropped = verifier.get("dropped") if isinstance(verifier, dict) else None
    diagnostic = diagnosis.get("confidence")
    complete = (status in ("diagnosed", "false_alarm", "inconclusive")
                and all(isinstance(value, str) and value.strip()
                        for value in (incident_id, component, diagnosis.get("failure_domain")))
                and type(dropped) is int and dropped >= 0
                and isinstance(diagnostic, dict) and diagnostic.get("level") in ("low", "medium", "high"))
    verified = complete and bool(evidence)
    action = book["action"] if reviewed else "investigate"
    calls = []
    change = Change()
    check_unavailable = False
    blocked_change = None
    if action not in _ADVISORIES - {"escalate"} and reviewed and verified and status == "diagnosed":
        preflight = fix_gate(diagnosis, action, level="medium", reviewed=reviewed, target=True, applied=False)
        if preflight["passed"]:
            try:
                registry = ToolRegistry(BundleAdapter(bundle_path))
                if action in _CHANGES:
                    change = find_change(registry, calls, trace["tool_calls"], evidence, action,
                                         diagnosis["failure_domain"], _alert_time(trace, incident_id))
                if change.proof != "passed":
                    # Try to return to the last known good state before handing the case to a person.
                    if restored := restore(registry, calls, trace["tool_calls"], evidence, diagnosis["failure_domain"], _alert_time(trace, incident_id)):
                        action, change = restored
            except (OSError, TypeError, ValueError, ToolError):
                blocked_change = "The bundle or change evidence could not be safely read."
            if change.proof == "failed" or change.patch_applies == "failed":
                blocked_change = "The local proof or patch check failed."
            elif change.proof == "not_provable" and action in _CHANGES:
                # §3.10: a change that cannot be proven goes to its owner. It is not dropped.
                action = "escalate"
                if not change.suggestion:
                    owner = mask_text(component)
                    change.suggestion = f"Hand this verified failure to the owner of {owner}, with the evidence below."
            check_unavailable = bool(change.patch and change.patch_applies == "not_applicable")
    confidence = remediation_confidence(
        status, action, verified=verified, reviewed=reviewed, target=change.target is not None,
        proof=change.proof, patch=change.patch_applies,
    )
    if check_unavailable:
        confidence["reasons"].append("patch check unavailable")
    gate = fix_gate(diagnosis, action, level=confidence["level"], reviewed=reviewed,
                    target=change.target is not None, applied=False)
    if blocked_change:
        gate["passed"] = False
        gate["reasons"].append(blocked_change)
        gate["next_evidence"].append("Check the current target and resolve the failed local check.")
    false_alarm = status == "false_alarm" and verified and dropped == 0
    if not complete or evidence is None or status == "false_alarm" and not false_alarm:
        gate["passed"] = False
        gate["reasons"].append("Diagnosis fields or a verifiable trace are missing.")
        gate["next_evidence"].append("Retrieve a complete diagnosis and its tool-call trace.")
    if false_alarm:
        action = "none"
        gate = {"passed": False, "reasons": ["Verified healthy; no change needed"], "next_evidence": []}
    planned = book if gate["passed"] else None
    book = planned or _book("generic") or {}
    prerequisites = list(book.get("prerequisites", ())) if not false_alarm else []
    if gate["passed"] and action in _CHANGES and change.patch_applies != "passed":
        prerequisites.append("A human must run `git apply --check` before using the patch.")
    ladder = book.get("ladder", {"contain": "", "correct": "", "prevent": ""})
    if planned and change.suggestion:
        ladder = {**ladder, "correct": change.suggestion}
    checks, undo = _specific_steps(action, change) if planned else ([], [])
    return {
        "incident_id": mask_text(incident_id) if isinstance(incident_id, str) else None,
        "actionable": gate["passed"],
        "action_type": action if gate["passed"] or false_alarm else "investigate",
        "summary": ("Verified healthy; no change needed" if false_alarm else
                    (change.suggestion if planned else None) or book.get("summary", "Gather additional evidence.")),
        "rationale": " ".join(confidence["reasons"] if gate["passed"] else gate["reasons"]),
        "target": change.target if not false_alarm else None,
        "patch": change.patch if planned and action in _CHANGES else None,
        "patch_applies": change.patch_applies if planned and action in _CHANGES else "not_applicable",
        "applied": False,
        "remediation_confidence": confidence,
        "prerequisites": prerequisites,
        "expected_impact": book.get("expected_impact", "") if not false_alarm else "No change is proposed.",
        "risks": book.get("risks", []) if not false_alarm else [],
        "alternatives": [],
        "affected_components": [mask_text(component)] if isinstance(component, str) and component else [],
        "validation": [*checks, *(book.get("validation", []) if not false_alarm else [])],
        "rollback": [*undo, *(book.get("rollback", []) if not false_alarm else [])],
        "ladder": ladder,
        "fix_proof": {"result": change.proof, "scope": "local_bundle_only", "method": change.method, "detail": change.detail,
                      **({"comparison": change.comparison} if change.comparison else {})},
        "evidence": [*(evidence or ()), *change.evidence],
        "remediation_calls": calls,
        "gate": gate,
    }
