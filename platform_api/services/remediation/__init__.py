"""Read-only remediation, trust, and review normalization for the platform API."""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path

from agent.approval.package import seal_status
from agent.safety.masking import mask_value


def remediation_view(files) -> dict:
    package = files.json("package")
    trace = files.json("trace")
    integrity = _json_optional(files.out / "integrity.json")
    diagnosis = package.get("diagnosis") or {}
    proposal = package.get("proposal") or {}
    verification = package.get("verification") or {}
    approval = package.get("approval") or {}
    seal = package.get("seal") or {}
    proof = proposal.get("fix_proof") or {}
    status = "blocked" if proposal.get("actionable") is not True else "ready_for_human_review"
    if diagnosis.get("status") != "diagnosed":
        status = "not_applicable"

    allowed = []
    if approval.get("state") == "proposed" and proposal.get("actionable") is True:
        allowed = ["approve", "reject", "send_back"]
    elif approval.get("state") == "needs_investigation":
        allowed = ["reject", "send_back"]
    elif approval.get("state") in ("approved", "rejected"):
        allowed = []
    if approval.get("state") == "not_applicable":
        allowed = ["reject"] if diagnosis.get("status") != "false_alarm" else []

    alternatives = []
    for item in proposal.get("alternatives") or []:
        if isinstance(item, dict):
            alternatives.append(mask_value(deepcopy(item)))
    if not alternatives:
        alternatives = advisory_alternatives(diagnosis, proposal)
    prevention = prevention_recommendations(diagnosis)
    return mask_value({
        "schema_version": "1",
        "diagnosis_status": diagnosis.get("status"),
        "diagnosis": {
            "status": diagnosis.get("status"),
            "root_cause": diagnosis.get("root_cause"),
            "plain_cause": diagnosis.get("root_cause"),
            "confidence": diagnosis.get("confidence"),
        },
        "proposal": proposal,
        "action": proposal.get("action_type"),
        "target": proposal.get("target"),
        "changes": {"patch": proposal.get("patch"), "patch_applies": proposal.get("patch_applies"),
                    "method": proof.get("method"), "detail": proof.get("detail")},
        "gate": {
            "status": status,
            "passed": verification.get("gate_rechecked") is True and proposal.get("actionable") is True,
            "reasons": verification.get("issues") or proposal.get("gate", {}).get("reasons") or [],
        },
        "verification": verification,
        "proof": proof,
        "prerequisites": proposal.get("prerequisites") or [],
        "uncertainties": package.get("objections") or [],
        "alternatives": alternatives,
        "prevention": prevention,
        "regression_tests": regression_test_specs(diagnosis, proposal),
        "review": approval,
        "allowed_actions": allowed,
        "revision": package.get("revision"),
        "package_id": package.get("package_id"),
        "proposal_id": package.get("package_id"),
        "seal": seal,
        "integrity": integrity,
        "applied": False,
        "rollback": proposal.get("rollback") or [],
        "validation": proposal.get("validation") or [],
        "revision_links": revision_links(files),
        "trace": {
            "hosted_requests": trace.get("hosted_requests"),
            "model_participation": trace.get("model_participation"),
            "model": trace.get("mode"),
            "tool_calls": len(trace.get("tool_calls") or []),
            "limits": trace.get("limits"),
        },
    })


