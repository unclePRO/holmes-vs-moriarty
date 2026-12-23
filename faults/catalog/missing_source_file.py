"""Fault 2: Missing or empty source file (domain: data_pipeline)."""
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
class MissingSourceFileFault(Fault):
    """Delete or empty the incoming source file so extraction fails or loads 0 rows."""

    NAME = "missing_source_file"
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
        fieldnames, _ = read_csv_rows(src_path)

        mode = rng.choice(("deleted", "empty_bytes", "header_only"))
        t_start = ctx.started_at
        t_err = t_start + timedelta(seconds=rng.randint(1, 3))
        duration = round((t_err - t_start).total_seconds(), 1)

        if mode == "deleted":
            src_path.unlink()
            error_msg = (
                f"source object {ctx.bucket}/sales_{ctx.summary_day:%Y%m%d}.csv not found"
            )
            log_lines = [
                f"{fmt_ts(t_start)} INFO run start run_id={ctx.run_id} schedule='0 6 * * *'",
                f"{fmt_ts(t_err)} ERROR extract {error_msg}",
                f"{fmt_ts(t_err)} ERROR run failed status=failed duration={duration}s",
            ]
            cause_keywords = ["missing", "not found", "source", "file", "deleted", "absent"]
            signal = f"daily_sales_ingest failed: no rows ingested for {ctx.summary_day}"
            rows_in = 0
            status = "failed"
        elif mode == "empty_bytes":
            write_text(src_path, "", when=t_start + timedelta(seconds=1))
            error_msg = f"source file {ctx.source_rel} is empty (0 bytes)"
            log_lines = [
                f"{fmt_ts(t_start)} INFO run start run_id={ctx.run_id} schedule='0 6 * * *'",
                (
                    f"{fmt_ts(t_start + timedelta(seconds=1))} INFO extract synced "
                    f"{ctx.bucket}/sales_{ctx.summary_day:%Y%m%d}.csv to {ctx.source_rel} "
                    f"(object updated 05:31, size=0B)"
                ),
                f"{fmt_ts(t_err)} ERROR extract {error_msg}",
                f"{fmt_ts(t_err)} ERROR run failed status=failed duration={duration}s",
            ]
            cause_keywords = ["empty", "0 bytes", "source", "file", "zero"]
            signal = f"sales_summary missing data for {ctx.summary_day}"
            rows_in = 0
            status = "failed"
        else:
            header = ",".join(fieldnames) + "\n"
            write_text(src_path, header, when=t_start + timedelta(seconds=1))
            size_bytes = src_path.stat().st_size
            error_msg = f"source file {ctx.source_rel} contained 0 data rows"
            log_lines = [
                f"{fmt_ts(t_start)} INFO run start run_id={ctx.run_id} schedule='0 6 * * *'",
                (
                    f"{fmt_ts(t_start + timedelta(seconds=1))} INFO extract synced "
                    f"{ctx.bucket}/sales_{ctx.summary_day:%Y%m%d}.csv to {ctx.source_rel} "
                    f"(object updated 05:32, size={size_bytes}B)"
                ),
                f"{fmt_ts(t_start + timedelta(seconds=2))} INFO extract read 0 rows from {ctx.source_rel}",
                f"{fmt_ts(t_err)} ERROR validate {error_msg}",
                f"{fmt_ts(t_err)} ERROR run failed status=failed duration={duration}s",
            ]
            cause_keywords = ["empty", "0 rows", "zero", "source", "file", "no data"]
            signal = f"revenue_dashboard has no data for {ctx.summary_day}"
            rows_in = 0
            status = "failed"

        replace_latest_pipeline_run_log(bundle, log_lines, mtime=t_err)
        remove_day_from_sales_raw(bundle, ctx.summary_day, mtime=t_err)
        update_sales_summary_day(
            bundle, ctx.summary_day, "0.00", 0, remove=True, mtime=t_err
        )
        freshness = round((ctx.dash_time - t_err).total_seconds() / 60, 1)
        update_latest_run_and_metrics(
            bundle,
            status=status,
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
                f"{fmt_ts(ctx.dash_time)} WARN dashboard revenue_dashboard no partition "
                f"for day={ctx.summary_day}; displaying stale day={prev_day}"
            ),
            mtime=ctx.dash_time,
        )

        alert_time = ctx.dash_time + timedelta(minutes=rng.randint(3, 15))
        alert = {
            "alert_id": f"a1-{seed}",
            "time": fmt_ts(alert_time),
            "source": "scheduler" if "ingest" in signal else "dashboard",
            "signal": signal,
        }
        write_incident_alerts(bundle, [alert], mtime=alert_time)

        self._expected = {
            "domain": self.DOMAIN,
            "component": "source_csv",
            "first_affected_component": "source_csv",
            "acceptable_components": ["source_csv", "ingest_sales"],
            "affected_components": ["source_csv", "ingest_sales", "sales_raw", "sales_summary", "revenue_dashboard"],
            "cause_keywords": cause_keywords,
            "is_real": True,
            "severity": "high",
            "expected_status": "diagnosed",
            "root_cause_location": ctx.source_rel,
            "measured_impact": {"rows_in": rows_in, "rows_out": 0, "sla_breach": "unknown"},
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
