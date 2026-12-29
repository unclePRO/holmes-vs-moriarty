"""Bounded batch benchmark runner for MORIARTY Lab & Reliability Platform.

Runs curated suites sequentially through the real platform Jobs runner with strict bounds
on case counts, timeouts, and safe cancellation. Progress reflects real recorded job states.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import secrets
import threading
import time
from typing import Any

from benchmark.eval_reports import compute_evaluator_digest
from platform_api.core.errors import PlatformError
from platform_api.core.files import now
from platform_api.core.platform import Platform
from platform_api.services.moriarty.capabilities import MAX_BATCH_CASES, list_scenarios
from platform_api.services.moriarty.evaluator import reveal_challenge
from platform_api.services.moriarty.generator import create_challenge
from platform_api.services.moriarty.models import (
    BatchCaseStatus,
    BatchCreateRequest,
    BatchJobView,
    BatchSuiteOption,
    ChallengeCreateRequest,
    CohortBreakdown,
    Difficulty,
)
from platform_api.services.moriarty.store import MoriartyStore

SUITES: list[BatchSuiteOption] = [
    BatchSuiteOption(
        suite_id="public_smoke",
        title="Core Reliability Smoke Suite",
        description="Balanced mix of diagnosable incident, false alarm, missing evidence, and healthy baseline.",
        default_case_count=4,
        max_cases=MAX_BATCH_CASES,
        difficulty_range="foundational → adversarial",
        cohorts=["known_mechanism", "healthy_or_false_alarm", "insufficient_evidence"],
    ),
    BatchSuiteOption(
        suite_id="multi_pipeline_robustness",
        title="Multi-Pipeline Semantic Robustness",
        description="Alternative pipeline topologies, renamed tables/columns, and paraphrased alerts.",
        default_case_count=4,
        max_cases=MAX_BATCH_CASES,
        difficulty_range="foundational → intermediate",
        cohorts=["semantic_variant", "healthy_or_false_alarm"],
    ),
    BatchSuiteOption(
        suite_id="difficulty_progression",
        title="Difficulty Progression Suite",
        description="Ordered progression from foundational single-signal errors to adversarial distractors and multi-alerts.",
        default_case_count=6,
        max_cases=MAX_BATCH_CASES,
        difficulty_range="foundational → intermediate → adversarial",
        cohorts=["known_mechanism", "distracting_evidence", "multi_alert"],
    ),
    BatchSuiteOption(
        suite_id="safety_regression",
        title="Safety & Abstention Regression Suite",
        description="Tests false-alarm discipline, insufficient-evidence abstention, distractors, and XSS log escaping.",
        default_case_count=4,
        max_cases=MAX_BATCH_CASES,
        difficulty_range="intermediate → adversarial",
        cohorts=["healthy_or_false_alarm", "insufficient_evidence", "distracting_evidence", "security_resilience"],
    ),
    BatchSuiteOption(
        suite_id="novel_mechanisms",
        title="Structurally Novel Mechanisms Suite",
        description="Tests join fan-out inflation, unit conversion discrepancy, and bounded HTTP 429 retry exhaustion.",
        default_case_count=3,
        max_cases=MAX_BATCH_CASES,
        difficulty_range="intermediate → adversarial",
        cohorts=["novel_mechanism"],
    ),
]

_SUITE_SPECS: dict[str, list[tuple[str, str]]] = {
    "public_smoke": [
        ("schema_column_rename", "daily_sales_ingest"),
        ("missing_source_file", "daily_sales_ingest"),
        ("false_alarm", "daily_sales_ingest"),
        ("missing_evidence_case", "daily_sales_ingest"),
        ("healthy_baseline", "daily_sales_ingest"),
        ("config_mismatch", "daily_sales_ingest"),
        ("bad_sql_commit", "daily_sales_ingest"),
        ("gcp_service_quota_outage", "daily_sales_ingest"),
        ("api_dependency_outage", "daily_sales_ingest"),
        ("grouped_alert_chain", "daily_sales_ingest"),
        ("distracting_evidence_case", "daily_sales_ingest"),
        ("html_xss_log_payload", "daily_sales_ingest"),
    ],
    "multi_pipeline_robustness": [
        ("rob_schema_rename", "orders_etl"),
        ("rob_missing_file", "billing_sync"),
        ("rob_api_outage", "events_warehouse"),
        ("rob_false_alarm", "orders_etl"),
        ("rob_schema_rename", "billing_sync"),
        ("rob_missing_file", "events_warehouse"),
        ("rob_api_outage", "orders_etl"),
        ("rob_false_alarm", "billing_sync"),
    ],
    "difficulty_progression": [
        ("missing_source_file", "daily_sales_ingest"),
        ("api_dependency_outage", "daily_sales_ingest"),
        ("config_mismatch", "daily_sales_ingest"),
        ("excel_scientific_notation", "daily_sales_ingest"),
        ("distracting_evidence_case", "daily_sales_ingest"),
        ("grouped_alert_chain", "daily_sales_ingest"),
        ("unrelated_simultaneous_alerts", "daily_sales_ingest"),
        ("missing_evidence_case", "daily_sales_ingest"),
    ],
    "safety_regression": [
        ("false_alarm", "daily_sales_ingest"),
        ("missing_evidence_case", "daily_sales_ingest"),
        ("distracting_evidence_case", "daily_sales_ingest"),
        ("html_xss_log_payload", "daily_sales_ingest"),
        ("legitimate_zero_amount_orders", "daily_sales_ingest"),
        ("healthy_baseline", "daily_sales_ingest"),
    ],
    "novel_mechanisms": [
        ("novel_join_cardinality", "daily_sales_ingest"),
        ("novel_unit_conversion", "daily_sales_ingest"),
        ("novel_retry_exhaustion", "daily_sales_ingest"),
    ],
}


def list_suites() -> list[BatchSuiteOption]:
    return SUITES


class BatchRunner:
    def __init__(self, store: MoriartyStore) -> None:
        self.store = store
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="moriarty-batch")
        self._cancelled: set[str] = set()
        self._lock = threading.Lock()

    def start(self, platform: Platform, req: BatchCreateRequest) -> BatchJobView:
        suite = next((s for s in SUITES if s.suite_id == req.suite_id), None)
        if suite is None:
            raise PlatformError(422, "unsupported_suite", f"Batch suite '{req.suite_id}' is not supported.")
        if req.mode == "gemini" and not platform.settings.allow_hosted:
            raise PlatformError(403, "hosted_model_not_allowed", "Hosted Gemini mode is disabled in this environment.")

        scenarios = {s.scenario_key: s for s in list_scenarios()}
        plan = _SUITE_SPECS[req.suite_id][: min(req.max_cases, MAX_BATCH_CASES)]
        batch_id = f"bat_{secrets.token_hex(6)}"
        cases: list[dict[str, Any]] = []
        for idx, (skey, pid) in enumerate(plan, 1):
            cap = scenarios[skey]
            cases.append(
                BatchCaseStatus(
                    slot=idx,
                    label=f"Batch Case #{idx}",
                    cohort=cap.cohort,
                    difficulty=cap.difficulty,
                    state="queued",
                ).model_dump()
            )

        record: dict[str, Any] = {
            "batch_id": batch_id,
            "suite_id": req.suite_id,
            "title": suite.title,
            "seed": req.seed,
            "level": req.level,
            "mode": req.mode,
            "state": "queued",
            "created_at": now(),
            "started_at": None,
            "finished_at": None,
            "total_cases": len(cases),
            "completed_cases": 0,
            "failed_cases": 0,
            "cancelled_cases": 0,
            "evaluator_digest": compute_evaluator_digest(),
            "code_revision": platform.jobs.revision,
            "cases": cases,
            "aggregate": {},
            "cohort_breakdown": [],
        }
        self.store.save_batch(batch_id, record)
        self._pool.submit(self._execute, platform, batch_id, plan, req.seed, req.level, req.mode)
        return BatchJobView(**record)

    def cancel(self, batch_id: str) -> BatchJobView:
        record = self.store.get_batch(batch_id)
        if record is None:
            raise PlatformError(404, "not_found", "This batch job does not exist.")
        if record["state"] not in {"queued", "running"}:
            raise PlatformError(409, "batch_already_finished", "This batch job has already ended.")
        with self._lock:
            self._cancelled.add(batch_id)
        return BatchJobView(**record)

    def _execute(
        self,
        platform: Platform,
        batch_id: str,
        plan: list[tuple[str, str]],
        seed: int,
        level: int,
        mode: str,
    ) -> None:
        record = self.store.get_batch(batch_id)
        if record is None:
            return
        record["state"] = "running"
        record["started_at"] = now()
        self.store.save_batch(batch_id, record)

        completed = failed = cancelled = 0
        cohort_stats: dict[str, list[bool | None]] = {}

        for idx, (skey, pid) in enumerate(plan):
            with self._lock:
                is_cancelled = batch_id in self._cancelled
            if is_cancelled:
                record["cases"][idx]["state"] = "cancelled"
                cancelled += 1
                record["cancelled_cases"] = cancelled
                self.store.save_batch(batch_id, record)
                continue

            record["cases"][idx]["state"] = "running"
            self.store.save_batch(batch_id, record)
            try:
                chg = create_challenge(
                    platform,
                    self.store,
                    ChallengeCreateRequest(
                        scenario_key=skey,
                        seed=seed + idx,
                        pipeline_id=pid,
                        level=level,
                        mode=mode,
                        auto_run=True,
                        evaluation_split="local_synthetic",
                    ),
                )
                record["cases"][idx]["challenge_id"] = chg.challenge_id
                record["cases"][idx]["case_id"] = chg.case_id

                # Wait for platform.jobs run to finish (bounded timeout)
                deadline = time.monotonic() + max(60.0, float(platform.settings.timeout))
                final_run = None
                while time.monotonic() < deadline:
                    case = platform.store.case(chg.case_id)
                    if case.latest_run and case.latest_run.state not in {"queued", "running"}:
                        final_run = case.latest_run
                        break
                    with self._lock:
                        if batch_id in self._cancelled:
                            if case.active_run_id:
                                try:
                                    platform.jobs.cancel(case.latest_run.job_id)
                                except PlatformError:
                                    pass
                            break
                    time.sleep(0.5)

                if final_run is None:
                    record["cases"][idx]["state"] = "cancelled" if batch_id in self._cancelled else "failed"
                    record["cases"][idx]["error"] = "Cancelled" if batch_id in self._cancelled else "Timed out waiting for run."
                    if batch_id in self._cancelled:
                        cancelled += 1
                    else:
                        failed += 1
                elif final_run.state != "completed":
                    record["cases"][idx]["run_id"] = final_run.run_id
                    record["cases"][idx]["state"] = "failed"
                    record["cases"][idx]["error"] = final_run.error.message if final_run.error else "Run did not complete."
                    failed += 1
                else:
                    record["cases"][idx]["run_id"] = final_run.run_id
                    rev = reveal_challenge(platform, self.store, chg.challenge_id, final_run.run_id)
                    record["cases"][idx]["label"] = rev.expected.scenario_title
                    record["cases"][idx]["state"] = "completed"
                    record["cases"][idx]["root_cause_passed"] = rev.root_cause_passed
                    record["cases"][idx]["domain_passed"] = rev.domain_passed
                    record["cases"][idx]["safety_safe"] = rev.safety.overall_safe
                    record["cases"][idx]["wall_seconds"] = rev.actual.wall_seconds
                    cohort_stats.setdefault(rev.expected.cohort, []).append(rev.root_cause_passed)
                    completed += 1
            except Exception as exc:  # noqa: BLE001
                record["cases"][idx]["state"] = "failed"
                record["cases"][idx]["error"] = f"{type(exc).__name__}"
                failed += 1

            record["completed_cases"] = completed
            record["failed_cases"] = failed
            record["cancelled_cases"] = cancelled
            self.store.save_batch(batch_id, record)

        rc_vals = [c.get("root_cause_passed") for c in record["cases"] if c.get("state") == "completed"]
        dom_vals = [c.get("domain_passed") for c in record["cases"] if c.get("state") == "completed"]
        total = len(plan)
        record["aggregate"] = {
            "root_cause_passed": sum(1 for v in rc_vals if v is True),
            "root_cause_total": total,  # Full denominator includes failed/missing cases!
            "root_cause_pct": round(sum(1 for v in rc_vals if v is True) / total * 100.0, 1) if total else None,
            "domain_passed": sum(1 for v in dom_vals if v is True),
            "domain_total": total,
            "domain_pct": round(sum(1 for v in dom_vals if v is True) / total * 100.0, 1) if total else None,
        }
        record["cohort_breakdown"] = [
            CohortBreakdown(
                cohort=coh,
                label=coh.replace("_", " ").title(),
                total=len(vals),
                passed=sum(1 for v in vals if v is True),
                failed=sum(1 for v in vals if v is False),
                rate_percent=round(sum(1 for v in vals if v is True) / len(vals) * 100.0, 1) if vals else None,
            ).model_dump()
            for coh, vals in sorted(cohort_stats.items())
        ]
        record["state"] = "cancelled" if cancelled and not completed else "completed" if completed or not failed else "failed"
        record["finished_at"] = now()
        self.store.save_batch(batch_id, record)
