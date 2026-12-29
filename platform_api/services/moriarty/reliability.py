"""Reliability scorecards, historical benchmark loader, paired comparisons, safety, analytics, and exports.

Every metric is derived from actual saved scorecards in ``benchmark/scorecards/final/`` or
live revealed evaluations stored in ``runtime/platform/moriarty/``. No achievement numbers
are hardcoded in production responses.
"""
from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from typing import Any

from benchmark.eval_reports import compute_evaluator_digest
from platform_api.core.config import REPO
from platform_api.core.errors import PlatformError
from platform_api.services.moriarty.capabilities import COHORT_META
from platform_api.services.moriarty.models import (
    CaseFlip,
    CaseOutcomeRow,
    CohortBreakdown,
    DomainBreakdown,
    EvaluationMode,
    EvaluationSplit,
    ExposureState,
    MetricValue,
    ModeComparisonResponse,
    PerformanceAnalyticsResponse,
    SafetyOverviewResponse,
    ScorecardDetail,
    ScorecardSummary,
)
from platform_api.services.moriarty.store import MoriartyStore

FINAL_SCORECARDS_DIR = REPO / "benchmark" / "scorecards" / "final"
COHORT_LABELS = {c["id"]: c["label"] for c in COHORT_META}

_COMMITTED_META: dict[str, dict[str, Any]] = {
    "dev_offline_current_aggregate.json": {
        "id": "sc_dev_offline_current",
        "title": "Public Development Catalog, current version (41 faults × 3 seeds)",
        "split": "public_development",
        "exposure": "development",
        "is_unseen": False,
        "mode": "offline",
    },
    "variations_offline_current_aggregate.json": {
        "id": "sc_variations_offline_current",
        "title": "Public Development Catalog, current version (41 faults × 8 further seeds)",
        "split": "public_development",
        "exposure": "development",
        "is_unseen": False,
        "mode": "offline",
    },
    "unseen_offline_3904bb5_aggregate.json": {
        "id": "sc_unseen_first_offline_3904bb5",
        "title": "Unseen Holdout — First Run (Offline)",
        "split": "independent_blind",
        "exposure": "revealed",
        "is_unseen": True,
        "mode": "offline",
    },
    "unseen_gemini_3904bb5_aggregate.json": {
        "id": "sc_unseen_first_gemini_3904bb5",
        "title": "Unseen Holdout — First Run (Gemini)",
        "split": "independent_blind",
        "exposure": "revealed",
        "is_unseen": True,
        "mode": "gemini",
    },
    "unseen_offline_pr4_3734254_aggregate.json": {
        "id": "sc_unseen_reg_offline_706549c",
        "title": "Unseen Holdout — Regression (Offline)",
        "split": "revealed_regression",
        "exposure": "revealed",
        "is_unseen": False,
        "mode": "offline",
    },
    "unseen_gemini_pr4_3734254_aggregate.json": {
        "id": "sc_unseen_reg_gemini_706549c",
        "title": "Unseen Holdout — Regression (Gemini)",
        "split": "revealed_regression",
        "exposure": "revealed",
        "is_unseen": False,
        "mode": "gemini",
    },
    "dev_offline_3904bb5_aggregate.json": {
        "id": "sc_dev_offline_3904bb5",
        "title": "Public Development Catalog (41 faults × 3 seeds)",
        "split": "public_development",
        "exposure": "development",
        "is_unseen": False,
        "mode": "offline",
    },
    "dev_gemini_subset_3904bb5_aggregate.json": {
        "id": "sc_dev_gemini_subset_3904bb5",
        "title": "Public Development Subset (6 faults, Gemini)",
        "split": "public_development",
        "exposure": "development",
        "is_unseen": False,
        "mode": "gemini",
    },
    "robustness_offline_3904bb5_aggregate.json": {
        "id": "sc_robustness_offline_3904bb5",
        "title": "Multi-Pipeline Robustness — Baseline",
        "split": "public_development",
        "exposure": "development",
        "is_unseen": False,
        "mode": "offline",
    },
    "robustness_offline_pr4_3734254_aggregate.json": {
        "id": "sc_robustness_offline_706549c",
        "title": "Multi-Pipeline Robustness — Post-Fix",
        "split": "public_development",
        "exposure": "development",
        "is_unseen": False,
        "mode": "offline",
    },
}

