#!/usr/bin/env python3
"""Healthy incident-bundle generator (Role A).

Usage:
    python -m bundle_gen.make_bundle --seed 1 --out runtime/bundles/healthy

Produces a HEALTHY bundle for the synthetic daily_sales_ingest pipeline:
  - partner drops yesterday's sales CSV into a GCS bucket
  - nightly job at 06:00 IST: sync file, validate header, verify emails via an
    external API, load into Cloud SQL (sales_raw), refresh sales_summary
  - the revenue dashboard reads sales_summary
Same seed gives the same bundle. Faults (Role B) copy a healthy bundle and break the copy.
Labels or expected answers are never written here.

All timestamps are naive ISO-8601 local time in IST (UTC+05:30). File modification
times and git commit times are set to the same IST moments, so evidence agrees.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import random
import shutil
import stat
import subprocess
import sys
from datetime import date, datetime, time, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from bundle_gen import repo_templates as rt

MARKER = ".bundle_marker.json"
COLUMNS = ["order_id", "amount", "customer_email", "created_at"]
DEFAULT_TODAY = "2026-12-23"
IST = timezone(timedelta(hours=5, minutes=30))
BUCKET = "gs://acme-sales-drop/daily"

FIRST_NAMES = ["aarav", "diya", "kabir", "meera", "rohan", "isha", "vikram", "ananya",
               "arjun", "nisha", "rahul", "priya", "sanjay", "tara", "dev", "kavya"]
LAST_NAMES = ["sharma", "iyer", "nair", "reddy", "khan", "patel", "gupta", "menon",
              "das", "joshi", "mehta", "rao", "singh", "bose", "pillai", "verma"]
DOMAINS = ["example.com", "example.org", "mail.example.net"]
AUTHORS = [("Asha Rao", "asha.rao@example.com"), ("Dev Patel", "dev.patel@example.com")]


# ---------------------------------------------------------------- helpers

def money(value: float) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def write_json(path: Path, obj) -> None:
    write_text(path, json.dumps(obj, indent=2) + "\n")


def write_csv(path: Path, fieldnames, rows) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def touch(path: Path, when: datetime) -> None:
    """Set a file's modification time to a naive IST datetime."""
    ts = when.replace(tzinfo=IST).timestamp()
    os.utime(path, (ts, ts))


# ---------------------------------------------------------------- data

def make_orders(rng: random.Random, day: date, n: int):
    seconds = sorted(rng.sample(range(0, 86400), n))
    rows = []
    for i, s in enumerate(seconds, 1):
        ts = datetime.combine(day, time.min) + timedelta(seconds=s)
        first, last = rng.choice(FIRST_NAMES), rng.choice(LAST_NAMES)
        email = f"{first}.{last}{rng.randint(1, 99)}@{rng.choice(DOMAINS)}"
        rows.append({
            "order_id": f"ORD-{day:%Y%m%d}-{i:04d}",
            "amount": str(money(rng.uniform(5, 400))),
            "customer_email": email,
            "created_at": ts.isoformat(),
        })
    return rows


