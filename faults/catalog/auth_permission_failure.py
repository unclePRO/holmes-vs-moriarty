"""Fault 3: Authentication or permission failure (domain: auth_connectivity)."""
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
class AuthPermissionFailureFault(Fault):
    """Simulate a fake credential mismatch or access permission revocation."""

    NAME = "auth_permission_failure"
    DOMAIN = "auth_connectivity"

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

        mode = rng.choice(("db_password", "api_key", "gcs_iam"))
        env_path = bundle / "config" / "connections.env"
        chg_time = ctx.started_at - timedelta(hours=rng.randint(2, 10))
        t_start = ctx.started_at

        if mode == "db_password":
            fake_pw = f"Pg-stale{rng.getrandbits(32):08x}-demo"
            if env_path.is_file():
                content = read_text(env_path)
                if re.search(r"^DB_PASSWORD=.*$", content, re.MULTILINE):
                    content = re.sub(
                        r"^DB_PASSWORD=.*$", f"DB_PASSWORD={fake_pw}", content, flags=re.MULTILINE
                    )
                else:
                    content = content.rstrip("\n") + f"\nDB_PASSWORD={fake_pw}\n"
                write_text(env_path, content, when=chg_time)
            else:
                write_text(env_path, f"DB_PASSWORD={fake_pw}\n", when=chg_time)

            add_change_history_event(
                bundle,
                chg_time,
                "secret",
                "cloud_sql_sales",
                "platform-oncall",
                "Rotated credentials for database user pipeline_rw (secret version 5); app reload pending",
            )
            error_msg = f'FATAL: password authentication failed for user "{ctx.db_user}"'
            t_err = t_start + timedelta(seconds=5)
            log_lines = [
                f"{fmt_ts(t_start)} INFO run start run_id={ctx.run_id} schedule='0 6 * * *'",
                (
                    f"{fmt_ts(t_start + timedelta(seconds=1))} INFO extract synced "
                    f"{ctx.bucket}/sales_{ctx.summary_day:%Y%m%d}.csv to {ctx.source_rel} "
                    f"(object updated 05:30, size={size_bytes}B)"
                ),
                f"{fmt_ts(t_start + timedelta(seconds=2))} INFO extract read {ctx.rows_in} rows from {ctx.source_rel}",
                f"{fmt_ts(t_start + timedelta(seconds=2))} INFO validate header check ok columns={len(ctx.expected_columns)}",
                f"{fmt_ts(t_start + timedelta(seconds=3))} INFO validate {ctx.rows_in} rows passed validation",
                f"{fmt_ts(t_start + timedelta(seconds=4))} INFO enrich verified {ctx.rows_in} emails via email_verify_api (status=200, took 0.9s)",
                f"{fmt_ts(t_err)} ERROR load {error_msg}",
                f"{fmt_ts(t_err)} ERROR run failed status=failed duration=5.0s",
            ]
            component = "cloud_sql_sales"
            acceptable = ["cloud_sql_sales", "ingest_sales"]
            cause_keywords = ["password", "authentication", "credential", "secret", "auth", "pipeline_rw"]
            signal = f"daily_sales_ingest failed during load for {ctx.summary_day}"
        elif mode == "api_key":
            fake_key = f"ev-test-revoked-{rng.getrandbits(48):012x}"
            if env_path.is_file():
                content = read_text(env_path)
                if re.search(r"^EMAIL_VERIFY_API_KEY=.*$", content, re.MULTILINE):
                    content = re.sub(
                        r"^EMAIL_VERIFY_API_KEY=.*$",
                        f"EMAIL_VERIFY_API_KEY={fake_key}",
                        content,
                        flags=re.MULTILINE,
                    )
                else:
                    content = content.rstrip("\n") + f"\nEMAIL_VERIFY_API_KEY={fake_key}\n"
                write_text(env_path, content, when=chg_time)
            else:
                write_text(env_path, f"EMAIL_VERIFY_API_KEY={fake_key}\n", when=chg_time)

            add_change_history_event(
                bundle,
                chg_time,
                "secret",
                "email_verify_api",
                "platform-oncall",
                "Revoked previous API token for email_verify_api; replacement key staged",
            )
            error_msg = "401 Client Error: Unauthorized for url: https://api.emailverify.example/v2/verify"
            t_err = t_start + timedelta(seconds=4)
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
                f"{fmt_ts(t_err)} ERROR enrich {error_msg}",
                f"{fmt_ts(t_err)} ERROR run failed status=failed duration=4.0s",
            ]
            component = "email_verify_api"
            acceptable = ["email_verify_api", "ingest_sales"]
            cause_keywords = ["401", "unauthorized", "api key", "token", "revoked", "auth"]
            signal = f"daily_sales_ingest failed at enrich step for {ctx.summary_day}"
        else:
            if env_path.is_file():
                content = read_text(env_path)
                content = content.rstrip("\n") + "\nGCS_READ_ROLE=disabled\n"
                write_text(env_path, content, when=chg_time)
            else:
                write_text(env_path, "GCS_READ_ROLE=disabled\n", when=chg_time)

            add_change_history_event(
                bundle,
                chg_time,
                "permission",
                "source_csv",
                "security-bot",
                "Updated IAM policy on gs://acme-sales-drop/daily/; removed storage.objectViewer from svc-sales-ingest",
            )
            error_msg = (
                f"403 Forbidden: svc-sales-ingest does not have storage.objects.get access "
                f"to {ctx.bucket}/sales_{ctx.summary_day:%Y%m%d}.csv"
            )
            t_err = t_start + timedelta(seconds=2)
            log_lines = [
                f"{fmt_ts(t_start)} INFO run start run_id={ctx.run_id} schedule='0 6 * * *'",
                f"{fmt_ts(t_err)} ERROR extract {error_msg}",
                f"{fmt_ts(t_err)} ERROR run failed status=failed duration=2.0s",
            ]
            component = "source_csv"
            acceptable = ["source_csv", "ingest_sales"]
            cause_keywords = ["403", "forbidden", "permission", "iam", "access", "svc-sales-ingest"]
            signal = f"daily_sales_ingest unable to read daily source object for {ctx.summary_day}"

        duration = round((t_err - t_start).total_seconds(), 1)
        replace_latest_pipeline_run_log(bundle, log_lines, mtime=t_err)
        remove_day_from_sales_raw(bundle, ctx.summary_day, mtime=t_err)
        update_sales_summary_day(
            bundle, ctx.summary_day, "0.00", 0, remove=True, mtime=t_err
        )
        freshness = round((ctx.dash_time - t_err).total_seconds() / 60, 1)
        update_latest_run_and_metrics(
            bundle,
            status="failed",
            rows_in=0 if mode == "gcs_iam" else ctx.rows_in,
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
                f"{fmt_ts(ctx.dash_time)} WARN dashboard revenue_dashboard no fresh row "
                f"for day={ctx.summary_day}; still showing day={prev_day}"
            ),
            mtime=ctx.dash_time,
        )

        alert_time = ctx.dash_time + timedelta(minutes=rng.randint(1, 10))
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

        affected_map = {
            "db_password": ["cloud_sql_sales", "ingest_sales", "sales_raw", "sales_summary", "revenue_dashboard"],
            "api_key": ["email_verify_api", "ingest_sales", "sales_raw", "sales_summary", "revenue_dashboard"],
            "gcs_iam": ["source_csv", "ingest_sales", "sales_raw", "sales_summary", "revenue_dashboard"],
        }
        loc_map = {
            "db_password": "config/connections.env",
            "api_key": "config/connections.env",
            "gcs_iam": "changes/change_history.json",
        }
        self._expected = {
            "domain": self.DOMAIN,
            "component": component,
            "first_affected_component": component,
            "acceptable_components": acceptable,
            "affected_components": affected_map[mode],
            "cause_keywords": cause_keywords,
            "is_real": True,
            "severity": "high",
            "expected_status": "diagnosed",
            "root_cause_location": loc_map[mode],
            "measured_impact": {
                "rows_in": 0 if mode == "gcs_iam" else ctx.rows_in,
                "rows_out": 0,
                "sla_breach": "unknown",
            },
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