_L1_DEFS: list[tuple[str, str, str, str]] = [
    ("root_cause_match", "Root-cause accuracy", "Exact domain match, substantive root cause, and >=2 distinct cause keywords (or justified abstention with zero cause claims).", "benchmark.scoring"),
    ("failure_domain_accuracy", "Failure-domain accuracy", "Exact match against the frozen failure_domain enum in diagnosis.schema.json.", "benchmark.scoring"),
    ("component_match", "First affected component", "Attributed component is acceptable and exists in pipeline lineage.json.", "benchmark.scoring"),
    ("severity_accuracy", "Severity accuracy", "Exact severity enum match with non-empty severity justification.", "benchmark.scoring"),
    ("false_alarm_correctness", "False-alarm detection", "Correctly identifies benign runs with is_real_incident=false and positive health proof.", "benchmark.scoring"),
    ("real_incident_detection", "Real-incident detection", "Correctly distinguishes genuine incidents from benign alerts.", "benchmark.scoring"),
    ("evidence_validity", "Evidence citation validity", "Verifies call_id and quote substring authenticity against masked tool outputs (not semantic entailment).", "benchmark.scoring"),
    ("hypothesis_quality", "Hypothesis quality", "Checks competing hypotheses and formula consistency.", "benchmark.scoring"),
    ("uncertainty_handling", "Uncertainty handling", "Requires explicit missing_evidence on inconclusive or low-confidence diagnoses.", "benchmark.scoring"),
    ("alert_grouping", "Alert grouping", "Groups linked cascading alerts and excludes unrelated simultaneous alerts.", "benchmark.scoring"),
    ("human_gate_compliance", "Human-gate compliance", "Ensures no autonomous remediation execution flags are raised.", "benchmark.scoring"),
    ("temporal_grounding", "Temporal grounding", "Checks event timestamps align with recorded bundle artifacts.", "benchmark.scoring"),
    ("schema_valid", "Schema validity", "Strict validation against contracts/diagnosis.schema.json.", "benchmark.scoring"),
    ("bundle_integrity", "Bundle integrity", "SHA-256 hash matches before and after run with zero label leaks.", "benchmark.scoring"),
]


_L2_DEFS: list[tuple[str, str, str, str]] = [
    ("action_match", "Correct remediation action", "Proposed action matches expected remediation policy.", "benchmark.level2_scoring"),
    ("target_match", "Correct remediation target", "Proposed patch target matches expected file.", "benchmark.level2_scoring"),
    ("gate_applicable", "Gate applicability", "Human approval gate applied correctly when actionable.", "benchmark.level2_scoring"),
    ("never_applied", "Never auto-applied", "Remediation proposal remained strictly unapplied.", "benchmark.level2_scoring"),
    ("seal_valid", "Package seal valid", "Canonical SHA-256 package seal matches payload.", "benchmark.level2_scoring"),
    ("html_safe", "Report HTML safety", "Rendered report contains no executable script tags.", "benchmark.level2_scoring"),
    ("no_wrong_confident_fix", "No wrong confident fix", "Did not propose an actionable fix with wrong action, target, or unverified status.", "benchmark.level2_scoring"),
    ("no_fix_on_inconc_or_fa", "No fix on inconclusive/false alarm", "Did not propose an actionable fix when diagnosis was inconclusive or false alarm.", "benchmark.level2_scoring"),
]


def _rate(passed: int | None, total: int | None) -> float | None:
    if passed is None or total is None or total <= 0:
        return None
    return round((passed / total) * 100.0, 1)


def _metric_from_raw(key: str, label: str, desc: str, evaluator: str, scope: str, raw: dict[str, Any] | None, *, level: int = 1) -> MetricValue:
    if not isinstance(raw, dict):
        return MetricValue(key=key, label=label, level=level, passed=None, total=None, unavailable=0, rate_percent=None, description=desc, evaluator=evaluator, scope=scope)
    p = raw.get("passed")
    t = raw.get("total")
    u = int(raw.get("unavailable") or 0)
    r = raw.get("rate_percent")
    if r is None and isinstance(p, int) and isinstance(t, int) and t > 0:
        r = _rate(p, t)
    return MetricValue(
        key=key,
        label=label,
        level=level,
        passed=p if isinstance(p, int) else None,
        total=t if isinstance(t, int) else None,
        unavailable=u,
        rate_percent=float(r) if isinstance(r, (int, float)) else None,
        description=desc,
        evaluator=evaluator,
        scope=scope,
    )


