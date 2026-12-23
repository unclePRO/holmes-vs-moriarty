"""Fault 5: Bad SQL or transformation commit (domain: sql_transform)."""
from __future__ import annotations

import random
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from faults._bundle_utils import (
    add_change_history_event,
    commit_repo_change,
    find_primary_incoming_csv,
    fmt_ts,
    get_run_context,
    money,
    read_incident_alerts,
    read_text,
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

SQL_BUG_VARIANTS: tuple[dict[str, Any], ...] = (
    {
        "id": "avg_instead_of_sum",
        "old": "SUM(amount)",
        "new": "AVG(amount)",
        "message": "Adjust summary aggregation query",
        "runtime_error": None,
        "keywords": ["avg", "sum", "aggregation", "commit", "sql", "summarize"],
    },
    {
        "id": "wrong_date_offset",
        "old": "WHERE created_at::date = %s",
        "new": "WHERE created_at::date = %s - INTERVAL '1 day'",
        "message": "Shift summary window filter by one day",
        "runtime_error": None,
        "keywords": ["date", "interval", "filter", "commit", "sql", "summarize", "where"],
    },
    {
        "id": "typo_column_in_sql",
        "old": "SUM(amount)",
        "new": "SUM(amt_total)",
        "message": "Refactor summary total expression",
        "runtime_error": 'column "amt_total" does not exist',
        "keywords": ["amt_total", "column", "sql", "commit", "summarize", "does not exist"],
    },
)


@register_fault
class BadSqlCommitFault(Fault):
    """Introduce a bad SQL/transformation commit in ``repo/pipeline/summarize.py``."""

    NAME = "bad_sql_commit"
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

        variant = rng.choice(SQL_BUG_VARIANTS)
        repo_dir = bundle / "repo"
        summarize_rel = "pipeline/summarize.py"
        summarize_path = repo_dir / summarize_rel

        if summarize_path.is_file():
            orig_code = read_text(summarize_path)
        else:
            orig_code = (
                "import logging\n\n"
                'log = logging.getLogger("summarize")\n\n'
                "SQL = (\n"
                '    "INSERT INTO sales_summary (day, total_amount, order_count) "\n'
                '    "SELECT created_at::date, SUM(amount), COUNT(*) FROM sales_raw "\n'
                '    "WHERE created_at::date = %s GROUP BY 1"\n'
                ")\n"
            )

        if variant["old"] in orig_code:
            buggy_code = orig_code.replace(variant["old"], variant["new"], 1)
        else:
            buggy_code = orig_code + f"\n# Modified query expression: {variant['new']}\n"

        commit_time = ctx.started_at - timedelta(hours=rng.randint(3, 18))
        author_name, author_email = rng.choice(
            [
                ("Dev Patel", "dev.patel@example.com"),
                ("Asha Rao", "asha.rao@example.com"),
            ]
        )
        short_hash = commit_repo_change(
            repo_dir,
            summarize_rel,
            buggy_code,
            variant["message"],
            author_name,
            author_email,
            commit_time,
        )
        add_change_history_event(
            bundle,
            commit_time + timedelta(minutes=25),
            "deploy",
            "ingest_sales",
            author_email.split("@", 1)[0],
            f"Deployed daily_sales_ingest at commit {short_hash}: {variant['message']}",
        )

        t_start = ctx.started_at
        t_sum = t_start + timedelta(seconds=7)
        duration = round((t_sum - t_start).total_seconds(), 1)

        base_lines = [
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
            f"{fmt_ts(t_start + timedelta(seconds=5))} INFO load connected to {ctx.db_name} as {ctx.db_user} via cloudsql-proxy",
            f"{fmt_ts(t_start + timedelta(seconds=6))} INFO load wrote {ctx.rows_in} rows to sales_raw",
        ]

        if variant["runtime_error"]:
            error_msg = variant["runtime_error"]
            log_lines = base_lines + [
                f"{fmt_ts(t_sum)} ERROR summarize {error_msg}",
                f"{fmt_ts(t_sum)} ERROR run failed status=failed duration={duration}s",
            ]
            update_sales_summary_day(
                bundle, ctx.summary_day, "0.00", 0, remove=True, mtime=t_sum
            )
            status = "failed"
            rows_out = 0
            signal = f"sales_summary failed to refresh for {ctx.summary_day}"
            dash_line = (
                f"{fmt_ts(ctx.dash_time)} WARN dashboard revenue_dashboard stale "
                f"sales_summary missing day={ctx.summary_day}"
            )
        elif variant["id"] == "avg_instead_of_sum":
            wrong_total = (
                money(ctx.total_amount / Decimal(max(1, ctx.rows_in)))
                if ctx.rows_in
                else Decimal("0.00")
            )
            error_msg = None
            log_lines = base_lines + [
                (
                    f"{fmt_ts(t_sum)} INFO summarize sales_summary updated for "
                    f"day={ctx.summary_day} total={wrong_total} orders={ctx.rows_in}"
                ),
                f"{fmt_ts(t_sum)} INFO run complete status=success duration={duration}s",
            ]
            update_sales_summary_day(
                bundle, ctx.summary_day, wrong_total, ctx.rows_in, mtime=t_sum
            )
            status = "success"
            rows_out = ctx.rows_in
            signal = (
                f"sales_summary total dropped sharply to {wrong_total} for {ctx.summary_day} "
                f"despite {ctx.rows_in} orders"
            )
            dash_line = (
                f"{fmt_ts(ctx.dash_time)} INFO dashboard revenue_dashboard refreshed "
                f"using sales_summary day={ctx.summary_day} total={wrong_total}"
            )
        else:
            # wrong_date_offset: summarizes wrong day, leaving target day empty.
            error_msg = None
            log_lines = base_lines + [
                (
                    f"{fmt_ts(t_sum)} INFO summarize sales_summary updated for "
                    f"day={ctx.summary_day} total=0.00 orders=0"
                ),
                f"{fmt_ts(t_sum)} INFO run complete status=success duration={duration}s",
            ]
            update_sales_summary_day(
                bundle, ctx.summary_day, "0.00", 0, mtime=t_sum
            )
            status = "success"
            rows_out = ctx.rows_in
            signal = (
                f"sales_summary shows 0 orders and 0.00 total for {ctx.summary_day} "
                f"after successful load"
            )
            dash_line = (
                f"{fmt_ts(ctx.dash_time)} INFO dashboard revenue_dashboard refreshed "
                f"using sales_summary day={ctx.summary_day} total=0.00"
            )

        replace_latest_pipeline_run_log(bundle, log_lines, mtime=t_sum)
        freshness = round((ctx.dash_time - t_sum).total_seconds() / 60, 1)
        update_latest_run_and_metrics(
            bundle,
            status=status,
            rows_in=ctx.rows_in,
            rows_out=rows_out,
            duration_seconds=duration,
            error=error_msg,
            finished_at=t_sum,
            freshness_minutes=freshness,
        )
        replace_latest_dashboard_log(bundle, dash_line, mtime=ctx.dash_time)

        alert_time = ctx.dash_time + timedelta(minutes=rng.randint(2, 10))
        write_incident_alerts(
            bundle,
            [
                {
                    "alert_id": f"a1-{seed}",
                    "time": fmt_ts(alert_time),
                    "source": "dashboard",
                    "signal": signal,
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
            "cause_keywords": list(variant["keywords"]) + [short_hash],
            "is_real": True,
            "severity": "high",
            "expected_status": "diagnosed",
            "root_cause_location": f"repo/{summarize_rel}",
            "measured_impact": {
                "rows_in": ctx.rows_in,
                "rows_out": rows_out,
                "pipeline_status": status,
            },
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
