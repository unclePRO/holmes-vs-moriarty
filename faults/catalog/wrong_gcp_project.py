"""Public Fault: Wrong GCP project ('acme-dev' vs 'acme-prod') (domain: infra_config)."""
from __future__ import annotations

import random
import re
from datetime import timedelta
from pathlib import Path
from typing import Any

from faults._bundle_utils import (
    add_change_history_event,
    find_primary_incoming_csv,
    fmt_ts,
    get_run_context,
    read_incident_alerts,
    read_text,
    remove_day_from_sales_raw,
    replace_latest_dashboard_log,
    replace_latest_pipeline_run_log,
    update_latest_run_and_metrics,
    update_sales_summary_day,
    write_incident_alerts,
    write_text,
)
from faults.base import Fault, register_fault, validate_bundle_dir, validate_seed


@register_fault
class WrongGcpProjectFault(Fault):
    """Point Cloud SQL ``instance`` in ``config/pipeline.yaml`` to ``acme-dev`` instead of ``acme-prod``."""

    NAME = "wrong_gcp_project"
    DOMAIN = "infra_config"

    def __init__(self) -> None:
        self._injected = False
        self._expected: dict[str, Any] = {}

    def inject(self, bundle_dir: str | Path, seed: int) -> None:
        validate_seed(seed)
        bundle = validate_bundle_dir(bundle_dir)
        rng = random.Random(seed)
        ctx = get_run_context(bundle)
        size_bytes = find_primary_incoming_csv(bundle).stat().st_size

        bad_project = rng.choice(("acme-dev", "acme-staging"))
        chg_time = ctx.started_at - timedelta(hours=rng.randint(3, 12))
        yaml_path = bundle / "config" / "pipeline.yaml"
        base_yml = read_text(yaml_path) if yaml_path.is_file() else ""
        if re.search(r"instance:\s*acme-prod:", base_yml):
            updated = re.sub(r"instance:\s*acme-prod:", f"instance: {bad_project}:", base_yml, count=1)
        elif "database:" in base_yml:
            updated = base_yml.replace(
                "database:\n",
                f"database:\n  instance: {bad_project}:asia-south1:sales-pg\n",
                1,
            )
        else:
            updated = base_yml.rstrip("\n") + f"\ndatabase:\n  instance: {bad_project}:asia-south1:sales-pg\n"
        write_text(yaml_path, updated, when=chg_time)

        add_change_history_event(
            bundle,
            chg_time,
            "config",
            "cloud_sql_sales",
            "platform-oncall",
            f"Updated database instance connection string to {bad_project}:asia-south1:sales-pg",
        )

        t_start = ctx.started_at
        t_sum = t_start + timedelta(seconds=7)
        duration = 7.0
        log_lines = [
            f"{fmt_ts(t_start)} INFO run start run_id={ctx.run_id} schedule='0 6 * * *'",
            f"{fmt_ts(t_start + timedelta(seconds=1))} INFO extract synced {ctx.bucket}/sales_{ctx.summary_day:%Y%m%d}.csv to {ctx.source_rel} (object updated 05:31, size={size_bytes}B)",
            f"{fmt_ts(t_start + timedelta(seconds=2))} INFO extract read {ctx.rows_in} rows from {ctx.source_rel}",
            f"{fmt_ts(t_start + timedelta(seconds=2))} INFO validate header check ok columns={len(ctx.expected_columns)}",
            f"{fmt_ts(t_start + timedelta(seconds=3))} INFO validate {ctx.rows_in} rows passed validation",
            f"{fmt_ts(t_start + timedelta(seconds=4))} INFO enrich verified {ctx.rows_in} emails via email_verify_api (status=200, took 0.9s)",
            f"{fmt_ts(t_start + timedelta(seconds=5))} INFO load connected to {bad_project}:asia-south1:sales-pg/{ctx.db_name} as {ctx.db_user} via cloudsql-proxy",
            f"{fmt_ts(t_start + timedelta(seconds=6))} INFO load wrote {ctx.rows_in} rows to sales_raw",
            f"{fmt_ts(t_sum)} INFO summarize sales_summary updated for day={ctx.summary_day} total={ctx.total_amount} orders={ctx.rows_in}",
            f"{fmt_ts(t_sum)} INFO run complete status=success duration={duration}s",
        ]
        replace_latest_pipeline_run_log(bundle, log_lines, mtime=t_sum)
        # Prod tables never received today's rows because writes went to dev/staging instance.
        remove_day_from_sales_raw(bundle, ctx.summary_day, mtime=t_sum)
        update_sales_summary_day(bundle, ctx.summary_day, "0.00", 0, remove=True, mtime=t_sum)
        update_latest_run_and_metrics(
            bundle,
            status="success",
            rows_in=ctx.rows_in,
            rows_out=ctx.rows_in,
            duration_seconds=duration,
            error=None,
            finished_at=t_sum,
            freshness_minutes=round((ctx.dash_time - t_sum).total_seconds() / 60, 1),
        )
        prev_day = ctx.summary_day - timedelta(days=1)
        replace_latest_dashboard_log(
            bundle,
            f"{fmt_ts(ctx.dash_time)} WARN dashboard revenue_dashboard missing sales_summary day={ctx.summary_day}; displaying stale day={prev_day}",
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
                    "signal": f"prod sales_summary missing day={ctx.summary_day} despite successful nightly run",
                }
            ],
            mtime=alert_time,
        )

        self._expected = {
            "domain": self.DOMAIN,
            "component": "cloud_sql_sales",
            "first_affected_component": "cloud_sql_sales",
            "acceptable_components": ["cloud_sql_sales", "ingest_sales"],
            "affected_components": ["cloud_sql_sales", "sales_raw", "sales_summary", "revenue_dashboard"],
            "cause_keywords": [bad_project, "acme-prod", "instance", "project", "pipeline.yaml", "config"],
            "is_real": True,
            "severity": "high",
            "expected_status": "diagnosed",
            "root_cause_location": "config/pipeline.yaml",
            "measured_impact": {"rows_in": ctx.rows_in, "prod_rows_committed": 0, "pipeline_status": "success"},
            "fault_name": self.NAME,
            "seed": seed,
            "target_project": bad_project,
        }
        self._injected = True

    def alerts(self, bundle_dir: str | Path) -> list[dict[str, Any]]:
        self._require_injected()
        return read_incident_alerts(validate_bundle_dir(bundle_dir))

    def expected(self) -> dict[str, Any]:
        self._require_injected()
        return dict(self._expected)