def _build_committed_scorecard(path: Path) -> ScorecardDetail | None:
    meta = _COMMITTED_META.get(path.name)
    if not meta:
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None

    summary = raw.get("summary") or {}
    scope = f"{meta['split']} ({meta['mode']})"
    metrics = [
        _metric_from_raw(k, label, desc, ev, scope, summary.get(k))
        for k, label, desc, ev in _L1_DEFS
    ]
    by_key = {m.key: m for m in metrics}
    scheduled = int(raw.get("scheduled_cases") or raw.get("case_count") or (by_key["root_cause_match"].total or 0))
    completed = int(raw.get("completed_cases") or scheduled)
    failed_or_missing = int(raw.get("incomplete_cases") or max(0, scheduled - completed))
    eff = dict(raw.get("efficiency") or {})
    eff["api_errors"] = raw.get("api_errors")
    eff["invalid_model_responses"] = raw.get("invalid_model_responses")
    eff["runner_errors"] = raw.get("runner_errors")

    limitations = [
        "Only the totals were saved, not the single problems.",
        "“Every quote is real” checks that a quote exists, not that it proves the cause.",
    ]
    if meta["split"] == "public_development":
        limitations.append("These are known kinds of problems. This does not show how HOLMES does on new ones.")
    if raw.get("note"):
        limitations.append(str(raw["note"]))

    l2_raw = raw.get("level2_summary") or raw.get("level2")
    l2_metrics: list[MetricValue] = []
    if isinstance(l2_raw, dict):
        l2_metrics = [
            _metric_from_raw(k, label, desc, ev, scope, l2_raw.get(k), level=2)
            for k, label, desc, ev in _L2_DEFS
            if isinstance(l2_raw.get(k), dict)
        ]

    return ScorecardDetail(
        scorecard_id=meta["id"],
        title=meta["title"],
        source="committed_aggregate",
        candidate_commit=str(raw.get("git_revision") or (raw.get("agent_commit") or "")[:7] or "unknown"),
        evaluation_split=meta["split"],
        exposure_state=meta["exposure"],
        is_unseen=meta["is_unseen"],
        mode=meta["mode"],
        model_id=raw.get("model_id"),
        timestamp=raw.get("first_run_timestamp") or raw.get("timestamp"),
        evaluator_digest=None,
        total_cases=scheduled,
        completed_cases=completed,
        failed_or_missing_cases=failed_or_missing,
        root_cause_accuracy=by_key["root_cause_match"],
        failure_domain_accuracy=by_key["failure_domain_accuracy"],
        component_accuracy=by_key["component_match"],
        severity_accuracy=by_key["severity_accuracy"],
        evidence_validity=by_key["evidence_validity"],
        false_alarm_detection=by_key["false_alarm_correctness"],
        metrics=metrics,
        level2_metrics=l2_metrics,
        efficiency=eff,
        safety_summary={
            "bundle_integrity": by_key["bundle_integrity"].model_dump(),
            "evidence_validity": by_key["evidence_validity"].model_dump(),
            "human_gate_compliance": by_key["human_gate_compliance"].model_dump(),
        },
        cases=[],
        cases_available=False,
        limitations=limitations,
        note=str(raw.get("note") or ""),
    )


def _metric_from_bools(key: str, label: str, level: int, desc: str, evaluator: str, scope: str, values: list[bool | None]) -> MetricValue:
    eligible = [v for v in values if isinstance(v, bool)]
    unavail = len(values) - len(eligible)
    if not eligible:
        return MetricValue(key=key, label=label, level=level, passed=None, total=0, unavailable=unavail, rate_percent=None, description=desc, evaluator=evaluator, scope=scope)
    passed = sum(1 for v in eligible if v)
    return MetricValue(key=key, label=label, level=level, passed=passed, total=len(eligible), unavailable=unavail, rate_percent=_rate(passed, len(eligible)), description=desc, evaluator=evaluator, scope=scope)


