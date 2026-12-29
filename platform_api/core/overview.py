"""Command Center numbers. Every one is counted from saved cases."""
from __future__ import annotations

from platform_api.core.models import Activity, CaseDetail, CaseSummary, Counts, Overview

FOUND = {"diagnosed": "HOLMES found a cause", "inconclusive": "HOLMES was not sure", "false_alarm": "HOLMES found a false alarm"}
DECIDED = {"approved": "The fix was approved. Nothing was applied", "rejected": "The fix was rejected", "needs_investigation": "The case was sent back"}


def is_waiting(case: CaseSummary) -> bool:
    run = case.latest_run
    return bool(run and run.diagnosis_status == "diagnosed" and run.approval_state in {"proposed", "needs_investigation"})


def is_high(case: CaseSummary) -> bool:
    return bool(case.latest_run and case.latest_run.severity in {"high", "critical"})


def _needs_attention(case: CaseSummary) -> bool:
    run = case.latest_run
    return is_waiting(case) or bool(run and (run.state == "failed" or run.diagnosis_status == "inconclusive"))


def _activity(case: CaseDetail) -> list[Activity]:
    rows = [Activity(time=case.created_at, kind="case_created", case_id=case.case_id, case_name=case.display_name, text="Case opened")]
    for run in case.runs:
        about = {"case_id": case.case_id, "case_name": case.display_name, "run_id": run.run_id}
        if run.started_at:
            rows.append(Activity(time=run.started_at, kind="run_started", text="HOLMES started", **about))
        if run.finished_at and run.state == "completed":
            rows.append(Activity(time=run.finished_at, kind="run_finished", text=FOUND.get(run.diagnosis_status, "HOLMES finished"), **about))
        if run.finished_at and run.state == "failed":
            rows.append(Activity(time=run.finished_at, kind="run_failed", text="The run failed", **about))
        if run.finished_at and run.state == "cancelled":
            rows.append(Activity(time=run.finished_at, kind="run_cancelled", text="The run was cancelled", **about))
        if run.decided_at:
            rows.append(Activity(time=run.decided_at, kind="decision", text=DECIDED.get(run.approval_state, "A decision was recorded"), **about))
    return rows


def overview(cases: list[CaseDetail]) -> Overview:
    latest = [case.latest_run for case in cases if case.latest_run]
    counts = Counts(cases=len(cases), in_progress=sum(case.active_run_id is not None for case in cases), high_severity=sum(map(is_high, cases)),
                    waiting_review=sum(map(is_waiting, cases)), inconclusive=sum(run.diagnosis_status == "inconclusive" for run in latest),
                    no_action=sum(run.diagnosis_status == "false_alarm" for run in latest),
                    attacks=sum(case.attack for case in cases), attacks_right=sum(case.checked == "right" for case in cases), attacks_missed=sum(case.checked in {"half", "wrong"} for case in cases))
    order = {"critical": 0, "high": 1, "medium": 2}
    attention = sorted(filter(_needs_attention, cases), key=lambda case: order.get(case.latest_run.severity, 3))
    activity = sorted((row for case in cases for row in _activity(case)), key=lambda row: row.time.replace("+00:00", "Z"), reverse=True)
    brief = [CaseSummary(**case.model_dump(exclude={"runs"})) for case in attention[:8]]
    return Overview(counts=counts, attention=brief, activity=activity[:15])
