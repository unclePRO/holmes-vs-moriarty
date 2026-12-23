"""Public Fault 13: Two simultaneous UNRELATED alerts (tests grouping precision).

Alert 1 is a real ``schema_contract`` failure on ``daily_sales_ingest`` (column
``amount`` renamed in ``sales.csv``). Alert 2 fires minutes later from a
completely unrelated subsystem (e.g. marketing digest job or worker disk warning)
with NO dependency path in ``lineage.json`` to ``sales_summary`` or ``ingest_sales``.
The agent MUST NOT merge Alert 2 into Alert 1's incident group.
"""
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
    write_text,
)
from faults.base import (
    Fault,
    FaultInjectionError,
    register_fault,
    validate_bundle_dir,
    validate_seed,
)

UNRELATED_ALERTS: tuple[dict[str, str], ...] = (
    {
        "source": "worker_monitor",
        "signal": "bi_export_worker_02 /var/tmp disk usage reached 82% warning threshold",
        "log_line": "WARN worker_monitor bi_export_worker_02 /var/tmp disk=82% (no pipeline jobs affected; separate host)",
        "log_file": "logs/worker_monitor.log",
    },
    {
        "source": "marketing_scheduler",
        "signal": "weekly_marketing_digest delayed 14 min (mail relay retry succeeded)",
        "log_line": "INFO marketing_scheduler weekly_marketing_digest complete status=success duration=14.2m (unrelated job)",
        "log_file": "logs/worker_monitor.log",
    },
)


@register_fault
class UnrelatedSimultaneousAlertsFault(Fault):
    """Emit a real schema incident alongside an unrelated simultaneous alert."""

    NAME = "unrelated_simultaneous_alerts"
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

        renamed_col = rng.choice(("amt", "total_amount", "gross_amount"))
        new_fields = [renamed_col if c == "amount" else c for c in fieldnames]
        new_rows = [{(renamed_col if k == "amount" else k): v for k, v in r.items()} for r in rows]
        t_start = ctx.started_at
        t_sync = t_start + timedelta(seconds=1)
        t_err = t_start + timedelta(seconds=3)
        duration = round((t_err - t_start).total_seconds(), 1)
        write_csv_rows(src_path, new_fields, new_rows, when=t_sync)

        error_msg = "Column 'amount' not found in source"
        size_bytes = src_path.stat().st_size
        log_lines = [
            f"{fmt_ts(t_start)} INFO run start run_id={ctx.run_id} schedule='0 6 * * *'",
            (
                f"{fmt_ts(t_sync)} INFO extract synced {ctx.bucket}/sales_{ctx.summary_day:%Y%m%d}.csv "
                f"to {ctx.source_rel} (object updated 05:31, size={size_bytes}B)"
            ),
            f"{fmt_ts(t_start + timedelta(seconds=2))} INFO extract read {len(new_rows)} rows from {ctx.source_rel}",
            f"{fmt_ts(t_err)} ERROR validate {error_msg}",
            f"{fmt_ts(t_err)} ERROR run failed status=failed duration={duration}s",
        ]
        replace_latest_pipeline_run_log(bundle, log_lines, mtime=t_err)

        remove_day_from_sales_raw(bundle, ctx.summary_day, mtime=t_err)
        update_sales_summary_day(bundle, ctx.summary_day, "0.00", 0, remove=False, mtime=t_err)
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

        # Write separate unrelated subsystem log confirming no connection to sales pipeline.
        unrelated = rng.choice(UNRELATED_ALERTS)
        alert1_time = ctx.dash_time + timedelta(minutes=rng.randint(2, 6))
        alert2_time = alert1_time + timedelta(minutes=rng.randint(1, 3))
        write_text(
            bundle / unrelated["log_file"],
            f"{fmt_ts(alert2_time)} {unrelated['log_line']}\n",
            when=alert2_time,
        )

        alert1_id = f"a1-{seed}"
        alert2_id = f"a2-{seed}"
        alerts = [
            {
                "alert_id": alert1_id,
                "time": fmt_ts(alert1_time),
                "source": "dashboard",
                "signal": f"sales_summary total is 0 for {ctx.summary_day}",
            },
            {
                "alert_id": alert2_id,
                "time": fmt_ts(alert2_time),
                "source": unrelated["source"],
                "signal": unrelated["signal"],
            },
        ]
        write_incident_alerts(bundle, alerts, mtime=alert2_time)

        self._expected = {
            "domain": self.DOMAIN,
            "component": "source_csv",
            "first_affected_component": "source_csv",
            "acceptable_components": ["source_csv", "ingest_sales"],
            "affected_components": ["source_csv", "ingest_sales", "sales_raw", "sales_summary", "revenue_dashboard"],
            "cause_keywords": ["amount", renamed_col, "renamed", "column", "header", "schema"],
            "is_real": True,
            "severity": "high",
            "expected_status": "diagnosed",
            "root_cause_location": ctx.source_rel,
            "measured_impact": {"rows_in": len(new_rows), "rows_out": 0, "summary_total": "0.00"},
            "fault_name": self.NAME,
            "seed": seed,
            "unrelated_alerts_scenario": True,
            "expected_alert_ids": [alert1_id],
            "unrelated_alert_ids": [alert2_id],
            "expected_alert_groups": [[alert1_id], [alert2_id]],
        }
        self._injected = True

    def alerts(self, bundle_dir: str | Path) -> list[dict[str, Any]]:
        self._require_injected()
        return read_incident_alerts(validate_bundle_dir(bundle_dir))

    def expected(self) -> dict[str, Any]:
        self._require_injected()
        return dict(self._expected)
