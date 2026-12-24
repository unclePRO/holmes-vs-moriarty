"""Public Fault: Corrupt file delivery (double-header CSV or gzip as .csv) (domain: data_quality)."""
from __future__ import annotations

import gzip
import random
from datetime import timedelta
from pathlib import Path
from typing import Any

from faults._bundle_utils import (
    find_primary_incoming_csv,
    fmt_ts,
    get_run_context,
    read_incident_alerts,
    read_text,
    remove_day_from_sales_raw,
    replace_latest_dashboard_log,
    replace_latest_pipeline_run_log,
    touch_ist,
    update_latest_run_and_metrics,
    update_sales_summary_day,
    write_incident_alerts,
    write_text,
)
from faults.base import Fault, register_fault, validate_bundle_dir, validate_seed


@register_fault
class CorruptFileDeliveryFault(Fault):
    """Deliver either a double-header CSV or a gzip binary disguised as ``sales.csv``."""

    NAME = "corrupt_file_delivery"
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

        mode = rng.choice(("double_header", "gzip_binary"))
        t_start = ctx.started_at
        t_sync = t_start + timedelta(seconds=1)
        orig_text = read_text(src_path)

        if mode == "double_header":
            lines = [ln for ln in orig_text.splitlines() if ln.strip()]
            header = lines[0]
            mid = max(2, len(lines) // 2)
            # Duplicate header row in the middle of the file (head looks clean!).
            lines.insert(mid, header)
            write_text(src_path, "\n".join(lines) + "\n", when=t_sync)
            size_bytes = src_path.stat().st_size
            t_err = t_start + timedelta(seconds=5)
            error_msg = (
                f'InvalidTextRepresentation: invalid input syntax for type numeric: "amount" '
                f"(row {mid} in {ctx.source_rel})"
            )
            log_lines = [
                f"{fmt_ts(t_start)} INFO run start run_id={ctx.run_id} schedule='0 6 * * *'",
                f"{fmt_ts(t_sync)} INFO extract synced {ctx.bucket}/sales_{ctx.summary_day:%Y%m%d}.csv to {ctx.source_rel} (object updated 05:31, size={size_bytes}B)",
                f"{fmt_ts(t_start + timedelta(seconds=2))} INFO extract read {len(lines) - 1} rows from {ctx.source_rel}",
                f"{fmt_ts(t_start + timedelta(seconds=3))} INFO validate header check ok columns={len(ctx.expected_columns)}",
                f"{fmt_ts(t_start + timedelta(seconds=4))} INFO enrich verified {ctx.rows_in} emails via email_verify_api (status=200, took 0.9s)",
                f"{fmt_ts(t_err)} ERROR load {error_msg}",
                f"{fmt_ts(t_err)} ERROR run failed status=failed duration=5.0s",
            ]
            rows_in = len(lines) - 1
            keywords = ["double header", "duplicate header", "header", "amount", "numeric", "row"]
        else:
            compressed = gzip.compress(orig_text.encode("utf-8"), mtime=0)
            src_path.write_bytes(compressed)
            touch_ist(src_path, t_sync)
            size_bytes = src_path.stat().st_size
            t_err = t_start + timedelta(seconds=2)
            error_msg = (
                f"UnicodeDecodeError: 'utf-8' codec can't decode byte 0x8b in position 1 "
                f"(file {ctx.source_rel} appears gzip-compressed)"
            )
            log_lines = [
                f"{fmt_ts(t_start)} INFO run start run_id={ctx.run_id} schedule='0 6 * * *'",
                f"{fmt_ts(t_sync)} INFO extract synced {ctx.bucket}/sales_{ctx.summary_day:%Y%m%d}.csv to {ctx.source_rel} (object updated 05:31, size={size_bytes}B)",
                f"{fmt_ts(t_err)} ERROR extract {error_msg}",
                f"{fmt_ts(t_err)} ERROR run failed status=failed duration=2.0s",
            ]
            rows_in = 0
            keywords = ["gzip", "binary", "unicodedecodeerror", "0x8b", "compressed", "utf-8"]

        duration = round((t_err - t_start).total_seconds(), 1)
        replace_latest_pipeline_run_log(bundle, log_lines, mtime=t_err)
        remove_day_from_sales_raw(bundle, ctx.summary_day, mtime=t_err)
        update_sales_summary_day(bundle, ctx.summary_day, "0.00", 0, remove=True, mtime=t_err)
        update_latest_run_and_metrics(
            bundle,
            status="failed",
            rows_in=rows_in,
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
            [
                {
                    "alert_id": f"a1-{seed}",
                    "time": fmt_ts(alert_time),
                    "source": "scheduler",
                    "signal": f"daily_sales_ingest failed parsing incoming file for {ctx.summary_day}",
                }
            ],
            mtime=alert_time,
        )

        self._expected = {
            "domain": self.DOMAIN,
            "component": "source_csv",
            "first_affected_component": "source_csv",
            "acceptable_components": ["source_csv", "ingest_sales", "sales_raw"],
            "affected_components": ["source_csv", "ingest_sales", "sales_raw", "sales_summary", "revenue_dashboard"],
            "cause_keywords": keywords,
            "is_real": True,
            "severity": "high",
            "expected_status": "diagnosed",
            "root_cause_location": ctx.source_rel,
            "measured_impact": {"rows_in": rows_in, "rows_out": 0, "file_size_bytes": size_bytes},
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