def simulate_run(rng: random.Random, run_date: date, summary_day: date, n: int,
                 total: Decimal, size_bytes: int) -> dict:
    """One healthy nightly run: pipeline log lines, run record, dashboard line, metrics row."""
    start = datetime.combine(run_date, time(6, 0)) + timedelta(seconds=rng.randint(0, 40))
    t = start
    lines = []

    def log(level, step, msg):
        nonlocal t
        t += timedelta(milliseconds=rng.randint(200, 1500))
        lines.append(f"{t:%Y-%m-%dT%H:%M:%S} {level} {step} {msg}")

    run_id = f"run-{run_date:%Y%m%d}"
    log("INFO", "run", f"start run_id={run_id} schedule='0 6 * * *'")

    late = rng.randint(2, 9) if rng.random() < 0.25 else 0
    updated = datetime.combine(run_date, time(5, 30)) + timedelta(minutes=late or rng.randint(0, 1))
    if late:
        log("WARN", "extract", f"source object updated {late} min after expected arrival (05:30)")
    log("INFO", "extract",
        f"synced {BUCKET}/sales_{summary_day:%Y%m%d}.csv to data/incoming/sales.csv "
        f"(object updated {updated:%H:%M}, size={size_bytes}B)")
    sync_time = t
    log("INFO", "extract", f"read {n} rows from data/incoming/sales.csv")
    log("INFO", "validate", f"header check ok columns={len(COLUMNS)}")
    log("INFO", "validate", f"{n} rows passed validation")

    slow = rng.random() < 0.12
    api_secs = round(rng.uniform(3.1, 4.2), 1) if slow else round(rng.uniform(0.3, 1.4), 1)
    if slow:
        log("WARN", "enrich", f"api latency {api_secs}s (threshold 3.0s)")
    log("INFO", "enrich", f"verified {n} emails via email_verify_api (status=200, took {api_secs}s)")

    if rng.random() < 0.15:
        log("WARN", "load", "connection retry 1/3 succeeded")
    log("INFO", "load", "connected to sales as pipeline_rw via cloudsql-proxy")
    if rng.random() < 0.20:
        log("WARN", "load", f"slow insert batch 1 took {rng.uniform(2.0, 3.4):.1f}s (threshold 2.0s)")
    log("INFO", "load", f"wrote {n} rows to sales_raw")
    log("INFO", "summarize", f"sales_summary updated for day={summary_day} total={total} orders={n}")

    end = t + timedelta(milliseconds=rng.randint(200, 800))
    duration = round((end - start).total_seconds(), 1)
    lines.append(f"{end:%Y-%m-%dT%H:%M:%S} INFO run complete status=success duration={duration}s")

    dash_time = end + timedelta(seconds=300 + rng.randint(0, 90))
    dash_line = (f"{dash_time:%Y-%m-%dT%H:%M:%S} INFO dashboard revenue_dashboard refreshed "
                 f"using sales_summary day={summary_day} total={total}")
    return {
        "lines": lines,
        "dash_line": dash_line,
        "sync_time": sync_time,
        "end": end,
        "dash_time": dash_time,
        "record": {
            "run_id": run_id,
            "pipeline": "daily_sales_ingest",
            "started_at": start.isoformat(),
            "finished_at": end.isoformat(),
            "status": "success",
            "summary_day": str(summary_day),
            "rows_in": n,
            "rows_out": n,
            "duration_seconds": duration,
            "error": None,
        },
        "metrics": {
            "run_id": run_id,
            "run_date": str(run_date),
            "summary_day": str(summary_day),
            "rows_in": n,
            "rows_out": n,
            "duration_seconds": duration,
            "enrich_seconds": api_secs,
            "freshness_minutes": round((dash_time - end).total_seconds() / 60, 1),
        },
    }


# ---------------------------------------------------------------- static content

PIPELINE_YAML = """pipeline:
  name: daily_sales_ingest
  schedule: "0 6 * * *"
  timezone: Asia/Kolkata
source:
  type: gcs
  bucket: gs://acme-sales-drop/daily/
  path: data/incoming/sales.csv
  expected_arrival: "05:30"
  expected_columns: [order_id, amount, customer_email, created_at]
  delimiter: ","
enrich:
  api: email_verify_api
  base_url: https://api.emailverify.example/v2
  api_key_env: EMAIL_VERIFY_API_KEY
  timeout_seconds: 10
  max_retries: 3
  rate_limit_per_minute: 120
database:
  type: cloudsql_postgres
  instance: acme-prod:asia-south1:sales-pg
  host: 127.0.0.1
  port: 5432
  name: sales
  user: pipeline_rw
  password_env: DB_PASSWORD
load:
  batch_size: 500
sla:
  freshness_minutes: 60
"""

SCHEMA = {
    "tables": {
        "sales_raw": {"columns": [
            {"name": "order_id", "type": "TEXT", "nullable": False, "primary_key": True},
            {"name": "amount", "type": "NUMERIC", "nullable": False, "primary_key": False},
            {"name": "customer_email", "type": "TEXT", "nullable": True, "primary_key": False},
            {"name": "created_at", "type": "TIMESTAMP", "nullable": False, "primary_key": False},
        ]},
        "sales_summary": {"columns": [
            {"name": "day", "type": "DATE", "nullable": False, "primary_key": True},
            {"name": "total_amount", "type": "NUMERIC", "nullable": False, "primary_key": False},
            {"name": "order_count", "type": "INTEGER", "nullable": False, "primary_key": False},
        ]},
    }
}

