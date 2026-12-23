"""Public Fault: Header capitalization mismatch 'Amount' vs 'amount' (domain: schema_contract)."""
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
from faults.base import Fault, FaultInjectionError, register_fault, validate_bundle_dir, validate_seed


@register_fault
class HeaderCaseMismatchFault(Fault):
    """Change CSV header casing (e.g. ``amount`` -> ``Amount``) while schema expects lowercase."""

    NAME = "header_case_mismatch"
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

        candidates = [c for c in ("amount", "customer_email", "order_id") if c in fieldnames]
        if not candidates:
            raise FaultInjectionError(f"Expected standard columns in {src_path}")
        orig_col = rng.choice(candidates)
        cased_col = orig_col.title() if orig_col == "amount" else orig_col.upper()

        new_fields = [cased_col if c == orig_col else c for c in fieldnames]
        new_rows = [{(cased_col if k == orig_col else k): v for k, v in r.items()} for r in rows]

        t_start = ctx.started_at
        t_sync = t_start + timedelta(seconds=1)
        t_err = t_start + timedelta(seconds=3)
        write_csv_rows(src_path, new_fields, new_rows, when=t_sync)

        error_msg = f"Column '{orig_col}' not found in source"
        log_lines = [
            f"{fmt_ts(t_start)} INFO run start run_id={ctx.run_id} schedule='0 6 * * *'",
            f"{fmt_ts(t_sync)} INFO extract synced {ctx.bucket}/sales_{ctx.summary_day:%Y%m%d}.csv to {ctx.source_rel} (object updated 05:31, size={src_path.stat().st_size}B)",
            f"{fmt_ts(t_start + timedelta(seconds=2))} INFO extract read {len(new_rows)} rows from {ctx.source_rel}",
            f"{fmt_ts(t_err)} ERROR validate {error_msg}",
            f"{fmt_ts(t_err)} ERROR run failed status=failed duration=3.0s",
        ]
        replace_latest_pipeline_run_log(bundle, log_lines, mtime=t_err)
        remove_day_from_sales_raw(bundle, ctx.summary_day, mtime=t_err)
        update_sales_summary_day(bundle, ctx.summary_day, "0.00", 0, remove=False, mtime=t_err)
        update_latest_run_and_metrics(
            bundle,
            status="failed",
            rows_in=len(new_rows),
            rows_out=0,
            duration_seconds=3.0,
            error=error_msg,
            finished_at=t_err,
            freshness_minutes=round((ctx.dash_time - t_err).total_seconds() / 60, 1),
        )
        replace_latest_dashboard_log(
            bundle,
            f"{fmt_ts(ctx.dash_time)} INFO dashboard revenue_dashboard refreshed using sales_summary day={ctx.summary_day} total=0.00",
            mtime=ctx.dash_time,
        )
        alert_time = ctx.dash_time + timedelta(minutes=rng.randint(2, 8))
        write_incident_alerts(
            bundle,
            [{"alert_id": f"a1-{seed}", "time": fmt_ts(alert_time), "source": "dashboard", "signal": f"sales_summary total is 0 for {ctx.summary_day}"}],
            mtime=alert_time,
        )

        self._expected = {
            "domain": self.DOMAIN,
            "component": "source_csv",
            "first_affected_component": "source_csv",
            "acceptable_components": ["source_csv", "ingest_sales"],
            "affected_components": ["source_csv", "ingest_sales", "sales_raw", "sales_summary", "revenue_dashboard"],
            "cause_keywords": [orig_col, "case", "capital", "header", "column", "schema"],
            "is_real": True,
            "severity": "high",
            "expected_status": "diagnosed",
            "root_cause_location": ctx.source_rel,
            "measured_impact": {"rows_in": len(new_rows), "rows_out": 0, "summary_total": "0.00"},
            "fault_name": self.NAME,
            "seed": seed,
            "original_column": orig_col,
            "actual_column": cased_col,
        }
        self._injected = True

    def alerts(self, bundle_dir: str | Path) -> list[dict[str, Any]]:
        self._require_injected()
        return read_incident_alerts(validate_bundle_dir(bundle_dir))

    def expected(self) -> dict[str, Any]:
        self._require_injected()
        return dict(self._expected)
