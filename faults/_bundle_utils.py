"""Shared bundle inspection and mutation helpers for fault injectors (Role B).

Supports both the minimal shared contract layout (``contracts/bundle_layout.md``)
and the richer generator layout documented in ``bundle_gen/BUNDLE_FORMAT.md``
(Role A), without depending on any Role A internal module or ``.bundle_marker.json``.
"""
from __future__ import annotations

import csv
import json
import os
import subprocess
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

from faults.base import FaultInjectionError, validate_alerts

IST = timezone(timedelta(hours=5, minutes=30))
DEFAULT_TODAY = date(2026, 12, 23)


@dataclass
class RunContext:
    """Metadata describing the latest nightly pipeline run in a bundle."""

    run_id: str
    run_date: date
    summary_day: date
    started_at: datetime
    finished_at: datetime
    dash_time: datetime
    rows_in: int
    total_amount: Decimal
    expected_columns: list[str]
    source_rel: str
    bucket: str = "gs://acme-sales-drop/daily"
    db_name: str = "sales"
    db_user: str = "pipeline_rw"


def money(value: Decimal | float | str) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def fmt_ts(dt: datetime) -> str:
    """Format naive IST timestamp matching bundle log grammar."""
    return dt.strftime("%Y-%m-%dT%H:%M:%S")


def touch_ist(path: Path, when: datetime) -> None:
    """Set file modification time to a naive IST datetime."""
    ts = when.replace(tzinfo=IST).timestamp()
    os.utime(path, (ts, ts))


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def write_text(path: Path, content: str, when: datetime | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8", newline="\n")
    if when is not None:
        touch_ist(path, when)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, obj: Any, when: datetime | None = None) -> None:
    write_text(path, json.dumps(obj, indent=2) + "\n", when=when)