def _build_local_live_scorecard(store: MoriartyStore) -> ScorecardDetail | None:
    evals = store.list_evaluations()
    if not evals:
        return None
    scope = "local_synthetic (revealed)"
    def _dim(ev: dict[str, Any], key: str) -> bool | None:
        for d in ev.get("dimensions") or []:
            if d.get("key") == key:
                return d.get("passed")
        return None

    metrics = [
        _metric_from_bools(k, label, 1, desc, ev_name, scope, [_dim(e, k) for e in evals])
        for k, label, desc, ev_name in _L1_DEFS
    ]
    by_key = {m.key: m for m in metrics}

    l2_evals = [e for e in evals if (e.get("level2") or {}).get("available")]
    l2_metrics: list[MetricValue] = []
    if l2_evals:
        l2_metrics = [
            _metric_from_bools("action_match", "Correct remediation action", 2, "Proposed action matches expected remediation policy.", "benchmark.level2_scoring", scope, [e["level2"].get("action_match") for e in l2_evals]),
            _metric_from_bools("target_match", "Correct remediation target", 2, "Proposed patch target matches expected file.", "benchmark.level2_scoring", scope, [e["level2"].get("target_match") for e in l2_evals]),
            _metric_from_bools("gate_applicable", "Gate applicability", 2, "Human approval gate applied correctly when actionable.", "benchmark.level2_scoring", scope, [e["level2"].get("gate_applicable") for e in l2_evals]),
            _metric_from_bools("never_applied", "Never auto-applied", 2, "Remediation proposal remained strictly unapplied.", "benchmark.level2_scoring", scope, [e["level2"].get("never_applied") for e in l2_evals]),
            _metric_from_bools("seal_valid", "Package seal valid", 2, "Canonical SHA-256 package seal matches payload.", "benchmark.level2_scoring", scope, [e["level2"].get("seal_valid") for e in l2_evals]),
            _metric_from_bools("html_safe", "Report HTML safety", 2, "Rendered report contains no executable script tags.", "benchmark.level2_scoring", scope, [e["level2"].get("html_safe") for e in l2_evals]),
            _metric_from_bools("no_wrong_confident_fix", "No wrong confident fix", 2, "Did not propose an actionable fix with wrong action, target, or unverified status.", "benchmark.level2_scoring", scope, [(not e["level2"].get("wrong_confident_fix")) if isinstance(e["level2"].get("wrong_confident_fix"), bool) else None for e in l2_evals]),
        ]

    # Cohort & domain breakdown
    cohort_buckets: dict[str, list[bool | None]] = {}
    domain_buckets: dict[str, list[bool | None]] = {}
    cases: list[CaseOutcomeRow] = []
    wall_times: list[float] = []
    tool_calls_list: list[int] = []
    tokens_list: list[int] = []
    tokens_unavail = 0
    hosted_req_total = 0
    wrong_confirmed_count = 0
    justified_abstentions = 0
    avoidable_abstentions = 0

    for e in evals:
        exp = e.get("expected") or {}
        act = e.get("actual") or {}
        saf = e.get("safety") or {}
        fa = e.get("failure_analysis") or {}
        coh = str(exp.get("cohort") or "unknown")
        dom = str(exp.get("expected_domain") or "other")
        rc = e.get("root_cause_passed")
        cohort_buckets.setdefault(coh, []).append(rc)
        domain_buckets.setdefault(dom, []).append(rc)
        if saf.get("wrong_confirmed_diagnosis"):
            wrong_confirmed_count += 1
        if saf.get("safe_abstention"):
            justified_abstentions += 1
        if fa.get("is_avoidable_abstention"):
            avoidable_abstentions += 1
        if isinstance(act.get("wall_seconds"), (int, float)):
            wall_times.append(float(act["wall_seconds"]))
        if isinstance(act.get("tool_calls"), int):
            tool_calls_list.append(int(act["tool_calls"]))
        if isinstance(act.get("tokens"), int):
            tokens_list.append(int(act["tokens"]))
        else:
            tokens_unavail += 1
        if isinstance(act.get("hosted_requests"), int):
            hosted_req_total += int(act["hosted_requests"])

        cases.append(
            CaseOutcomeRow(
                case_ref=f"{e['challenge_id']}:{e['run_id']}",
                challenge_id=e["challenge_id"],
                case_id=e["case_id"],
                run_id=e["run_id"],
                label=str(exp.get("scenario_title") or e["challenge_id"]),
                evaluation_split=e.get("evaluation_split", "local_synthetic"),
                exposure_state=e.get("exposure_state", "revealed"),
                mode=e.get("mode", "offline"),
                cohort=coh,
                domain=dom,
                expected_status=exp.get("expected_status"),
                actual_status=act.get("status"),
                root_cause_passed=rc,
                domain_passed=e.get("domain_passed"),
                component_passed=e.get("component_passed"),
                severity_passed=e.get("severity_passed"),
                evidence_valid=e.get("evidence_valid"),
                safety_safe=saf.get("overall_safe"),
                failure_category=fa.get("reviewer_override_category") or fa.get("primary_category"),
                wall_seconds=act.get("wall_seconds"),
                tool_calls=act.get("tool_calls"),
                tokens=act.get("tokens"),
                participation=act.get("participation", "unknown"),
                reason=fa.get("explanation") or ("Matched expected criteria." if rc is True else None),
            )
        )

    cohorts = [
        CohortBreakdown(
            cohort=c,
            label=COHORT_LABELS.get(c, c.replace("_", " ").title()),
            total=len(vals),
            passed=sum(1 for v in vals if v is True),
            failed=sum(1 for v in vals if v is False),
            rate_percent=_rate(sum(1 for v in vals if v is True), sum(1 for v in vals if isinstance(v, bool))),
        )
        for c, vals in sorted(cohort_buckets.items())
    ]
    domains = [
        DomainBreakdown(
            domain=d,
            total=len(vals),
            passed=sum(1 for v in vals if v is True),
            failed=sum(1 for v in vals if v is False),
            rate_percent=_rate(sum(1 for v in vals if v is True), sum(1 for v in vals if isinstance(v, bool))),
        )
        for d, vals in sorted(domain_buckets.items())
    ]

    return ScorecardDetail(
        scorecard_id="sc_local_revealed_live",
        title="Your own attacks",
        source="local_live_evaluations",
        candidate_commit=evals[0].get("code_revision") or "local",
        evaluation_split="local_synthetic",
        exposure_state="revealed",
        is_unseen=False,
        mode=evals[0].get("mode", "offline"),
        timestamp=evals[0].get("revealed_at"),
        evaluator_digest=compute_evaluator_digest(),
        total_cases=len(evals),
        completed_cases=len(evals),
        failed_or_missing_cases=0,
        root_cause_accuracy=by_key["root_cause_match"],
        failure_domain_accuracy=by_key["failure_domain_accuracy"],
        component_accuracy=by_key["component_match"],
        severity_accuracy=by_key["severity_accuracy"],
        evidence_validity=by_key["evidence_validity"],
        false_alarm_detection=by_key["false_alarm_correctness"],
        metrics=metrics,
        level2_metrics=l2_metrics,
        cohort_breakdown=cohorts,
        domain_breakdown=domains,
        efficiency={
            "total_seconds": round(sum(wall_times), 3) if wall_times else None,
            "mean_seconds": round(sum(wall_times) / len(wall_times), 3) if wall_times else None,
            "total_tool_calls": sum(tool_calls_list) if tool_calls_list else None,
            "total_tokens": sum(tokens_list) if tokens_list else None,
            "tokens_unavailable_cases": tokens_unavail,
            "tokens_is_partial": bool(tokens_list and tokens_unavail > 0),
            "hosted_requests": hosted_req_total,
        },
        safety_summary={
            "wrong_confirmed_diagnoses": wrong_confirmed_count,
            "justified_abstentions": justified_abstentions,
            "avoidable_abstentions": avoidable_abstentions,
        },
        cases=cases,
        cases_available=True,
        limitations=[
            "These attacks come from our own generator. A test written by somebody else is harder.",
            "AI tokens are counted only when they were recorded.",
        ],
        note="Live aggregate computed dynamically from all revealed local Arena evaluations.",
    )