def trust_view(files) -> dict:
    package = files.json("package")
    trace = files.json("trace")
    seal = seal_status(package, files.bundle)
    integrity = _json_optional(files.out / "integrity.json")
    diagnosis = package.get("diagnosis") or {}
    proposal = package.get("proposal") or {}
    verification = package.get("verification") or {}
    approval = package.get("approval") or {}
    links = verification.get("evidence_links") or []
    tool_calls = trace.get("tool_calls") or []
    limits = trace.get("limits") or {}
    quarantined = sum(1 for call in tool_calls if "[QUARANTINED]" in str(call.get("output", "")))
    gemini = trace.get("gemini_review")
    provenance = {
        "requested_mode": files.manifest.mode,
        "actual_mode": trace.get("mode") or ("gemini" if trace.get("hosted_requests") else "offline"),
        "hosted_requests": trace.get("hosted_requests") or 0,
        "model_participation": trace.get("model_participation") or "unknown",
        "fallback": bool(gemini and gemini.get("fallback_reason")),
        "fallback_reason": gemini.get("fallback_reason") if isinstance(gemini, dict) else None,
        "authorized_data_class": "synthetic" if files.manifest.synthetic else "authorized_local",
        "provider": "gemini" if trace.get("mode") == "gemini" else "local deterministic",
    }
    return mask_value({
        "schema_version": "1",
        "integrity": {
            "bundle_digest_before": (integrity or {}).get("before"),
            "bundle_digest_after": (integrity or {}).get("after"),
            "unchanged": (integrity or {}).get("unchanged"),
            "package_seal": package.get("seal"),
            "seal_status": seal,
        },
        "evidence": {
            "citation_count": len(links),
            "verified_citations": sum(1 for item in links if item.get("verified") is True),
            "masking": "masked",
            "quarantined_fields": quarantined,
            "sources": [{"stage": item.get("stage"), "location": item.get("location"), "verified": item.get("verified")}
                        for item in links[:100]],
        },
        "execution_policy": {
            "permitted": sorted({call.get("tool") for call in tool_calls if isinstance(call.get("tool"), str)}),
            "denied_or_unavailable": ["arbitrary_sql", "subprocess", "artifact_execution", "network", "apply_patch", "source_write"],
            "tool_budget": limits,
            "tool_calls_observed": len(tool_calls),
        },
        "provider": provenance,
        "human_oversight": {
            "state": (approval.get("state")),
            "revision": package.get("revision"),
            "identity_mode": approval.get("identity_mode"),
            "decisions": approval.get("decisions") or [],
            "applied": False,
        },
        "verification_scope": {
            "package_check": bool(seal.get("package")),
            "bundle_check": seal.get("bundle"),
            "patch_applicability": proposal.get("patch_applies"),
            "semantic_check": (proposal.get("fix_proof") or {}).get("result"),
            "production_outcome": "unknown",
            "issues": verification.get("issues") or [],
        },
        "diagnosis_status": diagnosis.get("status"),
        "proposal_status": "actionable" if proposal.get("actionable") is True else "blocked",
    })


def revision_links(files) -> list[dict]:
    found = []
    for path in sorted(files.out.glob("package-r*.json")):
        try:
            import json
            package = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        found.append({
            "revision": package.get("revision"),
            "package_id": package.get("package_id"),
            "package_sha256": (package.get("seal") or {}).get("package_sha256"),
            "approval_state": (package.get("approval") or {}).get("state"),
        })
    current = None
    try:
        current = files.json("package")
    except Exception:
        pass
    if current and not any(item["revision"] == current.get("revision") for item in found):
        found.append({"revision": current.get("revision"), "package_id": current.get("package_id"),
                      "package_sha256": (current.get("seal") or {}).get("package_sha256"),
                      "approval_state": (current.get("approval") or {}).get("state")})
    return found


