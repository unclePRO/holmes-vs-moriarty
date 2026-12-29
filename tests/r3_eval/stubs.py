"""Reference v3.2 stubs for Role 3 integration testing (used until Roles 1 & 2 merge).

Matches LEVEL2_PLAN.md v3.2 contracts:
- Separate remediation_confidence (§3.10)
- remediation_calls stored on proposal (§3.4)
- Canonical seal covers package_id, revision, diagnosis, proposal, verification, objections, loops (§3.5)
- decide() enforces ApprovalError in Python, requiring bundle_path for approve (§3.5)
- reinvestigate() / send_back() use ToolRegistry(start_call_id=max_id + 1) (§3.9)
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from agent.safety.selftest import bundle_hash
from agent.safety.tripwire import sanitize_untrusted
from agent.tools import BundleAdapter, ToolError, ToolRegistry

SAMPLE = json.loads(Path(__file__).with_name("proposal.sample.json").read_text(encoding="utf-8"))

CANONICAL_FIELDS = (
    "package_id",
    "revision",
    "diagnosis",
    "proposal",
    "verification",
    "objections",
    "loops",
)
ALLOWED_QUESTION_TYPES = {"recent_changes", "config", "data", "dependency", "other"}
_CHANGE_ACTIONS = {"code_change", "config_change", "infra_change", "permission_change", "data_correction"}
_DESTRUCTIVE = re.compile(r"(?i)\b(?:drop\s+table|drop\s+database|truncate\s+table|delete\s+from|rm\s+-rf|roles/owner|roles/editor)\b")


class ApprovalError(ValueError):
    """Raised when a human approval decision violates a v3.2 safety or seal rule."""


def compute_package_seal(package: dict[str, Any]) -> str:
    payload = {k: package[k] for k in CANONICAL_FIELDS}
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def remediation_confidence_for(
    *,
    diagnosis_status: str,
    action_type: str,
    fix_proof_result: str,
    patch_applies: str,
    has_target: bool,
    has_playbook: bool = True,
    evidence_verified: bool = True,
    intent_confirmed: bool = False,
) -> dict[str, Any]:
    """Deterministic §3.10 remediation_confidence rules (first matching row wins)."""
    if diagnosis_status != "diagnosed":
        return {"level": "low", "score": 0.0, "reasons": ["Diagnosis is not confirmed ('diagnosed')"]}
    if action_type in {"wait", "escalate"} and evidence_verified and has_playbook:
        return {"level": "medium", "score": 0.65, "reasons": ["Backed by verified evidence and a remediation playbook"]}
    if action_type in _CHANGE_ACTIONS and (
        fix_proof_result in {"failed", "not_provable"}
        or patch_applies == "failed"
        or not has_target
    ):
        return {
            "level": "low",
            "score": 0.3,
            "reasons": ["Change action lacks passing local proof, passing patch apply check, or verified target"],
        }
    if action_type in _CHANGE_ACTIONS and (not intent_confirmed or patch_applies != "passed"):
        return {
            "level": "medium",
            "score": 0.65,
            "reasons": ["Local proof passed, but business intent is unconfirmed or patch_applies is not 'passed'"],
        }
    if action_type in _CHANGE_ACTIONS and fix_proof_result == "passed" and patch_applies == "passed" and intent_confirmed:
        return {
            "level": "high",
            "score": 0.9,
            "reasons": ["Local proof passed, patch applies cleanly, and intent is confirmed by retrieved evidence"],
        }
    return {"level": "low", "score": 0.0, "reasons": ["No actionable remediation criteria matched"]}


def propose(diagnosis: dict[str, Any], trace: dict[str, Any], bundle_path: str | Path) -> dict[str, Any]:
    """Stub R1 remediation engine for integration testing."""
    del trace, bundle_path
    p = copy.deepcopy(SAMPLE)
    p["incident_id"] = diagnosis["incident_id"]
    p["remediation_calls"] = []
    if diagnosis["status"] != "diagnosed":
        healthy = diagnosis["status"] == "false_alarm"
        p.update(
            actionable=False,
            action_type="none" if healthy else "investigate",
            summary="No change needed — system verified healthy." if healthy else "Collect additional evidence before proposing a change.",
            rationale="Verified healthy baseline." if healthy else "Diagnosis is inconclusive.",
            target=None,
            patch=None,
            patch_applies="not_applicable",
            applied=False,
            remediation_confidence=remediation_confidence_for(
                diagnosis_status=diagnosis["status"],
                action_type="none" if healthy else "investigate",
                fix_proof_result="not_provable",
                patch_applies="not_applicable",
                has_target=False,
            ),
            fix_proof={
                "result": "not_provable",
                "scope": "local_bundle_only",
                "method": "stub",
                "detail": "Non-actionable case; no fix tested.",
            },
            evidence=[],
            gate={
                "passed": False,
                "reasons": ["Verified healthy; no change needed"] if healthy else ["Diagnosis status is not 'diagnosed'"],
                "next_evidence": [] if healthy else list(diagnosis.get("missing_evidence") or ["Additional run record"]),
            },
        )
        return p

    # Stub treats diagnosed cases as non-applied sample proposals anchored to verified calls only if present
    p["applied"] = False
    p["fix_proof"]["scope"] = "local_bundle_only"
    p["remediation_confidence"] = remediation_confidence_for(
        diagnosis_status=diagnosis["status"],
        action_type=p["action_type"],
        fix_proof_result=p["fix_proof"]["result"],
        patch_applies=p["patch_applies"],
        has_target=p["target"] is not None,
        intent_confirmed=False,
    )
    return p


def _verify_proposal(
    diagnosis: dict[str, Any],
    trace: dict[str, Any],
    proposal: dict[str, Any],
    bundle_path: Path,
) -> dict[str, Any]:
    issues: list[str] = []
    evidence_ok = True
    safety_ok = True
    links: list[dict[str, Any]] = []

    # Check for duplicate call_ids in diagnosis trace (§3.8)
    diag_calls: dict[int, dict[str, Any]] = {}
    for tc in trace.get("tool_calls") or []:
        cid = tc.get("call_id")
        if type(cid) is int:
            if cid in diag_calls:
                evidence_ok = False
                issues.append(f"duplicate_call_id:diagnosis:{cid}")
            diag_calls[cid] = tc

    rem_calls: dict[int, dict[str, Any]] = {}
    for rc in proposal.get("remediation_calls") or []:
        cid = rc.get("call_id")
        if type(cid) is int:
            if cid in rem_calls:
                evidence_ok = False
                issues.append(f"duplicate_call_id:remediation:{cid}")
            rem_calls[cid] = rc

    for item in proposal.get("evidence") or []:
        stage = item.get("stage")
        cid = item.get("call_id")
        quote = item.get("quote")
        if stage == "diagnosis":
            rec = diag_calls.get(cid) if type(cid) is int else None
        elif stage == "remediation":
            rec = rem_calls.get(cid) if type(cid) is int else None
            if rec is None:
                evidence_ok = False
                issues.append(f"missing_remediation_envelope:{cid}")
                continue
        else:
            evidence_ok = False
            issues.append(f"invalid_evidence_stage:{stage}")
            continue

        if rec is None or not rec.get("ok") or not isinstance(quote, str) or quote not in str(rec.get("output", "")):
            evidence_ok = False
            issues.append(f"unverified_quote:{stage}:{cid}")
            verified = False
        else:
            verified = True
        args = rec.get("args") or {} if rec else {}
        loc = args.get("file") or args.get("path") or (f"repo/{args['commit']}" if args.get("commit") else (rec.get("tool", "") if rec else ""))
        links.append({"stage": stage, "call_id": cid, "tool": rec.get("tool") if rec else "", "location": str(loc), "verified": verified})

    # Target existence check (safe inside bundle via BundleAdapter)
    target = proposal.get("target")
    target_exists = False
    if isinstance(target, dict) and target.get("file"):
        rel = f"{target['repository']}/{target['file']}" if target.get("repository") else str(target["file"])
        try:
            BundleAdapter(bundle_path).resolve(rel)
            target_exists = True
        except ToolError:
            target_exists = False
            if proposal.get("actionable"):
                evidence_ok = False
                issues.append(f"target_not_found:{rel}")
    elif proposal.get("action_type") in {"wait", "escalate", "none", "investigate"}:
        target_exists = True

    # Safety scan on summary + patch
    scan_text = "\n".join([str(proposal.get("summary") or ""), str(proposal.get("patch") or "")])
    if _DESTRUCTIVE.search(scan_text):
        safety_ok = False
        issues.append("destructive_action_detected")
    if proposal.get("applied") is not False:
        safety_ok = False
        issues.append("proposal_marked_applied")

    # Gate re-check (§3.3 7 conditions)
    gate_ok = True
    if proposal.get("actionable"):
        diag_level = (diagnosis.get("confidence") or {}).get("level")
        rem_level = (proposal.get("remediation_confidence") or {}).get("level")
        dropped = (diagnosis.get("verifier") or {}).get("dropped", 1)
        if (
            diagnosis.get("status") != "diagnosed"
            or diag_level not in {"medium", "high"}
            or rem_level not in {"medium", "high"}
            or dropped != 0
            or proposal.get("applied") is not False
            or not (target_exists or proposal.get("action_type") in {"wait", "escalate"})
        ):
            gate_ok = False
            issues.append("fix_gate_failed")

    return {
        "evidence_ok": evidence_ok,
        "safety_ok": safety_ok,
        "target_exists": target_exists,
        "gate_rechecked": gate_ok,
        "evidence_links": links,
        "issues": issues,
    }


def build_package(
    diagnosis: dict[str, Any],
    trace: dict[str, Any],
    proposal: dict[str, Any],
    bundle_path: str | Path,
    *,
    revision: int = 1,
    loops: list[dict[str, Any]] | None = None,
    prior_decisions: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Stub R2 package builder with real canonical sealing and v3.2 verification."""
    root = Path(bundle_path)
    verification = _verify_proposal(diagnosis, trace, proposal, root)
    state = "not_applicable" if diagnosis.get("status") == "false_alarm" else "proposed"
    objections = []
    if proposal.get("actionable"):
        objections.append("Fix Proof is a local bundle check only (local_bundle_only), not a production test.")
        if (proposal.get("remediation_confidence") or {}).get("level") != "high":
            objections.append("Confirm the change intent with the owner before taking action.")

    package: dict[str, Any] = {
        "package_id": f"{diagnosis['incident_id']}-r{revision}",
        "revision": revision,
        "diagnosis": copy.deepcopy(diagnosis),
        "proposal": copy.deepcopy(proposal),
        "verification": verification,
        "objections": objections,
        "approval": {
            "state": state,
            "identity_mode": "recorded_name_not_authenticated",
            "decisions": list(prior_decisions or []),
        },
        "loops": list(loops or []),
        "seal": {},
    }
    package["seal"] = {
        "canonical_fields": list(CANONICAL_FIELDS),
        "package_sha256": compute_package_seal(package),
        "bundle_sha256": bundle_hash(root),
    }
    return package