LINEAGE = {
    "components": [
        {"id": "source_csv", "type": "file", "location": "gs://acme-sales-drop/daily/", "criticality": "high",
         "description": "Daily sales file delivered by a partner",
         "expected_behavior": "Arrives by 05:30 IST every day; about 45 to 80 rows (3 to 6 KB)",
         "business_impact": "No file means no sales data for that day"},
        {"id": "email_verify_api", "type": "api", "external": True, "criticality": "medium",
         "description": "External API that verifies customer email addresses",
         "expected_behavior": "Answers within 3 seconds; limit 120 requests per minute",
         "business_impact": "The pipeline step fails if the limit is hit after 3 retries; no direct customer impact"},
        {"id": "ingest_sales", "type": "pipeline_step", "criticality": "high",
         "description": "Nightly job daily_sales_ingest (sync, validate, enrich, load, summarize)",
         "expected_behavior": "Starts at 06:00 IST and finishes with status success in about 5 to 15 seconds",
         "business_impact": "If it fails, sales_summary and the dashboard are not refreshed"},
        {"id": "cloud_sql_sales", "type": "database", "platform": "Cloud SQL for PostgreSQL", "criticality": "high",
         "description": "Database instance that holds sales_raw and sales_summary",
         "expected_behavior": "Available at 06:00 IST; an occasional short connection retry is normal",
         "business_impact": "If unreachable, nothing can be loaded and the dashboard keeps old data"},
        {"id": "sales_raw", "type": "table", "criticality": "medium",
         "description": "One row per order, loaded each night",
         "expected_behavior": "order_id is unique; about 45 to 80 new rows per day",
         "business_impact": "Source of every total in sales_summary"},
        {"id": "sales_summary", "type": "table", "criticality": "high", "sla": {"freshness_minutes": 60},
         "description": "Daily totals and order counts read by the dashboard",
         "expected_behavior": "One row per day, updated by the 06:00 run; total equals the sum of sales_raw for that day",
         "business_impact": "Wrong or missing rows show up as wrong revenue figures"},
        {"id": "revenue_dashboard", "type": "dashboard", "criticality": "high",
         "description": "Revenue dashboard read by business users",
         "expected_behavior": "Refreshes about 5 to 7 minutes after the pipeline run ends",
         "business_impact": "Business users see stale or wrong revenue if upstream steps fail"},
    ],
    "edges": [
        {"from": "source_csv", "to": "ingest_sales"},
        {"from": "email_verify_api", "to": "ingest_sales", "type": "service"},
        {"from": "cloud_sql_sales", "to": "ingest_sales", "type": "service"},
        {"from": "ingest_sales", "to": "sales_raw"},
        {"from": "sales_raw", "to": "sales_summary"},
        {"from": "sales_summary", "to": "revenue_dashboard"},
    ],
}


def past_incidents(today: date):
    return [
        {
            "incident_id": "INC-2026-041",
            "date": str(today - timedelta(days=25)),
            "signal": "Nightly run failed: database connection refused",
            "failure_domain": "gcp_service",
            "root_cause": "Cloud SQL maintenance restarted the instance during the nightly run; "
                          "connections were refused for several minutes.",
            "resolution": "Re-ran the pipeline after the instance recovered. The existing 3-attempt "
                          "connection retry covers short blips only. No code change.",
            "synthetic": True,
        },
        {
            "incident_id": "INC-2026-052",
            "date": str(today - timedelta(days=12)),
            "signal": "Nightly run failed: source object not found",
            "failure_domain": "data_pipeline",
            "root_cause": "Partner delivered the daily file about two hours after the expected arrival time.",
            "resolution": "Re-ran the pipeline once the file arrived. Asked the partner to meet the 05:30 delivery time.",
            "synthetic": True,
        },
    ]


def ticket_text(created: date) -> str:
    return (
        "TICKET-101\n"
        "Title: Dashboard refresh feels slow on Mondays\n"
        f"Created: {created}\n"
        "Status: resolved\n"
        "Notes: Monday files are larger after weekend orders. Refresh finishes within the "
        "60 minute target. No action needed.\n"
    )


def change_history(today: date, commits: list) -> tuple[list, datetime, datetime]:
    """Benign deployment / config / infra / permission events (red herrings for the agent)."""
    def at(days_before, hh, mm):
        return datetime.combine(today - timedelta(days=days_before), time(hh, mm))

    events = []
    last_deploy = None
    for c in commits:
        if c["days_before"] == 28:
            when = c["time"] + timedelta(hours=6)
        else:
            when = datetime.combine((c["time"] + timedelta(days=1)).date(), time(11, 0))
        last_deploy = when
        events.append((when, {
            "type": "deploy", "component": "ingest_sales", "actor": c["handle"],
            "description": f"Deployed daily_sales_ingest at commit {c['hash']}: {c['message']}",
        }))
    secret_time = at(21, 15, 30)
    events += [
        (at(25, 6, 2), {
            "type": "infra", "component": "cloud_sql_sales", "actor": "gcp-maintenance",
            "description": "Cloud SQL maintenance window (minor version update); instance restarted at 06:02",
        }),
        (secret_time, {
            "type": "secret", "component": "cloud_sql_sales", "actor": "platform-oncall",
            "description": "Rotated credentials for database user pipeline_rw (secret version 4); "
                           "pipeline configuration updated to the new version",
        }),
        (at(11, 12, 20), {
            "type": "permission", "component": "source_csv", "actor": "platform-oncall",
            "description": "Granted read access on gs://acme-sales-drop/daily/ to service account svc-sales-ingest",
        }),
        (at(6, 16, 45), {
            "type": "config", "component": "email_verify_api", "actor": "asha.rao",
            "description": "Upgraded email_verify_api plan to 120 requests per minute",
        }),
    ]
    events.sort(key=lambda e: e[0])
    out = [{"change_id": f"CHG-{i:04d}", "time": when.isoformat(), **body}
           for i, (when, body) in enumerate(events, 1)]
    return out, secret_time, last_deploy


