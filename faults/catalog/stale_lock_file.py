"""Public Fault: Stale lock file blocks nightly pipeline run (domain: data_pipeline)."""
from __future__ import annotations

import random
from datetime import timedelta
from pathlib import Path
from typing import Any

from faults._bundle_utils import (
    fmt_ts,
    get_run_context,
    read_incident_alerts,
    remove_day_from_sales_raw,
    replace_latest_dashboard_log,
    replace_latest_pipeline_run_log,
    update_latest_run_and_metrics,
    update_sales_summary_day,
    write_incident_alerts,
    write_text,
)
from faults.base import Fault, register_fault, validate_bundle_dir, validate_seed


@register_fault
class StaleLockFileFault(Fault):
    """Leave ``runs/daily_sales.lock`` from an earlier crashed job blocking today's run."""

    NAME = "stale_lock_file"
    DOMAIN = "data_pipeline"

    def __init__(self) -> None:
        self._injected = False
        self._expected: dict[str, Any] = {}

    def inject(self, bundle_dir: str | Path, seed: int) -> None:
        validate_seed(seed)
        bundle = validate_bundle_dir(bundle_dir)
        rng = random.Random(seed)
        ctx = get_run_context(bundle)

        t_start = ctx.started_at
        lock_time = t_start - timedelta(hours=rng.randint(10, 20))
        write_text(
            bundle / "runs" / "daily_sales.lock",
            f"pid=4821\nstarted_at={fmt_ts(lock_time)}\nrun_id=run-manual-backfill\n",
            when=lock_time,
        )

        t_end = t_start + timedelta(seconds=1)
        error_msg = "skipped: lock file runs/daily_sales.lock already exists (another instance appears running)"
        log_lines = [
            f"{fmt_ts(t_start)} INFO run start run_id={ctx.run_id} schedule='0 6 * * *'",
            f"{fmt_ts(t_end)} WARN run {error_msg}",
            f"{fmt_ts(t_end)} INFO run complete status=skipped duration=1.0s",
        ]
        replace_latest_pipeline_run_log(bundle, log_lines, mtime=t_end)
        remove_day_from_sales_raw(bundle, ctx.summary_day, mtime=t_end)
        update_sales_summary_day(bundle, ctx.summary_day, "0.00", 0, remove=True, mtime=t_end)
        update_latest_run_and_metrics(
            bundle,
            status="failed",
            rows_in=0,
            rows_out=0,
            duration_seconds=1.0,
            error=error_msg,
            finished_at=t_end,
            freshness_minutes=round((ctx.dash_time - t_end).total_seconds() / 60, 1),
        )
        replace_latest_dashboard_log(
            bundle,
            f"{fmt_ts(ctx.dash_time)} WARN dashboard revenue_dashboard stale sales_summary missing day={ctx.summary_day}",
            mtime=ctx.dash_time,
        )
        alert_time = ctx.dash_time + timedelta(minutes=rng.randint(2, 8))
        write_incident_alerts(
            bundle,
            [{"alert_id": f"a1-{seed}", "time": fmt_ts(alert_time), "source": "dashboard", "signal": f"sales_summary missing data for {ctx.summary_day}"}],
            mtime=alert_time,
        )

        self._expected = {
            "domain": self.DOMAIN,
            "component": "ingest_sales",
            "first_affected_component": "ingest_sales",
            "acceptable_components": ["ingest_sales"],
            "affected_components": ["ingest_sales", "sales_raw", "sales_summary", "revenue_dashboard"],
            "cause_keywords": ["lock", "stale", "daily_sales.lock", "skipped", "already exists"],
            "is_real": True,
            "severity": "high",
            "expected_status": "diagnosed",
            "root_cause_location": "runs/daily_sales.lock",
            "measured_impact": {"rows_in": 0, "rows_out": 0, "sla_breach": "unknown"},
            "fault_name": self.NAME,
            "seed": seed,
        }
        self._injected = True

    def alerts(self, bundle_dir: str | Path) -> list[dict[str, Any]]:
        self._require_injected()
        return read_incident_alerts(validate_bundle_dir(bundle_dir))

    def expected(self) -> dict[str, Any]:
        self._require_injected()
        return dict(self._expected)