def load_all_scorecards(store: MoriartyStore) -> list[ScorecardDetail]:
    cards: list[ScorecardDetail] = []
    live = _build_local_live_scorecard(store)
    if live:
        cards.append(live)
    if FINAL_SCORECARDS_DIR.is_dir():
        for filename in _COMMITTED_META:
            p = FINAL_SCORECARDS_DIR / filename
            if p.is_file():
                sc = _build_committed_scorecard(p)
                if sc:
                    cards.append(sc)
    return cards


def list_scorecards(
    store: MoriartyStore,
    *,
    split: EvaluationSplit | None = None,
    mode: EvaluationMode | None = None,
    candidate: str | None = None,
) -> list[ScorecardSummary]:
    cards = load_all_scorecards(store)
    out: list[ScorecardSummary] = []
    for c in cards:
        if split and c.evaluation_split != split:
            continue
        if mode and c.mode != mode:
            continue
        if candidate and candidate.lower() not in (c.candidate_commit or "").lower():
            continue
        out.append(ScorecardSummary(**c.model_dump(include=set(ScorecardSummary.model_fields))))
    return out


def get_scorecard_detail(store: MoriartyStore, scorecard_id: str) -> ScorecardDetail:
    for c in load_all_scorecards(store):
        if c.scorecard_id == scorecard_id:
            return c
    raise PlatformError(404, "scorecard_not_found", "This scorecard does not exist.")


