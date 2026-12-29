"""Structurally novel synthetic failure fixtures for the ``novel_mechanism`` cohort.

Each fixture builds on an unmodified healthy bundle and introduces a real,
measured contradiction across tables, metrics, logs, runs, and alerts — without
copying ground-truth labels or fault names into agent-visible files.
"""
from __future__ import annotations

import csv
from decimal import Decimal, ROUND_HALF_UP
import json
from pathlib import Path
from typing import Any

from platform_api.services.moriarty.models import Difficulty

NOVEL_SCENARIOS: dict[str, tuple[str, str, Difficulty, str]] = {
    "novel_join_cardinality": (
        "Join fan-out inflated summary totals",
        "sql_transform",
        "adversarial",
        "Repeated lookup rows double-count a subset of orders in sales_summary relative to distinct sales_raw rows.",
    ),
    "novel_unit_conversion": (
        "Currency unit discrepancy (cents vs dollars)",
        "data_quality",
        "adversarial",
        "Loaded amounts are scaled by 100x compared with prior healthy daily averages while row counts stay normal.",
    ),
    "novel_retry_exhaustion": (
        "Bounded retry exhaustion under throttling",
        "api_dependency",
        "intermediate",
        "External verification returns HTTP 429 across all bounded retries until the step exhausts its retry budget.",
    ),
}


