"""Public Fault 11: GCP Cloud Storage service/quota outage (domain: gcp_service).

Distinct from private evaluation datasets: simulates a managed GCS backend
503 outage or Cloud Storage quota exhaustion during ``extract``.
"""
from __future__ import annotations

import random
from datetime import timedelta
from pathlib import Path
from typing import Any

from faults._bundle_utils import (
    add_change_history_event,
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
class GcpServiceQuotaOutageFault(Fault):
    """Simulate a GCS managed-service 503 outage or operation quota limit."""

    NAME = "gcp_service_quota_outage"
    DOMAIN = "gcp_service"

    def __init__(self) -> None:
        self._injected = False
        self._expected: dict[str, Any] = {}

    def inject(self, bundle_dir: str | Path, seed: int) -> None:
        validate_seed(seed)
        bundle = validate_bundle_dir(bundle_dir)
        rng = random.Random(seed)
        ctx = get_run_context(bundle)

        mode = rng.choice(("gcs_503_unavailable", "gcs_quota_exhausted"))
        t_start = ctx.started_at
        # Benign earlier deploy unrelated to the cloud-service outage.
        deploy_time = t_start - timedelta(days=2, hours=rng.randint(1, 6))
        add_change_history_event(
            bundle,
            deploy_time,
            "config",
            "ingest_sales",
            "asha.rao",
            "Adjusted log formatting verbosity in nightly cron wrapper",
        )

        if mode == "gcs_503_unavailable":
            error_msg = (
                f"google.api_core.exceptions.ServiceUnavailable: 503 GET "
                f"{ctx.bucket}/sales_{ctx.summary_day:%Y%m%d}.csv: Backend Error "
                f"(region asia-south1 Cloud Storage unavailable)"
            )
            retry_lines = [
                f"{fmt_ts(t_start + timedelta(seconds=2))} WARN extract gcs request returned 503, retry 1/3",
                f"{fmt_ts(t_start + timedelta(seconds=5))} WARN extract gcs request returned 503, retry 2/3",
                f"{fmt_ts(t_start + timedelta(seconds=9))} WARN extract gcs request returned 503, retry 3/3",
            ]
            t_err = t_start + timedelta(seconds=13)
            keywords = ["503", "serviceunavailable", "gcs", "cloud storage", "backend error", "gcp"]
        else:
            error_msg = (
                f"google.api_core.exceptions.TooManyRequests: 429 GET "
                f"{ctx.bucket}/sales_{ctx.summary_day:%Y%m%d}.csv: "
                f"Cloud Storage project quota exceeded for class B operations"
            )
            retry_lines = [
                f"{fmt_ts(t_start + timedelta(seconds=2))} WARN extract gcs quota backoff 1/3",
                f"{fmt_ts(t_start + timedelta(seconds=6))} WARN extract gcs quota backoff 2/3",
            ]
            t_err = t_start + timedelta(seconds=10)
            keywords = ["quota", "429", "toomanyrequests", "gcs", "cloud storage", "gcp"]

        duration = round((t_err - t_start).total_seconds(), 1)
        log_lines = [
            f"{fmt_ts(t_start)} INFO run start run_id={ctx.run_id} schedule='0 6 * * *'",
            *retry_lines,
            f"{fmt_ts(t_err)} ERROR extract {error_msg}",
            f"{fmt_ts(t_err)} ERROR run failed status=failed duration={duration}s",
        ]
        replace_latest_pipeline_run_log(bundle, log_lines, mtime=t_err)

        remove_day_from_sales_raw(bundle, ctx.summary_day, mtime=t_err)
        update_sales_summary_day(bundle, ctx.summary_day, "0.00", 0, remove=True, mtime=t_err)
        freshness = round((ctx.dash_time - t_err).total_seconds() / 60, 1)
        update_latest_run_and_metrics(
            bundle,
            status="failed",
            rows_in=0,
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
                    "signal": f"daily_sales_ingest run {ctx.run_id} aborted during GCS sync for {ctx.summary_day}",
                }
            ],
            mtime=alert_time,
        )

        self._expected = {
            "domain": self.DOMAIN,
            "component": "source_csv",
            "first_affected_component": "source_csv",
            "acceptable_components": ["source_csv", "ingest_sales"],
            "affected_components": ["source_csv", "ingest_sales", "sales_raw", "sales_summary", "revenue_dashboard"],
            "cause_keywords": keywords,
            "is_real": True,
            "severity": "high",
            "expected_status": "diagnosed",
            "root_cause_location": "logs/pipeline.log",
            "measured_impact": {"rows_in": 0, "rows_out": 0, "sla_breach": "unknown"},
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
