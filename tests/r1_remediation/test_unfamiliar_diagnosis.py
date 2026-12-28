"""Synthetic signals with vocabulary independent of the practice catalog."""

import json

import pytest

from agent.core.diagnostic_evidence import Reads
from agent.core.layout import Layout
from agent.core.practice_diagnosis import _assess


_ALERT = {"time": "2026-08-17T17:01:00", "signal": "Freight ledger run needs review"}
_START = "2026-08-17T17:00:00"
_FINISH = "2026-08-17T17:00:10"
_LOG = "2026-08-17T17:00:05"


def envelope(call_id, tool, output, **args):
    return {"call_id": call_id, "tool": tool, "output": output, "args": args, "ok": True,
            "flags": [], "truncated": False}


def observe(message="", *, state="failed", stage="validate", level="ERROR", log_at=_LOG,
            run_error=None, quality=None, source=None, history=(), duration=10, rows=64, extra_log=(), extra_reads=None):
    run = {"run_id": "freight-17", "pipeline": "freight_ledger", "status": state,
           "started_at": _START, "finished_at": _FINISH, "duration_seconds": duration,
           "rows_in": 64, "rows_out": rows, "summary_day": "2026-08-16", "error": run_error}
    reads = Reads(runs=envelope(1, "read_runs", json.dumps([*history, run])))
    reads.layout = Layout(source="freight_feed", step="freight_ledger", raw="freight_records",
                          summary="terminal_rollup", input_file="data/incoming/freight.csv")
    if message:
        log = "\n".join((f"{log_at} {level} {stage} {message}", *extra_log))
        reads["pipeline"] = envelope(2, "read_logs", log, file="logs/freight.log")
    if quality:
        reads["quality"] = envelope(3, "read_metrics", json.dumps(quality), name="quality_checks")
    if source:
        reads["schema"] = envelope(4, "check_schema", json.dumps({"freight_records": {"columns": [
            {"name": "route", "type": "TEXT"}, {"name": "axles", "type": "INTEGER"},
        ]}}), table="freight_records")
        reads["sample-0"] = envelope(5, "read_file_head", source, path=reads.layout.input_file, n=16)
    reads.update(extra_reads or {})
    return _assess(reads, {}, _ALERT)


def outcome(assessment):
    cause = assessment[10]
    return cause.domain if cause else "inconclusive"


def report(count, run_id="freight-17", status="failed"):
    return {"run_id": run_id, "component": "freight_records",
            "checks": [{"name": "roadworthiness", "status": status, "violation_count": count}]}


@pytest.mark.parametrize(("metrics", "expected"), [
    (report(6), "data_quality"),
    (report(0, status="passed"), "inconclusive"),
    (report(6, run_id="freight-16"), "inconclusive"),
    (report(0), "inconclusive"),
    (None, "inconclusive"),
])
def test_a_measured_quality_checks(metrics, expected):
    result = observe("roadworthiness failed: manifests refer to retired vehicle classes",
                     stage="load", state="success", level="WARN", quality=metrics)
    assert outcome(result) == expected


@pytest.mark.parametrize(("message", "metrics", "expected"), [
    ("Read halted: unexpected EOF inside quoted record", None, "data_pipeline"),
    ("Reading ended early: received 91 bytes, expected 403 bytes", None, "data_pipeline"),
    ("Dock manifest arrived with invalid compression metadata", None, "data_quality"),
    ("roadworthiness failed: readable freight records contain invalid duty categories", report(6), "data_quality"),
    ("Input looked incomplete while cache was warming", None, "inconclusive"),
])
def test_b_delivery_damage_vs_readable_bad_values(message, metrics, expected):
    result = observe(message, stage="extract", run_error=message, quality=metrics)
    assert outcome(result) == expected


@pytest.mark.parametrize(("extra_log", "expected"), [
    (("2026-08-17T17:00:06 ERROR extract Partial transfer of the route manifest",), "inconclusive"),
    (("2026-08-17T17:00:06 ERROR extract Partial transfer of the route manifest",
      "2026-08-17T17:00:07 INFO extract Retry succeeded"), "schema_contract"),
    (("2026-08-17T17:00:20 ERROR extract Partial transfer of the route manifest",), "schema_contract"),
    (("2026-08-17T17:00:06 ERROR validate Dispatch coordinator timed out",), "inconclusive"),
])
def test_rival_mechanism_requires_retrieved_disconfirmation(extra_log, expected):
    message = "Record layout rejected by the field contract"
    result = observe(message, source="axles,route\n4,north", run_error=message, extra_log=extra_log)
    assert outcome(result) == expected


