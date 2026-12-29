"""Top-level InvestigationView normalization adapter.

Pure read-only transformation from authoritative HOLMES artifacts
(``diagnosis.json``, ``trace.json``, optional ``package.json`` / ``manifest``)
into the validated ``InvestigationView`` contract. Never mutates inputs.
"""
from __future__ import annotations

from typing import Any

from platform_api.services.investigation.alerts_impact_budget import (
    normalize_alerts,
    normalize_budget,
    normalize_impact,
)
from platform_api.services.investigation.causal_graph import build_causal_graph, normalize_hypotheses
from platform_api.services.investigation.digital_twin import build_pipeline_graph, extract_lineage
from platform_api.services.investigation.evidence_explorer import normalize_claims, normalize_evidence
from platform_api.services.investigation.masking import safe_text, safe_value
from platform_api.services.investigation.models import (
    DiagnosisSummary,
    GroundingView,
    InvestigationView,
    ReviewContext,
    VerifierView,
)
from platform_api.services.investigation.time_machine import build_timeline_events


def _collect_known_components(diagnosis: dict[str, Any], trace: dict[str, Any]) -> list[str]:
    comps: set[str] = set()
    first = str(diagnosis.get("first_affected_component") or "").strip()
    if first and first.lower() not in {"unknown", "none"}:
        comps.add(first)
    impact = diagnosis.get("impact") if isinstance(diagnosis.get("impact"), dict) else {}
    for key in ("affected", "unaffected"):
        for c in impact.get(key) or []:
            cs = str(c).strip()
            if cs and cs.lower() not in {"unknown", "none"}:
                comps.add(cs)
    lineage, _, _ = extract_lineage(trace)
    if lineage:
        for entry in lineage.get("components") or lineage.get("nodes") or []:
            if isinstance(entry, dict) and entry.get("id"):
                comps.add(str(entry["id"]))
    return sorted(comps)


