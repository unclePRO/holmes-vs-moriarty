"""Synthetic healthy-bundle fixture helper for Role B tests.

Builds a standalone healthy bundle matching ``contracts/bundle_layout.md`` and
``bundle_gen/BUNDLE_FORMAT.md`` so Role B tests run cleanly even before Role A's
``bundle_gen/make_bundle.py`` is merged onto ``main``.
"""
from __future__ import annotations

import csv
import json
import os
import subprocess
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from pathlib import Path

IST = timezone(timedelta(hours=5, minutes=30))
COLUMNS = ["order_id", "amount", "customer_email", "created_at"]


def _write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _touch(path: Path, when: datetime) -> None:
    ts = when.replace(tzinfo=IST).timestamp()
    os.utime(path, (ts, ts))


def _make_git_repo(repo_dir: Path, today: date) -> str:
    repo_dir.mkdir(parents=True, exist_ok=True)
    isolated = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    env = os.environ.copy()
    env.update(isolated)

    subprocess.run(
        ["git", "init", "-b", "main"],
        cwd=repo_dir,
        env=env,
        capture_output=True,
        check=True,
    )

    summarize_code = (
        "import logging\n\n"
        'log = logging.getLogger("summarize")\n\n'
        "SQL = (\n"
        '    "INSERT INTO sales_summary (day, total_amount, order_count) "\n'
        '    "SELECT created_at::date, SUM(amount), COUNT(*) FROM sales_raw "\n'
        '    "WHERE created_at::date = %s GROUP BY 1"\n'
        ")\n\n\n"
        "def summarize(conn, day):\n"
        "    cur = conn.cursor()\n"
        "    cur.execute(SQL, (day,))\n"
        "    conn.commit()\n"
    )
    validate_code = (
        "import logging\n\n"
        'log = logging.getLogger("validate")\n\n'
        'EXPECTED = ["order_id", "amount", "customer_email", "created_at"]\n\n\n'
        "def check_header(rows):\n"
        "    missing = [c for c in EXPECTED if rows and c not in rows[0]]\n"
        "    if missing:\n"
        '        raise ValueError(f"Column \'{missing[0]}\' not found in source")\n'
        '    log.info("header check ok columns=%d", len(EXPECTED))\n'
    )
    _write_text(repo_dir / "pipeline" / "__init__.py", "")
    _write_text(repo_dir / "pipeline" / "validate.py", validate_code)
    _write_text(repo_dir / "pipeline" / "summarize.py", summarize_code)
    _write_text(repo_dir / "README.md", "# daily_sales_ingest\n")

    when = datetime.combine(today - timedelta(days=10), time(10, 0))
    commit_env = env.copy()
    iso = when.replace(tzinfo=IST).isoformat()
    commit_env.update(
        {
            "GIT_AUTHOR_NAME": "Asha Rao",
            "GIT_AUTHOR_EMAIL": "asha.rao@example.com",
            "GIT_AUTHOR_DATE": iso,
            "GIT_COMMITTER_NAME": "Asha Rao",
            "GIT_COMMITTER_EMAIL": "asha.rao@example.com",
            "GIT_COMMITTER_DATE": iso,
        }
    )
    subprocess.run(["git", "add", "."], cwd=repo_dir, env=commit_env, capture_output=True, check=True)
    subprocess.run(
        ["git", "commit", "-m", "Initial pipeline baseline"],
        cwd=repo_dir,
        env=commit_env,
        capture_output=True,
        check=True,
    )
    res = subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"],
        cwd=repo_dir,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    return res.stdout.strip()