# ---------------------------------------------------------------- repo

def build_repo(repo: Path, today: date):
    """Create a real git repo with a plausible history. Returns (commits, file_times)."""
    repo.mkdir(parents=True, exist_ok=True)
    # Ignore the user's and the system's git settings so commit hashes match on every machine.
    isolated = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}

    def git(*args, env=None) -> str:
        try:
            res = subprocess.run(
                ["git", "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false",
                 "-c", f"core.hooksPath={os.devnull}", *args],
                cwd=repo, check=True, env={**os.environ, **isolated, **(env or {})},
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            )
        except subprocess.CalledProcessError as e:
            raise SystemExit(f"git {' '.join(args)} failed: {e.stderr.strip()}") from e
        return res.stdout.strip()

    git("init", "-q", "--template=")
    git("symbolic-ref", "HEAD", "refs/heads/main")

    commits, file_times = [], {}
    for days_before, author_idx, message, files in rt.COMMITS:
        when = datetime.combine(today - timedelta(days=days_before), time(10, 0))
        for rel, content in files.items():
            write_text(repo / rel, content)
            file_times[rel] = when
        name, email = AUTHORS[author_idx]
        stamp = f"{when.isoformat()} +0530"
        env = {
            "GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": email, "GIT_AUTHOR_DATE": stamp,
            "GIT_COMMITTER_NAME": name, "GIT_COMMITTER_EMAIL": email, "GIT_COMMITTER_DATE": stamp,
        }
        git("add", "-A")
        git("commit", "-q", "-m", message, env=env)
        commits.append({
            "hash": git("rev-parse", "--short=7", "HEAD"),
            "time": when, "days_before": days_before, "message": message,
            "author": name, "handle": email.split("@")[0],
        })
    return commits, file_times


# ---------------------------------------------------------------- build

def _force_remove_readonly(func, path, _exc) -> None:
    os.chmod(path, stat.S_IWRITE)
    func(path)


def prepare_out(out: Path) -> None:
    if out.exists():
        if (out / MARKER).exists():
            if sys.version_info >= (3, 12):
                shutil.rmtree(out, onexc=_force_remove_readonly)
            else:
                shutil.rmtree(out, onerror=_force_remove_readonly)
        elif any(out.iterdir()):
            raise SystemExit(f"Refusing to overwrite a folder that is not a generated bundle: {out}")
    out.mkdir(parents=True, exist_ok=True)


