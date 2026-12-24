"""Public Fault: Accidental revert of a fix disguised as merge commit (domain: sql_transform)."""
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
    replace_latest_dashboard_log,
    replace_latest_pipeline_run_log,
    update_latest_run_and_metrics,
    update_sales_summary_day,
    write_incident_alerts,
)
from faults.base import Fault, register_fault, validate_bundle_dir, validate_seed


@register_fault
class GitRevertOfFixFault(Fault):
    """Create 3 commits: break SQL, fix SQL, then accidentally revert fix in merge commit."""

    NAME = "git_revert_of_fix"
    DOMAIN = "sql_transform"

    def __init__(self) -> None:
        self._injected = False
        self._expected: dict[str, Any] = {}

    def inject(self, bundle_dir: str | Path, seed: int) -> None:
        validate_seed(seed)
        bundle = validate_bundle_dir(bundle_dir)
        rng = random.Random(seed)
        ctx = get_run_context(bundle)
        size_bytes = find_primary_incoming_csv(bundle).stat().st_size

        repo_dir = bundle / "repo"
        rel = "pipeline/summarize.py"
        orig = read_text(repo_dir / rel) if (repo_dir / rel).is_file() else "SQL = 'SELECT SUM(amount) FROM sales_raw'\n"
        broken = orig.replace("SUM(amount)", "SUM(amount_net)", 1) if "SUM(amount)" in orig else orig + "\n# broken: SUM(amount_net)\n"
        t_start = ctx.started_at

        h1 = commit_repo_change(repo_dir, rel, broken, "Refactor summary revenue expression", "Dev Patel", "dev.patel@example.com", t_start - timedelta(hours=30))
        h2 = commit_repo_change(repo_dir, rel, orig, "Fix summary column name back to amount", "Asha Rao", "asha.rao@example.com", t_start - timedelta(hours=20))
        h3 = commit_repo_change(repo_dir, rel, broken, "Merge branch main into release", "Dev Patel", "dev.patel@example.com", t_start - timedelta(hours=5))
        del h1, h2

        add_change_history_event(
            bundle,
            t_start - timedelta(hours=4, minutes=30),
            "deploy",
            "ingest_sales",
            "dev.patel",
            f"Deployed daily_sales_ingest at commit {h3}: Merge branch main into release",
        )

        t_sum = t_start + timedelta(seconds=7)
        duration = 7.0
        error_msg = 'column "amount_net" does not exist'
        log_lines = [
            f"{fmt_ts(t_start)} INFO run start run_id={ctx.run_id} schedule='0 6 * * *'",
            f"{fmt_ts(t_start + timedelta(seconds=1))} INFO extract synced {ctx.bucket}/sales_{ctx.summary_day:%Y%m%d}.csv to {ctx.source_rel} (object updated 05:31, size={size_bytes}B)",
            f"{fmt_ts(t_start + timedelta(seconds=2))} INFO extract read {ctx.rows_in} rows from {ctx.source_rel}",
            f"{fmt_ts(t_start + timedelta(seconds=2))} INFO validate header check ok columns={len(ctx.expected_columns)}",
            f"{fmt_ts(t_start + timedelta(seconds=3))} INFO validate {ctx.rows_in} rows passed validation",
            f"{fmt_ts(t_start + timedelta(seconds=4))} INFO enrich verified {ctx.rows_in} emails via email_verify_api (status=200, took 0.8s)",
            f"{fmt_ts(t_start + timedelta(seconds=5))} INFO load connected to {ctx.db_name} as {ctx.db_user} via cloudsql-proxy",
            f"{fmt_ts(t_start + timedelta(seconds=6))} INFO load wrote {ctx.rows_in} rows to sales_raw",
            f"{fmt_ts(t_sum)} ERROR summarize {error_msg}",
            f"{fmt_ts(t_sum)} ERROR run failed status=failed duration={duration}s",
        ]
        replace_latest_pipeline_run_log(bundle, log_lines, mtime=t_sum)
        update_sales_summary_day(bundle, ctx.summary_day, "0.00", 0, remove=True, mtime=t_sum)
        update_latest_run_and_metrics(
            bundle,
            status="failed",
            rows_in=ctx.rows_in,
            rows_out=0,
            duration_seconds=duration,
            error=error_msg,
            finished_at=t_sum,
            freshness_minutes=round((ctx.dash_time - t_sum).total_seconds() / 60, 1),
        )
        replace_latest_dashboard_log(
            bundle,
            f"{fmt_ts(ctx.dash_time)} WARN dashboard revenue_dashboard stale sales_summary missing day={ctx.summary_day}",
            mtime=ctx.dash_time,
        )
        alert_time = ctx.dash_time + timedelta(minutes=rng.randint(2, 8))
        write_incident_alerts(
            bundle,
            [{"alert_id": f"a1-{seed}", "time": fmt_ts(alert_time), "source": "dashboard", "signal": f"sales_summary failed to refresh for {ctx.summary_day}"}],
            mtime=alert_time,
        )

        self._expected = {
            "domain": self.DOMAIN,
            "component": "sales_summary",
            "first_affected_component": "sales_summary",
            "acceptable_components": ["sales_summary", "ingest_sales"],
            "affected_components": ["sales_summary", "revenue_dashboard"],
            "cause_keywords": ["revert", "merge", "amount_net", "column", "sql", "commit", h3],
            "is_real": True,
            "severity": "high",
            "expected_status": "diagnosed",
            "root_cause_location": f"repo/{rel}",
            "measured_impact": {"rows_in": ctx.rows_in, "rows_out": 0, "pipeline_status": "failed"},
            "fault_name": self.NAME,
            "seed": seed,
            "commit_hash": h3,
        }
        self._injected = True

    def alerts(self, bundle_dir: str | Path) -> list[dict[str, Any]]:
        self._require_injected()
        return read_incident_alerts(validate_bundle_dir(bundle_dir))

    def expected(self) -> dict[str, Any]:
        self._require_injected()
        return dict(self._expected)
