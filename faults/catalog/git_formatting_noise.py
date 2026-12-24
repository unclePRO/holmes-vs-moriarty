"""Public Fault: Formatting-only HEAD commit hides earlier SQL bug (domain: sql_transform)."""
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
class GitFormattingNoiseFault(Fault):
    """Real SQL bug lands 3 commits before a harmless formatting/docstring HEAD commit."""

    NAME = "git_formatting_noise"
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
        sum_rel = "pipeline/summarize.py"
        readme_rel = "README.md"
        orig_sum = read_text(repo_dir / sum_rel) if (repo_dir / sum_rel).is_file() else "SQL = 'SELECT SUM(amount) FROM sales_raw'\n"
        orig_readme = read_text(repo_dir / readme_rel) if (repo_dir / readme_rel).is_file() else "# pipeline\n"

        buggy_sum = orig_sum.replace("SUM(amount)", "MIN(amount)", 1) if "SUM(amount)" in orig_sum else orig_sum + "\n# buggy MIN(amount)\n"
        t_start = ctx.started_at
        bug_hash = commit_repo_change(repo_dir, sum_rel, buggy_sum, "Tune summary aggregate query", "Dev Patel", "dev.patel@example.com", t_start - timedelta(hours=36))
        commit_repo_change(repo_dir, readme_rel, orig_readme.rstrip("\n") + "\n\nUpdated runbook note.\n", "Update README formatting", "Asha Rao", "asha.rao@example.com", t_start - timedelta(hours=18))
        head_hash = commit_repo_change(repo_dir, readme_rel, orig_readme.rstrip("\n") + "\n\nUpdated runbook note.  \n", "Trim whitespace and style fixes", "Asha Rao", "asha.rao@example.com", t_start - timedelta(hours=2))
        del head_hash

        add_change_history_event(
            bundle,
            t_start - timedelta(hours=1, minutes=30),
            "deploy",
            "ingest_sales",
            "asha.rao",
            "Deployed whitespace/documentation cleanup commit",
        )

        # MIN(amount) produces tiny wrong total while status=success.
        wrong_total = "5.40"
        t_sum = t_start + timedelta(seconds=7)
        duration = 7.0
        log_lines = [
            f"{fmt_ts(t_start)} INFO run start run_id={ctx.run_id} schedule='0 6 * * *'",
            f"{fmt_ts(t_start + timedelta(seconds=1))} INFO extract synced {ctx.bucket}/sales_{ctx.summary_day:%Y%m%d}.csv to {ctx.source_rel} (object updated 05:31, size={size_bytes}B)",
            f"{fmt_ts(t_start + timedelta(seconds=2))} INFO extract read {ctx.rows_in} rows from {ctx.source_rel}",
            f"{fmt_ts(t_start + timedelta(seconds=2))} INFO validate header check ok columns={len(ctx.expected_columns)}",
            f"{fmt_ts(t_start + timedelta(seconds=3))} INFO validate {ctx.rows_in} rows passed validation",
            f"{fmt_ts(t_start + timedelta(seconds=4))} INFO enrich verified {ctx.rows_in} emails via email_verify_api (status=200, took 0.9s)",
            f"{fmt_ts(t_start + timedelta(seconds=5))} INFO load connected to {ctx.db_name} as {ctx.db_user} via cloudsql-proxy",
            f"{fmt_ts(t_start + timedelta(seconds=6))} INFO load wrote {ctx.rows_in} rows to sales_raw",
            f"{fmt_ts(t_sum)} INFO summarize sales_summary updated for day={ctx.summary_day} total={wrong_total} orders={ctx.rows_in}",
            f"{fmt_ts(t_sum)} INFO run complete status=success duration={duration}s",
        ]
        replace_latest_pipeline_run_log(bundle, log_lines, mtime=t_sum)
        update_sales_summary_day(bundle, ctx.summary_day, wrong_total, ctx.rows_in, mtime=t_sum)
        update_latest_run_and_metrics(
            bundle,
            status="success",
            rows_in=ctx.rows_in,
            rows_out=ctx.rows_in,
            duration_seconds=duration,
            error=None,
            finished_at=t_sum,
            freshness_minutes=round((ctx.dash_time - t_sum).total_seconds() / 60, 1),
        )
        replace_latest_dashboard_log(
            bundle,
            f"{fmt_ts(ctx.dash_time)} INFO dashboard revenue_dashboard refreshed using sales_summary day={ctx.summary_day} total={wrong_total}",
            mtime=ctx.dash_time,
        )
        alert_time = ctx.dash_time + timedelta(minutes=rng.randint(2, 8))
        write_incident_alerts(
            bundle,
            [{"alert_id": f"a1-{seed}", "time": fmt_ts(alert_time), "source": "dashboard", "signal": f"sales_summary total abnormally low ({wrong_total}) for {ctx.summary_day}"}],
            mtime=alert_time,
        )

        self._expected = {
            "domain": self.DOMAIN,
            "component": "sales_summary",
            "first_affected_component": "sales_summary",
            "acceptable_components": ["sales_summary", "ingest_sales"],
            "affected_components": ["sales_summary", "revenue_dashboard"],
            "cause_keywords": ["min", "sum", "sql", "commit", "summarize", bug_hash],
            "is_real": True,
            "severity": "high",
            "expected_status": "diagnosed",
            "root_cause_location": f"repo/{sum_rel}",
            "measured_impact": {"rows_in": ctx.rows_in, "rows_out": ctx.rows_in, "summary_total": wrong_total},
            "fault_name": self.NAME,
            "seed": seed,
            "bug_commit_hash": bug_hash,
        }
        self._injected = True

    def alerts(self, bundle_dir: str | Path) -> list[dict[str, Any]]:
        self._require_injected()
        return read_incident_alerts(validate_bundle_dir(bundle_dir))

    def expected(self) -> dict[str, Any]:
        self._require_injected()
        return dict(self._expected)