def build(out: Path, seed: int = 1, days: int = 7, today: date | None = None) -> dict:
    today = today or date.fromisoformat(DEFAULT_TODAY)
    if shutil.which("git") is None:
        raise SystemExit("git is required to build the bundle's repo/ folder")
    prepare_out(out)
    # Marker first: a build that stops halfway can then be rerun over the same folder.
    write_json(out / MARKER, {"generator": "bundle_gen.make_bundle", "seed": seed,
                              "today": str(today), "days": days})
    rng = random.Random(seed)

    # one feed per summary day: today-days .. today-1 (the run on day R processes day R-1)
    summary_days = [today - timedelta(days=k) for k in range(days, 0, -1)]
    feeds = {d: make_orders(rng, d, rng.randint(45, 80)) for d in summary_days}
    totals = {d: sum((Decimal(r["amount"]) for r in rows), Decimal("0.00")) for d, rows in feeds.items()}
    latest = summary_days[-1]

    src_rel = {d: ("data/incoming/sales.csv" if d == latest else f"data/archive/sales_{d:%Y%m%d}.csv")
               for d in summary_days}
    for d in summary_days:
        write_csv(out / src_rel[d], COLUMNS, feeds[d])
    sizes = {d: (out / src_rel[d]).stat().st_size for d in summary_days}

    # tables
    all_rows = [r for d in summary_days for r in feeds[d]]
    write_csv(out / "tables/sales_raw.csv", COLUMNS, all_rows)
    write_csv(out / "tables/sales_summary.csv", ["day", "total_amount", "order_count"],
              [{"day": str(d), "total_amount": str(totals[d]), "order_count": len(feeds[d])} for d in summary_days])
    write_json(out / "tables/schema.json", SCHEMA)

    # runs, logs, metrics
    infos = {d: simulate_run(rng, d + timedelta(days=1), d, len(feeds[d]), totals[d], sizes[d])
             for d in summary_days}
    write_text(out / "logs/pipeline.log", "\n".join(l for d in summary_days for l in infos[d]["lines"]) + "\n")
    write_text(out / "logs/dashboard.log", "\n".join(infos[d]["dash_line"] for d in summary_days) + "\n")
    write_json(out / "runs/pipeline_runs.json", [infos[d]["record"] for d in summary_days])
    write_csv(out / "metrics/run_metrics.csv",
              ["run_id", "run_date", "summary_day", "rows_in", "rows_out", "duration_seconds",
               "enrich_seconds", "freshness_minutes"],
              [infos[d]["metrics"] for d in summary_days])

    # config with FAKE secrets (for masking tests)
    write_text(out / "config/pipeline.yaml", PIPELINE_YAML)
    write_text(out / "config/connections.env", (
        "# Connection settings for daily_sales_ingest (synthetic; fake credentials)\n"
        "DB_HOST=127.0.0.1\n"
        "DB_PORT=5432\n"
        "DB_NAME=sales\n"
        "DB_USER=pipeline_rw\n"
        f"DB_PASSWORD=Pg-{rng.getrandbits(48):012x}-demo\n"
        f"EMAIL_VERIFY_API_KEY=ev-test-{rng.getrandbits(96):024x}\n"
        f"ALERT_API_TOKEN=sk-test-{rng.getrandbits(96):024x}\n"
        f"SLACK_WEBHOOK_URL=https://hooks.slack.example/services/T00000000/B00000000/{rng.getrandbits(80):020x}\n"
    ))

    # repo, change history, lineage, history, tickets, alerts
    commits, repo_times = build_repo(out / "repo", today)
    changes, secret_time, last_deploy = change_history(today, commits)
    write_json(out / "changes/change_history.json", changes)
    write_json(out / "lineage.json", LINEAGE)
    incidents = past_incidents(today)
    for inc in incidents:
        write_json(out / f"past_incidents/{inc['incident_id']}.json", inc)
    write_text(out / "tickets/TICKET-101.txt", ticket_text(today - timedelta(days=3)))
    write_text(out / "incident.json", "[]\n")

    # file modification times (IST) that agree with the logs and history
    snapshot = datetime.combine(today, time(9, 0))
    for p in out.rglob("*"):
        if p.is_file() and ".git" not in p.relative_to(out).parts:
            touch(p, snapshot)
    last = infos[latest]
    for d in summary_days:
        touch(out / src_rel[d], infos[d]["sync_time"])
    touch(out / "logs/pipeline.log", last["end"])
    touch(out / "logs/dashboard.log", last["dash_time"])
    for rel in ["runs/pipeline_runs.json", "metrics/run_metrics.csv", "tables/sales_raw.csv",
                "tables/sales_summary.csv", "tables/schema.json"]:
        touch(out / rel, last["end"])
    touch(out / "config/connections.env", secret_time)
    touch(out / "config/pipeline.yaml", last_deploy)
    touch(out / "lineage.json", datetime.combine(today - timedelta(days=30), time(10, 0)))
    for inc in incidents:
        touch(out / f"past_incidents/{inc['incident_id']}.json",
              datetime.combine(date.fromisoformat(inc["date"]), time(12, 0)))
    touch(out / "tickets/TICKET-101.txt", datetime.combine(today - timedelta(days=3), time(11, 0)))
    for rel, when in repo_times.items():
        touch(out / "repo" / rel, when)

    return {"out": str(out), "seed": seed, "days": days, "orders": len(all_rows),
            "latest_summary_day": str(latest), "latest_total": str(totals[latest])}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Generate a healthy incident bundle")
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--out", default="runtime/bundles/healthy")
    p.add_argument("--days", type=int, default=7, help="number of daily runs to include")
    p.add_argument("--today", default=DEFAULT_TODAY, help="bundle 'now' date (YYYY-MM-DD)")
    a = p.parse_args(argv)
    info = build(Path(a.out), a.seed, a.days, date.fromisoformat(a.today))
    print(f"Bundle written to {info['out']} (seed={info['seed']}, runs={info['days']}, orders={info['orders']})")
    print(f"Latest summary day {info['latest_summary_day']} total={info['latest_total']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
