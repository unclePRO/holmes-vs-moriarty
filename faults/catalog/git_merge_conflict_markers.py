"""Public Fault: Leftover git merge conflict markers in pipeline code (domain: app_code)."""
from __future__ import annotations

import random
from datetime import timedelta
from pathlib import Path
from typing import Any

from faults._bundle_utils import (
    add_change_history_event,
    commit_repo_change,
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
from faults.base import Fault, register_fault, validate_bundle_dir, validate_seed


@register_fault
class GitMergeConflictMarkersFault(Fault):
    """Commit literal ``<<<<<<< HEAD`` conflict markers into ``pipeline/summarize.py``."""

    NAME = "git_merge_conflict_markers"
    DOMAIN = "app_code"

    def __init__(self) -> None:
        self._injected = False
        self._expected: dict[str, Any] = {}

    def inject(self, bundle_dir: str | Path, seed: int) -> None:
        validate_seed(seed)
        bundle = validate_bundle_dir(bundle_dir)
        rng = random.Random(seed)
        ctx = get_run_context(bundle)

        rel = "pipeline/summarize.py"
        orig = read_text(bundle / "repo" / rel) if (bundle / "repo" / rel).is_file() else "SQL = 'SELECT 1'\n"
        conflicted = (
            "<<<<<<< HEAD\n"
            + orig.rstrip("\n")
            + "\n=======\n"
            + orig.rstrip("\n").replace("SUM(amount)", "COALESCE(SUM(amount), 0)")
            + "\n>>>>>>> main\n"
        )
        t_start = ctx.started_at
        short_hash = commit_repo_change(
            bundle / "repo",
            rel,
            conflicted,
            "Resolve merge with main",
            "Dev Patel",
            "dev.patel@example.com",
            t_start - timedelta(hours=rng.randint(3, 10)),
        )
        add_change_history_event(
            bundle,
            t_start - timedelta(hours=2, minutes=30),
            "deploy",
            "ingest_sales",
            "dev.patel",
            f"Deployed daily_sales_ingest at commit {short_hash}: Resolve merge with main",
        )

        t_err = t_start + timedelta(seconds=1)
        duration = 1.0
        error_msg = "SyntaxError: invalid syntax (pipeline/summarize.py, line 1: '<<<<<<< HEAD')"
        log_lines = [
            f"{fmt_ts(t_start)} INFO run start run_id={ctx.run_id} schedule='0 6 * * *'",
            f"{fmt_ts(t_err)} ERROR run {error_msg}",
            f"{fmt_ts(t_err)} ERROR run failed status=failed duration={duration}s",
        ]
        replace_latest_pipeline_run_log(bundle, log_lines, mtime=t_err)
        remove_day_from_sales_raw(bundle, ctx.summary_day, mtime=t_err)
        update_sales_summary_day(bundle, ctx.summary_day, "0.00", 0, remove=True, mtime=t_err)
        update_latest_run_and_metrics(
            bundle,
            status="failed",
            rows_in=0,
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
            [{"alert_id": f"a1-{seed}", "time": fmt_ts(alert_time), "source": "scheduler", "signal": f"daily_sales_ingest failed on import for {ctx.summary_day}"}],
            mtime=alert_time,
        )

        self._expected = {
            "domain": self.DOMAIN,
            "component": "ingest_sales",
            "first_affected_component": "ingest_sales",
            "acceptable_components": ["ingest_sales", "sales_summary"],
            "affected_components": ["ingest_sales", "sales_raw", "sales_summary", "revenue_dashboard"],
            "cause_keywords": ["merge conflict", "syntaxerror", "<<<<<<<", "summarize.py", short_hash],
            "is_real": True,
            "severity": "high",
            "expected_status": "diagnosed",
            "root_cause_location": f"repo/{rel}",
            "measured_impact": {"rows_in": 0, "rows_out": 0, "sla_breach": "unknown"},
            "fault_name": self.NAME,
            "seed": seed,
            "commit_hash": short_hash,
        }
        self._injected = True

    def alerts(self, bundle_dir: str | Path) -> list[dict[str, Any]]:
        self._require_injected()
        return read_incident_alerts(validate_bundle_dir(bundle_dir))

    def expected(self) -> dict[str, Any]:
        self._require_injected()
        return dict(self._expected)
