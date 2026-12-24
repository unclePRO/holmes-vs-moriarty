"""Public Fault: Trailing whitespace / CRLF on env secret or URL (domain: auth_connectivity)."""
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
    touch_ist,
    update_latest_run_and_metrics,
    update_sales_summary_day,
    write_incident_alerts,
)
from faults.base import Fault, register_fault, validate_bundle_dir, validate_seed


@register_fault
class EnvTrailingWhitespaceFault(Fault):
    """Inject a trailing space or CRLF ``\\r`` into a fake credential in ``connections.env``."""

    NAME = "env_trailing_whitespace"
    DOMAIN = "auth_connectivity"

    def __init__(self) -> None:
        self._injected = False
        self._expected: dict[str, Any] = {}

    def inject(self, bundle_dir: str | Path, seed: int) -> None:
        validate_seed(seed)
        bundle = validate_bundle_dir(bundle_dir)
        rng = random.Random(seed)
        ctx = get_run_context(bundle)
        size_bytes = find_primary_incoming_csv(bundle).stat().st_size

        mode = rng.choice(("trailing_space", "crlf_suffix"))
        chg_time = ctx.started_at - timedelta(hours=rng.randint(2, 9))
        env_path = bundle / "config" / "connections.env"
        suffix = " " if mode == "trailing_space" else "\r"
        if env_path.is_file():
            content = read_text(env_path)
            if re.search(r"^EMAIL_VERIFY_API_KEY=.*$", content, re.MULTILINE):
                content = re.sub(
                    r"^(EMAIL_VERIFY_API_KEY=.*)$",
                    lambda m: m.group(1) + suffix,
                    content,
                    flags=re.MULTILINE,
                )
            else:
                content = content.rstrip("\n") + f"\nEMAIL_VERIFY_API_KEY=ev-test-0000{suffix}\n"
        else:
            content = f"EMAIL_VERIFY_API_KEY=ev-test-0000{suffix}\n"
        env_path.parent.mkdir(parents=True, exist_ok=True)
        # Write raw bytes so literal '\r' is preserved on all platforms.
        env_path.write_bytes(content.encode("utf-8"))
        touch_ist(env_path, chg_time)

        add_change_history_event(
            bundle,
            chg_time,
            "secret",
            "email_verify_api",
            "platform-oncall",
            "Re-saved config/connections.env from secret store export",
        )

        t_start = ctx.started_at
        t_err = t_start + timedelta(seconds=4)
        duration = 4.0
        error_msg = (
            "InvalidHeader: Invalid leading/trailing whitespace in Authorization Bearer token"
            if mode == "trailing_space"
            else "InvalidHeader: Control character '\\r' in Authorization Bearer header"
        )
        log_lines = [
            f"{fmt_ts(t_start)} INFO run start run_id={ctx.run_id} schedule='0 6 * * *'",
            f"{fmt_ts(t_start + timedelta(seconds=1))} INFO extract synced {ctx.bucket}/sales_{ctx.summary_day:%Y%m%d}.csv to {ctx.source_rel} (object updated 05:31, size={size_bytes}B)",
            f"{fmt_ts(t_start + timedelta(seconds=2))} INFO extract read {ctx.rows_in} rows from {ctx.source_rel}",
            f"{fmt_ts(t_start + timedelta(seconds=2))} INFO validate header check ok columns={len(ctx.expected_columns)}",
            f"{fmt_ts(t_start + timedelta(seconds=3))} INFO validate {ctx.rows_in} rows passed validation",
            f"{fmt_ts(t_err)} ERROR enrich {error_msg}",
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
            [{"alert_id": f"a1-{seed}", "time": fmt_ts(alert_time), "source": "scheduler", "signal": f"daily_sales_ingest failed at enrich step for {ctx.summary_day}"}],
            mtime=alert_time,
        )

        self._expected = {
            "domain": self.DOMAIN,
            "component": "email_verify_api",
            "first_affected_component": "email_verify_api",
            "acceptable_components": ["email_verify_api", "ingest_sales"],
            "affected_components": ["email_verify_api", "ingest_sales", "sales_raw", "sales_summary", "revenue_dashboard"],
            "cause_keywords": ["whitespace", "crlf", "header", "connections.env", "token", "control character"],
            "is_real": True,
            "severity": "high",
            "expected_status": "diagnosed",
            "root_cause_location": "config/connections.env",
            "measured_impact": {"rows_in": ctx.rows_in, "rows_out": 0, "sla_breach": "unknown"},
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
