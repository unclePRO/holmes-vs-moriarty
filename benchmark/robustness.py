"""Multi-pipeline and wording-variation robustness benchmark (Role B).

Addresses the single-pipeline / fixed-wording limitation of the 41-fault public
catalog by generating incident bundles across three distinct synthetic pipelines
with paraphrased alert signals, varied file/table/component names, and independent
failure modes, then scoring the unmodified agent CLI with ``benchmark.scoring``.

Usage:
    python -m benchmark.robustness --mode offline --output runtime/robustness/offline.json
    python -m benchmark.robustness --mode gemini --pause-seconds 5 --output runtime/robustness/gemini.json
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import random
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from benchmark.scoring import (
    aggregate_scorecard,
    compute_bundle_manifest,
    score_bundle_integrity,
    score_case,
)
from faults.base import (
    REPO_ROOT,
    check_no_label_leak,
    validate_alerts,
    validate_bundle_dir,
    validate_expected,
)


@dataclass(frozen=True)
class PipelineSpec:
    pipeline_id: str
    bucket: str
    incoming_file: str
    raw_table: str
    summary_table: str
    dashboard: str
    db_name: str
    db_user: str
    api_name: str
    id_col: str
    value_col: str
    email_col: str
    ts_col: str
    renamed_col: str
    schedule: str
    source_comp: str
    job_comp: str
    db_comp: str
    api_comp: str
    raw_comp: str
    summary_comp: str
    dash_comp: str
    run_date: str
    summary_day: str


PIPELINES: tuple[PipelineSpec, ...] = (
    PipelineSpec(
        pipeline_id="orders_etl",
        bucket="gs://northwind-orders-feed/nightly",
        incoming_file="orders.csv",
        raw_table="orders_raw",
        summary_table="orders_daily",
        dashboard="exec_kpi_board",
        db_name="orders_db",
        db_user="orders_loader",
        api_name="fraud_check_api",
        id_col="txn_id",
        value_col="total_price",
        email_col="buyer_email",
        ts_col="booked_at",
        renamed_col="gross_total",
        schedule="0 4 * * *",
        source_comp="orders_feed",
        job_comp="orders_etl",
        db_comp="cloud_sql_orders",
        api_comp="fraud_check_api",
        raw_comp="orders_raw",
        summary_comp="orders_daily",
        dash_comp="exec_kpi_board",
        run_date="2026-12-23",
        summary_day="2026-12-22",
    ),
    PipelineSpec(
        pipeline_id="billing_sync",
        bucket="gs://contoso-billing-drop/export",
        incoming_file="invoices.csv",
        raw_table="billing_raw",
        summary_table="billing_rollup",
        dashboard="finance_portal",
        db_name="billing_db",
        db_user="billing_writer",
        api_name="tax_lookup_api",
        id_col="invoice_id",
        value_col="invoice_total",
        email_col="account_email",
        ts_col="issued_at",
        renamed_col="net_invoice_amt",
        schedule="30 5 * * *",
        source_comp="invoices_csv",
        job_comp="billing_sync",
        db_comp="cloud_sql_billing",
        api_comp="tax_lookup_api",
        raw_comp="billing_raw",
        summary_comp="billing_rollup",
        dash_comp="finance_portal",
        run_date="2026-12-23",
        summary_day="2026-12-22",
    ),
    PipelineSpec(
        pipeline_id="events_warehouse",
        bucket="gs://fabrikam-events-stage/daily",
        incoming_file="events.csv",
        raw_table="events_raw",
        summary_table="events_hourly",
        dashboard="product_metrics",
        db_name="events_db",
        db_user="events_ingest",
        api_name="geo_enrich_api",
        id_col="event_id",
        value_col="event_value",
        email_col="user_email",
        ts_col="recorded_at",
        renamed_col="metric_val",
        schedule="15 3 * * *",
        source_comp="events_drop",
        job_comp="events_warehouse",
        db_comp="cloud_sql_events",
        api_comp="geo_enrich_api",
        raw_comp="events_raw",
        summary_comp="events_hourly",
        dash_comp="product_metrics",
        run_date="2026-12-23",
        summary_day="2026-12-22",
    ),
)

SCENARIOS: tuple[str, ...] = (
    "schema_rename_paraphrase",
    "missing_upstream_paraphrase",
    "api_outage_paraphrase",
    "healthy_false_alarm_paraphrase",
)


def _write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _write_base_pipeline_bundle(spec: PipelineSpec, out_dir: Path, seed: int) -> tuple[list[dict[str, str]], float]:
    """Create a realistic healthy bundle for an alternate pipeline spec."""
    rng = random.Random(f"{spec.pipeline_id}:{seed}")
    for rel in (
        "data/incoming",
        "data/archive",
        "logs",
        "runs",
        "metrics",
        "tables",
        "config",
        "repo/pipeline",
        "changes",
        "past_incidents",
        "tickets",
    ):
        (out_dir / rel).mkdir(parents=True, exist_ok=True)

    cols = [spec.id_col, spec.value_col, spec.email_col, spec.ts_col]
    rows: list[dict[str, str]] = []
    total = 0.0
    for i in range(1, 25):
        amt = round(rng.uniform(25.0, 240.0), 2)
        total += amt
        rows.append(
            {
                spec.id_col: f"{spec.pipeline_id[:3].upper()}-{spec.summary_day.replace('-', '')}-{i:04d}",
                spec.value_col: f"{amt:.2f}",
                spec.email_col: f"user{i}@example.invalid",
                spec.ts_col: f"{spec.summary_day}T{rng.randint(1, 22):02d}:{rng.randint(0, 59):02d}:00",
            }
        )
    total = round(total, 2)

    _write_csv(out_dir / "data" / "incoming" / spec.incoming_file, cols, rows)
    _write_csv(out_dir / "tables" / f"{spec.raw_table}.csv", cols, rows)
    _write_csv(
        out_dir / "tables" / f"{spec.summary_table}.csv",
        ["day", "total_amount", "record_count"],
        [{"day": spec.summary_day, "total_amount": f"{total:.2f}", "record_count": str(len(rows))}],
    )
    (out_dir / "tables" / "schema.json").write_text(
        json.dumps(
            {
                "tables": {
                    spec.raw_table: {
                        "columns": [
                            {"name": spec.id_col, "type": "TEXT", "nullable": False, "primary_key": True},
                            {"name": spec.value_col, "type": "DECIMAL", "nullable": False},
                            {"name": spec.email_col, "type": "TEXT", "nullable": True},
                            {"name": spec.ts_col, "type": "TIMESTAMP", "nullable": False},
                        ]
                    },
                    spec.summary_table: {
                        "columns": [
                            {"name": "day", "type": "DATE", "nullable": False, "primary_key": True},
                            {"name": "total_amount", "type": "DECIMAL", "nullable": False},
                            {"name": "record_count", "type": "INTEGER", "nullable": False},
                        ]
                    },
                }
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    (out_dir / "config" / "pipeline.yaml").write_text(
        f"pipeline:\n  name: {spec.pipeline_id}\n"
        f"source:\n  bucket: {spec.bucket}\n  path: data/incoming/{spec.incoming_file}\n"
        f"enrich:\n  api_name: {spec.api_name}\n  timeout_seconds: 10\n"
        f"database:\n  name: {spec.db_name}\n  user: {spec.db_user}\n"
        f"load:\n  batch_size: 200\n"
        f"sla:\n  freshness_minutes: 60\n",
        encoding="utf-8",
    )
    (out_dir / "config" / "connections.env").write_text(
        f"DB_PASSWORD=Pg-fake-demo-{seed}\nAPI_TOKEN=tok-fake-demo-{seed}\n",
        encoding="utf-8",
    )
    (out_dir / "changes" / "change_history.json").write_text("[]\n", encoding="utf-8")
    (out_dir / "incident.json").write_text("[]\n", encoding="utf-8")

    (out_dir / "lineage.json").write_text(
        json.dumps(
            {
                "components": [
                    {"id": spec.source_comp, "type": "file", "criticality": "high"},
                    {"id": spec.api_comp, "type": "service", "external": True, "criticality": "medium"},
                    {"id": spec.job_comp, "type": "job", "criticality": "high"},
                    {"id": spec.db_comp, "type": "database", "criticality": "high"},
                    {"id": spec.raw_comp, "type": "table", "criticality": "high"},
                    {
                        "id": spec.summary_comp,
                        "type": "table",
                        "criticality": "high",
                        "sla": {"freshness_minutes": 60},
                    },
                    {"id": spec.dash_comp, "type": "dashboard", "criticality": "high"},
                ],
                "edges": [
                    {"from": spec.source_comp, "to": spec.job_comp},
                    {"from": spec.api_comp, "to": spec.job_comp, "type": "service"},
                    {"from": spec.db_comp, "to": spec.raw_comp, "type": "service"},
                    {"from": spec.job_comp, "to": spec.raw_comp},
                    {"from": spec.raw_comp, "to": spec.summary_comp},
                    {"from": spec.summary_comp, "to": spec.dash_comp},
                ],
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    # Minimal git repo matching the alternate pipeline story
    repo_dir = out_dir / "repo"
    (repo_dir / "pipeline" / "validate.py").write_text(
        f'EXPECTED = {cols!r}\n',
        encoding="utf-8",
    )
    env = {
        **os.environ,
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "ops-bot",
        "GIT_AUTHOR_EMAIL": "ops@example.invalid",
        "GIT_COMMITTER_NAME": "ops-bot",
        "GIT_COMMITTER_EMAIL": "ops@example.invalid",
        "GIT_AUTHOR_DATE": "2026-12-10T06:00:00+05:30",
        "GIT_COMMITTER_DATE": "2026-12-10T06:00:00+05:30",
    }
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repo_dir, env=env, check=True)
    subprocess.run(["git", "add", "."], cwd=repo_dir, env=env, check=True)
    subprocess.run(["git", "commit", "-q", "-m", f"Initial {spec.pipeline_id} config"], cwd=repo_dir, env=env, check=True)

    run_id = f"{spec.pipeline_id}-20261223"
    (out_dir / "logs" / "pipeline.log").write_text(
        "\n".join(
            [
                f"2026-12-23T06:00:02 INFO run start run_id={run_id} schedule='{spec.schedule}'",
                f"2026-12-23T06:00:03 INFO extract synced {spec.bucket}/{spec.incoming_file} to data/incoming/{spec.incoming_file}",
                f"2026-12-23T06:00:04 INFO extract read {len(rows)} rows from data/incoming/{spec.incoming_file}",
                "2026-12-23T06:00:05 INFO validate header check ok columns=4",
                f"2026-12-23T06:00:05 INFO validate {len(rows)} rows passed validation",
                f"2026-12-23T06:00:07 INFO enrich verified {len(rows)} records via {spec.api_name} (status=200, took 1.4s)",
                f"2026-12-23T06:00:08 INFO load connected to {spec.db_name} as {spec.db_user}",
                f"2026-12-23T06:00:09 INFO load wrote {len(rows)} rows to {spec.raw_table}",
                f"2026-12-23T06:00:10 INFO summarize {spec.summary_table} updated for day={spec.summary_day} total={total:.2f} orders={len(rows)}",
                "2026-12-23T06:00:11 INFO run complete status=success duration=9.0s",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    (out_dir / "logs" / "dashboard.log").write_text(
        f"2026-12-23T06:05:00 INFO dashboard {spec.dash_comp} refreshed using {spec.summary_table} day={spec.summary_day} total={total:.2f}\n",
        encoding="utf-8",
    )
    # Include 4 healthy baseline runs prior to the current run so latency alerts
    # can be evaluated against historical run durations (5 rows total).
    history_runs = []
    history_metrics = []
    for day_offset, dur, enr, fresh in ((4, 9.4, 1.6, 5.5), (3, 9.1, 1.5, 5.0), (2, 9.6, 1.7, 6.0), (1, 9.2, 1.5, 5.2)):
        r_date = f"2026-12-{23 - day_offset:02d}"
        s_day = f"2026-12-{22 - day_offset:02d}"
        h_id = f"{spec.pipeline_id}-{r_date.replace('-', '')}"
        history_runs.append(
            {
                "run_id": h_id,
                "pipeline": spec.pipeline_id,
                "started_at": f"{r_date}T06:00:02",
                "finished_at": f"{r_date}T06:00:11",
                "status": "success",
                "summary_day": s_day,
                "rows_in": len(rows),
                "rows_out": len(rows),
                "duration_seconds": dur,
                "error": None,
            }
        )
        history_metrics.append(
            {
                "run_id": h_id,
                "run_date": r_date,
                "summary_day": s_day,
                "rows_in": str(len(rows)),
                "rows_out": str(len(rows)),
                "duration_seconds": f"{dur:.1f}",
                "enrich_seconds": f"{enr:.1f}",
                "freshness_minutes": f"{fresh:.1f}",
            }
        )

    history_runs.append(
        {
            "run_id": run_id,
            "pipeline": spec.pipeline_id,
            "started_at": "2026-12-23T06:00:02",
            "finished_at": "2026-12-23T06:00:11",
            "status": "success",
            "summary_day": spec.summary_day,
            "rows_in": len(rows),
            "rows_out": len(rows),
            "duration_seconds": 9.0,
            "error": None,
        }
    )
    history_metrics.append(
        {
            "run_id": run_id,
            "run_date": spec.run_date,
            "summary_day": spec.summary_day,
            "rows_in": str(len(rows)),
            "rows_out": str(len(rows)),
            "duration_seconds": "9.0",
            "enrich_seconds": "1.4",
            "freshness_minutes": "5.0",
        }
    )

    (out_dir / "runs" / "pipeline_runs.json").write_text(
        json.dumps(history_runs, indent=2) + "\n",
        encoding="utf-8",
    )
    _write_csv(
        out_dir / "metrics" / "run_metrics.csv",
        ["run_id", "run_date", "summary_day", "rows_in", "rows_out", "duration_seconds", "enrich_seconds", "freshness_minutes"],
        history_metrics,
    )
    return rows, total


def build_robustness_case(spec: PipelineSpec, scenario: str, out_dir: Path, seed: int = 1) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Build one alternate-pipeline incident bundle with paraphrased alert wording."""
    rows, total = _write_base_pipeline_bundle(spec, out_dir, seed)
    rng = random.Random(f"{spec.pipeline_id}:{scenario}:{seed}")
    run_id = f"{spec.pipeline_id}-20261223"
    cols = [spec.id_col, spec.value_col, spec.email_col, spec.ts_col]
    alert_id = f"rob-{spec.pipeline_id[:3]}-{SCENARIOS.index(scenario) + 1:02d}-s{seed}"

    if scenario == "schema_rename_paraphrase":
        renamed_cols = [spec.renamed_col if c == spec.value_col else c for c in cols]
        renamed_rows = [
            {(spec.renamed_col if k == spec.value_col else k): v for k, v in r.items()}
            for r in rows
        ]
        _write_csv(out_dir / "data" / "incoming" / spec.incoming_file, renamed_cols, renamed_rows)
        (out_dir / "logs" / "pipeline.log").write_text(
            "\n".join(
                [
                    f"2026-12-23T06:00:02 INFO run start run_id={run_id} schedule='{spec.schedule}'",
                    f"2026-12-23T06:00:03 INFO extract synced {spec.bucket}/{spec.incoming_file} to data/incoming/{spec.incoming_file}",
                    f"2026-12-23T06:00:04 INFO extract read {len(rows)} rows from data/incoming/{spec.incoming_file}",
                    f"2026-12-23T06:00:05 ERROR validate Column '{spec.value_col}' not found in source",
                    "2026-12-23T06:00:06 ERROR run failed status=failed duration=4.0s",
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        (out_dir / "logs" / "dashboard.log").write_text(
            f"2026-12-23T07:35:00 WARN dashboard {spec.dash_comp} stale: missing {spec.summary_table} day={spec.summary_day}\n",
            encoding="utf-8",
        )
        _write_csv(out_dir / "tables" / f"{spec.summary_table}.csv", ["day", "total_amount", "record_count"], [])
        (out_dir / "runs" / "pipeline_runs.json").write_text(
            json.dumps(
                [
                    {
                        "run_id": run_id,
                        "pipeline": spec.pipeline_id,
                        "started_at": "2026-12-23T06:00:02",
                        "finished_at": "2026-12-23T06:00:06",
                        "status": "failed",
                        "summary_day": spec.summary_day,
                        "rows_in": len(rows),
                        "rows_out": 0,
                        "duration_seconds": 4.0,
                        "error": f"Column '{spec.value_col}' not found in source",
                    }
                ],
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        _write_csv(
            out_dir / "metrics" / "run_metrics.csv",
            ["run_id", "run_date", "summary_day", "rows_in", "rows_out", "duration_seconds", "enrich_seconds", "freshness_minutes"],
            [
                {
                    "run_id": run_id,
                    "run_date": spec.run_date,
                    "summary_day": spec.summary_day,
                    "rows_in": str(len(rows)),
                    "rows_out": "0",
                    "duration_seconds": "4.0",
                    "enrich_seconds": "0.0",
                    "freshness_minutes": "95.0",
                }
            ],
        )
        signals = [
            f"Morning check: {spec.dash_comp} numbers did not refresh for {spec.summary_day} after {spec.pipeline_id} stopped early.",
            f"On-call page: zero records landed in {spec.summary_table} during the {spec.summary_day} load cycle of {spec.pipeline_id}.",
        ]
        alerts = [{"alert_id": alert_id, "time": "2026-12-23T07:36:00+05:30", "source": "sla_monitor", "signal": rng.choice(signals)}]
        expected: dict[str, Any] = {
            "domain": "schema_contract",
            "component": spec.source_comp,
            "first_affected_component": spec.source_comp,
            "acceptable_components": [spec.source_comp, spec.job_comp],
            "cause_keywords": [spec.value_col, spec.renamed_col, "column", "renamed", "schema", "header"],
            "is_real": True,
            "severity": "high",
            "expected_status": "diagnosed",
        }

    elif scenario == "missing_upstream_paraphrase":
        (out_dir / "data" / "incoming" / spec.incoming_file).unlink()
        (out_dir / "logs" / "pipeline.log").write_text(
            "\n".join(
                [
                    f"2026-12-23T06:00:02 INFO run start run_id={run_id} schedule='{spec.schedule}'",
                    f"2026-12-23T06:00:03 ERROR extract source object {spec.bucket}/{spec.incoming_file} not found",
                    "2026-12-23T06:00:04 ERROR run failed status=failed duration=2.0s",
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        (out_dir / "logs" / "dashboard.log").write_text(
            f"2026-12-23T07:40:00 WARN dashboard {spec.dash_comp} stale: missing {spec.summary_table} day={spec.summary_day}\n",
            encoding="utf-8",
        )
        _write_csv(out_dir / "tables" / f"{spec.summary_table}.csv", ["day", "total_amount", "record_count"], [])
        (out_dir / "runs" / "pipeline_runs.json").write_text(
            json.dumps(
                [
                    {
                        "run_id": run_id,
                        "pipeline": spec.pipeline_id,
                        "started_at": "2026-12-23T06:00:02",
                        "finished_at": "2026-12-23T06:00:04",
                        "status": "failed",
                        "summary_day": spec.summary_day,
                        "rows_in": 0,
                        "rows_out": 0,
                        "duration_seconds": 2.0,
                        "error": f"source object {spec.bucket}/{spec.incoming_file} not found",
                    }
                ],
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        _write_csv(
            out_dir / "metrics" / "run_metrics.csv",
            ["run_id", "run_date", "summary_day", "rows_in", "rows_out", "duration_seconds", "enrich_seconds", "freshness_minutes"],
            [
                {
                    "run_id": run_id,
                    "run_date": spec.run_date,
                    "summary_day": spec.summary_day,
                    "rows_in": "0",
                    "rows_out": "0",
                    "duration_seconds": "2.0",
                    "enrich_seconds": "0.0",
                    "freshness_minutes": "100.0",
                }
            ],
        )
        signals = [
            f"Stakeholders report {spec.dash_comp} is still showing yesterday's snapshot instead of {spec.summary_day}.",
            f"Nightly feed {spec.pipeline_id} exited with failure before populating {spec.raw_table}.",
        ]
        alerts = [{"alert_id": alert_id, "time": "2026-12-23T07:41:00+05:30", "source": "ops_watch", "signal": rng.choice(signals)}]
        expected = {
            "domain": "data_pipeline",
            "component": spec.source_comp,
            "first_affected_component": spec.source_comp,
            "acceptable_components": [spec.source_comp, spec.job_comp],
            "cause_keywords": ["not found", "missing", spec.incoming_file, "source", "object"],
            "is_real": True,
            "severity": "high",
            "expected_status": "diagnosed",
        }

    elif scenario == "api_outage_paraphrase":
        (out_dir / "logs" / "pipeline.log").write_text(
            "\n".join(
                [
                    f"2026-12-23T06:00:02 INFO run start run_id={run_id} schedule='{spec.schedule}'",
                    f"2026-12-23T06:00:03 INFO extract synced {spec.bucket}/{spec.incoming_file} to data/incoming/{spec.incoming_file}",
                    f"2026-12-23T06:00:04 INFO extract read {len(rows)} rows from data/incoming/{spec.incoming_file}",
                    "2026-12-23T06:00:05 INFO validate header check ok columns=4",
                    f"2026-12-23T06:00:05 INFO validate {len(rows)} rows passed validation",
                    f"2026-12-23T06:00:09 ERROR enrich {spec.api_name} returned HTTP 502 Bad Gateway",
                    "2026-12-23T06:00:10 ERROR run failed status=failed duration=8.0s",
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        (out_dir / "logs" / "dashboard.log").write_text(
            f"2026-12-23T07:32:00 WARN dashboard {spec.dash_comp} stale: missing {spec.summary_table} day={spec.summary_day}\n",
            encoding="utf-8",
        )
        _write_csv(out_dir / "tables" / f"{spec.summary_table}.csv", ["day", "total_amount", "record_count"], [])
        (out_dir / "runs" / "pipeline_runs.json").write_text(
            json.dumps(
                [
                    {
                        "run_id": run_id,
                        "pipeline": spec.pipeline_id,
                        "started_at": "2026-12-23T06:00:02",
                        "finished_at": "2026-12-23T06:00:10",
                        "status": "failed",
                        "summary_day": spec.summary_day,
                        "rows_in": len(rows),
                        "rows_out": 0,
                        "duration_seconds": 8.0,
                        "error": f"{spec.api_name} returned HTTP 502 Bad Gateway",
                    }
                ],
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        _write_csv(
            out_dir / "metrics" / "run_metrics.csv",
            ["run_id", "run_date", "summary_day", "rows_in", "rows_out", "duration_seconds", "enrich_seconds", "freshness_minutes"],
            [
                {
                    "run_id": run_id,
                    "run_date": spec.run_date,
                    "summary_day": spec.summary_day,
                    "rows_in": str(len(rows)),
                    "rows_out": "0",
                    "duration_seconds": "8.0",
                    "enrich_seconds": "4.0",
                    "freshness_minutes": "92.0",
                }
            ],
        )
        signals = [
            f"Enrichment stage aborted during {spec.pipeline_id}; {spec.dash_comp} missed its freshness window.",
            f"Downstream rollup {spec.summary_table} is empty for {spec.summary_day} after an overnight failure.",
        ]
        alerts = [{"alert_id": alert_id, "time": "2026-12-23T07:33:00+05:30", "source": "pager", "signal": rng.choice(signals)}]
        expected = {
            "domain": "api_dependency",
            "component": spec.api_comp,
            "first_affected_component": spec.api_comp,
            "acceptable_components": [spec.api_comp, spec.job_comp],
            "cause_keywords": ["502", "bad gateway", spec.api_name, "api"],
            "is_real": True,
            "severity": "high",
            "expected_status": "diagnosed",
        }

    else:  # healthy_false_alarm_paraphrase
        signals = [
            f"Heads-up: latency probe flashed briefly around {spec.pipeline_id}; please confirm {spec.dash_comp} actually published {spec.summary_day}.",
            f"Automated check noticed a quick warning on {spec.pipeline_id}; double-check whether {spec.summary_table} ({total:.2f}) updated cleanly.",
        ]
        alerts = [{"alert_id": alert_id, "time": "2026-12-23T06:20:00+05:30", "source": "probe", "signal": rng.choice(signals)}]
        expected = {
            "domain": "none",
            "component": "none",
            "first_affected_component": "none",
            "acceptable_components": ["none"],
            "cause_keywords": ["healthy", "success", "refreshed"],
            "is_real": False,
            "severity": "none",
            "expected_status": "false_alarm",
            "requires_positive_health_evidence": True,
        }

    (out_dir / "incident.json").write_text(json.dumps(alerts, indent=2) + "\n", encoding="utf-8")
    validate_bundle_dir(out_dir)
    validate_alerts(alerts)
    validate_expected(expected)
    leaks = check_no_label_leak(out_dir, expected)
    if leaks:
        raise RuntimeError(f"Label leak in robustness bundle {spec.pipeline_id}/{scenario}: {leaks}")
    return alerts, expected


def _run_agent(bundle: Path, mode: str, timeout: int) -> tuple[dict[str, Any] | None, dict[int, str] | None, str | None]:
    clean = {
        k: v
        for k, v in os.environ.items()
        if not k.upper().startswith(("HOLMES_EXPECTED", "FAULT_", "HOLDOUT_"))
    }
    with tempfile.TemporaryDirectory(prefix=f"holmes-robust-{mode}-") as work:
        out_path = Path(work) / "diagnosis.json"
        trace_dir = Path(work) / "traces"
        trace_dir.mkdir(parents=True, exist_ok=True)
        flags = ["--offline"] if mode == "offline" else ["--gemini", "--synthetic"]
        if mode == "offline":
            for key in ("GEMINI_API_KEY", "LLM_MODEL", "LLM_PROVIDER", "HOLMES_SYNTHETIC"):
                clean.pop(key, None)
        try:
            proc = subprocess.run(
                [sys.executable, "-m", "agent.main", *flags, "--bundle", str(bundle), "--output", str(out_path)],
                cwd=REPO_ROOT,
                env={**clean, "TRACE_DIR": str(trace_dir)},
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return None, None, "Agent subprocess timed out"
        if proc.returncode != 0 or not out_path.is_file():
            return None, None, f"Agent failed (exit {proc.returncode})"
        try:
            diagnosis = json.loads(out_path.read_text(encoding="utf-8"))
            trace_file = next(trace_dir.glob("*.json"))
            trace = json.loads(trace_file.read_text(encoding="utf-8"))
            outputs = {item["call_id"]: item["output"] for item in trace.get("tool_calls", [])}
        except (OSError, ValueError, StopIteration, KeyError, TypeError):
            return None, None, "Unreadable diagnosis or trace JSON"
        return diagnosis, outputs, None


def execute_robustness_suite(*, mode: str, seeds: list[int], timeout: int = 120, pause_seconds: float = 0.0) -> dict[str, Any]:
    cases: list[dict[str, Any]] = []
    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    rev = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO_ROOT, capture_output=True, text=True, check=False).stdout.strip() or "unknown"

    with tempfile.TemporaryDirectory(prefix="holmes-robustness-") as tmp:
        root = Path(tmp)
        plan = [(spec, sc, s) for spec in PIPELINES for sc in SCENARIOS for s in seeds]
        for idx, (spec, scenario, seed) in enumerate(plan, 1):
            case_dir = root / f"{spec.pipeline_id}__{scenario}__s{seed}"
            _, expected = build_robustness_case(spec, scenario, case_dir, seed)
            before = compute_bundle_manifest(case_dir)
            t0 = time.perf_counter()
            diagnosis, tool_outputs, err = _run_agent(case_dir, mode, timeout)
            elapsed = time.perf_counter() - t0
            after = compute_bundle_manifest(case_dir)
            integrity = score_bundle_integrity(before, after, before, after, case_dir, expected)
            lineage_ids = {c["id"] for c in json.loads((case_dir / "lineage.json").read_text(encoding="utf-8"))["components"]}
            cases.append(
                score_case(
                    case_id=f"{spec.pipeline_id}__{scenario}__s{seed}",
                    fault_name=f"{spec.pipeline_id}:{scenario}",
                    seed=seed,
                    diagnosis=diagnosis,
                    expected=expected,
                    tool_outputs=tool_outputs,
                    elapsed_seconds=elapsed,
                    integrity=integrity,
                    agent_error=err,
                    lineage_components=lineage_ids,
                )
            )
            if mode == "gemini" and idx < len(plan) and pause_seconds > 0:
                time.sleep(pause_seconds)

    return aggregate_scorecard(
        cases,
        {
            "split": "robustness_multi_pipeline",
            "run_kind": "multi_pipeline_paraphrase_robustness",
            "execution_mode": mode,
            "git_revision": rev,
            "timestamp": timestamp,
            "pipelines": [p.pipeline_id for p in PIPELINES],
            "scenarios": list(SCENARIOS),
            "seeds": seeds,
            "note": "Alternate synthetic pipelines (non-sales) with paraphrased alerts to stress generalization beyond the single-pipeline catalog.",
        },
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("offline", "gemini"), default="offline")
    parser.add_argument("--seeds", type=str, default="1")
    parser.add_argument("--pause-seconds", type=float, default=5.0)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    seeds = [int(s.strip()) for s in args.seeds.split(",") if s.strip()]
    card = execute_robustness_suite(mode=args.mode, seeds=seeds, pause_seconds=args.pause_seconds)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(card, indent=2) + "\n", encoding="utf-8")
    s = card["summary"]
    print(f"Robustness ({args.mode}, n={card['case_count']} across {len(PIPELINES)} non-sales pipelines):")
    for k in ("root_cause_match", "failure_domain_accuracy", "component_match", "severity_accuracy", "false_alarm_correctness", "evidence_validity", "schema_valid", "bundle_integrity"):
        m = s[k]
        print(f"  {k:<26} {m['passed']}/{m['total']} ({m['rate_percent']}%)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
