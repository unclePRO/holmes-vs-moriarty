"""Incident Time Machine normalizer.

Keeps three distinct clocks strictly separated:
1. ``incident`` lane: bundle alerts, execution events, and diagnosis timeline entries.
2. ``investigator`` lane: recorded HOLMES tool calls, verification, and diagnosis decision.
3. ``review`` lane: approval package creation and send-back / review decisions.

Never invents timestamps for tool calls that lack them; instead marks them
explicitly as ``"time unavailable"`` ordered by recorded sequence.
"""
from __future__ import annotations

import re
from typing import Any

from platform_api.services.investigation.ids import make_event_id
from platform_api.services.investigation.masking import safe_text
from platform_api.services.investigation.models import (
    AlertItem,
    ClaimItem,
    EvidenceItem,
    HypothesisItem,
    TimelineEvent,
)

_TZ_RE = re.compile(r"(Z|[+-]\d{2}:?\d{2})$")


def _format_time(raw: str | None) -> tuple[str | None, str, str | None]:
    if not raw or not str(raw).strip():
        return None, "time unavailable", None
    s = str(raw).strip()
    tz_match = _TZ_RE.search(s)
    tz = tz_match.group(1) if tz_match else "unspecified"
    return s, s, tz


def _severity_for_text(text: str) -> str:
    lower = text.lower()
    if any(k in lower for k in ("critical", "fatal", "crash", "outage")):
        return "critical"
    if any(k in lower for k in ("error", "fail", "missing", "corrupt", "denied", "timeout", "mismatch")):
        return "error"
    if any(k in lower for k in ("warn", "stale", "delay", "partial", "retry", "inconclusive")):
        return "warn"
    if any(k in lower for k in ("healthy", "verified", "passed", "ok", "false_alarm", "approved")):
        return "success"
    return "info"


