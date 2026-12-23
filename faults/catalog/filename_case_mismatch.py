"""Public Fault: Case-sensitive filename mismatch ``Sales.csv`` (domain: data_pipeline)."""
from __future__ import annotations

import random
from datetime import timedelta
from pathlib import Path
from typing import Any

from faults._bundle_utils import (
    find_primary_incoming_csv,
    fmt_ts,
    get_run_context,
    read_incident_alerts,
    remove_day_from_sales_raw,
    replace_latest_dashboard_log,
    replace_latest_pipeline_run_log,
    update_latest_run_and_metrics,
    update_sales_summary_day,
    write_incident_alerts,
)
from faults.base import Fault, register_fault, validate_bundle_dir, validate_seed


@register_fault
class FilenameCaseMismatchFault(Fault):
    """Rename ``sales.csv`` to ``Sales.csv`` using a two-step rename (NTFS-safe)."""

    NAME = "filename_case_mismatch"
    DOMAIN = "data_pipeline"

    def __init__(self) -> None:
        self._injected = False
        self._expected: dict[str, Any] = {}

    def inject(self, bundle_dir: str | Path, seed: int) -> None:
        validate_seed(seed)
        bundle = validate_bundle_dir(bundle_dir)
        rng = random.Random(seed)
        ctx = get_run_context(bundle)
        src_path = find_primary_incoming_csv(bundle)
        new_name = rng.choice(("Sales.csv", "SALES.CSV"))
        # Two-step rename ensures directory entry casing updates on Windows NTFS too.
        pivot = src_path.with_name("_case_pivot.csv")
        target = src_path.with_name(new_name)
        src_path.rename(pivot)
        pivot.rename(target)

        t_start = ctx.started_at
        t_err = t_start + timedelta(seconds=2)
        error_msg = f"FileNotFoundError: [Errno 2] No such file or directory: '{ctx.source_rel}'"
        log_lines = [
            f"{fmt_ts(t_start)} INFO run start run_id={ctx.run_id} schedule='0 6 * * *'",
            f"{fmt_ts(t_err)} ERROR extract {error_msg}",
            f"{fmt_ts(t_err)} ERROR run failed status=failed duration=2.0s",
        ]
        replace_latest_pipeline_run_log(bundle, log_lines, mtime=t_err)
        remove_day_from_sales_raw(bundle, ctx.summary_day, mtime=t_err)
        update_sales_summary_day(bundle, ctx.summary_day, "0.00", 0, remove=True, mtime=t_err)
        update_latest_run_and_metrics(
            bundle,
            status="failed",
            rows_in=0,
            rows_out=0,
            duration_seconds=2.0,
            error=error_msg,
            finished_at=t_err,
            freshness_minutes=round((ctx.dash_time - t_err).total_seconds() / 60, 1),
        )
        replace_latest_dashboard_log(
            bundle,
            f"{fmt_ts(ctx.dash_time)} WARN dashboard revenue_dashboard stale sales_summary missing day={ctx.summary_day}",
            mtime=ctx.dash_time,
        )
        alert_time = ctx.dash_time + timedelta(minutes=rng.randint(2, 8))
        write_incident_alerts(
            bundle,
            [{"alert_id": f"a1-{seed}", "time": fmt_ts(alert_time), "source": "scheduler", "signal": f"daily_sales_ingest failed: source file missing for {ctx.summary_day}"}],
            mtime=alert_time,
        )

        self._expected = {
            "domain": self.DOMAIN,
            "component": "source_csv",
            "first_affected_component": "source_csv",
            "acceptable_components": ["source_csv", "ingest_sales"],
            "affected_components": ["source_csv", "ingest_sales", "sales_raw", "sales_summary", "revenue_dashboard"],
            "cause_keywords": ["case", new_name.lower(), "sales.csv", "filename", "uppercase", "capital"],
            "is_real": True,
            "severity": "high",
            "expected_status": "diagnosed",
            "root_cause_location": f"data/incoming/{new_name}",
            "measured_impact": {"rows_in": 0, "rows_out": 0, "sla_breach": "unknown"},
            "fault_name": self.NAME,
            "seed": seed,
            "actual_filename": new_name,
        }
        self._injected = True

    def alerts(self, bundle_dir: str | Path) -> list[dict[str, Any]]:
        self._require_injected()
        return read_incident_alerts(validate_bundle_dir(bundle_dir))

    def expected(self) -> dict[str, Any]:
        self._require_injected()
        return dict(self._expected)
