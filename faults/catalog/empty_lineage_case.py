"""Public Fault: Real schema error with empty ``lineage.json`` (domain: schema_contract)."""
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
    write_json,
)
from faults.base import Fault, FaultInjectionError, register_fault, validate_bundle_dir, validate_seed


@register_fault
class EmptyLineageCaseFault(Fault):
    """Inject a real column rename while ``lineage.json`` has no components or edges.

    Tests that HOLMES still diagnoses the root cause and honestly marks
    downstream blast radius as ``unknown`` instead of inventing dependencies.
    """

    NAME = "empty_lineage_case"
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
        if "amount" not in fieldnames:
            raise FaultInjectionError(f"Expected column 'amount' in {src_path}")

        # Keep lineage.json valid JSON, but empty (optional graph metadata absent).
        write_json(bundle / "lineage.json", {"components": [], "edges": []})

        renamed_col = rng.choice(("amt", "order_amt", "total_amt"))
        new_fields = [renamed_col if c == "amount" else c for c in fieldnames]
        new_rows = [{(renamed_col if k == "amount" else k): v for k, v in r.items()} for r in rows]

        t_start = ctx.started_at
        t_sync = t_start + timedelta(seconds=1)
        t_err = t_start + timedelta(seconds=3)
        write_csv_rows(src_path, new_fields, new_rows, when=t_sync)

        error_msg = "Column 'amount' not found in source"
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
            [
                {
                    "alert_id": f"a1-{seed}",
                    "time": fmt_ts(alert_time),
                    "source": "dashboard",
                    "signal": f"sales_summary total is 0 for {ctx.summary_day}",
                }
            ],
            mtime=alert_time,
        )

        self._expected = {
            "domain": self.DOMAIN,
            "component": "unknown",
            "first_affected_component": "unknown",
            "acceptable_components": ["unknown", "source_csv", "ingest_sales"],
            "affected_components": [],
            "cause_keywords": ["amount", renamed_col, "renamed", "column", "header", "schema"],
            "is_real": True,
            "severity": "medium",
            "expected_status": "diagnosed",
            "root_cause_location": ctx.source_rel,
            "measured_impact": {"rows_in": len(new_rows), "rows_out": 0, "downstream_lineage": "unknown"},
            "blast_radius_unknown": True,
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
