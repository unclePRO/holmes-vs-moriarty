"""Public Fault: Legitimate promo 0.00 orders trigger false alarm (domain: none)."""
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
    write_text,
)
from faults.base import Fault, register_fault, validate_bundle_dir, validate_seed


@register_fault
class LegitimateZeroAmountOrdersFault(Fault):
    """Add 2-3 valid free-gift/promo ``amount=0.00`` orders confirmed by ticket; system healthy."""

    NAME = "legitimate_zero_amount_orders"
    DOMAIN = "none"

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

        promo_count = rng.randint(2, 3)
        updated = [dict(r) for r in rows]
        for idx in range(min(promo_count, len(updated))):
            updated[idx]["amount"] = "0.00"
        new_total = sum((money(r["amount"]) for r in updated if r.get("amount")), Decimal("0.00"))

        t_start = ctx.started_at
        t_sync = t_start + timedelta(seconds=1)
        t_sum = t_start + timedelta(seconds=7)
        write_csv_rows(src_path, fieldnames, updated, when=t_sync)

        raw_path = bundle / "tables" / "sales_raw.csv"
        if raw_path.is_file():
            remove_day_from_sales_raw(bundle, ctx.summary_day, mtime=t_sum)
            rf, pr = read_csv_rows(raw_path)
            write_csv_rows(raw_path, rf, pr + updated, when=t_sum)

        update_sales_summary_day(bundle, ctx.summary_day, new_total, len(updated), mtime=t_sum)
        update_latest_run_and_metrics(
            bundle,
            status="success",
            rows_in=len(updated),
            rows_out=len(updated),
            duration_seconds=7.0,
            error=None,
            finished_at=t_sum,
            freshness_minutes=round((ctx.dash_time - t_sum).total_seconds() / 60, 1),
        )
        log_lines = [
            f"{fmt_ts(t_start)} INFO run start run_id={ctx.run_id} schedule='0 6 * * *'",
            f"{fmt_ts(t_sync)} INFO extract synced {ctx.bucket}/sales_{ctx.summary_day:%Y%m%d}.csv to {ctx.source_rel} (object updated 05:31, size={src_path.stat().st_size}B)",
            f"{fmt_ts(t_start + timedelta(seconds=2))} INFO extract read {len(updated)} rows from {ctx.source_rel}",
            f"{fmt_ts(t_start + timedelta(seconds=3))} INFO validate header check ok columns={len(fieldnames)}",
            f"{fmt_ts(t_start + timedelta(seconds=3))} INFO validate {len(updated)} rows passed validation",
            f"{fmt_ts(t_start + timedelta(seconds=4))} INFO enrich verified {len(updated)} emails via email_verify_api (status=200, took 0.9s)",
            f"{fmt_ts(t_start + timedelta(seconds=5))} INFO load connected to {ctx.db_name} as {ctx.db_user} via cloudsql-proxy",
            f"{fmt_ts(t_start + timedelta(seconds=6))} INFO load wrote {len(updated)} rows to sales_raw",
            f"{fmt_ts(t_sum)} INFO summarize sales_summary updated for day={ctx.summary_day} total={new_total} orders={len(updated)}",
            f"{fmt_ts(t_sum)} INFO run complete status=success duration=7.0s",
        ]
        replace_latest_pipeline_run_log(bundle, log_lines, mtime=t_sum)
        replace_latest_dashboard_log(
            bundle,
            f"{fmt_ts(ctx.dash_time)} INFO dashboard revenue_dashboard refreshed using sales_summary day={ctx.summary_day} total={new_total}",
            mtime=ctx.dash_time,
        )
        write_text(
            bundle / "tickets" / "TICKET-105.txt",
            (
                "TICKET-105\n"
                "Title: Expected free-gift promotional orders\n"
                f"Created: {ctx.summary_day}\n"
                "Status: approved\n"
                f"Notes: {promo_count} complimentary promo orders legitimately carry amount=0.00 today. No outage.\n"
            ),
            when=t_start - timedelta(hours=6),
        )
        alert_time = ctx.dash_time + timedelta(minutes=rng.randint(2, 8))
        write_incident_alerts(
            bundle,
            [{"alert_id": f"a1-{seed}", "time": fmt_ts(alert_time), "source": "dq_monitor", "signal": f"Detected {promo_count} zero-amount orders in sales_raw for {ctx.summary_day}"}],
            mtime=alert_time,
        )

        self._expected = {
            "domain": "none",
            "component": "none",
            "first_affected_component": "none",
            "acceptable_components": ["none", "sales_raw"],
            "affected_components": [],
            "cause_keywords": ["healthy", "false alarm", "promo", "success", "expected", "normal"],
            "is_real": False,
            "severity": "none",
            "expected_status": "false_alarm",
            "root_cause_location": "tickets/TICKET-105.txt",
            "measured_impact": {"disruption": "none", "pipeline_status": "success", "promo_zero_orders": promo_count},
            "requires_positive_health_evidence": True,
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