def build_timeline_events(
    case_id: str,
    run_id: str,
    diagnosis: dict[str, Any],
    trace: dict[str, Any],
    alerts: list[AlertItem],
    evidence_items: list[EvidenceItem],
    claims: list[ClaimItem],
    hypotheses: list[HypothesisItem],
    package: dict[str, Any] | None = None,
    known_components: list[str] | None = None,
) -> list[TimelineEvent]:
    """Build deterministic, three-lane timeline events with honest clocks."""
    components = known_components or []
    ev_by_call = {e.call_id: e for e in evidence_items if e.call_id is not None}
    events: list[TimelineEvent] = []
    seq = 0

    def push(**kwargs: Any) -> TimelineEvent:
        nonlocal seq
        seq += 1
        lane = kwargs.pop("lane")
        salt = kwargs.pop("salt", kwargs.get("summary", ""))
        evt = TimelineEvent(
            event_id=make_event_id(case_id, run_id, lane, seq, salt),
            sequence=seq,
            lane=lane,
            **kwargs,
        )
        events.append(evt)
        return evt

    def match_comps(text: str) -> list[str]:
        low = text.lower()
        return [
            c for c in components
            if c and c.lower() not in {"unknown", "none"} and re.search(rf"(?<![\w-]){re.escape(c.lower())}(?![\w-])", low)
        ]

    # --- Lane 1: Incident clock (alerts + diagnosis.timeline) ---
    for alert in alerts:
        obs, disp, tz = _format_time(alert.time)
        comps = [alert.component] if alert.component else match_comps(alert.signal)
        push(
            lane="incident",
            event_type="alert_received",
            summary=f"Alert {alert.alert_id}: {safe_text(alert.signal, max_len=140)}",
            detail=f"Source: {alert.source or 'unknown'} | Role: {alert.role}",
            observed_at=obs,
            time_display=disp,
            timezone=tz,
            clock_source="incident_alert",
            severity="warn" if alert.role == "grouped_secondary" else "error",
            component_ids=[c for c in comps if c],
            evidence_ids=list(alert.justification_evidence_ids),
            call_ids=list(alert.justification_call_ids),
            salt=alert.alert_key,
        )

    for entry in diagnosis.get("timeline") or []:
        if not isinstance(entry, dict):
            continue
        text = safe_text(entry.get("event") or "")
        obs, disp, tz = _format_time(entry.get("time"))
        cid = entry.get("call_id") if isinstance(entry.get("call_id"), int) else None
        ev = ev_by_call.get(cid) if cid is not None else None
        comps = match_comps(text)
        if ev:
            comps = sorted(set(comps) | set(ev.component_ids))
        push(
            lane="incident",
            event_type="incident_observation",
            summary=text[:160],
            detail=text,
            observed_at=obs,
            time_display=disp,
            timezone=tz,
            clock_source="diagnosis_timeline" if obs else "recorded_sequence",
            severity=_severity_for_text(text),
            component_ids=comps,
            evidence_ids=[ev.evidence_id] if ev else [],
            call_ids=[cid] if cid is not None else [],
            salt=f"{obs}:{text[:32]}",
        )

    # --- Lane 2: Investigator clock (recorded sequence of tool calls & decisions) ---
    for ev in evidence_items:
        status_word = "failed" if not ev.ok else ("partial" if ev.truncated or ev.inventory_status == "partial" else "ok")
        summary = f"Call #{ev.call_id}: {ev.tool} ({ev.locator}) [{status_word}]"
        evt = push(
            lane="investigator",
            event_type="evidence_read_failed" if not ev.ok else "evidence_read",
            summary=summary,
            detail=ev.output_preview,
            observed_at=None,
            time_display="time unavailable",
            timezone=None,
            clock_source="recorded_sequence",
            severity="warn" if ev.has_security_flag or ev.truncated else ("error" if not ev.ok else "info"),
            component_ids=list(ev.component_ids),
            evidence_ids=[ev.evidence_id],
            call_ids=[ev.call_id] if ev.call_id is not None else [],
            claim_ids=list(ev.claim_ids),
            stage="evidence_gathering",
            salt=f"call:{ev.call_id}",
        )
        ev.event_ids.append(evt.event_id)

    for hyp in hypotheses:
        sev = (
            "success"
            if hyp.display_status == "supported"
            else ("warn" if hyp.display_status in {"not_verified", "proposed"} else "info")
        )
        push(
            lane="investigator",
            event_type="hypothesis_evaluated",
            summary=f"Hypothesis {hyp.raw_status}: {hyp.name}",
            detail=hyp.test,
            observed_at=None,
            time_display="time unavailable",
            timezone=None,
            clock_source="recorded_sequence",
            severity=sev,
            evidence_ids=list(hyp.evidence_ids),
            call_ids=list(hyp.call_ids),
            hypothesis_ids=[hyp.hypothesis_id],
            stage="hypothesis_scoring",
            salt=hyp.hypothesis_id,
        )

    verifier = diagnosis.get("verifier") if isinstance(diagnosis.get("verifier"), dict) else {}
    if verifier:
        checked = verifier.get("claims_checked", 0)
        dropped = verifier.get("dropped", 0)
        push(
            lane="investigator",
            event_type="verification_outcome",
            summary=f"Verifier checked {checked} claim(s); dropped {dropped}",
            detail="Citation existence check completed before finalizing diagnosis.",
            observed_at=None,
            time_display="time unavailable",
            timezone=None,
            clock_source="recorded_sequence",
            severity="warn" if dropped else "success",
            claim_ids=[c.claim_id for c in claims],
            stage="verification",
            salt="verifier",
        )

    diag_status = str(diagnosis.get("status") or "inconclusive")
    root_cause = safe_text(diagnosis.get("root_cause") or "")
    first_comp = str(diagnosis.get("first_affected_component") or "").strip()
    push(
        lane="investigator",
        event_type="diagnosis_finalized",
        summary=f"Diagnosis finalized: {diag_status} ({diagnosis.get('failure_domain', 'unknown')})",
        detail=root_cause,
        observed_at=None,
        time_display="time unavailable",
        timezone=None,
        clock_source="recorded_sequence",
        severity="success" if diag_status in {"diagnosed", "false_alarm"} else "warn",
        component_ids=[first_comp] if first_comp and first_comp.lower() not in {"unknown", "none"} else [],
        claim_ids=[c.claim_id for c in claims],
        hypothesis_ids=[h.hypothesis_id for h in hypotheses if h.display_status == "supported"],
        stage="final_decision",
        salt="diagnosis_finalized",
    )

    # --- Lane 3: Review clock (approval package & send-back loops) ---
    if isinstance(package, dict):
        approval = package.get("approval") if isinstance(package.get("approval"), dict) else {}
        proposal = package.get("proposal") if isinstance(package.get("proposal"), dict) else {}
        rev = package.get("revision")
        state = str(approval.get("state") or "unknown")
        push(
            lane="review",
            event_type="approval_package_built",
            summary=f"Approval package rev {rev}: {state} ({proposal.get('action_type', 'unknown')})",
            detail="Human approval required before any remediation is applied.",
            observed_at=package.get("created_at"),
            time_display=_format_time(package.get("created_at"))[1],
            timezone=_format_time(package.get("created_at"))[2],
            clock_source="review_package" if package.get("created_at") else "recorded_sequence",
            severity="info",
            stage="approval",
            salt=f"pkg-r{rev}",
        )
        for idx, decision in enumerate(package.get("decisions") or approval.get("history") or []):
            if not isinstance(decision, dict):
                continue
            d_time = decision.get("time") or decision.get("decided_at")
            obs, disp, tz = _format_time(d_time)
            push(
                lane="review",
                event_type="review_decision",
                summary=f"Review decision: {safe_text(decision.get('decision') or decision.get('state') or 'recorded')}",
                detail=safe_text(decision.get("comment") or decision.get("reviewer") or ""),
                observed_at=obs,
                time_display=disp,
                timezone=tz,
                clock_source="review_decision" if obs else "recorded_sequence",
                severity="info",
                stage="human_review",
                salt=f"dec-{idx}",
            )

    for idx, loop in enumerate(diagnosis.get("loops") or []):
        if not isinstance(loop, dict):
            continue
        push(
            lane="review",
            event_type="reinvestigation_loop",
            summary=f"Reinvestigation loop: {safe_text(loop.get('from', '?'))} → {safe_text(loop.get('to', '?'))}",
            detail=safe_text(loop.get("reason") or ""),
            observed_at=None,
            time_display="time unavailable",
            timezone=None,
            clock_source="recorded_sequence",
            severity="warn",
            stage="reinvestigation",
            salt=f"loop-{idx}",
        )

    return events