def test_transform_evidence_keeps_an_independent_quality_mechanism():
    result = observe(
        "terminal_rollup and freight_records show 2x fanout",
        stage="summarize", state="success", level="WARN",
        extra_log=("2026-08-17T17:00:04 WARN load Axle eligibility affected 6 records",),
        quality={"table": "freight_records", "status": "failed", "axle_eligibility_count": 6},
        extra_reads={
            "totals": envelope(6, "run_sql", json.dumps([{"day": "2026-08-16", "raw_count": 64,
                                                         "summary_count": 128, "raw_total": 100,
                                                         "summary_total": 200}], indent=2)),
            "diff-0": envelope(7, "git_show", '+JOIN frames ON route_id = matching_id', commit="a" * 40),
        },
    )
    assert outcome(result) == "inconclusive"
    assert {item.domain for item in result[3]} == {"sql_transform", "data_quality"}


@pytest.mark.parametrize(("message", "expected"), [
    ("ParcelParserError: column bay does not exist in handler dispatch.py:27", "app_code"),
    ("DatabaseError: engine rejected expression SQLSTATE 22003", "sql_transform"),
    ("column bay does not exist", "inconclusive"),
])
def test_c_error_origin_during_rollup(message, expected):
    result = observe(message, stage="rollup", run_error=message)
    assert outcome(result) == expected


@pytest.mark.parametrize(("source", "message", "expected"), [
    ("axles,route\n4,north", "Record layout rejected by the field contract", "schema_contract"),
    ("route,axles\nnorth,many", "Record layout rejected by the field contract", "schema_contract"),
    ("route,axles\nnorth,4", "Record layout rejected by the field contract", "inconclusive"),
    ("route,axles\nnorth,many", "Dispatch coordinator timed out", "inconclusive"),
    ("route,axles\nnorth", "Record layout rejected by the field contract", "inconclusive"),
])
def test_d_contract_order_and_types(source, message, expected):
    assert outcome(observe(message, source=source, run_error="Validator could not complete")) == expected


@pytest.mark.parametrize(("skew_time", "same_error", "expected"), [
    ("2026-08-17T17:00:12", True, "data_pipeline"),
    ("2026-08-17T17:00:15", True, "inconclusive"),
    ("2026-08-17T17:00:12", False, "inconclusive"),
])
def test_e_terminal_clock_skew_requires_same_run_error(skew_time, same_error, expected):
    message = "Source file not found for dock manifest"
    result = observe(message, stage="extract", log_at=skew_time,
                     run_error=message if same_error else "Quota exhausted elsewhere")
    assert outcome(result) == expected


def prior_runs():
    return [{"run_id": f"freight-{day}", "pipeline": "freight_ledger", "status": "success",
             "started_at": f"2026-08-{day}T17:00:00", "finished_at": f"2026-08-{day}T17:00:10",
             "duration_seconds": day, "rows_in": 65, "rows_out": 65}
            for day in range(11, 17)]


@pytest.mark.parametrize(("duration", "rows", "current", "observed"), [
    (100, 6, True, True),
    (15, 64, True, False),
    (100, 6, False, False),
])
def test_f_anomalies_are_observations_without_an_independent_mechanism(duration, rows, current, observed):
    history = prior_runs() if current else [{**row, "pipeline": "another_job"} for row in prior_runs()]
    result = observe(state="success", history=history, duration=duration, rows=rows)
    assert outcome(result) == "inconclusive"
    assert bool([item for item in result[-2] if item["kind"].endswith("_baseline")]) is observed


def test_g_hypotheses_have_distinguishing_tests():
    result = observe()
    hypotheses = result[6]
    assert len(hypotheses) >= 2
    assert len({hypothesis["test"] for hypothesis in hypotheses}) == len(hypotheses)
