"""Investigation Revision Comparison engine (Role C — C12).

Compares versioned ``package-r{n}.json`` and ``trace-r{n}.json`` artifacts produced
by Role D's send-back workflow without mutating original records.
"""
from __future__ import annotations

from typing import Any

from platform_api.services.investigation.masking import safe_text, safe_value
from platform_api.services.investigation.models import FieldChange, RevisionComparison

_COMPARED_DIAG_FIELDS = (
    "status",
    "failure_domain",
    "severity",
    "first_affected_component",
    "root_cause",
    "symptom",
    "is_real_incident",
)


def _extract_diag(package: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(package, dict):
        return {}
    if isinstance(package.get("diagnosis"), dict):
        return package["diagnosis"]
    return package


def _tool_call_map(trace: dict[str, Any] | None) -> dict[tuple[str, str], dict[str, Any]]:
    result: dict[tuple[str, str], dict[str, Any]] = {}
    if not isinstance(trace, dict):
        return result
    for call in trace.get("tool_calls") or []:
        if not isinstance(call, dict):
            continue
        tool = str(call.get("tool") or "unknown")
        args = call.get("args") if isinstance(call.get("args"), dict) else {}
        loc = str(args.get("path") or args.get("file") or args.get("table") or args.get("query") or "")
        key = (tool, loc)
        result[key] = {
            "call_id": call.get("call_id"),
            "tool": tool,
            "locator": safe_text(loc or tool),
            "ok": bool(call.get("ok", False)),
            "preview": safe_text(str(call.get("output") or ""), max_len=160),
        }
    return result


def compare_revisions(
    *,
    case_id: str,
    run_id: str,
    base_revision: int,
    target_revision: int,
    base_package: dict[str, Any] | None,
    target_package: dict[str, Any] | None,
    base_trace: dict[str, Any] | None = None,
    target_trace: dict[str, Any] | None = None,
    available_revisions: list[int] | None = None,
) -> RevisionComparison:
    base_diag = _extract_diag(base_package)
    target_diag = _extract_diag(target_package)

    changes: list[FieldChange] = []
    unchanged: list[FieldChange] = []

    for field in _COMPARED_DIAG_FIELDS:
        before = safe_value(base_diag.get(field))
        after = safe_value(target_diag.get(field))
        entry = FieldChange(field=field, before=before, after=after, changed=(before != after))
        if entry.changed:
            changes.append(entry)
        else:
            unchanged.append(entry)

    # Compare confidence level & score if present
    b_conf = base_diag.get("confidence") if isinstance(base_diag.get("confidence"), dict) else {}
    t_conf = target_diag.get("confidence") if isinstance(target_diag.get("confidence"), dict) else {}
    for sub in ("level", "score"):
        before, after = b_conf.get(sub), t_conf.get(sub)
        entry = FieldChange(field=f"confidence.{sub}", before=before, after=after, changed=(before != after))
        (changes if entry.changed else unchanged).append(entry)

    # Compare verifier dropped count
    b_ver = base_diag.get("verifier") if isinstance(base_diag.get("verifier"), dict) else {}
    t_ver = target_diag.get("verifier") if isinstance(target_diag.get("verifier"), dict) else {}
    for sub in ("claims_checked", "dropped"):
        before, after = b_ver.get(sub), t_ver.get(sub)
        entry = FieldChange(field=f"verifier.{sub}", before=before, after=after, changed=(before != after))
        (changes if entry.changed else unchanged).append(entry)

    # Compare tool call evidence
    b_calls = _tool_call_map(base_trace)
    t_calls = _tool_call_map(target_trace)
    added_keys = sorted(set(t_calls) - set(b_calls))
    removed_keys = sorted(set(b_calls) - set(t_calls))
    unchanged_ev_count = len(set(b_calls) & set(t_calls))

    # Extract review questions / send-back history
    review_questions: list[dict[str, Any]] = []
    for pkg in (base_package, target_package):
        if not isinstance(pkg, dict):
            continue
        for loop in pkg.get("loops") or []:
            if isinstance(loop, dict) and loop not in review_questions:
                review_questions.append(safe_value(loop))
        approval = pkg.get("approval") if isinstance(pkg.get("approval"), dict) else {}
        if approval.get("question_type") or approval.get("comment"):
            q = safe_value(
                {
                    "revision": pkg.get("revision"),
                    "question_type": approval.get("question_type"),
                    "reviewer": approval.get("reviewer"),
                    "comment": approval.get("comment"),
                    "state": approval.get("state"),
                }
            )
            if q not in review_questions:
                review_questions.append(q)

    b_state = (base_package or {}).get("approval", {}).get("state") if isinstance(base_package, dict) else None
    t_state = (target_package or {}).get("approval", {}).get("state") if isinstance(target_package, dict) else None
    approval_change = FieldChange(
        field="approval.state",
        before=b_state,
        after=t_state,
        changed=(b_state != t_state),
    )

    return RevisionComparison(
        case_id=case_id,
        run_id=run_id,
        base_revision=base_revision,
        target_revision=target_revision,
        available_revisions=sorted(set(available_revisions or [base_revision, target_revision])),
        diagnosis_changes=changes,
        unchanged_findings=unchanged,
        evidence_added=[t_calls[k] for k in added_keys],
        evidence_removed=[b_calls[k] for k in removed_keys],
        evidence_unchanged_count=unchanged_ev_count,
        review_questions=review_questions,
        approval_state_change=approval_change,
    )
