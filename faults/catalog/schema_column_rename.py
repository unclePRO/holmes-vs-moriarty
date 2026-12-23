"""Fault 1: Schema column rename (domain: schema_contract)."""
from __future__ import annotations

import random
from datetime import timedelta
from pathlib import Path
from typing import Any

from faults._bundle_utils import (
    find_primary_incoming_csv,
    fmt_ts,
    get_run_context,
    read_csv_rows,
    read_incident_alerts,
    remove_day_from_sales_raw,
    replace_latest_dashboard_log,
    replace_latest_pipeline_run_log,
    update_latest_run_and_metrics,
    update_sales_summary_day,
    write_csv_rows,
    write_incident_alerts,
)
from faults.base import (
    Fault,
    FaultInjectionError,
    register_fault,
    validate_bundle_dir,
    validate_seed,
)

COLUMN_RENAMES: dict[str, tuple[str, ...]] = {
    "amount": ("amt", "total_amount", "order_amount", "gross_amt"),
    "customer_email": ("email", "cust_email", "buyer_email"),
    "created_at": ("order_ts", "created_ts", "event_time"),
}


@register_fault
class SchemaColumnRenameFault(Fault):
    """Rename a column in the incoming CSV while downstream expects the old name."""

    NAME = "schema_column_rename"
    DOMAIN = "schema_contract"

    def __init__(self) -> None:
        self._injected = False
        self._expected: dict[str, Any] = {}

    def inject(self, bundle_dir: str | Path, seed: int) -> None:
        validate_seed(seed)
        bundle = validate_bundle_dir(bundle_dir)
        rng = random.Random(seed)
        ctx = get_run_context(bundle)

        src_path = find_primary_incoming_csv(bundle)
        fieldnames, rows = read_csv_rows(src_path)
        candidates = [c for c in COLUMN_RENAMES if c in fieldnames]
        if not candidates:
            raise FaultInjectionError(
                f"Incoming CSV {src_path} has none of the expected columns {list(COLUMN_RENAMES)}"
            )

        original_col = rng.choice(candidates)
        renamed_col = rng.choice(COLUMN_RENAMES[original_col])

        new_fieldnames = [renamed_col if c == original_col else c for c in fieldnames]
        new_rows = [
            {(renamed_col if k == original_col else k): v for k, v in row.items()}
            for row in rows
        ]
        sync_time = ctx.started_at + timedelta(seconds=1)
        write_csv_rows(src_path, new_fieldnames, new_rows, when=sync_time)

        # Simulate pipeline failing at validate step due to missing expected column.
        t_start = ctx.started_at
        t_sync = t_start + timedelta(seconds=1)
        t_read = t_start + timedelta(seconds=2)
        t_err = t_start + timedelta(seconds=3)
        duration = round((t_err - t_start).total_seconds(), 1)
        size_bytes = src_path.stat().st_size
        error_msg = f"Column '{original_col}' not found in source"

        log_lines = [
            f"{fmt_ts(t_start)} INFO run start run_id={ctx.run_id} schedule='0 6 * * *'",
            (
                f"{fmt_ts(t_sync)} INFO extract synced {ctx.bucket}/sales_{ctx.summary_day:%Y%m%d}.csv "
                f"to {ctx.source_rel} (object updated 05:31, size={size_bytes}B)"
            ),
            f"{fmt_ts(t_read)} INFO extract read {len(new_rows)} rows from {ctx.source_rel}",
            f"{fmt_ts(t_err)} ERROR validate {error_msg}",
            f"{fmt_ts(t_err)} ERROR run failed status=failed duration={duration}s",
        ]
        replace_latest_pipeline_run_log(bundle, log_lines, mtime=t_err)

        remove_day_from_sales_raw(bundle, ctx.summary_day, mtime=t_err)
        update_sales_summary_day(
            bundle, ctx.summary_day, "0.00", 0, remove=False, mtime=t_err
        )
        freshness = round((ctx.dash_time - t_err).total_seconds() / 60, 1)
        update_latest_run_and_metrics(
            bundle,
            status="failed",
            rows_in=len(new_rows),
            rows_out=0,
            duration_seconds=duration,
            error=error_msg,
            finished_at=t_err,
            freshness_minutes=freshness,
        )
        replace_latest_dashboard_log(
            bundle,
            (
                f"{fmt_ts(ctx.dash_time)} INFO dashboard revenue_dashboard refreshed "
                f"using sales_summary day={ctx.summary_day} total=0.00"
            ),
            mtime=ctx.dash_time,
        )

        alert_time = ctx.dash_time + timedelta(minutes=rng.randint(2, 12))
        signal = rng.choice(
            [
                f"sales_summary total is 0 for {ctx.summary_day}",
                f"revenue_dashboard reports zero revenue for {ctx.summary_day}",
                f"daily_sales_ingest failed validation for {ctx.summary_day}",
            ]
        )
        alert = {
            "alert_id": f"a1-{seed}",
            "time": fmt_ts(alert_time),
            "source": "dashboard" if "dashboard" in signal or "sales_summary" in signal else "scheduler",
            "signal": signal,
        }
        write_incident_alerts(bundle, [alert], mtime=alert_time)

        self._expected = {
            "domain": self.DOMAIN,
            "component": "source_csv",
            "first_affected_component": "source_csv",
            "acceptable_components": ["source_csv", "ingest_sales"],
            "affected_components": ["source_csv", "ingest_sales", "sales_raw", "sales_summary", "revenue_dashboard"],
            "cause_keywords": [
                original_col,
                renamed_col,
                "renamed",
                "column",
                "header",
                "schema",
            ],
            "is_real": True,
            "severity": "high",
            "expected_status": "diagnosed",
            "root_cause_location": ctx.source_rel,
            "measured_impact": {"rows_in": len(new_rows), "rows_out": 0, "summary_total": "0.00"},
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
