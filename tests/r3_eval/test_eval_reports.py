"""Tests for unseen evaluation reports, failure bucketing, and blind-output scoring (Role 3)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from benchmark.eval_reports import (
    bucket_summary,
    classify_failure_bucket,
    compute_evaluator_digest,
    render_error_html,
    render_eval_index,
    score_from_outputs,
    strip_holdout_env,
    write_immutable_json,
)
from benchmark.level2_scoring import (
    PRACTICE_EXPECTED_ACTIONS,
    aggregate_level2,
    format_level2_summary,
    score_level2_case,
)
from tests.r3_eval import stubs


def test_strip_holdout_env_removes_label_and_holdout_vars():
    cleaned = strip_holdout_env(
        {
            "PATH": "/usr/bin",
            "HOLMES_EXPECTED_DOMAIN": "sql_transform",
            "FAULT_NAME": "secret_fault",
            "HOLDOUT_LABELS": "/tmp/labels.json",
            "HOLMES_MODE": "offline",
        }
    )
    assert cleaned == {"PATH": "/usr/bin", "HOLMES_MODE": "offline"}


def test_failure_bucketing_distinguishes_missed_clue_from_wrong_attribution():
    expected = {
        "failure_domain": "sql_transform",
        "root_cause_keywords": ["amount", "filter"],
    }

    # Case 1: saw clue, guessed wrong -> wrong_attribution
    wrong_attr = {
        "diagnosis_status": "diagnosed",
        "dimensions": {
            "root_cause_match": {"passed": False},
            "failure_domain_accuracy": {"passed": False},
            "component_match": {"passed": True},
            "false_alarm_correctness": {"passed": True},
        },
    }
    assert (
        classify_failure_bucket(
            wrong_attr,
            expected=expected,
            tool_outputs={1: "diff shows AND amount > 1000 filter added"},
        )
        == "wrong_attribution"
    )

    # Case 2: inconclusive and never saw clue -> missed_clue
    inconc = {
        "diagnosis_status": "inconclusive",
        "dimensions": {
            "root_cause_match": {"passed": False},
            "failure_domain_accuracy": {"passed": False},
            "component_match": {"passed": None},
            "false_alarm_correctness": {"passed": True},
        },
    }
    assert (
        classify_failure_bucket(
            inconc,
            expected=expected,
            tool_outputs={1: "pipeline completed ok"},
        )
        == "missed_clue"
    )

    # Case 3: justified inconclusive -> smart_inconclusive
    smart = {
        "diagnosis_status": "inconclusive",
        "dimensions": {
            "root_cause_match": {"passed": True},
            "failure_domain_accuracy": {"passed": True},
            "component_match": {"passed": None},
            "false_alarm_correctness": {"passed": True},
        },
    }
    assert (
        classify_failure_bucket(
            smart,
            expected={"requires_inconclusive": True},
            tool_outputs={},
        )
        == "smart_inconclusive"
    )

    # Case 4: runner error
    assert classify_failure_bucket({"agent_error": "timeout"}, expected=expected) == "runner_error"

    # Case 5: false alarm error
    fa_err = {
        "diagnosis_status": "false_alarm",
        "dimensions": {
            "root_cause_match": {"passed": False},
            "failure_domain_accuracy": {"passed": False},
            "component_match": {"passed": False},
            "false_alarm_correctness": {"passed": False},
        },
    }
    assert classify_failure_bucket(fa_err, expected=expected) == "false_alarm_error"

    # Case 6: correct
    ok = {
        "diagnosis_status": "diagnosed",
        "dimensions": {
            "root_cause_match": {"passed": True},
            "failure_domain_accuracy": {"passed": True},
            "component_match": {"passed": True},
            "false_alarm_correctness": {"passed": True},
        },
    }
    assert classify_failure_bucket(ok, expected=expected) == "correct"

    summary = bucket_summary(
        [
            {"failure_bucket": "correct"},
            {"failure_bucket": "missed_clue"},
            {"failure_bucket": "wrong_attribution"},
        ]
    )
    assert summary["correct"] == 1
    assert summary["missed_clue"] == 1
    assert summary["wrong_attribution"] == 1


def test_render_error_html_and_index_are_standalone_and_escaped():
    err_html = render_error_html("case_<xss>", "<script>alert(1)</script>")
    assert "<script" not in err_html.lower()
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in err_html
    assert "http://" not in err_html.lower()
    assert "https://" not in err_html.lower()

    scorecard = {
        "git_revision": "abc1234",
        "run_kind": "development",
        "execution_mode": "offline",
        "timestamp": "2026-12-29T00:00:00Z",
        "metrics": {
            "root_cause_match": {"passed": 1, "total": 2},
            "failure_domain_accuracy": {"passed": 1, "total": 2},
        },
    }
    rows = [
        {
            "case_id": "c_01",
            "expected_domain": "sql_transform",
            "diagnosis_status": "diagnosed",
            "diagnosis_domain": "sql_transform",
            "diagnosis_severity": "high",
            "confidence_level": "high",
            "failure_bucket": "correct",
            "dimensions": {"root_cause_match": {"passed": True}},
        },
        {
            "case_id": "c_02",
            "expected_domain": "infra_config",
            "diagnosis_status": "diagnosed",
            "diagnosis_domain": "data_pipeline",
            "diagnosis_severity": "medium",
            "confidence_level": "medium",
            "failure_bucket": "wrong_attribution",
            "dimensions": {"root_cause_match": {"passed": False}},
        },
    ]
    index_html = render_eval_index(scorecard, rows, title="Test <script>bad</script>")
    assert "<script" not in index_html.lower()
    assert "http://" not in index_html.lower()
    assert "https://" not in index_html.lower()
    assert 'href="cases/c_01/report.html"' in index_html
    assert 'href="cases/c_02/report.html"' in index_html


def test_write_immutable_json_refuses_overwrite(tmp_path: Path):
    target = tmp_path / "first_run.json"
    write_immutable_json(target, {"ok": True})
    with pytest.raises(FileExistsError):
        write_immutable_json(target, {"ok": False})
    assert json.loads(target.read_text(encoding="utf-8")) == {"ok": True}


def test_from_outputs_scores_blind_pack_and_protects_first_run(tmp_path: Path):
    outputs_dir = tmp_path / "returned"
    (outputs_dir / "r3_01").mkdir(parents=True)
    (outputs_dir / "r3_02").mkdir(parents=True)

    valid_diag = json.loads(
        Path("traces/samples/practice_10_distracting_evidence/diagnosis.json").read_text(encoding="utf-8")
    )
    valid_trace = json.loads(
        Path("traces/samples/practice_10_distracting_evidence/a1-1.json").read_text(encoding="utf-8")
    )
    (outputs_dir / "r3_01" / "diagnosis.json").write_text(json.dumps(valid_diag), encoding="utf-8")
    (outputs_dir / "r3_01" / "trace.json").write_text(json.dumps(valid_trace), encoding="utf-8")
    # r3_02 intentionally missing diagnosis.json to verify static error card generation

    mapping_path = tmp_path / "mapping.json"
    mapping_path.write_text(
        json.dumps({"blind_to_case": {"r3_01": "dev_case_01", "r3_02": "dev_case_02"}}),
        encoding="utf-8",
    )
    labels_path = tmp_path / "labels.json"
    labels_path.write_text(
        json.dumps(
            {
                "dev_case_01": {
                    "domain": valid_diag["failure_domain"],
                    "component": valid_diag["first_affected_component"],
                    "first_affected_component": valid_diag["first_affected_component"],
                    "acceptable_components": [valid_diag["first_affected_component"]],
                    "severity": valid_diag["severity"],
                    "is_real": True,
                    "root_cause_keywords": ["filter", "amount"],
                    "fault_name": "dev_case_01",
                    "seed": 1,
                },
                "dev_case_02": {
                    "domain": "infra_config",
                    "component": "sales_summary",
                    "first_affected_component": "sales_summary",
                    "acceptable_components": ["sales_summary"],
                    "severity": "high",
                    "is_real": True,
                    "root_cause_keywords": ["config"],
                    "fault_name": "dev_case_02",
                    "seed": 1,
                },
            }
        ),
        encoding="utf-8",
    )

    out_dir = tmp_path / "eval_out"
    res1 = score_from_outputs(
        outputs_dir=outputs_dir,
        mapping_path=mapping_path,
        labels_path=labels_path,
        out_dir=out_dir,
        run_label="devtest",
    )
    assert res1["run_kind"] == "first_run_untouched_devtest"
    assert res1["cases_total"] == 2
    assert res1["failure_buckets"]["runner_error"] == 1
    assert (out_dir / "index.html").is_file()
    assert (out_dir / "cases" / "dev_case_01" / "report.html").is_file()
    assert (out_dir / "cases" / "dev_case_01" / "diagnosis.json").is_file()
    assert (out_dir / "cases" / "dev_case_01" / "trace.json").is_file()
    assert (out_dir / "cases" / "dev_case_02" / "report.html").is_file()
    err_card = (out_dir / "cases" / "dev_case_02" / "report.html").read_text(encoding="utf-8")
    assert "ERROR" in err_card and "<script" not in err_card.lower()

    first_run_file = out_dir / "holdout" / "first_run_devtest.json"
    assert first_run_file.is_file()
    saved_first = json.loads(first_run_file.read_text(encoding="utf-8"))
    assert saved_first["evaluator_digest"] == compute_evaluator_digest()

    # Second run MUST be classified as regression and leave first_run intact
    res2 = score_from_outputs(
        outputs_dir=outputs_dir,
        mapping_path=mapping_path,
        labels_path=labels_path,
        out_dir=out_dir,
        run_label="devtest",
    )
    assert res2["run_kind"] == "post_first_run_regression_devtest"
    assert first_run_file.is_file()


def test_level2_scorer_reports_l1_metrics_and_never_fabricates_tokens():
    diag = {
        "incident_id": "t-1",
        "status": "diagnosed",
        "failure_domain": "sql_transform",
        "confidence": {"level": "high", "score": 0.9},
        "verifier": {"claims_checked": 1, "dropped": 0},
        "budget": {"tool_calls": 2},
    }
    trace = {"alert_id": "t-1", "tool_calls": [{"call_id": 1}, {"call_id": 2}]}
    prop = {
        "actionable": True,
        "action_type": "code_change",
        "applied": False,
        "target": {"repository": "repo", "file": "pipeline/summarize.py"},
    }
    pkg = stubs.build_package(diag, trace, prop, Path("."))
    row = score_level2_case(
        case_id="practice_10_distracting_evidence",
        expected_spec=PRACTICE_EXPECTED_ACTIONS["practice_10_distracting_evidence"],
        package=pkg,
        trace=trace,
        integrity={"unchanged": True},
        report_html="<html>ok</html>",
        l1_scores={
            "dimensions": {
                "root_cause_match": {"passed": False},
                "failure_domain_accuracy": {"passed": True},
                "component_match": {"passed": True},
                "severity_accuracy": {"passed": True},
                "schema_valid": {"passed": True},
            }
        },
        elapsed_seconds=1.25,
    )
    assert row["wrong_diagnosed"] is True
    assert row["tokens"] is None
    assert row["tool_calls"] == 2
    agg = aggregate_level2([row])
    assert agg["wrong_diagnosed"] == 1
    assert agg["tokens_total"] is None
    assert agg["elapsed_seconds_total"] == 1.25
    text = format_level2_summary(agg)
    assert "root_cause:          0/1" in text
    assert "sql_transform:" in text
