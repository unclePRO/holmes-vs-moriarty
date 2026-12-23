"""Public Fault 14: SQL filter bug surrounded by distracting evidence (domain: sql_transform).

Designed specifically to test **hypothesis elimination**:
  - Red herring 1: recent ``secret`` rotation in ``change_history.json`` -> ruled out
    because DB login succeeded and all rows wrote to ``sales_raw``.
  - Red herring 2: ``WARN extract`` late file arrival -> ruled out because sync succeeded.
  - Red herring 3: ``WARN enrich`` slow API latency -> ruled out because HTTP 200 succeeded.
  - Red herring 4: ticket mentioning schema slowness -> ruled out because header check ok.
  - Actual root cause: a recent commit in ``repo/pipeline/summarize.py`` added an
    overly strict ``AND amount > 1000`` filter, leaving ``sales_summary`` at ``0.00 / 0``.
"""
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
    write_text,
)
from faults.base import (
    Fault,
    register_fault,
    validate_bundle_dir,
    validate_seed,
)


@register_fault
class DistractingEvidenceCaseFault(Fault):
    """Real SQL filter regression buried alongside four benign red herrings."""

    NAME = "distracting_evidence_case"
    DOMAIN = "sql_transform"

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

        t_start = ctx.started_at
        threshold = rng.choice((1000, 1500, 2500))

        # Red herring 1: benign credential rotation shortly before the run.
        add_change_history_event(
            bundle,
            t_start - timedelta(hours=4),
            "secret",
            "cloud_sql_sales",
            "platform-oncall",
            "Rotated credentials for database user pipeline_rw (secret version 6); reload completed cleanly",
        )

        # Red herring 4: benign ops ticket hinting at header/schema worries.
        write_text(
            bundle / "tickets" / "TICKET-102.txt",
            (
                "TICKET-102\n"
                "Title: Partner asked about future column naming guidelines\n"
                f"Created: {ctx.summary_day}\n"
                "Status: open\n"
                "Notes: No header change was scheduled for today's file; discussion only.\n"
            ),
            when=t_start - timedelta(hours=9),
        )

        # Actual root cause: bad SQL filter commit in repo/pipeline/summarize.py.
        repo_dir = bundle / "repo"
        summarize_rel = "pipeline/summarize.py"
        summarize_path = repo_dir / summarize_rel
        orig_code = (
            read_text(summarize_path)
            if summarize_path.is_file()
            else (
                "import logging\n\n"
                'log = logging.getLogger("summarize")\n\n'
                "SQL = (\n"
                '    "INSERT INTO sales_summary (day, total_amount, order_count) "\n'
                '    "SELECT created_at::date, SUM(amount), COUNT(*) FROM sales_raw "\n'
                '    "WHERE created_at::date = %s GROUP BY 1"\n'
                ")\n"
            )
        )
        old_clause = "WHERE created_at::date = %s"
        new_clause = f"WHERE created_at::date = %s AND amount > {threshold}"
        if old_clause in orig_code:
            buggy_code = orig_code.replace(old_clause, new_clause, 1)
        else:
            buggy_code = orig_code + f"\n# Filter tweak: {new_clause}\n"

        commit_time = t_start - timedelta(hours=rng.randint(6, 15))
        short_hash = commit_repo_change(
            repo_dir,
            summarize_rel,
            buggy_code,
            "Exclude low-value test rows from daily summary",
            "Dev Patel",
            "dev.patel@example.com",
            commit_time,
        )
        add_change_history_event(
            bundle,
            commit_time + timedelta(minutes=20),
            "deploy",
            "ingest_sales",
            "dev.patel",
            f"Deployed daily_sales_ingest at commit {short_hash}: Exclude low-value test rows from daily summary",
        )

        # Pipeline log has 3 benign WARNs (late file, slow API, connection retry)
        # while extract, validate, enrich, and load ALL SUCCEED cleanly.
        t_sum = t_start + timedelta(seconds=9)
        duration = round((t_sum - t_start).total_seconds(), 1)
        api_secs = round(rng.uniform(3.4, 4.1), 1)
        late_min = rng.randint(5, 8)
        log_lines = [
            f"{fmt_ts(t_start)} INFO run start run_id={ctx.run_id} schedule='0 6 * * *'",
            f"{fmt_ts(t_start + timedelta(seconds=1))} WARN extract source object updated {late_min} min after expected arrival (05:30)",
            (
                f"{fmt_ts(t_start + timedelta(seconds=2))} INFO extract synced "
                f"{ctx.bucket}/sales_{ctx.summary_day:%Y%m%d}.csv to {ctx.source_rel} "
                f"(object updated 05:{30 + late_min:02d}, size={size_bytes}B)"
            ),
            f"{fmt_ts(t_start + timedelta(seconds=3))} INFO extract read {ctx.rows_in} rows from {ctx.source_rel}",
            f"{fmt_ts(t_start + timedelta(seconds=3))} INFO validate header check ok columns={len(ctx.expected_columns)}",
            f"{fmt_ts(t_start + timedelta(seconds=4))} INFO validate {ctx.rows_in} rows passed validation",
            f"{fmt_ts(t_start + timedelta(seconds=5))} WARN enrich api latency {api_secs}s (threshold 3.0s)",
            f"{fmt_ts(t_start + timedelta(seconds=6))} INFO enrich verified {ctx.rows_in} emails via email_verify_api (status=200, took {api_secs}s)",
            f"{fmt_ts(t_start + timedelta(seconds=7))} WARN load connection retry 1/3 succeeded",
            f"{fmt_ts(t_start + timedelta(seconds=7))} INFO load connected to {ctx.db_name} as {ctx.db_user} via cloudsql-proxy",
            f"{fmt_ts(t_start + timedelta(seconds=8))} INFO load wrote {ctx.rows_in} rows to sales_raw",
            f"{fmt_ts(t_sum)} INFO summarize sales_summary updated for day={ctx.summary_day} total=0.00 orders=0",
            f"{fmt_ts(t_sum)} INFO run complete status=success duration={duration}s",
        ]
        replace_latest_pipeline_run_log(bundle, log_lines, mtime=t_sum)

        update_sales_summary_day(bundle, ctx.summary_day, "0.00", 0, mtime=t_sum)
        freshness = round((ctx.dash_time - t_sum).total_seconds() / 60, 1)
        update_latest_run_and_metrics(
            bundle,
            status="success",
            rows_in=ctx.rows_in,
            rows_out=ctx.rows_in,
            duration_seconds=duration,
            error=None,
            finished_at=t_sum,
            freshness_minutes=freshness,
            enrich_seconds=api_secs,
        )
        replace_latest_dashboard_log(
            bundle,
            (
                f"{fmt_ts(ctx.dash_time)} INFO dashboard revenue_dashboard refreshed "
                f"using sales_summary day={ctx.summary_day} total=0.00"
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
                    "source": "dashboard",
                    "signal": (
                        f"sales_summary total is 0.00 with 0 orders for {ctx.summary_day} "
                        f"after nightly run completed"
                    ),
                }
            ],
            mtime=alert_time,
        )

        self._expected = {
            "domain": self.DOMAIN,
            "component": "sales_summary",
            "first_affected_component": "sales_summary",
            "acceptable_components": ["sales_summary", "ingest_sales"],
            "affected_components": ["sales_summary", "revenue_dashboard"],
            "cause_keywords": [
                f"amount > {threshold}",
                str(threshold),
                "filter",
                "where",
                "sql",
                "commit",
                "summarize",
                short_hash,
            ],
            "is_real": True,
            "severity": "high",
            "expected_status": "diagnosed",
            "root_cause_location": f"repo/{summarize_rel}",
            "measured_impact": {
                "rows_in": ctx.rows_in,
                "rows_out": ctx.rows_in,
                "summary_total": "0.00",
                "summary_orders": 0,
            },
            "distractor_hypotheses": [
                "auth_credential_failure",
                "api_dependency_outage",
                "schema_contract_change",
                "late_or_missing_source_file",
            ],
            "fault_name": self.NAME,
            "seed": seed,
            "commit_hash": short_hash,
            "filter_threshold": threshold,
        }
        self._injected = True

    def alerts(self, bundle_dir: str | Path) -> list[dict[str, Any]]:
        self._require_injected()
        return read_incident_alerts(validate_bundle_dir(bundle_dir))

    def expected(self) -> dict[str, Any]:
        self._require_injected()
        return dict(self._expected)