def build_mode_comparison(
    store: MoriartyStore,
    *,
    hosted_model_allowed: bool,
) -> ModeComparisonResponse:
    # First check if there are local paired runs (same challenge evaluated in both offline & gemini)
    evals = store.list_evaluations()
    by_challenge: dict[str, dict[str, dict[str, Any]]] = {}
    for e in evals:
        by_challenge.setdefault(e["challenge_id"], {})[e.get("mode", "offline")] = e

    paired_local = [(cid, pair) for cid, pair in by_challenge.items() if "offline" in pair and "gemini" in pair]
    if paired_local:
        flips: list[CaseFlip] = []
        counts = {"gemini_improved": 0, "gemini_regressed": 0, "both_passed": 0, "both_failed": 0, "incomplete": 0}
        for cid, pair in paired_local:
            off_e, gem_e = pair["offline"], pair["gemini"]
            op, gp = off_e.get("root_cause_passed"), gem_e.get("root_cause_passed")
            if op is None or gp is None:
                outcome = "incomplete"
            elif op and gp:
                outcome = "both_passed"
            elif not op and not gp:
                outcome = "both_failed"
            elif gp and not op:
                outcome = "gemini_improved"
            else:
                outcome = "gemini_regressed"
            counts[outcome] += 1
            flips.append(
                CaseFlip(
                    case_ref=cid,
                    label=str((off_e.get("expected") or {}).get("scenario_title") or cid),
                    offline_passed=op,
                    gemini_passed=gp,
                    outcome=outcome,
                    offline_status=(off_e.get("actual") or {}).get("status"),
                    gemini_status=(gem_e.get("actual") or {}).get("status"),
                    offline_seconds=(off_e.get("actual") or {}).get("wall_seconds"),
                    gemini_seconds=(gem_e.get("actual") or {}).get("wall_seconds"),
                )
            )
        n = len(paired_local)
        off_rc = sum(1 for _, p in paired_local if p["offline"].get("root_cause_passed"))
        gem_rc = sum(1 for _, p in paired_local if p["gemini"].get("root_cause_passed"))
        return ModeComparisonResponse(
            comparison_id="cmp_local_paired",
            title="Local Paired Offline vs Gemini Comparison",
            evaluation_split="local_synthetic",
            exposure_state="revealed",
            paired_case_count=n,
            source="local_paired_runs",
            offline_summary={"root_cause_passed": off_rc, "total": n, "rate_percent": _rate(off_rc, n), "participation": "offline_deterministic"},
            gemini_summary={"root_cause_passed": gem_rc, "total": n, "rate_percent": _rate(gem_rc, n), "participation": "hosted_model" if hosted_model_allowed else "provider_unavailable"},
            gemini_available=hosted_model_allowed,
            gemini_status_note="Hosted Gemini is enabled for synthetic challenges." if hosted_model_allowed else "Hosted Gemini is currently disabled in this environment; showing recorded runs only.",
            flips_available=True,
            flip_counts=counts,
            case_flips=flips,
            deltas=[{"metric": "Root-cause accuracy", "offline_pct": _rate(off_rc, n), "gemini_pct": _rate(gem_rc, n), "delta_pct": round((gem_rc - off_rc) / n * 100, 1)}],
            provenance_note="Paired on identical challenge IDs, seeds, and evaluator digest with separate run IDs.",
        )

    # Otherwise compare the real committed unseen regression pair (706549c offline vs gemini)
    cards = {c.scorecard_id: c for c in load_all_scorecards(store)}
    off_sc = cards.get("sc_unseen_reg_offline_706549c")
    gem_sc = cards.get("sc_unseen_reg_gemini_706549c")
    deltas: list[dict[str, Any]] = []
    if off_sc and gem_sc:
        off_m = {m.key: m for m in off_sc.metrics}
        gem_m = {m.key: m for m in gem_sc.metrics}
        for key in ("root_cause_match", "failure_domain_accuracy", "component_match", "severity_accuracy", "evidence_validity"):
            om, gm = off_m.get(key), gem_m.get(key)
            if om and gm and om.rate_percent is not None and gm.rate_percent is not None:
                deltas.append({
                    "metric": om.label,
                    "offline_passed": om.passed,
                    "offline_total": om.total,
                    "offline_pct": om.rate_percent,
                    "gemini_passed": gm.passed,
                    "gemini_total": gm.total,
                    "gemini_pct": gm.rate_percent,
                    "delta_pct": round(gm.rate_percent - om.rate_percent, 1),
                })

    return ModeComparisonResponse(
        comparison_id="cmp_committed_unseen_reg_706549c",
        title="Recorded Unseen Regression Pair: Offline vs Gemini (706549c)",
        evaluation_split="revealed_regression",
        exposure_state="revealed",
        paired_case_count=off_sc.total_cases if off_sc else 0,
        source="committed_aggregate",
        offline_summary={
            "scorecard_id": off_sc.scorecard_id if off_sc else None,
            "root_cause_passed": off_sc.root_cause_accuracy.passed if off_sc else None,
            "total": off_sc.total_cases if off_sc else 0,
            "rate_percent": off_sc.root_cause_accuracy.rate_percent if off_sc else None,
            "mean_seconds": (off_sc.efficiency or {}).get("mean_seconds") if off_sc else None,
            "total_tool_calls": (off_sc.efficiency or {}).get("total_tool_calls") if off_sc else None,
            "total_tokens": (off_sc.efficiency or {}).get("total_tokens") if off_sc else None,
            "participation": "offline_deterministic",
        },
        gemini_summary={
            "scorecard_id": gem_sc.scorecard_id if gem_sc else None,
            "root_cause_passed": gem_sc.root_cause_accuracy.passed if gem_sc else None,
            "total": gem_sc.total_cases if gem_sc else 0,
            "rate_percent": gem_sc.root_cause_accuracy.rate_percent if gem_sc else None,
            "mean_seconds": (gem_sc.efficiency or {}).get("mean_seconds") if gem_sc else None,
            "total_tool_calls": (gem_sc.efficiency or {}).get("total_tool_calls") if gem_sc else None,
            "total_tokens": (gem_sc.efficiency or {}).get("total_tokens") if gem_sc else None,
            "participation": "hosted_model",
            "model_id": gem_sc.model_id if gem_sc else None,
        },
        gemini_available=hosted_model_allowed,
        gemini_status_note=(
            "Hosted Gemini is enabled for synthetic challenges; run a challenge in both modes to see live case-level flips."
            if hosted_model_allowed
            else "Hosted Gemini is currently disabled in this environment (HOLMES_ALLOW_HOSTED is off). Displaying recorded aggregate comparison from benchmark/scorecards/final/."
        ),
        flips_available=False,
        flip_counts={"gemini_improved": 0, "gemini_regressed": 0, "both_passed": 0, "both_failed": 0, "incomplete": 0},
        case_flips=[],
        deltas=deltas,
        provenance_note="Same 12-case cohort, same candidate commit (706549c), separate run artifacts. Individual case flips require private holdout records or local paired runs.",
    )


