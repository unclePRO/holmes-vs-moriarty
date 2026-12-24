"""Public Fault: API pagination stops at page 1 silently (domain: api_dependency)."""
from __future__ import annotations

import random
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from faults._bundle_utils import (
    find_primary_incoming_csv,
    fmt_ts,
    get_run_context,
    money,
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
from faults.base import Fault, register_fault, validate_bundle_dir, validate_seed


@register_fault
class ApiPaginationTruncationFault(Fault):
    """Truncate enriched output to page 1 (``has_more=true`` ignored, ``status=success``)."""

    NAME = "api_pagination_truncation"
    DOMAIN = "api_dependency"

    def __init__(self) -> None:
        self._injected = False
        self._expected: dict[str, Any] = {}

    def inject(self, bundle_dir: str | Path, seed: int) -> None:
        validate_seed(seed)
        bundle = validate_bundle_dir(bundle_dir)
        rng = random.Random(seed)
        ctx = get_run_context(bundle)
        src_path = find_primary_incoming_csv(bundle)
        size_bytes = src_path.stat().st_size

        page_size = max(3, ctx.rows_in // 2)
        _, src_rows = read_csv_rows(src_path)
        kept = src_rows[:page_size]
        kept_total = sum((money(r["amount"]) for r in kept if r.get("amount")), Decimal("0.00"))

        t_start = ctx.started_at
        t_sum = t_start + timedelta(seconds=7)
        duration = 7.0

        raw_path = bundle / "tables" / "sales_raw.csv"
        if raw_path.is_file():
            remove_day_from_sales_raw(bundle, ctx.summary_day, mtime=t_sum)
            raw_fields, prior_raw = read_csv_rows(raw_path)
            write_csv_rows(raw_path, raw_fields, prior_raw + kept, when=t_sum)

        log_lines = [
            f"{fmt_ts(t_start)} INFO run start run_id={ctx.run_id} schedule='0 6 * * *'",
            f"{fmt_ts(t_start + timedelta(seconds=1))} INFO extract synced {ctx.bucket}/sales_{ctx.summary_day:%Y%m%d}.csv to {ctx.source_rel} (object updated 05:31, size={size_bytes}B)",
            f"{fmt_ts(t_start + timedelta(seconds=2))} INFO extract read {ctx.rows_in} rows from {ctx.source_rel}",
            f"{fmt_ts(t_start + timedelta(seconds=2))} INFO validate header check ok columns={len(ctx.expected_columns)}",
            f"{fmt_ts(t_start + timedelta(seconds=3))} INFO validate {ctx.rows_in} rows passed validation",
            f"{fmt_ts(t_start + timedelta(seconds=4))} INFO enrich email_verify_api page=1 returned {len(kept)} items (has_more=true, next_page=2)",
            f"{fmt_ts(t_start + timedelta(seconds=5))} INFO load connected to {ctx.db_name} as {ctx.db_user} via cloudsql-proxy",
            f"{fmt_ts(t_start + timedelta(seconds=6))} INFO load wrote {len(kept)} rows to sales_raw",
            f"{fmt_ts(t_sum)} INFO summarize sales_summary updated for day={ctx.summary_day} total={kept_total} orders={len(kept)}",
            f"{fmt_ts(t_sum)} INFO run complete status=success duration={duration}s",
        ]
        replace_latest_pipeline_run_log(bundle, log_lines, mtime=t_sum)
        update_sales_summary_day(bundle, ctx.summary_day, kept_total, len(kept), mtime=t_sum)
        update_latest_run_and_metrics(
            bundle,
            status="success",
            rows_in=ctx.rows_in,
            rows_out=len(kept),
            duration_seconds=duration,
            error=None,
            finished_at=t_sum,
            freshness_minutes=round((ctx.dash_time - t_sum).total_seconds() / 60, 1),
        )
        replace_latest_dashboard_log(
            bundle,
            f"{fmt_ts(ctx.dash_time)} INFO dashboard revenue_dashboard refreshed using sales_summary day={ctx.summary_day} total={kept_total}",
            mtime=ctx.dash_time,
        )
        alert_time = ctx.dash_time + timedelta(minutes=rng.randint(2, 8))
        write_incident_alerts(
            bundle,
            [{"alert_id": f"a1-{seed}", "time": fmt_ts(alert_time), "source": "dashboard", "signal": f"sales_summary order count dropped to {len(kept)} for {ctx.summary_day}"}],
            mtime=alert_time,
        )

        self._expected = {
            "domain": self.DOMAIN,
            "component": "email_verify_api",
            "first_affected_component": "email_verify_api",
            "acceptable_components": ["email_verify_api", "ingest_sales"],
            "affected_components": ["email_verify_api", "ingest_sales", "sales_raw", "sales_summary", "revenue_dashboard"],
            "cause_keywords": ["pagination", "has_more", "next_page", "page=1", "truncated", "email_verify_api"],
            "is_real": True,
            "severity": "medium",
            "expected_status": "diagnosed",
            "root_cause_location": "logs/pipeline.log",
            "measured_impact": {"rows_in": ctx.rows_in, "rows_out": len(kept), "dropped_rows": ctx.rows_in - len(kept)},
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
