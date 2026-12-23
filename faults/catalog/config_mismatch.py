"""Fault 8: Configuration mismatch in environment config (domain: infra_config).

Distinct from private evaluation cases: alters source bucket path or load batch_size
configuration (no DB port changes, no real secrets).
"""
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
from faults.base import (
    Fault,
    register_fault,
    validate_bundle_dir,
    validate_seed,
)


@register_fault
class ConfigMismatchFault(Fault):
    """Introduce an environment configuration mismatch in ``config/pipeline.yaml``."""

    NAME = "config_mismatch"
    DOMAIN = "infra_config"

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

        mode = rng.choice(("wrong_bucket", "zero_batch_size"))
        chg_time = ctx.started_at - timedelta(hours=rng.randint(3, 12))
        yaml_path = bundle / "config" / "pipeline.yaml"
        t_start = ctx.started_at

        if mode == "wrong_bucket":
            bad_bucket = "gs://acme-sales-staging/daily/"
            if yaml_path.is_file():
                yml = read_text(yaml_path)
                if re.search(r"bucket:\s*\S+", yml):
                    yml = re.sub(r"bucket:\s*\S+", f"bucket: {bad_bucket}", yml)
                else:
                    yml = yml.rstrip("\n") + f"\nsource:\n  bucket: {bad_bucket}\n"
                write_text(yaml_path, yml, when=chg_time)
            else:
                write_text(yaml_path, f"source:\n  bucket: {bad_bucket}\n", when=chg_time)

            add_change_history_event(
                bundle,
                chg_time,
                "config",
                "ingest_sales",
                "dev.patel",
                f"Updated source.bucket configuration to {bad_bucket}",
            )
            error_msg = (
                f"source object {bad_bucket}sales_{ctx.summary_day:%Y%m%d}.csv not found "
                f"(configured bucket does not match partner delivery bucket)"
            )
            t_err = t_start + timedelta(seconds=2)
            log_lines = [
                f"{fmt_ts(t_start)} INFO run start run_id={ctx.run_id} schedule='0 6 * * *'",
                f"{fmt_ts(t_err)} ERROR extract {error_msg}",
                f"{fmt_ts(t_err)} ERROR run failed status=failed duration=2.0s",
            ]
            rows_in = 0
            keywords = ["bucket", "staging", "config", "mismatch", "pipeline.yaml"]
            signal = f"daily_sales_ingest failed to locate input object for {ctx.summary_day}"
            measured_impact = {"rows_in": 0, "rows_out": 0, "sla_breach": "unknown"}
        else:
            if yaml_path.is_file():
                yml = read_text(yaml_path)
                if re.search(r"batch_size:\s*\d+", yml):
                    yml = re.sub(r"batch_size:\s*\d+", "batch_size: 0", yml)
                else:
                    yml = yml.rstrip("\n") + "\nload:\n  batch_size: 0\n"
                write_text(yaml_path, yml, when=chg_time)
            else:
                write_text(yaml_path, "load:\n  batch_size: 0\n", when=chg_time)

            add_change_history_event(
                bundle,
                chg_time,
                "config",
                "ingest_sales",
                "asha.rao",
                "Updated load.batch_size in config/pipeline.yaml to 0",
            )
            error_msg = "ValueError: range() arg 3 must not be zero (load.batch_size=0)"
            t_err = t_start + timedelta(seconds=5)
            log_lines = [
                f"{fmt_ts(t_start)} INFO run start run_id={ctx.run_id} schedule='0 6 * * *'",
                (
                    f"{fmt_ts(t_start + timedelta(seconds=1))} INFO extract synced "
                    f"{ctx.bucket}/sales_{ctx.summary_day:%Y%m%d}.csv to {ctx.source_rel} "
                    f"(object updated 05:31, size={size_bytes}B)"
                ),
                f"{fmt_ts(t_start + timedelta(seconds=2))} INFO extract read {ctx.rows_in} rows from {ctx.source_rel}",
                f"{fmt_ts(t_start + timedelta(seconds=2))} INFO validate header check ok columns={len(ctx.expected_columns)}",
                f"{fmt_ts(t_start + timedelta(seconds=3))} INFO validate {ctx.rows_in} rows passed validation",
                f"{fmt_ts(t_start + timedelta(seconds=4))} INFO enrich verified {ctx.rows_in} emails via email_verify_api (status=200, took 0.8s)",
                f"{fmt_ts(t_err)} ERROR load {error_msg}",
                f"{fmt_ts(t_err)} ERROR run failed status=failed duration=5.0s",
            ]
            rows_in = ctx.rows_in
            keywords = ["batch_size", "zero", "config", "pipeline.yaml", "load"]
            signal = f"daily_sales_ingest aborted during load for {ctx.summary_day}"
            measured_impact = {"rows_in": ctx.rows_in, "rows_out": 0, "sla_breach": "unknown"}

        duration = round((t_err - t_start).total_seconds(), 1)
        replace_latest_pipeline_run_log(bundle, log_lines, mtime=t_err)
        remove_day_from_sales_raw(bundle, ctx.summary_day, mtime=t_err)
        update_sales_summary_day(bundle, ctx.summary_day, "0.00", 0, remove=True, mtime=t_err)
        freshness = round((ctx.dash_time - t_err).total_seconds() / 60, 1)
        update_latest_run_and_metrics(
            bundle,
            status="failed",
            rows_in=rows_in,
            rows_out=0,
            duration_seconds=duration,
            error=error_msg,
            finished_at=t_err,
            freshness_minutes=freshness,
        )
        prev_day = ctx.summary_day - timedelta(days=1)
        replace_latest_dashboard_log(
            bundle,
            (
                f"{fmt_ts(ctx.dash_time)} WARN dashboard revenue_dashboard missing "
                f"sales_summary day={ctx.summary_day}; displaying stale day={prev_day}"
            ),
            mtime=ctx.dash_time,
        )

        alert_time = ctx.dash_time + timedelta(minutes=rng.randint(2, 10))
        write_incident_alerts(
            bundle,
            [
                {
                    "alert_id": f"a1-{seed}",
                    "time": fmt_ts(alert_time),
                    "source": "scheduler",
                    "signal": signal,
                }
            ],
            mtime=alert_time,
        )

        self._expected = {
            "domain": self.DOMAIN,
            "component": "ingest_sales",
            "first_affected_component": "ingest_sales",
            "acceptable_components": ["ingest_sales"],
            "affected_components": ["ingest_sales", "sales_raw", "sales_summary", "revenue_dashboard"],
            "cause_keywords": keywords,
            "is_real": True,
            "severity": "high",
            "expected_status": "diagnosed",
            "root_cause_location": "config/pipeline.yaml",
            "measured_impact": measured_impact,
            "fault_name": self.NAME,
            "seed": seed,
            "variant": mode,
        }
        self._injected = True

    def alerts(self, bundle_dir: str | Path) -> list[dict[str, Any]]:
        self._require_injected()
        return read_incident_alerts(validate_bundle_dir(bundle_dir))

    def expected(self) -> dict[str, Any]:
        self._require_injected()
        return dict(self._expected)
