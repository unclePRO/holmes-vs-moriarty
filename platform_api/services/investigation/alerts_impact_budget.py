"""Multi-alert correlation, Business Impact Intelligence, and Budget Monitor normalizers."""
from __future__ import annotations

import json
from typing import Any

from platform_api.services.investigation.ids import make_alert_key
from platform_api.services.investigation.masking import safe_text
from platform_api.services.investigation.models import (
    AlertGroupSummary,
    AlertItem,
    BudgetView,
    EvidenceItem,
    ImpactView,
    PipelineGraph,
)


def _parse_alerts_from_trace(trace: dict[str, Any]) -> list[dict[str, Any]]:
    alert_read = trace.get("alert_read")
    if isinstance(alert_read, dict) and alert_read.get("ok") and alert_read.get("output"):
        try:
            parsed = json.loads(alert_read["output"]) if isinstance(alert_read["output"], str) else alert_read["output"]
            if isinstance(parsed, list):
                return [a for a in parsed if isinstance(a, dict)]
            if isinstance(parsed, dict):
                return [parsed]
        except (TypeError, ValueError):
            pass
    return []


def normalize_alerts(
    case_id: str,
    run_id: str,
    diagnosis: dict[str, Any],
    trace: dict[str, Any],
    evidence_by_call: dict[int, EvidenceItem],
) -> tuple[list[AlertItem], list[AlertGroupSummary]]:
    """Build case-scoped alerts and correlation groups preserving original IDs."""
    raw_alerts = _parse_alerts_from_trace(trace)
    alert_group_ids = [str(a) for a in (diagnosis.get("alert_group") or []) if a]
    primary_id = str(trace.get("alert_id") or (alert_group_ids[0] if alert_group_ids else ""))
    ungrouped_ids = {str(a) for a in (trace.get("ungrouped_alert_ids") or []) if a}

    links_by_alert: dict[str, list[int]] = {}
    for link in trace.get("alert_links") or []:
        if isinstance(link, dict) and link.get("alert_id") and isinstance(link.get("call_id"), int):
            links_by_alert.setdefault(str(link["alert_id"]), []).append(link["call_id"])

    by_id: dict[str, dict[str, Any]] = {}
    for entry in raw_alerts:
        aid = str(entry.get("alert_id") or "")
        if aid:
            by_id[aid] = entry
    for aid in [*alert_group_ids, *ungrouped_ids]:
        by_id.setdefault(aid, {"alert_id": aid, "signal": "Alert ID recorded without expanded payload."})

    if not by_id and primary_id:
        by_id[primary_id] = {"alert_id": primary_id, "signal": safe_text(diagnosis.get("symptom") or "Primary alert")}

    primary_group_id = f"grp:{case_id}:primary"
    items: list[AlertItem] = []
    primary_keys: list[str] = []
    primary_ids: list[str] = []
    corroborating_evs: set[str] = set()
    ungrouped_items: list[AlertItem] = []

    for aid, entry in by_id.items():
        akey = make_alert_key(case_id, run_id, aid)
        cids = links_by_alert.get(aid, [])
        ev_ids = [evidence_by_call[c].evidence_id for c in cids if c in evidence_by_call]
        corroborating_evs.update(ev_ids)

        if aid == primary_id:
            role = "primary"
            gid = primary_group_id
            justification = "Earliest/primary scoped alert driving this investigation."
        elif aid in alert_group_ids:
            role = "grouped_secondary"
            gid = primary_group_id
            justification = (
                f"Correlated via recorded log/timing link (call #{', #'.join(str(c) for c in cids)})."
                if cids
                else "Included in diagnosis.alert_group."
            )
        elif aid in ungrouped_ids:
            role = "ungrouped"
            gid = None
            justification = "Kept separate: no corroborated propagation or shared causal link recorded."
        else:
            role = "unknown"
            gid = None
            justification = "Present in incident bundle; grouping status not recorded."

        item = AlertItem(
            alert_key=akey,
            alert_id=aid,
            time=str(entry.get("time")) if entry.get("time") else None,
            source=safe_text(entry["source"]) if entry.get("source") else None,
            signal=safe_text(entry.get("signal") or ""),
            component=safe_text(entry["component"]) if entry.get("component") else None,
            role=role,  # type: ignore[arg-type]
            group_id=gid,
            justification_evidence_ids=ev_ids,
            justification_call_ids=cids,
            justification=justification,
        )
        items.append(item)
        if gid == primary_group_id:
            primary_keys.append(akey)
            primary_ids.append(aid)
        else:
            ungrouped_items.append(item)

    groups: list[AlertGroupSummary] = []
    if primary_keys:
        groups.append(
            AlertGroupSummary(
                group_id=primary_group_id,
                label=f"Correlated Incident Group ({len(primary_keys)})",
                kind="primary_group",
                alert_keys=primary_keys,
                alert_ids=primary_ids,
                reason="Grouped strictly by evidenced propagation, component overlap, and timing.",
                corroborated_by_evidence_ids=sorted(corroborating_evs),
            )
        )
    if ungrouped_items:
        groups.append(
            AlertGroupSummary(
                group_id=f"grp:{case_id}:ungrouped",
                label=f"Independent / Ungrouped ({len(ungrouped_items)})",
                kind="ungrouped",
                alert_keys=[a.alert_key for a in ungrouped_items],
                alert_ids=[a.alert_id for a in ungrouped_items],
                reason="Retained independently; co-occurrence alone is never used to merge incidents.",
            )
        )

    return items, groups


