"""Public Fault: Sentinel null strings ('NULL', 'N/A', '-', 'None') (domain: data_quality)."""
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
class SentinelNullStringsFault(Fault):
    """Replace values with string sentinels (``'N/A'``, ``'NULL'``, ``'-'``, ``'None'``)."""

    NAME = "sentinel_null_strings"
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

        sentinel = rng.choice(("N/A", "NULL", "-", "None"))
        affected_count = max(3, min(len(rows) // 3, rng.randint(4, 10)))
        chosen = sorted(rng.sample(range(len(rows)), affected_count))
        corrupted = [dict(r) for r in rows]
        for idx in chosen:
            if "customer_email" in corrupted[idx] and idx % 2 == 0:
                corrupted[idx]["customer_email"] = sentinel
            elif "amount" in corrupted[idx]:
                corrupted[idx]["amount"] = sentinel

        t_start = ctx.started_at
        t_sync = t_start + timedelta(seconds=1)
        t_sum = t_start + timedelta(seconds=7)
        write_csv_rows(src_path, fieldnames, corrupted, when=t_sync)

        raw_path = bundle / "tables" / "sales_raw.csv"
        if raw_path.is_file():
            remove_day_from_sales_raw(bundle, ctx.summary_day, mtime=t_sum)
            rf, pr = read_csv_rows(raw_path)
            write_csv_rows(raw_path, rf, pr + corrupted, when=t_sum)

        valid_total = sum(
            (money(r["amount"]) for r in corrupted if r.get("amount") not in ("", sentinel)),
            Decimal("0.00"),
        )
        log_lines = [
            f"{fmt_ts(t_start)} INFO run start run_id={ctx.run_id} schedule='0 6 * * *'",
            f"{fmt_ts(t_sync)} INFO extract synced {ctx.bucket}/sales_{ctx.summary_day:%Y%m%d}.csv to {ctx.source_rel} (object updated 05:31, size={src_path.stat().st_size}B)",
            f"{fmt_ts(t_start + timedelta(seconds=2))} INFO extract read {len(corrupted)} rows from {ctx.source_rel}",
            f"{fmt_ts(t_start + timedelta(seconds=3))} INFO validate header check ok columns={len(fieldnames)}",
            f"{fmt_ts(t_start + timedelta(seconds=3))} INFO validate {len(corrupted)} rows passed empty-string check",
            f"{fmt_ts(t_start + timedelta(seconds=4))} WARN enrich skipped {sum(1 for r in corrupted if r.get('customer_email') == sentinel)} literal sentinel values ('{sentinel}')",
            f"{fmt_ts(t_start + timedelta(seconds=6))} INFO load wrote {len(corrupted)} rows to sales_raw",
            f"{fmt_ts(t_sum)} INFO summarize sales_summary updated for day={ctx.summary_day} total={valid_total} orders={len(corrupted)}",
            f"{fmt_ts(t_sum)} INFO run complete status=success duration=7.0s",
        ]
        replace_latest_pipeline_run_log(bundle, log_lines, mtime=t_sum)
        update_sales_summary_day(bundle, ctx.summary_day, valid_total, len(corrupted), mtime=t_sum)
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
                    "sentinel_value": sentinel,
                    "sentinel_rows": affected_count,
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
            f"{fmt_ts(ctx.dash_time)} INFO dashboard revenue_dashboard refreshed using sales_summary day={ctx.summary_day} total={valid_total}",
            mtime=ctx.dash_time,
        )
        alert_time = ctx.dash_time + timedelta(minutes=rng.randint(2, 8))
        write_incident_alerts(
            bundle,
            [{"alert_id": f"a1-{seed}", "time": fmt_ts(alert_time), "source": "dq_monitor", "signal": f"sales_raw contains invalid literal values on {ctx.summary_day}"}],
            mtime=alert_time,
        )

        self._expected = {
            "domain": self.DOMAIN,
            "component": "sales_raw",
            "first_affected_component": "sales_raw",
            "acceptable_components": ["sales_raw", "source_csv"],
            "affected_components": ["sales_raw", "sales_summary", "revenue_dashboard"],
            "cause_keywords": ["sentinel", sentinel.lower(), "literal", "null", "quality"],
            "is_real": True,
            "severity": "medium",
            "expected_status": "diagnosed",
            "root_cause_location": ctx.source_rel,
            "measured_impact": {"sentinel_rows": affected_count, "rows_in": len(corrupted)},
            "fault_name": self.NAME,
            "seed": seed,
            "sentinel": sentinel,
        }
        self._injected = True

    def alerts(self, bundle_dir: str | Path) -> list[dict[str, Any]]:
        self._require_injected()
        return read_incident_alerts(validate_bundle_dir(bundle_dir))

    def expected(self) -> dict[str, Any]:
        self._require_injected()
        return dict(self._expected)