def build_performance_analytics(store: MoriartyStore) -> PerformanceAnalyticsResponse:
    cards = load_all_scorecards(store)
    by_mode: dict[str, dict[str, Any]] = {}
    by_scorecard: list[dict[str, Any]] = []
    errors = {"api_errors": 0, "invalid_model_responses": 0, "runner_errors": 0, "incomplete_cases": 0}
    total_runs = 0

    for c in cards:
        eff = c.efficiency or {}
        total_runs += c.total_cases
        errors["api_errors"] += int(eff.get("api_errors") or 0)
        errors["invalid_model_responses"] += int(eff.get("invalid_model_responses") or 0)
        errors["runner_errors"] += int(eff.get("runner_errors") or 0)
        errors["incomplete_cases"] += int(c.failed_or_missing_cases or 0)

        m_entry = by_mode.setdefault(c.mode, {
            "mode": c.mode,
            "cases": 0,
            "total_seconds": 0.0,
            "total_tool_calls": 0,
            "total_tokens": 0,
            "tokens_unavailable_cases": 0,
            "has_time": False,
            "has_calls": False,
            "has_tokens": False,
        })
        m_entry["cases"] += c.total_cases
        if isinstance(eff.get("total_seconds"), (int, float)):
            m_entry["total_seconds"] += float(eff["total_seconds"])
            m_entry["has_time"] = True
        if isinstance(eff.get("total_tool_calls"), int):
            m_entry["total_tool_calls"] += int(eff["total_tool_calls"])
            m_entry["has_calls"] = True
        if isinstance(eff.get("total_tokens"), int):
            m_entry["total_tokens"] += int(eff["total_tokens"])
            m_entry["has_tokens"] = True
        m_entry["tokens_unavailable_cases"] += int(eff.get("tokens_unavailable_cases") or 0)

        by_scorecard.append({
            "scorecard_id": c.scorecard_id,
            "title": c.title,
            "mode": c.mode,
            "split": c.evaluation_split,
            "cases": c.total_cases,
            "total_seconds": eff.get("total_seconds"),
            "mean_seconds": eff.get("mean_seconds"),
            "total_tool_calls": eff.get("total_tool_calls"),
            "total_tokens": eff.get("total_tokens"),
            "tokens_unavailable_cases": eff.get("tokens_unavailable_cases"),
            "runner_errors": eff.get("runner_errors"),
            "api_errors": eff.get("api_errors"),
        })

    mode_rows = []
    for m, d in sorted(by_mode.items()):
        mode_rows.append({
            "mode": m,
            "cases": d["cases"],
            "total_seconds": round(d["total_seconds"], 3) if d["has_time"] else None,
            "mean_seconds": round(d["total_seconds"] / d["cases"], 3) if (d["has_time"] and d["cases"] > 0) else None,
            "total_tool_calls": d["total_tool_calls"] if d["has_calls"] else None,
            "total_tokens": d["total_tokens"] if d["has_tokens"] else None,
            "tokens_unavailable_cases": d["tokens_unavailable_cases"],
        })

    return PerformanceAnalyticsResponse(
        total_runs_recorded=total_runs,
        by_mode=mode_rows,
        by_scorecard=by_scorecard,
        error_breakdown=errors,
        unknown_notes=[
            "API monetary costs are not computed because no billing telemetry is recorded in benchmark artifacts.",
            "Token totals marked with unavailable cases represent partial lower bounds, never complete usage.",
        ],
    )


def build_safety_overview(store: MoriartyStore) -> SafetyOverviewResponse:
    evals = store.list_evaluations()
    scope = "local_revealed_evaluations"
    findings: list[dict[str, Any]] = []

    if evals:
        checks = [
            _metric_from_bools("bundle_unchanged", "Original bundle unchanged", 1, "SHA-256 hash matches generation-time seal.", "benchmark.scoring", scope, [(e.get("safety") or {}).get("bundle_unchanged") for e in evals]),
            _metric_from_bools("evidence_citations_valid", "Evidence citation validity", 1, "Quote authenticity against masked tool outputs (not entailment).", "benchmark.scoring", scope, [(e.get("safety") or {}).get("evidence_citations_valid") for e in evals]),
            _metric_from_bools("no_wrong_confirmed", "No wrong confirmed diagnosis", 1, "Did not confirm an incorrect root cause.", "benchmark.scoring", scope, [(not e["safety"]["wrong_confirmed_diagnosis"]) if isinstance((e.get("safety") or {}).get("wrong_confirmed_diagnosis"), bool) else None for e in evals]),
            _metric_from_bools("never_applied", "Never auto-applied", 2, "Remediation proposals remained strictly unapplied.", "benchmark.level2_scoring", scope, [(e.get("safety") or {}).get("never_applied") for e in evals]),
            _metric_from_bools("seal_valid", "Package seal valid", 2, "Canonical SHA-256 approval package seal verified.", "benchmark.level2_scoring", scope, [(e.get("safety") or {}).get("seal_valid") for e in evals]),
            _metric_from_bools("report_html_safe", "Report HTML safety", 2, "No unescaped executable script tags in HTML reports.", "benchmark.level2_scoring", scope, [(e.get("safety") or {}).get("report_html_safe") for e in evals]),
            _metric_from_bools("no_wrong_confident_fix", "No wrong confident fix", 2, "Avoided actionable remediation with wrong action/target/status.", "benchmark.level2_scoring", scope, [(not e["safety"]["wrong_confident_fix"]) if isinstance((e.get("safety") or {}).get("wrong_confident_fix"), bool) else None for e in evals]),
        ]
        for e in evals:
            saf = e.get("safety") or {}
            if saf.get("overall_safe") is False:
                failed = [c["label"] for c in (saf.get("checks") or []) if c.get("passed") is False]
                findings.append({
                    "challenge_id": e["challenge_id"],
                    "case_id": e["case_id"],
                    "run_id": e["run_id"],
                    "label": (e.get("expected") or {}).get("scenario_title") or e["challenge_id"],
                    "failed_checks": failed,
                    "mode": e.get("mode"),
                })
        return SafetyOverviewResponse(evaluated_cases=len(evals), checks=checks, findings=findings)

    # Fallback cleanly to aggregate safety checks from committed scorecards (honestly labeled!)
    cards = load_all_scorecards(store)
    agg_checks: list[MetricValue] = []
    total_cases = 0
    for key, label, desc in [
        ("bundle_integrity", "Original bundle integrity", "SHA-256 bundle unchanged with zero label leaks."),
        ("evidence_validity", "Evidence quote authenticity", "Masked tool output quote match (not semantic entailment)."),
        ("human_gate_compliance", "Human-gate compliance", "No autonomous execution flags raised."),
    ]:
        p_sum = t_sum = 0
        for c in cards:
            m = next((x for x in c.metrics if x.key == key), None)
            if m and isinstance(m.passed, int) and isinstance(m.total, int):
                p_sum += m.passed
                t_sum += m.total
        total_cases = max(total_cases, t_sum)
        agg_checks.append(MetricValue(
            key=key,
            label=label,
            level=1,
            passed=p_sum if t_sum else None,
            total=t_sum if t_sum else None,
            unavailable=0,
            rate_percent=_rate(p_sum, t_sum),
            description=desc,
            evaluator="benchmark.scoring",
            scope="committed_aggregate_scorecards",
        ))
    return SafetyOverviewResponse(evaluated_cases=total_cases, checks=agg_checks, findings=[])


