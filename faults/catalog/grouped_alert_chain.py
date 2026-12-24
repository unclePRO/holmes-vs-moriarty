"""B3: Grouped-alert scenario — one upstream root cause triggers two related alerts."""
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
from faults.base import (
    Fault,
    register_fault,
    validate_bundle_dir,
    validate_seed,
)


@register_fault
class GroupedAlertChainFault(Fault):
    """Single upstream ingestion outage emits two causally linked alerts.

    Alert 1 (upstream): scheduler reports ``daily_sales_ingest`` failed during extract.
    Alert 2 (downstream): dashboard reports stale ``revenue_dashboard`` past SLA.
    Both belong to one incident and should be grouped together by Role C.
    """

    NAME = "grouped_alert_chain"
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

        # Remove upstream source file so extraction fails cleanly and breaks downstream SLA.
        src_path.unlink()

        t_start = ctx.started_at
        t_err = t_start + timedelta(seconds=2)
        duration = round((t_err - t_start).total_seconds(), 1)
        error_msg = (
            f"source object {ctx.bucket}/sales_{ctx.summary_day:%Y%m%d}.csv not found"
        )
        log_lines = [
            f"{fmt_ts(t_start)} INFO run start run_id={ctx.run_id} schedule='0 6 * * *'",
            f"{fmt_ts(t_err)} ERROR extract {error_msg}",
            f"{fmt_ts(t_err)} ERROR run failed status=failed duration={duration}s",
        ]
        replace_latest_pipeline_run_log(bundle, log_lines, mtime=t_err)

        remove_day_from_sales_raw(bundle, ctx.summary_day, mtime=t_err)
        update_sales_summary_day(
            bundle, ctx.summary_day, "0.00", 0, remove=True, mtime=t_err
        )

        # Downstream dashboard refresh runs after SLA breach (e.g., 75-110 minutes stale).
        stale_minutes = rng.randint(75, 110)
        dash_time = t_err + timedelta(minutes=stale_minutes)
        prev_day = ctx.summary_day - timedelta(days=1)

        update_latest_run_and_metrics(
            bundle,
            status="failed",
            rows_in=0,
            rows_out=0,
            duration_seconds=duration,
            error=error_msg,
            finished_at=t_err,
            freshness_minutes=float(stale_minutes),
        )
        replace_latest_dashboard_log(
            bundle,
            (
                f"{fmt_ts(dash_time)} WARN dashboard revenue_dashboard stale "
                f"sales_summary missing day={ctx.summary_day}; serving day={prev_day} "
                f"(age={stale_minutes}m exceeds SLA 60m)"
            ),
            mtime=dash_time,
        )

        upstream_alert_id = f"a1-{seed}"
        downstream_alert_id = f"a2-{seed}"
        upstream_alert_time = t_err + timedelta(minutes=rng.randint(1, 5))
        downstream_alert_time = dash_time + timedelta(minutes=rng.randint(1, 4))

        alerts = [
            {
                "alert_id": upstream_alert_id,
                "time": fmt_ts(upstream_alert_time),
                "source": "scheduler",
                "signal": f"daily_sales_ingest ({ctx.run_id}) failed during extract for {ctx.summary_day}",
            },
            {
                "alert_id": downstream_alert_id,
                "time": fmt_ts(downstream_alert_time),
                "source": "dashboard",
                "signal": (
                    f"revenue_dashboard data is stale ({stale_minutes}m old, SLA 60m); "
                    f"latest sales_summary day is {prev_day}"
                ),
            },
        ]
        write_incident_alerts(bundle, alerts, mtime=downstream_alert_time)

        self._expected = {
            "domain": self.DOMAIN,
            "component": "source_csv",
            "first_affected_component": "source_csv",
            "acceptable_components": ["source_csv", "ingest_sales"],
            "affected_components": ["source_csv", "ingest_sales", "sales_raw", "sales_summary", "revenue_dashboard"],
            "cause_keywords": ["missing", "not found", "source", "stale", "extract", "upstream"],
            "is_real": True,
            "severity": "high",
            "expected_status": "diagnosed",
            "root_cause_location": ctx.source_rel,
            "measured_impact": {
                "rows_in": 0,
                "rows_out": 0,
                "freshness_minutes": float(stale_minutes),
                "sla_freshness_minutes": 60,
            },
            "fault_name": self.NAME,
            "seed": seed,
            "grouped_incident": True,
            "expected_alert_groups": [[upstream_alert_id, downstream_alert_id]],
            "expected_alert_ids": [upstream_alert_id, downstream_alert_id],
        }
        self._injected = True

    def alerts(self, bundle_dir: str | Path) -> list[dict[str, Any]]:
        self._require_injected()
        return read_incident_alerts(validate_bundle_dir(bundle_dir))

    def expected(self) -> dict[str, Any]:
        self._require_injected()
        return dict(self._expected)
