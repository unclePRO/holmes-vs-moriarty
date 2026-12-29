from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from agent.approval.package import seal_status
from agent.safety.selftest import bundle_hash


ALLOWED_CHECKS = frozenset({"package_integrity", "patch_applicability", "static_semantics", "synthetic_fixture"})
MAX_REQUEST_BYTES = 8_000


def simulate(files, requested_checks=None) -> dict:
    package = files.json("package")
    revision = package.get("revision")
    seal = seal_status(package, files.bundle)
    requested = list(dict.fromkeys(requested_checks or sorted(ALLOWED_CHECKS)))
    if any(check not in ALLOWED_CHECKS for check in requested):
        raise ValueError("Unsupported check category.")
    proposal = package.get("proposal") or {}
    proof = proposal.get("fix_proof") or {}
    comparison = proof.get("comparison") or {}

    checks = []
    if "package_integrity" in requested:
        checks.append({"check_id": "package-integrity", "kind": "package_integrity",
                       "status": "pass" if seal.get("package") and seal.get("bundle") else "fail",
                       "scope": "local_bundle_only", "limitations": "Seal verification does not establish diagnosis accuracy.",
                       "evidence_ids": [], "measured_value": None, "reference_value": None, "unit": None, "duration": 0})
    if "patch_applicability" in requested:
        applicability = proposal.get("patch_applies")
        status = "pass" if applicability == "passed" else "fail" if applicability == "failed" else "not_applicable"
        checks.append({"check_id": "patch-applicability", "kind": "patch_applicability", "status": status,
                       "scope": "isolated_target_copy_check", "limitations": "A match is not a production correctness proof.",
                       "evidence_ids": [item.get("call_id") for item in proposal.get("evidence") or []], "measured_value": None,
                       "reference_value": None, "unit": None, "duration": 0})
    if "static_semantics" in requested:
        semantic = proof.get("result")
        status = "pass" if semantic == "passed" else "fail" if semantic == "failed" else "unknown"
        checks.append({"check_id": "static-semantics", "kind": "static_semantics", "status": status,
                       "scope": "supported_local_semantic_check", "limitations": "Production outcome is unknown.",
                       "evidence_ids": [item.get("call_id") for item in proposal.get("evidence") or []],
                       "measured_value": None, "reference_value": None, "unit": None, "duration": 0})
    if "synthetic_fixture" in requested:
        now, after = comparison.get("now"), comparison.get("after")
        measurable = type(now) in (int, float) and type(after) in (int, float)
        checks.append({"check_id": "synthetic-fixture", "kind": "synthetic_fixture",
                       "status": "pass" if measurable and proof.get("result") == "passed" else "unknown",
                       "scope": "controlled_synthetic_fixture", "limitations": "Synthetic calculation only; no proposed patch was executed.",
                       "evidence_ids": [item.get("call_id") for item in proposal.get("evidence") or []],
                       "measured_value": after if measurable else None, "reference_value": now if measurable else None,
                       "unit": "local_fixture_units", "duration": 0})

    input_payload = {"revision": revision, "proposal_id": package.get("package_id"), "checks": requested}
    canonical = json.dumps(input_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    bundle_digest = bundle_hash(files.bundle)
    proposal_digest = (package.get("seal") or {}).get("package_sha256") or hashlib.sha256(canonical).hexdigest()
    result = {
        "schema_version": "1",
        "check_id": hashlib.sha256(canonical + b":" + proposal_digest.encode()).hexdigest(),
        "proposal_revision": revision,
        "proposal_id": package.get("package_id"),
        "proposal_digest": proposal_digest,
        "input_bundle_digest": bundle_digest,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "scope": "local_bundle_only; no artifact execution; no source mutation",
        "limitations": ["Applicability is separate from semantic correctness.", "Production outcome unknown."],
        "checks": checks,
        "applied": False,
    }
    target = files.out / "revisions" / f"r{revision}" / "simulation.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_file():
        existing = json.loads(target.read_text(encoding="utf-8"))
        if existing.get("proposal_digest") == proposal_digest:
            return existing
    target.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return result
