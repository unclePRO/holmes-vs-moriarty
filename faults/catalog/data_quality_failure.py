"""Fault 4: Data-quality failure with nulls and duplicates (domain: data_quality)."""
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
from faults.base import (
    Fault,
    FaultInjectionError,
    register_fault,
    validate_bundle_dir,
    validate_seed,
)


@register_fault
class DataQualityFailureFault(Fault):
    """Inject unexpected null values and duplicate records into incoming and raw data."""

    NAME = "data_quality_failure"
    DOMAIN = "data_quality"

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
        if len(rows) < 6:
            raise FaultInjectionError(
                f"Need at least 6 rows in {src_path} to inject nulls and duplicates"
            )

        # Inject unexpected null/empty values in amount and customer_email.
        null_count = max(3, min(len(rows) // 4, rng.randint(4, 12)))
        null_indices = sorted(rng.sample(range(len(rows)), null_count))
        corrupted = [dict(r) for r in rows]
        for idx in null_indices:
            if "amount" in corrupted[idx] and idx % 2 == 0:
                corrupted[idx]["amount"] = ""
            elif "customer_email" in corrupted[idx]:
                corrupted[idx]["customer_email"] = ""
            else:
                corrupted[idx][fieldnames[1]] = ""

        # Inject duplicate records preserving exact order_id values.
        dup_count = max(2, min(len(rows) // 5, rng.randint(3, 10)))
        dup_indices = rng.sample(range(len(rows)), dup_count)
        duplicates = [dict(corrupted[i]) for i in dup_indices]
        corrupted.extend(duplicates)

        t_start = ctx.started_at
        t_sync = t_start + timedelta(seconds=1)
        write_csv_rows(src_path, fieldnames, corrupted, when=t_sync)

        # Propagate bad records into tables/sales_raw.csv and tables/sales_summary.csv.
        raw_path = bundle / "tables" / "sales_raw.csv"
        if raw_path.is_file():
            remove_day_from_sales_raw(bundle, ctx.summary_day, mtime=t_start + timedelta(seconds=6))
            raw_fields, prior_raw = read_csv_rows(raw_path)
            write_csv_rows(
                raw_path,
                raw_fields,
                prior_raw + corrupted,
                when=t_start + timedelta(seconds=6),
            )

        valid_amounts = [
            money(r["amount"]) for r in corrupted if r.get("amount", "").strip() != ""
        ]
        corrupted_total = sum(valid_amounts, Decimal("0.00"))
        null_amounts = sum(1 for r in corrupted if not r.get("amount", "").strip())
        null_emails = sum(1 for r in corrupted if not r.get("customer_email", "").strip())

        t_val = t_start + timedelta(seconds=3)
        t_load = t_start + timedelta(seconds=6)
        t_sum = t_start + timedelta(seconds=7)
        duration = round((t_sum - t_start).total_seconds(), 1)
        size_bytes = src_path.stat().st_size

        log_lines = [
            f"{fmt_ts(t_start)} INFO run start run_id={ctx.run_id} schedule='0 6 * * *'",
            (
                f"{fmt_ts(t_sync)} INFO extract synced {ctx.bucket}/sales_{ctx.summary_day:%Y%m%d}.csv "
                f"to {ctx.source_rel} (object updated 05:31, size={size_bytes}B)"
            ),
            f"{fmt_ts(t_start + timedelta(seconds=2))} INFO extract read {len(corrupted)} rows from {ctx.source_rel}",
            f"{fmt_ts(t_val)} INFO validate header check ok columns={len(fieldnames)}",
            (
                f"{fmt_ts(t_val)} WARN validate data quality issues detected: "
                f"null_amount={null_amounts} null_email={null_emails} duplicate_order_id={dup_count}"
            ),
            f"{fmt_ts(t_val)} INFO validate {len(corrupted)} rows passed header validation",
            (
                f"{fmt_ts(t_start + timedelta(seconds=4))} INFO enrich verified "
                f"{len(corrupted) - null_emails} emails via email_verify_api (status=200, took 1.1s)"
            ),
            f"{fmt_ts(t_start + timedelta(seconds=5))} INFO load connected to {ctx.db_name} as {ctx.db_user} via cloudsql-proxy",
            f"{fmt_ts(t_load)} WARN load wrote {len(corrupted)} rows to sales_raw including {dup_count} duplicate order_id rows and {null_amounts} null amount rows",
            f"{fmt_ts(t_sum)} INFO summarize sales_summary updated for day={ctx.summary_day} total={corrupted_total} orders={len(corrupted)}",
            f"{fmt_ts(t_sum)} INFO run complete status=success duration={duration}s",
        ]
        replace_latest_pipeline_run_log(bundle, log_lines, mtime=t_sum)

        update_sales_summary_day(
            bundle, ctx.summary_day, corrupted_total, len(corrupted), mtime=t_sum
        )
        freshness = round((ctx.dash_time - t_sum).total_seconds() / 60, 1)
        update_latest_run_and_metrics(
            bundle,
            status="success",
            rows_in=len(corrupted),
            rows_out=len(corrupted),
            duration_seconds=duration,
            error=None,
            finished_at=t_sum,
            freshness_minutes=freshness,
        )
        replace_latest_dashboard_log(
            bundle,
            (
                f"{fmt_ts(ctx.dash_time)} INFO dashboard revenue_dashboard refreshed "
                f"using sales_summary day={ctx.summary_day} total={corrupted_total}"
            ),
            mtime=ctx.dash_time,
        )

        # Write a quality check summary JSON in metrics/ (realistic observability artifact).
        metrics_dq = bundle / "metrics" / "quality_checks.json"
        import json

        metrics_dq.write_text(
            json.dumps(
                {
                    "summary_day": str(ctx.summary_day),
                    "table": "sales_raw",
                    "row_count": len(corrupted),
                    "null_amount_rows": null_amounts,
                    "null_email_rows": null_emails,
                    "duplicate_order_ids": dup_count,
                    "status": "failed",
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
            newline="\n",
        )

        alert_time = ctx.dash_time + timedelta(minutes=rng.randint(2, 10))
        write_incident_alerts(
            bundle,
            [
                {
                    "alert_id": f"a1-{seed}",
                    "time": fmt_ts(alert_time),
                    "source": "dq_monitor",
                    "signal": (
                        f"sales_raw anomalies on {ctx.summary_day}: "
                        f"unexpected row count spike ({len(corrupted)} rows) and null values detected"
                    ),
                }
            ],
            mtime=alert_time,
        )

        self._expected = {
            "domain": self.DOMAIN,
            "component": "sales_raw",
            "first_affected_component": "sales_raw",
            "acceptable_components": ["sales_raw", "source_csv", "ingest_sales"],
            "affected_components": ["sales_raw", "sales_summary", "revenue_dashboard"],
            "cause_keywords": [
                "null",
                "duplicate",
                "quality",
                "corrupt",
                "order_id",
            ],
            "is_real": True,
            "severity": "medium",
            "expected_status": "diagnosed",
            "root_cause_location": ctx.source_rel,
            "measured_impact": {
                "row_count": len(corrupted),
                "null_amount_rows": null_amounts,
                "null_email_rows": null_emails,
                "duplicate_order_ids": dup_count,
            },
            "fault_name": self.NAME,
            "seed": seed,
            "null_amount_rows": null_amounts,
            "null_email_rows": null_emails,
            "duplicate_order_ids": dup_count,
        }
        self._injected = True

    def alerts(self, bundle_dir: str | Path) -> list[dict[str, Any]]:
        self._require_injected()
        return read_incident_alerts(validate_bundle_dir(bundle_dir))

    def expected(self) -> dict[str, Any]:
        self._require_injected()
        return dict(self._expected)