def normalize_impact(
    diagnosis: dict[str, Any],
    pipeline: PipelineGraph,
    evidence_by_call: dict[int, EvidenceItem],
) -> ImpactView:
    sev_j = diagnosis.get("severity_justification") if isinstance(diagnosis.get("severity_justification"), dict) else {}
    measured: list[str] = []
    impact_obj = diagnosis.get("impact") if isinstance(diagnosis.get("impact"), dict) else {}
    affected = [str(c) for c in (impact_obj.get("affected") or []) if str(c).strip() and str(c).lower() not in {"none", "unknown"}]
    unaffected = [str(c) for c in (impact_obj.get("unaffected") or []) if str(c).strip() and str(c).lower() not in {"none", "unknown"}]

    for c in affected:
        measured.append(f"Observed impacted component: {c}")
    for d in sev_j.get("downstream") or []:
        text = safe_text(d)
        if text and f"Observed impacted component: {text}" not in measured:
            measured.append(f"Reported downstream impact: {text}")

    potential = [
        n.component_id
        for n in pipeline.nodes
        if n.is_potential_blast_radius and not n.is_observed_affected and not n.is_explicitly_healthy
    ]
    unknowns = [safe_text(u) for u in (sev_j.get("unknowns") or []) if u]
    sla_raw = str(sev_j.get("sla") or "unknown").strip()
    if sla_raw.lower() == "unknown" and not any("sla" in u.lower() for u in unknowns):
        unknowns.append("SLA target or freshness breach status is unknown.")

    ev_cids = [c for c in (sev_j.get("evidence_call_ids") or []) if isinstance(c, int)]
    ev_ids = [evidence_by_call[c].evidence_id for c in ev_cids if c in evidence_by_call]

    return ImpactView(
        measured=measured,
        potential_downstream=sorted(potential),
        unaffected_verified=sorted(unaffected),
        unknowns=unknowns,
        business_impact=safe_text(sev_j["business_impact"]) if sev_j.get("business_impact") else None,
        sla_status=safe_text(sla_raw),
        severity_status=str(sev_j["status"]) if sev_j.get("status") else None,
        evidence_call_ids=ev_cids,
        evidence_ids=ev_ids,
    )


def normalize_budget(
    diagnosis: dict[str, Any],
    trace: dict[str, Any],
    manifest: dict[str, Any] | None = None,
) -> BudgetView:
    diag_budget = diagnosis.get("budget") if isinstance(diagnosis.get("budget"), dict) else {}
    trace_budget = trace.get("budget") if isinstance(trace.get("budget"), dict) else {}
    limits = trace.get("limits") if isinstance(trace.get("limits"), dict) else {}
    m = manifest or {}

    calls_used = trace_budget.get("tool_calls", diag_budget.get("tool_calls"))
    calls_limit = limits.get("tool_calls", m.get("max_tool_calls"))
    calls_remaining = (
        max(0, int(calls_limit) - int(calls_used))
        if isinstance(calls_used, int) and isinstance(calls_limit, int)
        else None
    )

    seconds = trace_budget.get("seconds", diag_budget.get("seconds"))
    seconds_limit = limits.get("seconds", m.get("max_seconds"))
    tokens = trace_budget.get("tokens", diag_budget.get("tokens"))
    tokens_limit = limits.get("tokens", m.get("max_tokens"))
    stopped = limits.get("stopped") or m.get("stopped_reason")
    hosted_reqs = trace.get("hosted_requests")
    mode = str(trace.get("mode") or m.get("mode") or "unknown")
    tool_mode = str(trace.get("tool_mode")) if trace.get("tool_mode") else None
    usage_reported = trace.get("usage_reported") if isinstance(trace.get("usage_reported"), bool) else None

    fallback = m.get("provider_fallback")
    if fallback is None and isinstance(trace.get("provider_fallback"), bool):
        fallback = trace["provider_fallback"]
    fallback_reason = m.get("fallback_reason") or trace.get("fallback_reason")

    if stopped:
        term = "limit_reached"
    elif diagnosis.get("status"):
        term = "completed"
    else:
        term = "unknown"

    return BudgetView(
        mode=mode,
        tool_mode=tool_mode,
        execution_kind="recorded_replay",
        tool_calls_used=int(calls_used) if isinstance(calls_used, int) else None,
        tool_calls_limit=int(calls_limit) if isinstance(calls_limit, int) else None,
        tool_calls_remaining=calls_remaining,
        seconds_elapsed=round(float(seconds), 3) if isinstance(seconds, (int, float)) else None,
        seconds_limit=float(seconds_limit) if isinstance(seconds_limit, (int, float)) else None,
        tokens_reported=int(tokens) if isinstance(tokens, int) else None,
        tokens_limit=int(tokens_limit) if isinstance(tokens_limit, int) else None,
        usage_reported=usage_reported,
        hosted_requests=int(hosted_reqs) if isinstance(hosted_reqs, int) else None,
        hosted_responses_validated=(
            int(trace["hosted_responses_validated"])
            if isinstance(trace.get("hosted_responses_validated"), int)
            else None
        ),
        model_directed_reads=(
            int(trace["model_directed_reads"])
            if isinstance(trace.get("model_directed_reads"), int)
            else None
        ),
        provider_fallback=bool(fallback) if isinstance(fallback, bool) else None,
        fallback_reason=safe_text(fallback_reason) if fallback_reason else None,
        stopped_reason=safe_text(stopped) if stopped else None,
        termination_status=term,
    )