def build_investigation_view(
    *,
    case_id: str,
    run_id: str,
    diagnosis: dict[str, Any],
    trace: dict[str, Any] | None = None,
    package: dict[str, Any] | None = None,
    available_revisions: list[int] | None = None,
    manifest: dict[str, Any] | None = None,
    title: str | None = None,
) -> InvestigationView:
    """Normalize authorized masked artifacts into ``InvestigationView``."""
    safe_trace = trace if isinstance(trace, dict) else {}
    missing_fields: list[str] = []
    warnings: list[str] = []

    if not safe_trace:
        missing_fields.append("trace")
        warnings.append("Trace artifact is missing; showing diagnosis summary only.")

    known_components = _collect_known_components(diagnosis, safe_trace)
    evidence_items, ev_by_call = normalize_evidence(case_id, run_id, safe_trace, known_components)
    claims = normalize_claims(case_id, run_id, diagnosis, ev_by_call, known_components)
    hypotheses = normalize_hypotheses(case_id, run_id, diagnosis, ev_by_call)
    pipeline = build_pipeline_graph(case_id, diagnosis, safe_trace, evidence_items)
    alerts, alert_groups = normalize_alerts(case_id, run_id, diagnosis, safe_trace, ev_by_call)
    events = build_timeline_events(
        case_id,
        run_id,
        diagnosis,
        safe_trace,
        alerts,
        evidence_items,
        claims,
        hypotheses,
        package=package,
        known_components=known_components,
    )
    causal_graph = build_causal_graph(case_id, run_id, diagnosis, hypotheses, ev_by_call)
    impact = normalize_impact(diagnosis, pipeline, ev_by_call)
    budget = normalize_budget(diagnosis, safe_trace, manifest=manifest)

    if not pipeline.lineage_available:
        missing_fields.append("lineage")
    if budget.tool_calls_limit is None:
        missing_fields.append("budget.tool_calls_limit")
    if budget.stopped_reason is None and budget.termination_status == "unknown":
        missing_fields.append("budget.stopped_reason")
    if not safe_trace.get("tool_calls"):
        missing_fields.append("trace.tool_calls")
    if any(r.call_id is not None and not r.resolved for c in claims for r in c.evidence):
        warnings.append("One or more claim citations could not be resolved to an ok tool envelope.")

    conf = diagnosis.get("confidence") if isinstance(diagnosis.get("confidence"), dict) else {}
    diag_summary = DiagnosisSummary(
        incident_id=str(diagnosis.get("incident_id") or case_id),
        status=str(diagnosis.get("status") or "inconclusive"),
        is_real_incident=diagnosis.get("is_real_incident") if isinstance(diagnosis.get("is_real_incident"), bool) else None,
        failure_domain=str(diagnosis.get("failure_domain") or "other"),
        severity=str(diagnosis.get("severity") or "none"),
        first_affected_component=str(diagnosis.get("first_affected_component") or "unknown"),
        symptom=safe_text(diagnosis.get("symptom") or ""),
        root_cause=safe_text(diagnosis.get("root_cause") or ""),
        causal_chain=[safe_text(s) for s in (diagnosis.get("causal_chain") or [])],
        missing_evidence=[safe_text(m) for m in (diagnosis.get("missing_evidence") or [])],
        confidence_level=str(conf["level"]) if conf.get("level") else None,
        confidence_score=float(conf["score"]) if isinstance(conf.get("score"), (int, float)) else None,
        confidence_breakdown=safe_value(conf.get("breakdown") if isinstance(conf.get("breakdown"), dict) else {}),
    )

    gr = safe_trace.get("grounding") if isinstance(safe_trace.get("grounding"), dict) else {}
    gr_cids = [c for c in (gr.get("outcome_call_ids") or []) if isinstance(c, int)]
    grounding = GroundingView(
        confirmed=gr.get("confirmed") if isinstance(gr.get("confirmed"), bool) else None,
        admissible=gr.get("admissible") if isinstance(gr.get("admissible"), bool) else None,
        reason=safe_text(gr["reason"]) if gr.get("reason") else None,
        outcome_call_ids=gr_cids,
        outcome_evidence_ids=[ev_by_call[c].evidence_id for c in gr_cids if c in ev_by_call],
    )

    vr = diagnosis.get("verifier") if isinstance(diagnosis.get("verifier"), dict) else {}
    verifier = VerifierView(
        claims_checked=int(vr["claims_checked"]) if isinstance(vr.get("claims_checked"), int) else None,
        dropped=int(vr["dropped"]) if isinstance(vr.get("dropped"), int) else None,
    )

    pkg = package if isinstance(package, dict) else {}
    approval = pkg.get("approval") if isinstance(pkg.get("approval"), dict) else {}
    proposal = pkg.get("proposal") if isinstance(pkg.get("proposal"), dict) else {}
    seal = pkg.get("seal") if isinstance(pkg.get("seal"), dict) else {}
    review = ReviewContext(
        has_package=bool(pkg),
        revision=int(pkg["revision"]) if isinstance(pkg.get("revision"), int) else None,
        approval_state=str(approval["state"]) if approval.get("state") else None,
        proposal_action_type=str(proposal["action_type"]) if proposal.get("action_type") else None,
        proposal_actionable=proposal.get("actionable") if isinstance(proposal.get("actionable"), bool) else None,
        seal_sha256=str(seal["package_sha256"]) if seal.get("package_sha256") else None,
        available_revisions=sorted(set(available_revisions or ([] if not pkg else [int(pkg.get("revision") or 1)]))),
        loops=safe_value(diagnosis.get("loops") if isinstance(diagnosis.get("loops"), list) else []),
    )

    playbooks_used = [str(p) for p in (safe_trace.get("playbooks") or []) if p]
    sec_flags = safe_value(safe_trace.get("security_flags") or diagnosis.get("flags") or [])
    if not isinstance(sec_flags, list):
        sec_flags = []

    return InvestigationView(
        case_id=case_id,
        run_id=run_id,
        title=safe_text(title or case_id.replace("_", " ").replace("-", " ")),
        execution_mode="recorded_replay",
        execution_label="Recorded Investigation Replay",
        status=diag_summary.status,
        diagnosis=diag_summary,
        alerts=alerts,
        alert_groups=alert_groups,
        pipeline=pipeline,
        events=events,
        evidence=evidence_items,
        claims=claims,
        hypotheses=hypotheses,
        causal_graph=causal_graph,
        impact=impact,
        budget=budget,
        grounding=grounding,
        verifier=verifier,
        review=review,
        playbooks_used=playbooks_used,
        security_flags=[f if isinstance(f, dict) else {"flag": str(f)} for f in sec_flags],
        missing_fields=sorted(set(missing_fields)),
        warnings=warnings,
        original_diagnosis_fields=safe_value(
            {
                "incident_id": diagnosis.get("incident_id"),
                "status": diagnosis.get("status"),
                "failure_domain": diagnosis.get("failure_domain"),
                "severity": diagnosis.get("severity"),
                "first_affected_component": diagnosis.get("first_affected_component"),
                "alert_group": diagnosis.get("alert_group"),
            }
        ),
    )
