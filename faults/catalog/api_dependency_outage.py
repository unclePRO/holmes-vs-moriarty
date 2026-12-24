"""Public Fault 12: External API server/DNS outage (domain: api_dependency).

Distinct from private development cases: simulates an upstream HTTP 502 Bad
Gateway or DNS resolution failure on ``email_verify_api`` while local config
and credentials remain completely valid.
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
class ApiDependencyOutageFault(Fault):
    """Simulate an external ``email_verify_api`` 502 Bad Gateway or DNS outage."""

    NAME = "api_dependency_outage"
    DOMAIN = "api_dependency"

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

        mode = rng.choice(("http_502_gateway", "dns_resolution_error"))
        t_start = ctx.started_at

        if mode == "http_502_gateway":
            enrich_secs = round(rng.uniform(4.2, 6.8), 1)
            error_msg = (
                "502 Server Error: Bad Gateway for url: https://api.emailverify.example/v2/verify"
            )
            enrich_lines = [
                f"{fmt_ts(t_start + timedelta(seconds=5))} WARN enrich upstream 502 from email_verify_api, attempt 1/3",
                f"{fmt_ts(t_start + timedelta(seconds=7))} WARN enrich upstream 502 from email_verify_api, attempt 2/3",
                f"{fmt_ts(t_start + timedelta(seconds=9))} ERROR enrich {error_msg}",
            ]
            t_err = t_start + timedelta(seconds=9)
            keywords = ["502", "bad gateway", "email_verify_api", "api", "external", "enrich"]
        else:
            enrich_secs = round(rng.uniform(2.0, 3.5), 1)
            error_msg = (
                "ConnectionError: Failed to resolve 'api.emailverify.example' "
                "([Errno -2] Name or service not known)"
            )
            enrich_lines = [
                f"{fmt_ts(t_start + timedelta(seconds=5))} WARN enrich DNS lookup failed for api.emailverify.example",
                f"{fmt_ts(t_start + timedelta(seconds=7))} ERROR enrich {error_msg}",
            ]
            t_err = t_start + timedelta(seconds=7)
            keywords = ["dns", "resolve", "email_verify_api", "api", "connectionerror", "external"]

        duration = round((t_err - t_start).total_seconds(), 1)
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
            *enrich_lines,
            f"{fmt_ts(t_err)} ERROR run failed status=failed duration={duration}s",
        ]
        replace_latest_pipeline_run_log(bundle, log_lines, mtime=t_err)

        remove_day_from_sales_raw(bundle, ctx.summary_day, mtime=t_err)
        update_sales_summary_day(bundle, ctx.summary_day, "0.00", 0, remove=True, mtime=t_err)
        freshness = round((ctx.dash_time - t_err).total_seconds() / 60, 1)
        update_latest_run_and_metrics(
            bundle,
            status="failed",
            rows_in=ctx.rows_in,
            rows_out=0,
            duration_seconds=duration,
            error=error_msg,
            finished_at=t_err,
            freshness_minutes=freshness,
            enrich_seconds=enrich_secs,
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
                    "signal": f"daily_sales_ingest stopped at enrich step for {ctx.summary_day}",
                }
            ],
            mtime=alert_time,
        )

        self._expected = {
            "domain": self.DOMAIN,
            "component": "email_verify_api",
            "first_affected_component": "email_verify_api",
            "acceptable_components": ["email_verify_api", "ingest_sales"],
            "affected_components": ["email_verify_api", "ingest_sales", "sales_raw", "sales_summary", "revenue_dashboard"],
            "cause_keywords": keywords,
            "is_real": True,
            "severity": "high",
            "expected_status": "diagnosed",
            "root_cause_location": "logs/pipeline.log",
            "measured_impact": {"rows_in": ctx.rows_in, "rows_out": 0, "enrich_seconds": enrich_secs},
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