def read_csv_rows(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with open(path, "r", newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        fieldnames = list(reader.fieldnames or [])
        rows = list(reader)
    return fieldnames, rows


def write_csv_rows(
    path: Path,
    fieldnames: list[str],
    rows: list[dict[str, Any]],
    when: datetime | None = None,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    if when is not None:
        touch_ist(path, when)


def find_primary_incoming_csv(bundle: Path) -> Path:
    incoming = bundle / "data" / "incoming"
    preferred = incoming / "sales.csv"
    if preferred.is_file():
        return preferred
    csvs = sorted(incoming.glob("*.csv"))
    if csvs:
        return csvs[0]
    raise FaultInjectionError(f"No incoming CSV found under {incoming}")


def get_expected_columns(bundle: Path, table_name: str = "sales_raw") -> list[str]:
    schema_path = bundle / "tables" / "schema.json"
    if schema_path.is_file():
        schema = read_json(schema_path)
        table = schema.get("tables", {}).get(table_name)
        if isinstance(table, dict) and isinstance(table.get("columns"), list):
            cols = [c["name"] for c in table["columns"] if isinstance(c, dict) and "name" in c]
            if cols:
                return cols
    src = find_primary_incoming_csv(bundle)
    fieldnames, _ = read_csv_rows(src)
    if fieldnames:
        return fieldnames
    return ["order_id", "amount", "customer_email", "created_at"]


def get_run_context(bundle: Path) -> RunContext:
    """Extract metadata for the latest run from the bundle (tolerant of minimal bundles)."""
    incoming = find_primary_incoming_csv(bundle)
    source_rel = incoming.relative_to(bundle).as_posix()
    expected_columns = get_expected_columns(bundle)
    _, src_rows = read_csv_rows(incoming)

    run_id = f"run-{DEFAULT_TODAY:%Y%m%d}"
    run_date = DEFAULT_TODAY
    summary_day = DEFAULT_TODAY - timedelta(days=1)
    started_at = datetime.combine(DEFAULT_TODAY, time(6, 0, 5))
    finished_at = started_at + timedelta(seconds=8)
    dash_time = finished_at + timedelta(minutes=5)
    rows_in = len(src_rows)

    runs_path = bundle / "runs" / "pipeline_runs.json"
    if runs_path.is_file():
        runs = read_json(runs_path)
        if isinstance(runs, list) and runs:
            last = runs[-1]
            run_id = str(last.get("run_id", run_id))
            if last.get("started_at"):
                started_at = datetime.fromisoformat(str(last["started_at"]))
                run_date = started_at.date()
            if last.get("finished_at"):
                finished_at = datetime.fromisoformat(str(last["finished_at"]))
            if last.get("summary_day"):
                summary_day = date.fromisoformat(str(last["summary_day"]))
            else:
                summary_day = run_date - timedelta(days=1)
            if isinstance(last.get("rows_in"), int):
                rows_in = last["rows_in"]

    dash_log = bundle / "logs" / "dashboard.log"
    if dash_log.is_file():
        lines = [ln for ln in read_text(dash_log).splitlines() if ln.strip()]
        if lines:
            head = lines[-1].split(" ", 1)[0]
            try:
                dash_time = datetime.fromisoformat(head)
            except ValueError:
                pass

    total_amount = Decimal("0.00")
    summary_path = bundle / "tables" / "sales_summary.csv"
    if summary_path.is_file():
        _, srows = read_csv_rows(summary_path)
        if srows and srows[-1].get("total_amount"):
            total_amount = money(srows[-1]["total_amount"])
    elif src_rows and "amount" in src_rows[0]:
        total_amount = sum((money(r["amount"]) for r in src_rows if r.get("amount")), Decimal("0.00"))

    return RunContext(
        run_id=run_id,
        run_date=run_date,
        summary_day=summary_day,
        started_at=started_at,
        finished_at=finished_at,
        dash_time=dash_time,
        rows_in=rows_in,
        total_amount=total_amount,
        expected_columns=expected_columns,
        source_rel=source_rel,
    )


def replace_latest_pipeline_run_log(
    bundle: Path,
    new_lines: list[str],
    mtime: datetime | None = None,
) -> None:
    """Replace the latest run block in ``logs/pipeline.log`` while keeping prior history."""
    log_path = bundle / "logs" / "pipeline.log"
    existing_lines: list[str] = []
    if log_path.is_file():
        existing_lines = [ln for ln in read_text(log_path).splitlines() if ln.strip()]

    start_idx = None
    for idx in range(len(existing_lines) - 1, -1, -1):
        if " INFO run start " in existing_lines[idx]:
            start_idx = idx
            break

    kept = existing_lines[:start_idx] if start_idx is not None else existing_lines
    updated = kept + new_lines
    write_text(log_path, "\n".join(updated) + "\n", when=mtime)


def replace_latest_dashboard_log(
    bundle: Path,
    new_line: str,
    mtime: datetime | None = None,
) -> None:
    """Replace the last event line in ``logs/dashboard.log``."""
    dash_path = bundle / "logs" / "dashboard.log"
    existing: list[str] = []
    if dash_path.is_file():
        existing = [ln for ln in read_text(dash_path).splitlines() if ln.strip()]
    if existing:
        existing[-1] = new_line
    else:
        existing = [new_line]
    write_text(dash_path, "\n".join(existing) + "\n", when=mtime)


def update_latest_run_and_metrics(
    bundle: Path,
    *,
    status: str,
    rows_in: int,
    rows_out: int,
    duration_seconds: float,
    error: str | None,
    finished_at: datetime,
    freshness_minutes: float | None = None,
    enrich_seconds: float | None = None,
) -> None:
    """Update the last entry of ``runs/pipeline_runs.json`` and ``metrics/run_metrics.csv``."""
    runs_path = bundle / "runs" / "pipeline_runs.json"
    if runs_path.is_file():
        runs = read_json(runs_path)
        if isinstance(runs, list) and runs:
            last = runs[-1]
            last["status"] = status
            last["rows_in"] = rows_in
            last["rows_out"] = rows_out
            last["duration_seconds"] = round(duration_seconds, 1)
            last["error"] = error
            last["finished_at"] = fmt_ts(finished_at)
            write_json(runs_path, runs, when=finished_at)

    metrics_path = bundle / "metrics" / "run_metrics.csv"
    if metrics_path.is_file():
        fieldnames, mrows = read_csv_rows(metrics_path)
        if mrows:
            last_m = mrows[-1]
            if "rows_in" in last_m:
                last_m["rows_in"] = str(rows_in)
            if "rows_out" in last_m:
                last_m["rows_out"] = str(rows_out)
            if "duration_seconds" in last_m:
                last_m["duration_seconds"] = str(round(duration_seconds, 1))
            if enrich_seconds is not None and "enrich_seconds" in last_m:
                last_m["enrich_seconds"] = str(round(enrich_seconds, 1))
            if freshness_minutes is not None and "freshness_minutes" in last_m:
                last_m["freshness_minutes"] = str(round(freshness_minutes, 1))
            write_csv_rows(metrics_path, fieldnames, mrows, when=finished_at)


def remove_day_from_sales_raw(bundle: Path, summary_day: date, mtime: datetime | None = None) -> None:
    """Remove rows belonging to ``summary_day`` from ``tables/sales_raw.csv``."""
    raw_path = bundle / "tables" / "sales_raw.csv"
    if not raw_path.is_file():
        return
    fieldnames, rows = read_csv_rows(raw_path)
    day_prefix = str(summary_day)
    kept = [r for r in rows if not r.get("created_at", "").startswith(day_prefix)]
    write_csv_rows(raw_path, fieldnames, kept, when=mtime)


def update_sales_summary_day(
    bundle: Path,
    summary_day: date,
    total_amount: Decimal | str,
    order_count: int,
    *,
    remove: bool = False,
    mtime: datetime | None = None,
) -> None:
    """Update or remove a day's row in ``tables/sales_summary.csv``."""
    summary_path = bundle / "tables" / "sales_summary.csv"
    if not summary_path.is_file():
        return
    fieldnames, rows = read_csv_rows(summary_path)
    day_str = str(summary_day)
    if remove:
        rows = [r for r in rows if r.get("day") != day_str]
    else:
        updated = False
        for r in rows:
            if r.get("day") == day_str:
                r["total_amount"] = str(money(total_amount))
                r["order_count"] = str(order_count)
                updated = True
                break
        if not updated:
            rows.append(
                {
                    "day": day_str,
                    "total_amount": str(money(total_amount)),
                    "order_count": str(order_count),
                }
            )
    write_csv_rows(summary_path, fieldnames, rows, when=mtime)


def add_change_history_event(
    bundle: Path,
    when: datetime,
    change_type: str,
    component: str,
    actor: str,
    description: str,
) -> None:
    """Append a change event to ``changes/change_history.json`` if the folder/file exists."""
    chg_path = bundle / "changes" / "change_history.json"
    if not chg_path.is_file():
        return
    events = read_json(chg_path)
    if not isinstance(events, list):
        return
    next_num = len(events) + 1
    events.append(
        {
            "change_id": f"CHG-{next_num:04d}",
            "time": fmt_ts(when),
            "type": change_type,
            "component": component,
            "actor": actor,
            "description": description,
        }
    )
    write_json(chg_path, events, when=when)


def write_incident_alerts(bundle: Path, alerts: list[dict[str, Any]], mtime: datetime | None = None) -> None:
    """Validate and write alerts into ``bundle/incident.json``."""
    validate_alerts(alerts)
    write_json(bundle / "incident.json", alerts, when=mtime)


def read_incident_alerts(bundle: Path) -> list[dict[str, Any]]:
    """Read and validate alerts from ``bundle/incident.json``."""
    incident_path = bundle / "incident.json"
    if not incident_path.is_file():
        raise FaultInjectionError(f"Missing incident.json in {bundle}")
    data = read_json(incident_path)
    validate_alerts(data)
    return data


def run_git(repo_dir: Path, args: list[str], extra_env: dict[str, str] | None = None) -> str:
    """Execute a git command inside ``repo_dir`` with isolated config."""
    env = os.environ.copy()
    env.update({"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"})
    if extra_env:
        env.update(extra_env)
    cmd = ["git", "-c", f"safe.directory={repo_dir.as_posix()}", *args]
    proc = subprocess.run(
        cmd,
        cwd=repo_dir,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        raise FaultInjectionError(
            f"git command failed ({' '.join(args)}) in {repo_dir}: {proc.stderr.strip()}"
        )
    return proc.stdout.strip()


def commit_repo_change(
    repo_dir: Path,
    rel_path: str,
    content: str,
    message: str,
    author_name: str,
    author_email: str,
    when: datetime,
) -> str:
    """Write a file in ``repo_dir`` and create a deterministic git commit.

    Returns the short commit hash.
    """
    if not (repo_dir / ".git").exists():
        raise FaultInjectionError(f"Bundle repo is not a git repository: {repo_dir}")

    target = repo_dir / rel_path
    write_text(target, content, when=when)
    run_git(repo_dir, ["add", rel_path])
    git_date = when.replace(tzinfo=IST).isoformat()
    env = {
        "GIT_AUTHOR_NAME": author_name,
        "GIT_AUTHOR_EMAIL": author_email,
        "GIT_AUTHOR_DATE": git_date,
        "GIT_COMMITTER_NAME": author_name,
        "GIT_COMMITTER_EMAIL": author_email,
        "GIT_COMMITTER_DATE": git_date,
    }
    run_git(repo_dir, ["commit", "-m", message], extra_env=env)
    return run_git(repo_dir, ["rev-parse", "--short", "HEAD"])


def get_lineage_components(bundle: Path) -> set[str]:
    """Return component IDs declared in ``lineage.json``."""
    lineage_path = bundle / "lineage.json"
    if not lineage_path.is_file():
        return set()
    data = read_json(lineage_path)
    comps = data.get("components", [])
    return {c["id"] for c in comps if isinstance(c, dict) and "id" in c}
