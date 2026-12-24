"""Public Fault: Whitespace-padded duplicate order_ids bypass naive dedup (domain: data_quality)."""
from __future__ import annotations

import json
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
class WhitespacePaddedKeysFault(Fault):
    """Append duplicate rows whose ``order_id`` carries trailing whitespace."""

    NAME = "whitespace_padded_keys"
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

        dup_count = max(2, min(len(rows) // 3, rng.randint(3, 8)))
        padded_dups = []
        for idx in rng.sample(range(len(rows)), dup_count):
            row = dict(rows[idx])
            row["order_id"] = row["order_id"] + " "
            padded_dups.append(row)
        corrupted = list(rows) + padded_dups

        t_start = ctx.started_at
        t_sync = t_start + timedelta(seconds=1)
        t_sum = t_start + timedelta(seconds=7)
        write_csv_rows(src_path, fieldnames, corrupted, when=t_sync)

        raw_path = bundle / "tables" / "sales_raw.csv"
        if raw_path.is_file():
            remove_day_from_sales_raw(bundle, ctx.summary_day, mtime=t_sum)
            rf, pr = read_csv_rows(raw_path)
            write_csv_rows(raw_path, rf, pr + corrupted, when=t_sum)

        total = sum((money(r["amount"]) for r in corrupted if r.get("amount")), Decimal("0.00"))
        log_lines = [
            f"{fmt_ts(t_start)} INFO run start run_id={ctx.run_id} schedule='0 6 * * *'",
            f"{fmt_ts(t_sync)} INFO extract synced {ctx.bucket}/sales_{ctx.summary_day:%Y%m%d}.csv to {ctx.source_rel} (object updated 05:31, size={src_path.stat().st_size}B)",
            f"{fmt_ts(t_start + timedelta(seconds=2))} INFO extract read {len(corrupted)} rows from {ctx.source_rel}",
            f"{fmt_ts(t_start + timedelta(seconds=3))} INFO validate header check ok columns={len(fieldnames)}",
            f"{fmt_ts(t_start + timedelta(seconds=3))} INFO validate exact order_id dedup found 0 duplicates",
            f"{fmt_ts(t_start + timedelta(seconds=6))} INFO load wrote {len(corrupted)} rows to sales_raw",
            f"{fmt_ts(t_sum)} INFO summarize sales_summary updated for day={ctx.summary_day} total={total} orders={len(corrupted)}",
            f"{fmt_ts(t_sum)} INFO run complete status=success duration=7.0s",
        ]
        replace_latest_pipeline_run_log(bundle, log_lines, mtime=t_sum)
        update_sales_summary_day(bundle, ctx.summary_day, total, len(corrupted), mtime=t_sum)
        update_latest_run_and_metrics(
            bundle,
            status="success",
            rows_in=len(corrupted),
            rows_out=len(corrupted),
            duration_seconds=7.0,
            error=None,
            finished_at=t_sum,
            freshness_minutes=round((ctx.dash_time - t_sum).total_seconds() / 60, 1),
        )
        (bundle / "metrics" / "quality_checks.json").write_text(
            json.dumps(
                {
                    "summary_day": str(ctx.summary_day),
                    "table": "sales_raw",
                    "row_count": len(corrupted),
                    "trimmed_duplicate_order_ids": dup_count,
                    "status": "failed",
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
            newline="\n",
        )
        replace_latest_dashboard_log(
            bundle,
            f"{fmt_ts(ctx.dash_time)} INFO dashboard revenue_dashboard refreshed using sales_summary day={ctx.summary_day} total={total}",
            mtime=ctx.dash_time,
        )
        alert_time = ctx.dash_time + timedelta(minutes=rng.randint(2, 8))
        write_incident_alerts(
            bundle,
            [{"alert_id": f"a1-{seed}", "time": fmt_ts(alert_time), "source": "dq_monitor", "signal": f"sales_summary order count higher than unique trimmed keys on {ctx.summary_day}"}],
            mtime=alert_time,
        )

        self._expected = {
            "domain": self.DOMAIN,
            "component": "sales_raw",
            "first_affected_component": "sales_raw",
            "acceptable_components": ["sales_raw", "source_csv"],
            "affected_components": ["sales_raw", "sales_summary", "revenue_dashboard"],
            "cause_keywords": ["whitespace", "trailing", "duplicate", "order_id", "trim"],
            "is_real": True,
            "severity": "medium",
            "expected_status": "diagnosed",
            "root_cause_location": ctx.source_rel,
            "measured_impact": {"row_count": len(corrupted), "trimmed_duplicate_order_ids": dup_count},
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
