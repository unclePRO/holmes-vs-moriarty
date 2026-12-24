"""Public Fault: Duplicate YAML key silently overrides valid setting (domain: infra_config)."""
from __future__ import annotations

import random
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
class YamlDuplicateKeyFault(Fault):
    """Append a duplicate ``load.batch_size`` key inside ``config/pipeline.yaml``."""

    NAME = "yaml_duplicate_key"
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

        chg_time = ctx.started_at - timedelta(hours=rng.randint(3, 12))
        yaml_path = bundle / "config" / "pipeline.yaml"
        base_yml = read_text(yaml_path) if yaml_path.is_file() else "load:\n  batch_size: 500\n"
        if "load:" in base_yml:
            updated = base_yml.replace("batch_size: 500", "batch_size: 500\n  # quick override\n  batch_size: 0", 1)
            if updated == base_yml:
                updated = base_yml.rstrip("\n") + "\nload:\n  batch_size: 500\n  batch_size: 0\n"
        else:
            updated = base_yml.rstrip("\n") + "\nload:\n  batch_size: 500\n  batch_size: 0\n"
        write_text(yaml_path, updated, when=chg_time)

        add_change_history_event(
            bundle,
            chg_time,
            "config",
            "ingest_sales",
            "dev.patel",
            "Edited load settings in config/pipeline.yaml",
        )

        t_start = ctx.started_at
        t_err = t_start + timedelta(seconds=5)
        duration = 5.0
        error_msg = "ValueError: range() arg 3 must not be zero (batch_size=0)"
        log_lines = [
            f"{fmt_ts(t_start)} INFO run start run_id={ctx.run_id} schedule='0 6 * * *'",
            f"{fmt_ts(t_start + timedelta(seconds=1))} INFO extract synced {ctx.bucket}/sales_{ctx.summary_day:%Y%m%d}.csv to {ctx.source_rel} (object updated 05:31, size={size_bytes}B)",
            f"{fmt_ts(t_start + timedelta(seconds=2))} INFO extract read {ctx.rows_in} rows from {ctx.source_rel}",
            f"{fmt_ts(t_start + timedelta(seconds=2))} INFO validate header check ok columns={len(ctx.expected_columns)}",
            f"{fmt_ts(t_start + timedelta(seconds=3))} INFO validate {ctx.rows_in} rows passed validation",
            f"{fmt_ts(t_start + timedelta(seconds=4))} INFO enrich verified {ctx.rows_in} emails via email_verify_api (status=200, took 0.9s)",
            f"{fmt_ts(t_err)} ERROR load {error_msg}",
            f"{fmt_ts(t_err)} ERROR run failed status=failed duration={duration}s",
        ]
        replace_latest_pipeline_run_log(bundle, log_lines, mtime=t_err)
        remove_day_from_sales_raw(bundle, ctx.summary_day, mtime=t_err)
        update_sales_summary_day(bundle, ctx.summary_day, "0.00", 0, remove=True, mtime=t_err)
        update_latest_run_and_metrics(
            bundle,
            status="failed",
            rows_in=ctx.rows_in,
            rows_out=0,
            duration_seconds=duration,
            error=error_msg,
            finished_at=t_err,
            freshness_minutes=round((ctx.dash_time - t_err).total_seconds() / 60, 1),
        )
        replace_latest_dashboard_log(
            bundle,
            f"{fmt_ts(ctx.dash_time)} WARN dashboard revenue_dashboard missing sales_summary day={ctx.summary_day}",
            mtime=ctx.dash_time,
        )
        alert_time = ctx.dash_time + timedelta(minutes=rng.randint(2, 8))
        write_incident_alerts(
            bundle,
            [{"alert_id": f"a1-{seed}", "time": fmt_ts(alert_time), "source": "scheduler", "signal": f"daily_sales_ingest failed at load for {ctx.summary_day}"}],
            mtime=alert_time,
        )

        self._expected = {
            "domain": self.DOMAIN,
            "component": "ingest_sales",
            "first_affected_component": "ingest_sales",
            "acceptable_components": ["ingest_sales"],
            "affected_components": ["ingest_sales", "sales_raw", "sales_summary", "revenue_dashboard"],
            "cause_keywords": ["duplicate", "batch_size", "yaml", "override", "pipeline.yaml"],
            "is_real": True,
            "severity": "high",
            "expected_status": "diagnosed",
            "root_cause_location": "config/pipeline.yaml",
            "measured_impact": {"rows_in": ctx.rows_in, "rows_out": 0, "sla_breach": "unknown"},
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