def build_healthy_test_bundle(out_dir: Path, today: date = date(2026, 12, 23)) -> Path:
    """Create a realistic healthy bundle for Role B tests."""
    days = [today - timedelta(days=2), today - timedelta(days=1)]
    all_rows: list[dict[str, object]] = []
    summary_rows: list[dict[str, object]] = []
    log_lines: list[str] = []
    dash_lines: list[str] = []
    run_records: list[dict[str, object]] = []
    metric_rows: list[dict[str, object]] = []

    latest_day = days[-1]
    for d in days:
        rows = []
        total = Decimal("0.00")
        for i in range(1, 13):
            amt = Decimal("100.00") + Decimal(i * 5)
            total += amt
            rows.append(
                {
                    "order_id": f"ORD-{d:%Y%m%d}-{i:04d}",
                    "amount": f"{amt:.2f}",
                    "customer_email": f"user{i}@example.com",
                    "created_at": datetime.combine(d, time(10, i)).isoformat(),
                }
            )
        rel = "data/incoming/sales.csv" if d == latest_day else f"data/archive/sales_{d:%Y%m%d}.csv"
        _write_csv(out_dir / rel, COLUMNS, rows)
        all_rows.extend(rows)
        summary_rows.append({"day": str(d), "total_amount": f"{total:.2f}", "order_count": len(rows)})

        run_date = d + timedelta(days=1)
        start = datetime.combine(run_date, time(6, 0, 5))
        end = start + timedelta(seconds=8)
        dash_t = end + timedelta(minutes=5)
        run_id = f"run-{run_date:%Y%m%d}"
        size_b = (out_dir / rel).stat().st_size

        log_lines.extend(
            [
                f"{start:%Y-%m-%dT%H:%M:%S} INFO run start run_id={run_id} schedule='0 6 * * *'",
                f"{(start + timedelta(seconds=1)):%Y-%m-%dT%H:%M:%S} INFO extract synced gs://acme-sales-drop/daily/sales_{d:%Y%m%d}.csv to data/incoming/sales.csv (object updated 05:31, size={size_b}B)",
                f"{(start + timedelta(seconds=2)):%Y-%m-%dT%H:%M:%S} INFO extract read {len(rows)} rows from data/incoming/sales.csv",
                f"{(start + timedelta(seconds=2)):%Y-%m-%dT%H:%M:%S} INFO validate header check ok columns=4",
                f"{(start + timedelta(seconds=3)):%Y-%m-%dT%H:%M:%S} INFO validate {len(rows)} rows passed validation",
                f"{(start + timedelta(seconds=4)):%Y-%m-%dT%H:%M:%S} INFO enrich verified {len(rows)} emails via email_verify_api (status=200, took 0.9s)",
                f"{(start + timedelta(seconds=5)):%Y-%m-%dT%H:%M:%S} INFO load connected to sales as pipeline_rw via cloudsql-proxy",
                f"{(start + timedelta(seconds=6)):%Y-%m-%dT%H:%M:%S} INFO load wrote {len(rows)} rows to sales_raw",
                f"{(start + timedelta(seconds=7)):%Y-%m-%dT%H:%M:%S} INFO summarize sales_summary updated for day={d} total={total:.2f} orders={len(rows)}",
                f"{end:%Y-%m-%dT%H:%M:%S} INFO run complete status=success duration=8.0s",
            ]
        )
        dash_lines.append(
            f"{dash_t:%Y-%m-%dT%H:%M:%S} INFO dashboard revenue_dashboard refreshed using sales_summary day={d} total={total:.2f}"
        )
        run_records.append(
            {
                "run_id": run_id,
                "pipeline": "daily_sales_ingest",
                "started_at": start.isoformat(),
                "finished_at": end.isoformat(),
                "status": "success",
                "summary_day": str(d),
                "rows_in": len(rows),
                "rows_out": len(rows),
                "duration_seconds": 8.0,
                "error": None,
            }
        )
        metric_rows.append(
            {
                "run_id": run_id,
                "run_date": str(run_date),
                "summary_day": str(d),
                "rows_in": len(rows),
                "rows_out": len(rows),
                "duration_seconds": 8.0,
                "enrich_seconds": 0.9,
                "freshness_minutes": 5.0,
            }
        )

    _write_csv(out_dir / "tables" / "sales_raw.csv", COLUMNS, all_rows)
    _write_csv(out_dir / "tables" / "sales_summary.csv", ["day", "total_amount", "order_count"], summary_rows)
    _write_text(
        out_dir / "tables" / "schema.json",
        json.dumps(
            {
                "tables": {
                    "sales_raw": {
                        "columns": [
                            {"name": "order_id", "type": "TEXT", "nullable": False, "primary_key": True},
                            {"name": "amount", "type": "NUMERIC", "nullable": False, "primary_key": False},
                            {"name": "customer_email", "type": "TEXT", "nullable": True, "primary_key": False},
                            {"name": "created_at", "type": "TIMESTAMP", "nullable": False, "primary_key": False},
                        ]
                    },
                    "sales_summary": {
                        "columns": [
                            {"name": "day", "type": "DATE", "nullable": False, "primary_key": True},
                            {"name": "total_amount", "type": "NUMERIC", "nullable": False, "primary_key": False},
                            {"name": "order_count", "type": "INTEGER", "nullable": False, "primary_key": False},
                        ]
                    },
                }
            },
            indent=2,
        )
        + "\n",
    )

    _write_text(out_dir / "logs" / "pipeline.log", "\n".join(log_lines) + "\n")
    _write_text(out_dir / "logs" / "dashboard.log", "\n".join(dash_lines) + "\n")
    _write_text(out_dir / "runs" / "pipeline_runs.json", json.dumps(run_records, indent=2) + "\n")
    _write_csv(
        out_dir / "metrics" / "run_metrics.csv",
        ["run_id", "run_date", "summary_day", "rows_in", "rows_out", "duration_seconds", "enrich_seconds", "freshness_minutes"],
        metric_rows,
    )

    _write_text(
        out_dir / "config" / "pipeline.yaml",
        "pipeline:\n  name: daily_sales_ingest\ndatabase:\n  host: 127.0.0.1\n  port: 5432\n  name: sales\nenrich:\n  timeout_seconds: 10\nsla:\n  freshness_minutes: 60\n",
    )
    _write_text(
        out_dir / "config" / "connections.env",
        "DB_HOST=127.0.0.1\nDB_PORT=5432\nDB_NAME=sales\nDB_USER=pipeline_rw\n"
        "DB_PASSWORD=Pg-healthy0001-demo\n"
        "EMAIL_VERIFY_API_KEY=ev-test-healthy000000000000\n"
        "ALERT_API_TOKEN=sk-test-healthy000000000000\n",
    )

    commit_hash = _make_git_repo(out_dir / "repo", today)
    _write_text(
        out_dir / "changes" / "change_history.json",
        json.dumps(
            [
                {
                    "change_id": "CHG-0001",
                    "time": f"{today - timedelta(days=10)}T11:00:00",
                    "type": "deploy",
                    "component": "ingest_sales",
                    "actor": "asha.rao",
                    "description": f"Deployed daily_sales_ingest at commit {commit_hash}: Initial pipeline baseline",
                }
            ],
            indent=2,
        )
        + "\n",
    )
    _write_text(
        out_dir / "lineage.json",
        json.dumps(
            {
                "components": [
                    {"id": "source_csv", "type": "file", "criticality": "high"},
                    {"id": "email_verify_api", "type": "api", "external": True},
                    {"id": "ingest_sales", "type": "pipeline_step"},
                    {"id": "cloud_sql_sales", "type": "database"},
                    {"id": "sales_raw", "type": "table"},
                    {"id": "sales_summary", "type": "table", "sla": {"freshness_minutes": 60}},
                    {"id": "revenue_dashboard", "type": "dashboard", "criticality": "high"},
                ],
                "edges": [
                    {"from": "source_csv", "to": "ingest_sales"},
                    {"from": "email_verify_api", "to": "ingest_sales", "type": "service"},
                    {"from": "cloud_sql_sales", "to": "ingest_sales", "type": "service"},
                    {"from": "ingest_sales", "to": "sales_raw"},
                    {"from": "sales_raw", "to": "sales_summary"},
                    {"from": "sales_summary", "to": "revenue_dashboard"},
                ],
            },
            indent=2,
        )
        + "\n",
    )
    _write_text(
        out_dir / "past_incidents" / "INC-2026-041.json",
        json.dumps(
            {
                "incident_id": "INC-2026-041",
                "date": str(today - timedelta(days=25)),
                "signal": "Nightly run failed: database connection refused",
                "failure_domain": "gcp_service",
                "root_cause": "Cloud SQL maintenance restarted the instance.",
                "resolution": "Re-ran after recovery.",
                "synthetic": True,
            },
            indent=2,
        )
        + "\n",
    )
    _write_text(out_dir / "tickets" / "TICKET-101.txt", "TICKET-101\nStatus: resolved\n")
    _write_text(out_dir / "incident.json", "[]\n")

    snap = datetime.combine(today, time(9, 0))
    for p in out_dir.rglob("*"):
        if p.is_file() and ".git" not in p.relative_to(out_dir).parts:
            _touch(p, snap)
    return out_dir