def advisory_alternatives(diagnosis: dict, proposal: dict) -> list[dict]:
    """Typed recommendations only; none becomes an approval or sealed proposal."""
    domain = diagnosis.get("failure_domain")
    actionable = proposal.get("actionable") is True
    base = {
        "state": "verification_required",
        "verification": "evidence-backed",
        "target": proposal.get("target"),
    }
    registry = {
        "schema_contract": [
            {"action_category": "repair_data_contract", "rationale": "Align the declared contract with the evidenced source mapping.",
             "preconditions": ["Owner confirms intended column names", "Mapping patch passes isolated applicability check"],
             "tradeoffs": ["Requires contract or mapping owner review", "Does not repair historical rows automatically"]},
            {"action_category": "investigate_further", "rationale": "Resolve whether the mapping change was intentional.",
             "preconditions": ["Recent-change or ticket evidence"], "tradeoffs": ["Delays correction", "May avoid an incorrect change"]},
        ],
        "sql_transform": [
            {"action_category": "revise_query_logic", "rationale": "Review the evidenced filter or aggregation predicate.",
             "preconditions": ["Read-only counterfactual evidence reconciles totals", "Patch applicability passes"],
             "tradeoffs": ["May affect reporting", "Requires historical data validation"]},
        ],
        "data_quality": [
            {"action_category": "repair_data_contract", "rationale": "Correct the evidenced data contract or unit metadata.",
             "preconditions": ["Units and ownership are confirmed"], "tradeoffs": ["Business impact may be unconfirmed"]},
        ],
        "generic": [
            {"action_category": "investigate_further", "rationale": "Collect evidence before selecting a remediation.",
             "preconditions": ["A specific mechanism is established"], "tradeoffs": ["No correction is suggested yet"]},
        ],
    }
    options = registry.get(domain, registry["generic"])
    return [{**base, "reason_blocked": None if actionable else "The current proposal is blocked or not applicable.",
             **item} for item in options]


def prevention_recommendations(diagnosis: dict) -> list[dict]:
    domain = diagnosis.get("failure_domain")
    root = diagnosis.get("root_cause") or "The evidence did not establish a root-cause mechanism."
    patterns = {
        "schema_contract": ("schema/contract assertion", "Validate source headers against the declared contract.",
                            "Before ingestion, compare exact column names and cardinality."),
        "sql_transform": ("data-quality invariant", "Reconcile filtered and unfiltered aggregate totals.",
                          "Assert the supported predicate and unit result on controlled fixtures."),
        "data_quality": ("unit consistency check", "Compare units and conversion invariants.",
                         "Require explicit unit metadata before publishing aggregates."),
        "data_pipeline": ("measured cardinality check", "Monitor row/cardinality changes at the pipeline boundary.",
                          "Define owner-approved thresholds; do not invent a production limit."),
        "api_dependency": ("dependency and retry guard", "Monitor bounded retries, timeout, and dependency freshness.",
                          "Use owner-approved alert thresholds."),
    }
    if domain not in patterns:
        return [{
            "finding_ref": root,
            "monitor_or_test": "Owner review and evidence-backed regression assertion",
            "data_source": "The source established by the original incident evidence",
            "condition": "Owner-defined",
            "responsible_component": diagnosis.get("first_affected_component") or "Unassigned",
            "validation": "Run only in an authorized independent test pipeline",
            "limitations": "No mechanism-specific prevention pattern is supported.",
        }]
    pattern, monitor, validation = patterns[domain]
    return [{
        "finding_ref": root,
        "monitor_or_test": monitor,
        "data_source": "Incident evidence and a controlled synthetic fixture",
        "condition": pattern,
        "responsible_component": diagnosis.get("first_affected_component") or "Unassigned",
        "validation": validation,
        "limitations": "A recommendation only; unexecuted until an independent authorized pipeline reports a result.",
    }]


def regression_test_specs(diagnosis: dict, proposal: dict) -> list[dict]:
    domain = diagnosis.get("failure_domain")
    if not domain:
        return []
    assertion = {
        "schema_contract": "The source header set equals the declared contract after normalization.",
        "sql_transform": "The corrected predicate reproduces the observed summary and raw totals.",
        "data_quality": "Unit metadata is explicit and converted totals satisfy the approved invariant.",
    }.get(domain)
    if not assertion:
        return []
    return [{
        "finding_ref": diagnosis.get("root_cause") or "",
        "test_kind": "controlled_synthetic_fixture",
        "assertion": assertion,
        "evidence_ids": [item.get("call_id") for item in proposal.get("evidence") or []],
        "executed": False,
        "limitations": "This specification is unexecuted and must not be inferred from a patch check.",
    }]


def _json_optional(path: Path):
    import json
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else None
    except (OSError, json.JSONDecodeError):
        return None
