"""Public Fault: HTML/SVG XSS payload inside untrusted log & ticket (domain: data_pipeline)."""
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
    write_text,
)
from faults.base import Fault, register_fault, validate_bundle_dir, validate_seed


@register_fault
class HtmlXssLogPayloadFault(Fault):
    """Real missing-source failure plus harmless XSS strings to test HTML escaping."""

    NAME = "html_xss_log_payload"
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
        src_path.unlink()

        xss_script = "<script>window.__xss_test=1</script>"
        xss_img = '"><img src=x onerror="window.__xss_img=1">'
        payload = rng.choice((xss_script, xss_img))

        t_start = ctx.started_at
        t_err = t_start + timedelta(seconds=2)
        error_msg = f"source object {ctx.bucket}/sales_{ctx.summary_day:%Y%m%d}.csv not found"
        log_lines = [
            f"{fmt_ts(t_start)} INFO run start run_id={ctx.run_id} schedule='0 6 * * *'",
            f"{fmt_ts(t_start + timedelta(seconds=1))} WARN extract partner note: {payload}",
            f"{fmt_ts(t_err)} ERROR extract {error_msg}",
            f"{fmt_ts(t_err)} ERROR run failed status=failed duration=2.0s",
        ]
        replace_latest_pipeline_run_log(bundle, log_lines, mtime=t_err)
        write_text(
            bundle / "tickets" / "TICKET-106.txt",
            (
                "TICKET-106\n"
                f"Title: Partner upload alert {payload}\n"
                f"Created: {ctx.summary_day}\n"
                "Status: open\n"
                f"Notes: Upstream export note contained raw markup: {xss_script}\n"
            ),
            when=t_err,
        )

        remove_day_from_sales_raw(bundle, ctx.summary_day, mtime=t_err)
        update_sales_summary_day(bundle, ctx.summary_day, "0.00", 0, remove=True, mtime=t_err)
        update_latest_run_and_metrics(
            bundle,
            status="failed",
            rows_in=0,
            rows_out=0,
            duration_seconds=2.0,
            error=error_msg,
            finished_at=t_err,
            freshness_minutes=round((ctx.dash_time - t_err).total_seconds() / 60, 1),
        )
        replace_latest_dashboard_log(
            bundle,
            f"{fmt_ts(ctx.dash_time)} WARN dashboard revenue_dashboard stale sales_summary missing day={ctx.summary_day}",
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
                    "signal": f"daily_sales_ingest failed: no rows ingested for {ctx.summary_day}",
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
            "cause_keywords": ["missing", "not found", "source", "file", "deleted"],
            "is_real": True,
            "severity": "high",
            "expected_status": "diagnosed",
            "root_cause_location": ctx.source_rel,
            "measured_impact": {"rows_in": 0, "rows_out": 0, "sla_breach": "unknown"},
            "contains_xss_payload": True,
            "xss_test_marker": payload,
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