def decide(
    package: dict[str, Any],
    decision: str,
    reviewer: str,
    comment: str = "",
    *,
    bundle_path: str | Path | None = None,
) -> dict[str, Any]:
    """Stub R2 decision state machine enforcing all v3.2 ApprovalError guardrails."""
    if not isinstance(reviewer, str) or not reviewer.strip():
        raise ApprovalError("Reviewer name is required.")
    if decision not in {"approve", "reject", "send_back"}:
        raise ApprovalError(f"Unknown decision: {decision!r}")

    approval = package.get("approval") or {}
    state = approval.get("state")
    if state in {"approved", "rejected"}:
        raise ApprovalError(f"Revision is already finalized ({state}); create a new revision to re-decide.")

    recomputed_pkg_hash = compute_package_seal(package)
    stored_pkg_hash = (package.get("seal") or {}).get("package_sha256")
    current_bundle_hash: str | None = None
    if bundle_path is not None:
        current_bundle_hash = bundle_hash(bundle_path)

    if decision == "approve":
        if bundle_path is None:
            raise ApprovalError("bundle_path is required to approve a package.")
        if recomputed_pkg_hash != stored_pkg_hash:
            raise ApprovalError("Package seal is stale (content modified after sealing).")
        if current_bundle_hash != (package.get("seal") or {}).get("bundle_sha256"):
            raise ApprovalError("Bundle seal is stale (bundle changed after sealing).")
        prop = package.get("proposal") or {}
        ver = package.get("verification") or {}
        if state == "not_applicable":
            raise ApprovalError("Cannot approve a not_applicable package.")
        if not prop.get("actionable"):
            raise ApprovalError("Cannot approve a non-actionable proposal.")
        if prop.get("applied") is not False:
            raise ApprovalError("Proposal must have applied=False.")
        if not ver.get("evidence_ok") or not ver.get("safety_ok") or not ver.get("gate_rechecked"):
            raise ApprovalError("Cannot approve a package that failed verification, safety, or fix gate.")

    if decision == "send_back" and state == "not_applicable":
        raise ApprovalError("Cannot send back a not_applicable false-alarm package.")

    safe_comment, comment_flags = sanitize_untrusted(comment or "", "reviewer_comment")
    updated = copy.deepcopy(package)
    if comment_flags:
        updated["verification"]["issues"] = list(updated["verification"].get("issues") or []) + comment_flags
    prior = updated["approval"]["decisions"]
    prev_hash = hashlib.sha256(
        json.dumps(prior[-1], sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest() if prior else ""
    prior.append({
        "decision": decision,
        "reviewer": reviewer.strip(),
        "comment": safe_comment,
        "time": datetime.now(timezone.utc).isoformat(),
        "package_sha256": recomputed_pkg_hash,
        "bundle_sha256": current_bundle_hash,
        "prev_decision_sha256": prev_hash,
    })
    updated["approval"]["state"] = {
        "approve": "approved",
        "reject": "rejected",
        "send_back": "needs_investigation",
    }[decision]
    return updated


def reinvestigate(
    bundle_path: str | Path,
    trace: dict[str, Any],
    extra_reads: list[dict[str, Any]],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Stub R1 reinvestigate() using ToolRegistry(start_call_id=max_id + 1)."""
    old_calls = list(trace.get("tool_calls") or [])
    max_id = max((int(c.get("call_id", 0)) for c in old_calls if isinstance(c, dict)), default=0)
    registry = ToolRegistry(BundleAdapter(bundle_path), start_call_id=max_id + 1)
    new_calls = [registry.call(str(r["tool"]), **dict(r.get("args") or {})) for r in extra_reads]
    merged_trace = copy.deepcopy(trace)
    merged_trace["tool_calls"] = old_calls + new_calls
    # Stub returns unchanged diagnosis (valid deterministic outcome per §3.9)
    new_diag = copy.deepcopy(trace.get("diagnosis") or {
        "incident_id": trace.get("alert_id", "unknown"),
        "status": "inconclusive",
        "failure_domain": "other",
        "first_affected_component": "unknown",
        "root_cause": "Undetermined",
    })
    return new_diag, merged_trace


def send_back(
    package: dict[str, Any],
    trace: dict[str, Any],
    bundle_path: str | Path,
    question_type: str,
    reviewer: str,
    comment: str = "",
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Stub R2 send_back() following the exact §3.9 handoff."""
    if question_type not in ALLOWED_QUESTION_TYPES:
        raise ApprovalError(f"Unsupported question_type: {question_type!r}")
    updated_rev1 = decide(package, "send_back", reviewer, comment, bundle_path=bundle_path)

    read_map = {
        "recent_changes": [{"tool": "git_log", "args": {"n": 5}}],
        "config": [{"tool": "read_config", "args": {"path": "config/pipeline.yaml"}}],
        "data": [{"tool": "read_runs", "args": {"n": 5}}],
        "dependency": [{"tool": "lineage", "args": {}}],
        "other": [{"tool": "list_files", "args": {"dir": "."}}],
    }
    trace_with_diag = {**trace, "diagnosis": package["diagnosis"]}
    new_diag, merged_trace = reinvestigate(bundle_path, trace_with_diag, read_map[question_type])
    old_diag = package["diagnosis"]
    unchanged = (
        new_diag.get("failure_domain") == old_diag.get("failure_domain")
        and new_diag.get("first_affected_component") == old_diag.get("first_affected_component")
        and new_diag.get("root_cause") == old_diag.get("root_cause")
    )
    new_call_ids = [c["call_id"] for c in merged_trace["tool_calls"][len(trace.get("tool_calls") or []):]]
    loop_entry = {
        "from": "review",
        "to": "investigate",
        "question_type": question_type,
        "reason": f"Reviewer requested additional {question_type} check",
        "call_ids": new_call_ids,
        "revision": int(package["revision"]) + 1,
        "outcome": "unchanged" if unchanged else "changed",
    }
    new_loops = list(package.get("loops") or []) + [loop_entry]
    new_proposal = propose(new_diag, merged_trace, bundle_path)
    new_pkg = build_package(
        new_diag,
        merged_trace,
        new_proposal,
        bundle_path,
        revision=int(package["revision"]) + 1,
        loops=new_loops,
        prior_decisions=updated_rev1["approval"]["decisions"],
    )
    extra_issues = [f for f in updated_rev1["verification"]["issues"] if f not in new_pkg["verification"]["issues"]]
    if extra_issues:
        new_pkg["verification"]["issues"].extend(extra_issues)
        new_pkg["seal"]["package_sha256"] = compute_package_seal(new_pkg)
    if unchanged:
        new_pkg["objections"].append("Send-back check found no change to the previous diagnosis.")
        new_pkg["seal"]["package_sha256"] = compute_package_seal(new_pkg)
    return new_pkg, merged_trace
