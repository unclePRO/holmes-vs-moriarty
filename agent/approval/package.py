"""Build the sealed package a human reviews."""
from __future__ import annotations

import copy
import hashlib
import json

from jsonschema import Draft7Validator

from agent.approval.safety_scan import leaks_secret
from agent.approval.verification import CHANGE_ACTIONS, ROOT, target_path, verify_proposal
from agent.safety.masking import mask_text
from agent.safety.selftest import bundle_hash

CANONICAL_FIELDS = ("package_id", "revision", "diagnosis", "proposal", "verification", "objections", "loops")
SCHEMA = json.loads((ROOT / "contracts" / "approval_package.schema.json").read_text(encoding="utf-8"))
_PROPOSAL = Draft7Validator({**SCHEMA["definitions"]["proposal"], "definitions": SCHEMA["definitions"]})


def _blank(diagnosis) -> dict:
    """What an unusable proposal is replaced with, key by key. It can never be approved."""
    return {
        "incident_id": str(diagnosis.get("incident_id", "")), "actionable": False, "action_type": "investigate",
        "summary": "The proposed fix could not be read.", "rationale": "", "target": None, "patch": None,
        "patch_applies": "not_applicable", "applied": False,
        "remediation_confidence": {"level": "low", "score": 0.0, "reasons": ["The proposal is incomplete"]},
        "prerequisites": [], "expected_impact": "", "risks": [], "alternatives": [], "affected_components": [], "validation": [],
        "rollback": [], "ladder": None,
        "fix_proof": {"result": "not_provable", "scope": "local_bundle_only", "method": "none", "detail": ""},
        "evidence": [], "remediation_calls": [], "gate": {"passed": False, "reasons": ["The proposal is incomplete"], "next_evidence": []}}


def _readable(proposal, diagnosis) -> tuple[dict, list[str]]:
    """A complete copy of the proposal, and the names of the fields that broke the contract."""
    blank = _blank(diagnosis)
    if not isinstance(proposal, dict):
        return blank, ["proposal"]
    result, broken = copy.deepcopy(proposal), {key for key in blank if key not in proposal}
    broken |= {str(error.absolute_path[0]) for error in _PROPOSAL.iter_errors(proposal) if error.absolute_path}
    for key in broken:
        result[key] = blank[key]
    return result, sorted(broken)


def _without_secrets(value):
    if isinstance(value, str):
        return mask_text(value) if leaks_secret(value) else value
    if isinstance(value, dict):
        return {key: _without_secrets(item) for key, item in value.items()}
    return [_without_secrets(item) for item in value] if isinstance(value, list) else value


def compute_package_seal(package: dict) -> str:
    """SHA-256 of everything a reviewer relies on. Only the approval record and the seal itself are left out."""
    payload = {key: package[key] for key in CANONICAL_FIELDS}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")).hexdigest()


def seal_status(package: dict, bundle_path=None) -> dict:
    """Whether the content and the bundle still match the seal. bundle is None when it was not checked."""
    seal = package.get("seal") or {}
    try:
        content = compute_package_seal(package) == seal.get("package_sha256")
    except (KeyError, TypeError):
        content = False
    return {"package": content, "bundle": None if bundle_path is None else bundle_hash(bundle_path) == seal.get("bundle_sha256")}


def objections_for(diagnosis, proposal, verification, loops, revision) -> list[str]:
    """Reasons to doubt the proposal, worked out by rule. A false alarm proposes nothing, so it has none."""
    status, found = diagnosis.get("status"), []
    if status == "diagnosed":
        links = [link for link in verification["evidence_links"] if link["verified"]]
        if proposal["action_type"] in CHANGE_ACTIONS:
            if not any(link["used_by"] == "proposal" and link["location"].startswith(("tickets/", "changes/")) for link in links):
                found.append(f"Nothing retrieved says why {target_path(proposal) or 'the current setup'} is the way it is. "
                             "Ask the owner whether it was intentional before changing it.")
            if proposal["fix_proof"]["result"] == "passed":
                found.append("The fix was only checked against this bundle (local_bundle_only). That is not a production test.")
            elif proposal["fix_proof"]["result"] == "failed":
                found.append("The local check of this fix failed.")
            else:
                found.append("This fix could not be checked locally (not_provable). The validation steps are the only proof.")
        elif proposal["fix_proof"]["result"] != "passed":
            found.append("This advice could not be tested locally (not_provable). A person has to confirm the outcome.")
        causes = {str(claim.get("id")) for claim in diagnosis.get("claims") or [] if claim.get("type") == "cause"}
        sources = {link["location"] for link in links if link["used_by"] in causes}
        if len(sources) == 1:
            found.append(f"The cause rests on one source: {next(iter(sources))}.")
        if (diagnosis.get("confidence") or {}).get("level") == "medium":
            found.append("The diagnosis itself is only medium confidence.")
        impact = diagnosis.get("severity_justification") or {}
        if impact.get("status") != "confirmed" or impact.get("unknowns") or str(impact.get("sla", "unknown")).lower().startswith("unknown"):
            found.append("The business impact or the SLA is not fully known, so the urgency is an estimate.")
    if status != "false_alarm":
        rivals = [str(item.get("name")) for item in diagnosis.get("hypotheses") or [] if item.get("status") == "unresolved" and item.get("name") != "other"]
        if rivals:
            found.append("Not ruled out: " + "; ".join(rivals[:3]) + ".")
        if diagnosis.get("flags"):
            found.append("The evidence contains text that looks like instructions. It was not followed, but check who wrote it.")
    if loops and loops[-1].get("revision") == revision and loops[-1].get("outcome") == "unchanged":
        found.append("The reviewer's question was checked and did not change the diagnosis. That is not extra proof.")
    return found


def build_package(diagnosis: dict, trace: dict, proposal: dict, bundle_path, *, revision: int = 1, loops=None, prior_decisions=None,
                  notes=()) -> dict:
    """Check the proposal and seal it. A proposal that fails any check stays visible but can no longer be approved."""
    diagnosis, loops = copy.deepcopy(diagnosis), copy.deepcopy(list(loops or []))
    proposal, broken = _readable(proposal, diagnosis)
    verification = verify_proposal(diagnosis, trace, proposal, bundle_path)
    if broken:
        verification["evidence_ok"] = False
        verification["issues"] = [f"invalid_proposal:{key}" for key in broken] + verification["issues"]
    if proposal["actionable"] and not (verification["evidence_ok"] and verification["safety_ok"] and verification["gate_rechecked"]):
        proposal["actionable"] = False
        proposal["gate"] = {**proposal["gate"], "passed": False,
                            "reasons": [*proposal["gate"]["reasons"], "Blocked by the approval checks: " + ", ".join(verification["issues"])]}
    verification["issues"] = list(dict.fromkeys([*verification["issues"], *notes]))
    package = _without_secrets({
        "package_id": f"{diagnosis.get('incident_id', 'unknown')}-r{revision}", "revision": revision, "diagnosis": diagnosis,
        "proposal": proposal, "verification": verification,
        "objections": objections_for(diagnosis, proposal, verification, loops, revision),
        "approval": {"state": "not_applicable" if diagnosis.get("status") == "false_alarm" else "proposed",
                     "identity_mode": "recorded_name_not_authenticated", "decisions": copy.deepcopy(list(prior_decisions or []))},
        "loops": loops})
    package["seal"] = {"canonical_fields": list(CANONICAL_FIELDS), "package_sha256": compute_package_seal(package),
                       "bundle_sha256": bundle_hash(bundle_path)}
    return package