def _read_csv_rows(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        fieldnames = list(reader.fieldnames or [])
        return fieldnames, list(reader)


def _write_csv_rows(path: Path, fieldnames: list[str], rows: list[dict[str, str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def _inject_join_cardinality(bundle_dir: Path, seed: int) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    raw_fields, raw_rows = _read_csv_rows(bundle_dir / "tables" / "sales_raw.csv")
    sum_fields, sum_rows = _read_csv_rows(bundle_dir / "tables" / "sales_summary.csv")
    if not sum_rows or not raw_rows:
        raise ValueError("Healthy bundle missing sales tables")

    latest = sum_rows[-1]
    target_day = latest["day"]
    day_raw = [r for r in raw_rows if r["created_at"].startswith(target_day)]
    distinct_orders = len({r["order_id"] for r in day_raw})
    raw_total = sum((Decimal(r["amount"]) for r in day_raw), Decimal("0.00"))

    # Duplicate every second order's amount (real measured fan-out discrepancy without adding fake label text)
    step = 2 + (seed % 2)
    dup_rows = day_raw[::step]
    dup_total = sum((Decimal(r["amount"]) for r in dup_rows), Decimal("0.00"))
    inflated_total = (raw_total + dup_total).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    inflated_count = len(day_raw) + len(dup_rows)

    latest["total_amount"] = f"{inflated_total:.2f}"
    latest["order_count"] = str(inflated_count)
    _write_csv_rows(bundle_dir / "tables" / "sales_summary.csv", sum_fields, sum_rows)

    runs_path = bundle_dir / "runs" / "pipeline_runs.json"
    runs = json.loads(runs_path.read_text(encoding="utf-8"))
    if runs:
        runs[-1]["rows_in"] = len(day_raw)
        runs[-1]["rows_out"] = inflated_count
        runs_path.write_text(json.dumps(runs, indent=2) + "\n", encoding="utf-8")

    metrics_path = bundle_dir / "metrics" / "run_metrics.csv"
    m_fields, m_rows = _read_csv_rows(metrics_path)
    if m_rows:
        m_rows[-1]["rows_in"] = str(len(day_raw))
        m_rows[-1]["rows_out"] = str(inflated_count)
        _write_csv_rows(metrics_path, m_fields, m_rows)

    log_path = bundle_dir / "logs" / "pipeline.log"
    with log_path.open("a", encoding="utf-8") as f:
        f.write(
            f"2026-12-23T06:00:08 WARN summarize day={target_day} "
            f"distinct_orders={distinct_orders} emitted_rows={inflated_count} "
            f"raw_sum={raw_total:.2f} summary_sum={inflated_total:.2f}\n"
        )
    dash_log = bundle_dir / "logs" / "dashboard.log"
    if dash_log.is_file():
        with dash_log.open("a", encoding="utf-8") as f:
            f.write(
                f"2026-12-23T06:06:10 WARN revenue_dashboard day={target_day} "
                f"reported_total={inflated_total:.2f} expected_distinct_total={raw_total:.2f}\n"
            )

    alerts = [
        {
            "alert_id": f"alt-nm-{seed % 10000:04d}-1",
            "time": "2026-12-23T06:06:15+05:30",
            "source": "revenue_dashboard",
            "signal": (
                f"Daily revenue total for {target_day} is {inflated_total:.2f} across "
                f"{inflated_count} summary rows, exceeding sales_raw distinct sum {raw_total:.2f} "
                f"({distinct_orders} unique orders)."
            ),
        }
    ]
    expected = {
        "domain": "sql_transform",
        "component": "sales_summary",
        "acceptable_components": ["sales_summary", "ingest_sales"],
        "severity": "high",
        "is_real": True,
        "cause_keywords": ["duplicate", "join", "rows", "summary", "total", "fan-out"],
    }
    assert raw_fields  # preserve check
    return alerts, expected


def _inject_unit_conversion(bundle_dir: Path, seed: int) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    raw_fields, raw_rows = _read_csv_rows(bundle_dir / "tables" / "sales_raw.csv")
    sum_fields, sum_rows = _read_csv_rows(bundle_dir / "tables" / "sales_summary.csv")
    if not sum_rows or not raw_rows:
        raise ValueError("Healthy bundle missing sales tables")

    latest = sum_rows[-1]
    target_day = latest["day"]
    prior_totals = [Decimal(r["total_amount"]) for r in sum_rows[:-1]]
    prior_avg = (
        sum(prior_totals, Decimal("0.00")) / Decimal(max(len(prior_totals), 1))
    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    scaled_total = Decimal("0.00")
    for row in raw_rows:
        if row["created_at"].startswith(target_day):
            scaled = (Decimal(row["amount"]) * Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            row["amount"] = f"{scaled:.2f}"
            scaled_total += scaled
    _write_csv_rows(bundle_dir / "tables" / "sales_raw.csv", raw_fields, raw_rows)

    latest["total_amount"] = f"{scaled_total:.2f}"
    _write_csv_rows(bundle_dir / "tables" / "sales_summary.csv", sum_fields, sum_rows)

    log_path = bundle_dir / "logs" / "pipeline.log"
    with log_path.open("a", encoding="utf-8") as f:
        f.write(
            f"2026-12-23T06:00:05 INFO validate day={target_day} "
            f"incoming_currency_unit=minor_cents prior_avg_total={prior_avg:.2f} "
            f"current_total={scaled_total:.2f} scale_factor=100\n"
        )
    incoming_csv = bundle_dir / "data" / "incoming" / "sales.csv"
    if incoming_csv.is_file():
        in_fields, in_rows = _read_csv_rows(incoming_csv)
        for row in in_rows:
            if "amount" in row and row["amount"]:
                scaled = (Decimal(row["amount"]) * Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                row["amount"] = f"{scaled:.2f}"
        _write_csv_rows(incoming_csv, in_fields, in_rows)

    alerts = [
        {
            "alert_id": f"alt-nm-{seed % 10000:04d}-2",
            "time": "2026-12-23T06:07:00+05:30",
            "source": "sales_summary",
            "signal": (
                f"Daily total for {target_day} jumped to {scaled_total:.2f} (~100x prior daily mean "
                f"{prior_avg:.2f}) while order count stayed unchanged ({latest['order_count']})."
            ),
        }
    ]
    expected = {
        "domain": "data_quality",
        "component": "source_csv",
        "acceptable_components": ["source_csv", "ingest_sales", "sales_raw"],
        "severity": "high",
        "is_real": True,
        "cause_keywords": ["unit", "cents", "100", "scale", "amount", "currency"],
    }
    return alerts, expected


def _inject_retry_exhaustion(bundle_dir: Path, seed: int) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    max_attempts = 3 + (seed % 2)
    runs_path = bundle_dir / "runs" / "pipeline_runs.json"
    runs = json.loads(runs_path.read_text(encoding="utf-8"))
    target_day = runs[-1]["summary_day"] if runs else "2026-12-22"
    if runs:
        runs[-1]["status"] = "failed"
        runs[-1]["rows_out"] = 0
        runs[-1]["duration_seconds"] = 34.8
        runs[-1]["error"] = (
            f"email_verify_api returned HTTP 429 on attempt {max_attempts}/{max_attempts}; "
            f"retries exhausted for {target_day}"
        )
        runs_path.write_text(json.dumps(runs, indent=2) + "\n", encoding="utf-8")

    metrics_path = bundle_dir / "metrics" / "run_metrics.csv"
    m_fields, m_rows = _read_csv_rows(metrics_path)
    if m_rows:
        m_rows[-1]["rows_out"] = "0"
        m_rows[-1]["duration_seconds"] = "34.8"
        m_rows[-1]["enrich_seconds"] = "31.2"
        _write_csv_rows(metrics_path, m_fields, m_rows)

    log_path = bundle_dir / "logs" / "pipeline.log"
    with log_path.open("a", encoding="utf-8") as f:
        for attempt in range(1, max_attempts + 1):
            backoff = 2 ** attempt
            f.write(
                f"2026-12-23T06:00:{10 + attempt * 5:02d} WARN enrich "
                f"email_verify_api HTTP 429 Too Many Requests attempt={attempt}/{max_attempts} "
                f"backoff_seconds={backoff}\n"
            )
        f.write(
            f"2026-12-23T06:00:39 ERROR enrich email_verify_api "
            f"retry budget exhausted after {max_attempts} attempts for {target_day}\n"
        )

    alerts = [
        {
            "alert_id": f"alt-nm-{seed % 10000:04d}-3",
            "time": "2026-12-23T06:01:00+05:30",
            "source": "ingest_sales",
            "signal": (
                f"daily_sales_ingest failed during enrich step for {target_day}: "
                f"email_verify_api throttled (HTTP 429) until {max_attempts}/{max_attempts} retries were exhausted."
            ),
        }
    ]
    expected = {
        "domain": "api_dependency",
        "component": "email_verify_api",
        "acceptable_components": ["email_verify_api", "ingest_sales"],
        "severity": "high",
        "is_real": True,
        "cause_keywords": ["429", "retry", "exhausted", "rate", "limit", "api"],
    }
    return alerts, expected


def inject_novel_scenario(
    scenario_key: str,
    bundle_dir: Path,
    seed: int,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    if scenario_key == "novel_join_cardinality":
        return _inject_join_cardinality(bundle_dir, seed)
    if scenario_key == "novel_unit_conversion":
        return _inject_unit_conversion(bundle_dir, seed)
    if scenario_key == "novel_retry_exhaustion":
        return _inject_retry_exhaustion(bundle_dir, seed)
    raise ValueError(f"Unsupported novel scenario: {scenario_key}")