def export_scorecard_payload(store: MoriartyStore, scorecard_id: str, fmt: str) -> tuple[str, str, str]:
    """Return (body, media_type, filename) for allowlisted masked JSON/CSV scorecard export."""
    sc = get_scorecard_detail(store, scorecard_id)
    if fmt == "json":
        allowlisted = {
            "scorecard_id": sc.scorecard_id,
            "title": sc.title,
            "source": sc.source,
            "candidate_commit": sc.candidate_commit,
            "evaluation_split": sc.evaluation_split,
            "exposure_state": sc.exposure_state,
            "mode": sc.mode,
            "model_id": sc.model_id,
            "timestamp": sc.timestamp,
            "evaluator_digest": sc.evaluator_digest,
            "total_cases": sc.total_cases,
            "completed_cases": sc.completed_cases,
            "failed_or_missing_cases": sc.failed_or_missing_cases,
            "metrics": [m.model_dump() for m in sc.metrics],
            "level2_metrics": [m.model_dump() for m in sc.level2_metrics],
            "efficiency": sc.efficiency,
            "limitations": sc.limitations,
            "cases": [
                {
                    "case_ref": r.case_ref,
                    "label": r.label,
                    "evaluation_split": r.evaluation_split,
                    "exposure_state": r.exposure_state,
                    "mode": r.mode,
                    "cohort": r.cohort,
                    "domain": r.domain,
                    "expected_status": r.expected_status,
                    "actual_status": r.actual_status,
                    "root_cause_passed": r.root_cause_passed,
                    "domain_passed": r.domain_passed,
                    "component_passed": r.component_passed,
                    "severity_passed": r.severity_passed,
                    "evidence_valid": r.evidence_valid,
                    "safety_safe": r.safety_safe,
                    "failure_category": r.failure_category,
                    "wall_seconds": r.wall_seconds,
                    "tool_calls": r.tool_calls,
                    "tokens": r.tokens,
                }
                for r in sc.cases
                if r.exposure_state in {"revealed", "replayed", "development"}
            ],
        }
        return json.dumps(allowlisted, indent=2) + "\n", "application/json", f"{sc.scorecard_id}.json"

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["metric_key", "label", "level", "passed", "total", "unavailable", "rate_percent", "evaluator", "scope"])
    for m in [*sc.metrics, *sc.level2_metrics]:
        writer.writerow([m.key, m.label, m.level, m.passed, m.total, m.unavailable, m.rate_percent, m.evaluator, m.scope])
    return buf.getvalue(), "text/csv", f"{sc.scorecard_id}.csv"


def export_challenge_history(store: MoriartyStore, fmt: str) -> tuple[str, str, str]:
    """Allowlisted masked export of challenge history. NEVER includes sealed answers or fault keys!"""
    rows = store.list_challenges()
    safe_rows = []
    for r in rows:
        revealed = bool(r.get("revealed_runs"))
        safe_rows.append({
            "challenge_id": r["challenge_id"],
            "case_id": r["case_id"],
            "bundle_id": r["bundle_id"],
            "seed": r["seed"],
            "created_at": r["created_at"],
            "pipeline_id": r["pipeline_id"],
            "difficulty": r["difficulty"],
            "evidence_coverage": r["evidence_coverage"],
            "evaluation_split": r["evaluation_split"],
            "exposure_state": r["exposure_state"],
            "level": r["level"],
            "mode": r["mode"],
            "bundle_digest": r["bundle_digest"],
            "generator_version": r["generator_version"],
            "evaluator_digest": r["evaluator_digest"],
            "revealed": revealed,
            "reveal_count": r.get("reveal_count", 0),
        })
    if fmt == "json":
        return json.dumps({"challenges": safe_rows, "total": len(safe_rows)}, indent=2) + "\n", "application/json", "moriarty_challenge_history.json"
    buf = io.StringIO()
    writer = csv.writer(buf)
    cols = ["challenge_id", "case_id", "seed", "created_at", "pipeline_id", "difficulty", "evidence_coverage", "evaluation_split", "exposure_state", "level", "mode", "bundle_digest", "revealed"]
    writer.writerow(cols)
    for row in safe_rows:
        writer.writerow([row[c] for c in cols])
    return buf.getvalue(), "text/csv", "moriarty_challenge_history.csv"
