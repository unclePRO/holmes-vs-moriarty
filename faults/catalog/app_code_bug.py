"""Fault 10: Application code regression commit (domain: app_code)."""
from __future__ import annotations

import random
from datetime import timedelta
from pathlib import Path
from typing import Any

from faults._bundle_utils import (
    add_change_history_event,
    commit_repo_change,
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
)
from faults.base import (
    Fault,
    register_fault,
    validate_bundle_dir,
    validate_seed,
)

APP_CODE_VARIANTS: tuple[dict[str, Any], ...] = (
    {
        "id": "key_error_email",
        "message": "Normalize email field during validation",
        "snippet": (
            '\n\ndef _normalize_email(row):\n'
            '    return row["email_address"].strip().lower()\n'
        ),
        "error": "KeyError: 'email_address'",
        "keywords": ["keyerror", "email_address", "validate.py", "commit", "code"],
    },
    {
        "id": "zero_division_ratio",
        "message": "Log validation pass ratio after header check",
        "snippet": (
            '\n\ndef _pass_ratio(passed, skipped=0):\n'
            '    return passed / skipped\n'
        ),
        "error": "ZeroDivisionError: division by zero",
        "keywords": ["zerodivisionerror", "division by zero", "validate.py", "commit", "code"],
    },
)


@register_fault
class AppCodeBugFault(Fault):
    """Introduce a Python runtime bug via a recent commit to ``pipeline/validate.py``."""

    NAME = "app_code_bug"
    DOMAIN = "app_code"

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

        variant = rng.choice(APP_CODE_VARIANTS)
        repo_dir = bundle / "repo"
        val_rel = "pipeline/validate.py"
        val_path = repo_dir / val_rel
        base_code = read_text(val_path) if val_path.is_file() else "def check_header(rows):\n    pass\n"

        commit_time = ctx.started_at - timedelta(hours=rng.randint(4, 16))
        author_name, author_email = rng.choice(
            [
                ("Dev Patel", "dev.patel@example.com"),
                ("Asha Rao", "asha.rao@example.com"),
            ]
        )
        short_hash = commit_repo_change(
            repo_dir,
            val_rel,
            base_code.rstrip("\n") + variant["snippet"],
            variant["message"],
            author_name,
            author_email,
            commit_time,
        )
        add_change_history_event(
            bundle,
            commit_time + timedelta(minutes=20),
            "deploy",
            "ingest_sales",
            author_email.split("@", 1)[0],
            f"Deployed daily_sales_ingest at commit {short_hash}: {variant['message']}",
        )

        t_start = ctx.started_at
        t_err = t_start + timedelta(seconds=3)
        duration = round((t_err - t_start).total_seconds(), 1)
        error_msg = variant["error"]

        log_lines = [
            f"{fmt_ts(t_start)} INFO run start run_id={ctx.run_id} schedule='0 6 * * *'",
            (
                f"{fmt_ts(t_start + timedelta(seconds=1))} INFO extract synced "
                f"{ctx.bucket}/sales_{ctx.summary_day:%Y%m%d}.csv to {ctx.source_rel} "
                f"(object updated 05:31, size={size_bytes}B)"
            ),
            f"{fmt_ts(t_start + timedelta(seconds=2))} INFO extract read {ctx.rows_in} rows from {ctx.source_rel}",
            f"{fmt_ts(t_err)} ERROR validate {error_msg}",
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
                    "signal": f"daily_sales_ingest crashed during validate step for {ctx.summary_day}",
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
            "cause_keywords": list(variant["keywords"]) + [short_hash],
            "is_real": True,
            "severity": "high",
            "expected_status": "diagnosed",
            "root_cause_location": f"repo/{val_rel}",
            "measured_impact": {"rows_in": ctx.rows_in, "rows_out": 0, "sla_breach": "unknown"},
            "fault_name": self.NAME,
            "seed": seed,
            "variant": variant["id"],
            "commit_hash": short_hash,
        }
        self._injected = True

    def alerts(self, bundle_dir: str | Path) -> list[dict[str, Any]]:
        self._require_injected()
        return read_incident_alerts(validate_bundle_dir(bundle_dir))

    def expected(self) -> dict[str, Any]:
        self._require_injected()
        return dict(self._expected)
