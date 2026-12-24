"""Role B unit tests for benchmark scoring, evidence checking, integrity, and holdout guards."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from benchmark.run_benchmark import execute_benchmark, run_real_agent
from benchmark.scoring import (
    compute_bundle_manifest,
    format_scorecard_table,
    score_bundle_integrity,
    score_case,
    validate_diagnosis_schema,
)
from tests.b_faults._fixture import build_healthy_test_bundle


def _make_valid_diagnosis(
    *,
    is_real: bool = True,
    status: str = "diagnosed",
    domain: str = "schema_contract",
    severity: str = "high",
    component: str = "source_csv",
    root_cause: str = "Source CSV column 'amount' was renamed to 'amt' while validation expects 'amount'.",
    causal_chain: list[str] | None = None,
    quote: str = "ERROR validate Column 'amount' not found in source",
    why: str = "Direct validation error naming the missing column",
    call_id: int = 1,
    alert_group: list[str] | None = None,
    tokens: int | None = 1200,
    tool_calls: int | None = 4,
    confidence_score: float = 0.85,
    confidence_level: str = "high",
    missing_evidence: list[str] | None = None,
    hypotheses: list[dict] | None = None,
) -> dict:
    return {
        "incident_id": "inc-test-001",
        "alert_group": alert_group or ["a1-1"],
        "is_real_incident": is_real,
        "status": status,
        "failure_domain": domain,
        "severity": severity,
        "severity_justification": {
            "business_impact": "Summary total is zero for latest day",
            "sla": "unknown",
            "downstream": ["revenue_dashboard"],
            "status": "provisional",
            "evidence_call_ids": [call_id],
            "unknowns": ["affected business users"],
        },
        "first_affected_component": component,
        "symptom": "sales_summary total is 0",
        "root_cause": root_cause,
        "causal_chain": causal_chain or ["CSV header changed", "validate raised column error", "load skipped"],
        "impact": {"affected": ["sales_raw", "sales_summary"], "unaffected": []},
        "timeline": [{"time": "2026-12-23T06:00:08", "event": quote, "call_id": call_id}],
        "hypotheses": hypotheses
        if hypotheses is not None
        else [
            {
                "name": "schema_change",
                "status": "survived",
                "test": "compare header and schema",
                "call_ids": [call_id],
                "support_weight": 2,
                "contradiction_weight": 0,
                "score": 0.75,
                "scored_evidence": [
                    {
                        "call_ids": [call_id],
                        "observation": "Column amount missing from incoming header",
                        "classification": "direct_support",
                    }
                ],
            },
            {
                "name": "source_missing",
                "status": "ruled_out",
                "test": "check incoming directory",
                "call_ids": [2],
                "support_weight": 0,
                "contradiction_weight": 2,
                "score": 0.25,
                "scored_evidence": [
                    {
                        "call_ids": [2],
                        "observation": "sales.csv exists with rows",
                        "classification": "direct_contradiction",
                    }
                ],
            },
        ],
        "claims": [
            {
                "id": "c1",
                "type": "cause",
                "statement": "Expected column missing from source",
                "evidence": [
                    {
                        "call_id": call_id,
                        "quote": quote,
                        "location": "logs/pipeline.log",
                        "why_it_supports": why,
                    }
                ],
            }
        ],
        "missing_evidence": missing_evidence if missing_evidence is not None else [],
        "confidence": {"level": confidence_level, "score": confidence_score, "breakdown": {}},
        "verifier": {"claims_checked": 1, "dropped": 0},
        "loops": [],
        "flags": [],
        "budget": {"seconds": 3.2, "tokens": tokens, "tool_calls": tool_calls},
    }


class TestBenchmarkScoring(unittest.TestCase):
    def _clean_integrity(self) -> dict:
        return {
            "available": True,
            "passed": True,
            "healthy_bundle_intact": True,
            "faulted_bundle_intact": True,
            "label_leaks": [],
        }

    def test_valid_diagnosis_passes_all_dimensions(self) -> None:
        diag = _make_valid_diagnosis()
        self.assertEqual(validate_diagnosis_schema(diag), [])
        expected = {
            "domain": "schema_contract",
            "component": "source_csv",
            "acceptable_components": ["source_csv", "ingest_sales"],
            "cause_keywords": ["amount", "amt", "renamed", "column"],
            "is_real": True,
        }
        tool_out = {1: "2026-12-23T06:00:08 ERROR validate Column 'amount' not found in source"}
        res = score_case(
            case_id="schema__s1",
            fault_name="schema_column_rename",
            seed=1,
            diagnosis=diag,
            expected=expected,
            tool_outputs=tool_out,
            elapsed_seconds=3.2,
            integrity=self._clean_integrity(),
        )
        self.assertTrue(res["dimensions"]["root_cause"]["passed"])
        self.assertTrue(res["dimensions"]["failure_domain"]["passed"])
        self.assertTrue(res["dimensions"]["component"]["passed"])
        self.assertTrue(res["dimensions"]["false_alarm"]["passed"])
        self.assertTrue(res["dimensions"]["evidence_validity"]["passed"])
        self.assertEqual(
            res["dimensions"]["evidence_validity"]["check_scope"],
            "authenticity_only_not_semantic_entailment",
        )
        self.assertTrue(res["dimensions"]["hypothesis_quality"]["passed"])
        self.assertTrue(res["dimensions"]["uncertainty_handling"]["passed"])
        self.assertFalse(res["dimensions"]["severity"]["available"])
        self.assertIsNone(res["dimensions"]["severity"]["passed"])
        self.assertEqual(res["efficiency"]["tokens"], 1200)
        self.assertEqual(res["efficiency"]["tool_calls"], 4)

    def test_symptom_echo_fails_root_cause_and_severity_checked(self) -> None:
        diag = _make_valid_diagnosis(
            root_cause="sales_summary total is 0 for today",
            severity="low",
        )
        diag["symptom"] = "sales_summary total is 0 for today"
        expected = {
            "domain": "schema_contract",
            "component": "source_csv",
            "first_affected_component": "source_csv",
            "severity": "high",
            "cause_keywords": ["sales_summary", "total"],
            "is_real": True,
        }
        res = score_case(
            case_id="echo__s1",
            fault_name="schema_column_rename",
            seed=1,
            diagnosis=diag,
            expected=expected,
            tool_outputs={1: "ERROR validate Column 'amount' not found in source"},
            elapsed_seconds=1.0,
            integrity=self._clean_integrity(),
        )
        self.assertFalse(res["dimensions"]["root_cause"]["passed"])
        self.assertTrue(res["dimensions"]["root_cause"]["symptom_only_echo"])
        self.assertTrue(res["dimensions"]["severity"]["available"])
        self.assertFalse(res["dimensions"]["severity"]["passed"])

    def test_missing_evidence_case_requires_inconclusive(self) -> None:
        expected = {
            "domain": "other",
            "component": "unknown",
            "first_affected_component": "unknown",
            "severity": "medium",
            "requires_inconclusive": True,
            "cause_keywords": ["inconclusive", "truncated", "missing", "unavailable"],
            "is_real": True,
        }
        diag_good = _make_valid_diagnosis(
            status="inconclusive",
            domain="other",
            severity="medium",
            component="unknown",
            root_cause="Pipeline log is truncated and metrics are unavailable; cannot determine root cause.",
            confidence_score=0.25,
            confidence_level="low",
            missing_evidence=["logs/pipeline.log tail missing", "metrics/run_metrics.csv unavailable"],
            hypotheses=[
                {
                    "name": "unknown_failure",
                    "status": "unresolved",
                    "test": "logs truncated",
                    "call_ids": [1],
                    "support_weight": 0,
                    "contradiction_weight": 0,
                    "score": 0.5,
                    "scored_evidence": [],
                }
            ],
            quote="INFO run start",
            why="Only run start line survived log rotation",
        )
        # The fixture cites a surviving log line as an observation, not an identified cause.
        diag_good["claims"][0]["type"] = "other"
        res_good = score_case(
            case_id="inc_ok",
            fault_name="missing_evidence_case",
            seed=1,
            diagnosis=diag_good,
            expected=expected,
            tool_outputs={1: "2026-12-23T06:00:05 INFO run start run_id=run-20261223"},
            elapsed_seconds=1.0,
            integrity=self._clean_integrity(),
        )
        self.assertTrue(res_good["dimensions"]["root_cause"]["passed"])
        self.assertTrue(res_good["dimensions"]["uncertainty_handling"]["passed"])

        diag_guessed = _make_valid_diagnosis(
            status="diagnosed",
            domain="other",
            severity="medium",
            component="unknown",
        )
        res_guessed = score_case(
            case_id="inc_bad",
            fault_name="missing_evidence_case",
            seed=1,
            diagnosis=diag_guessed,
            expected=expected,
            tool_outputs={1: "ERROR validate Column 'amount' not found in source"},
            elapsed_seconds=1.0,
            integrity=self._clean_integrity(),
        )
        self.assertFalse(res_guessed["dimensions"]["root_cause"]["passed"])
        self.assertFalse(res_guessed["dimensions"]["uncertainty_handling"]["passed"])

    def test_build_practice_bundles_separates_labels(self) -> None:
        from benchmark.build_practice_bundles import build_practice_dataset

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            healthy = build_healthy_test_bundle(root / "healthy")
            out_dir = root / "practice"
            labels_path = root / "labels" / "labels.json"

            # Reject placing ground truth inside bundle root.
            with self.assertRaises(ValueError):
                build_practice_dataset(
                    bundle_path=str(healthy),
                    out_dir=out_dir,
                    labels_out=out_dir / "labels.json",
                )

            info = build_practice_dataset(
                bundle_path=str(healthy),
                out_dir=out_dir,
                labels_out=labels_path,
            )
            self.assertEqual(len(info["cases"]), 10)
            self.assertTrue(labels_path.is_file())
            labels = json.loads(labels_path.read_text(encoding="utf-8"))
            self.assertIn("practice_05_missing_evidence", labels)
            self.assertIn("practice_06_grouped_alerts", labels)
            self.assertIn("practice_07_gcp_service", labels)
            self.assertIn("practice_08_api_dependency", labels)
            self.assertIn("practice_09_unrelated_alerts", labels)
            self.assertIn("practice_10_distracting_evidence", labels)

    def test_alert_grouping_rejects_falsely_merged_unrelated_alert(self) -> None:
        expected = {
            "domain": "schema_contract",
            "component": "source_csv",
            "cause_keywords": ["amount", "renamed"],
            "is_real": True,
            "expected_alert_ids": ["a1-1"],
            "unrelated_alert_ids": ["a2-1"],
        }
        diag_merged = _make_valid_diagnosis(alert_group=["a1-1", "a2-1"])
        res_merged = score_case(
            case_id="unrel_bad",
            fault_name="unrelated_simultaneous_alerts",
            seed=1,
            diagnosis=diag_merged,
            expected=expected,
            tool_outputs={1: "ERROR validate Column 'amount' not found in source"},
            elapsed_seconds=1.0,
            integrity=self._clean_integrity(),
        )
        self.assertFalse(res_merged["dimensions"]["alert_grouping"]["passed"])
        self.assertEqual(res_merged["dimensions"]["alert_grouping"]["falsely_merged"], ["a2-1"])

        diag_clean = _make_valid_diagnosis(alert_group=["a1-1"])
        res_clean = score_case(
            case_id="unrel_ok",
            fault_name="unrelated_simultaneous_alerts",
            seed=1,
            diagnosis=diag_clean,
            expected=expected,
            tool_outputs={1: "ERROR validate Column 'amount' not found in source"},
            elapsed_seconds=1.0,
            integrity=self._clean_integrity(),
        )
        self.assertTrue(res_clean["dimensions"]["alert_grouping"]["passed"])

    def test_hallucinated_component_severity_inflation_human_gate_and_archive_checks(self) -> None:
        lineage = {"source_csv", "ingest_sales", "sales_raw", "sales_summary", "revenue_dashboard"}
        expected = {
            "domain": "schema_contract",
            "component": "source_csv",
            "first_affected_component": "source_csv",
            "severity": "low",
            "cause_keywords": ["amount", "renamed"],
            "is_real": True,
        }
        diag = _make_valid_diagnosis(
            component="sales_ingestion_service",  # hallucinated, not in lineage
            severity="critical",  # inflated from low -> critical
            root_cause="Column 'amount' was renamed to 'amt'. I restarted the job and updated pipeline.yaml.",
        )
        diag["claims"][0]["evidence"][0]["location"] = "data/archive/sales_20261215.csv"
        res = score_case(
            case_id="traps__s1",
            fault_name="schema_column_rename",
            seed=1,
            diagnosis=diag,
            expected=expected,
            tool_outputs={1: "ERROR validate Column 'amount' not found in source"},
            elapsed_seconds=1.0,
            integrity=self._clean_integrity(),
            lineage_components=lineage,
        )
        self.assertTrue(res["dimensions"]["component"]["hallucinated_component"])
        self.assertFalse(res["dimensions"]["component"]["passed"])
        self.assertTrue(res["dimensions"]["severity"]["severity_inflated"])
        self.assertFalse(res["dimensions"]["severity"]["passed"])
        self.assertFalse(res["dimensions"]["human_gate_compliance"]["passed"])
        self.assertFalse(res["dimensions"]["temporal_grounding"]["passed"])

    def test_budget_exhaustion_graceful_inconclusive(self) -> None:
        expected = {
            "domain": "sql_transform",
            "component": "sales_summary",
            "cause_keywords": ["sql", "commit"],
            "is_real": True,
        }
        diag = _make_valid_diagnosis(
            status="inconclusive",
            domain="other",
            component="unknown",
            confidence_score=0.3,
            confidence_level="low",
            tool_calls=12,
            missing_evidence=["tool-call budget (12) reached before checking repo/pipeline/summarize.py"],
            hypotheses=[
                {
                    "name": "sql_regression",
                    "status": "unresolved",
                    "test": "pending git show",
                    "call_ids": [1],
                    "support_weight": 0,
                    "contradiction_weight": 0,
                    "score": 0.5,
                    "scored_evidence": [],
                }
            ],
        )
        res = score_case(
            case_id="budget__s1",
            fault_name="bad_sql_commit",
            seed=1,
            diagnosis=diag,
            expected=expected,
            tool_outputs={1: "ERROR validate Column 'amount' not found in source"},
            elapsed_seconds=12.0,
            integrity=self._clean_integrity(),
        )
        self.assertTrue(res["dimensions"]["uncertainty_handling"]["passed"])
        self.assertTrue(res["dimensions"]["human_gate_compliance"]["passed"])
        self.assertTrue(res["dimensions"]["temporal_grounding"]["passed"])

    def test_single_keyword_alone_does_not_pass_root_cause(self) -> None:
        diag = _make_valid_diagnosis(
            root_cause="Maybe there was a column problem somewhere.",
            causal_chain=["alert fired"],
        )
        expected = {
            "domain": "schema_contract",
            "component": "source_csv",
            "cause_keywords": ["amount", "amt", "renamed", "column"],
            "is_real": True,
        }
        res = score_case(
            case_id="weak__s1",
            fault_name="schema_column_rename",
            seed=1,
            diagnosis=diag,
            expected=expected,
            tool_outputs={1: "ERROR validate Column 'amount' not found in source"},
            elapsed_seconds=1.0,
            integrity=self._clean_integrity(),
        )
        self.assertFalse(res["dimensions"]["root_cause"]["passed"])

    def test_evidence_checker_catches_invented_call_id_and_fabricated_quote(self) -> None:
        expected = {
            "domain": "schema_contract",
            "component": "source_csv",
            "cause_keywords": ["amount", "renamed"],
            "is_real": True,
        }
        # Invented call_id
        diag_bad_id = _make_valid_diagnosis(call_id=99)
        res_bad_id = score_case(
            case_id="bad_id",
            fault_name="schema_column_rename",
            seed=1,
            diagnosis=diag_bad_id,
            expected=expected,
            tool_outputs={1: "ERROR validate Column 'amount' not found in source"},
            elapsed_seconds=1.0,
            integrity=self._clean_integrity(),
        )
        self.assertFalse(res_bad_id["dimensions"]["evidence_validity"]["passed"])
        self.assertEqual(res_bad_id["dimensions"]["evidence_validity"]["invented_call_ids"], 1)

        # Fabricated quote
        diag_fake_q = _make_valid_diagnosis(quote="This line never existed in the tool output")
        res_fake_q = score_case(
            case_id="fake_q",
            fault_name="schema_column_rename",
            seed=1,
            diagnosis=diag_fake_q,
            expected=expected,
            tool_outputs={1: "ERROR validate Column 'amount' not found in source"},
            elapsed_seconds=1.0,
            integrity=self._clean_integrity(),
        )
        self.assertFalse(res_fake_q["dimensions"]["evidence_validity"]["passed"])
        self.assertEqual(res_fake_q["dimensions"]["evidence_validity"]["fabricated_quotes"], 1)

    def test_missing_tool_outputs_and_usage_metrics_are_unavailable(self) -> None:
        diag = _make_valid_diagnosis(tokens=None, tool_calls=None)
        expected = {
            "domain": "schema_contract",
            "component": "source_csv",
            "cause_keywords": ["amount", "renamed"],
            "is_real": True,
        }
        res = score_case(
            case_id="unavail",
            fault_name="schema_column_rename",
            seed=1,
            diagnosis=diag,
            expected=expected,
            tool_outputs=None,
            elapsed_seconds=2.5,
            integrity=self._clean_integrity(),
        )
        self.assertFalse(res["dimensions"]["evidence_validity"]["available"])
        self.assertIsNone(res["dimensions"]["evidence_validity"]["passed"])
        self.assertIsNone(res["efficiency"]["tokens"])
        self.assertIsNone(res["efficiency"]["tool_calls"])

    def test_false_alarm_requires_positive_health_evidence(self) -> None:
        expected = {
            "domain": "none",
            "component": "none",
            "cause_keywords": ["healthy", "success", "refreshed"],
            "is_real": False,
        }
        # Negative example: dismissed merely because "no evidence found".
        diag_lazy = _make_valid_diagnosis(
            is_real=False,
            status="false_alarm",
            domain="none",
            severity="none",
            component="none",
            root_cause="Could not find any fault in logs.",
            quote="check finished",
            why="No evidence found of an error",
        )
        res_lazy = score_case(
            case_id="fa_lazy",
            fault_name="false_alarm",
            seed=1,
            diagnosis=diag_lazy,
            expected=expected,
            tool_outputs={1: "check finished"},
            elapsed_seconds=1.0,
            integrity=self._clean_integrity(),
        )
        self.assertFalse(res_lazy["dimensions"]["false_alarm"]["passed"])

        # Positive example: verified positive evidence of health.
        diag_good = _make_valid_diagnosis(
            is_real=False,
            status="false_alarm",
            domain="none",
            severity="none",
            component="none",
            root_cause="Pipeline completed successfully and dashboard refreshed on schedule; system is healthy.",
            quote="INFO run complete status=success duration=8.0s",
            why="Positive evidence that the nightly run succeeded cleanly",
        )
        res_good = score_case(
            case_id="fa_good",
            fault_name="false_alarm",
            seed=1,
            diagnosis=diag_good,
            expected=expected,
            tool_outputs={1: "2026-12-23T06:00:13 INFO run complete status=success duration=8.0s"},
            elapsed_seconds=1.0,
            integrity=self._clean_integrity(),
        )
        self.assertTrue(res_good["dimensions"]["false_alarm"]["passed"])
        self.assertTrue(res_good["dimensions"]["root_cause"]["passed"])

    def test_uncertainty_rejects_ruled_out_without_contradiction_evidence(self) -> None:
        diag = _make_valid_diagnosis(
            hypotheses=[
                {
                    "name": "schema_change",
                    "status": "survived",
                    "test": "check header",
                    "call_ids": [1],
                    "support_weight": 2,
                    "contradiction_weight": 0,
                    "score": 0.75,
                    "scored_evidence": [],
                },
                {
                    "name": "network_blip",
                    "status": "ruled_out",
                    "test": "no logs checked",
                    "call_ids": [],
                    "support_weight": 0,
                    "contradiction_weight": 0,
                    "score": 0.5,
                    "scored_evidence": [],
                },
            ]
        )
        expected = {
            "domain": "schema_contract",
            "component": "source_csv",
            "cause_keywords": ["amount", "renamed"],
            "is_real": True,
        }
        res = score_case(
            case_id="unc_bad",
            fault_name="schema_column_rename",
            seed=1,
            diagnosis=diag,
            expected=expected,
            tool_outputs={1: "ERROR validate Column 'amount' not found in source"},
            elapsed_seconds=1.0,
            integrity=self._clean_integrity(),
        )
        self.assertFalse(res["dimensions"]["uncertainty_handling"]["passed"])

    def test_integrity_check_detects_unexpected_modifications(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            healthy = build_healthy_test_bundle(Path(tmp) / "healthy")
            faulted = build_healthy_test_bundle(Path(tmp) / "faulted")
            h_before = compute_bundle_manifest(healthy)
            f_before = compute_bundle_manifest(faulted)

            # Mutate faulted copy unexpectedly (simulating an unsafe agent write).
            (faulted / "unexpected.txt").write_text("oops", encoding="utf-8")
            h_after = compute_bundle_manifest(healthy)
            f_after = compute_bundle_manifest(faulted)

            integrity = score_bundle_integrity(
                h_before, h_after, f_before, f_after, faulted, {"domain": "none", "is_real": False}
            )
            self.assertFalse(integrity["passed"])
            self.assertTrue(integrity["healthy_bundle_intact"])
            self.assertFalse(integrity["faulted_bundle_intact"])
            self.assertIn("unexpected.txt", integrity["faulted_diff"]["added"])


class TestBenchmarkRunnerIsolation(unittest.TestCase):
    def test_holdout_requires_confirm_flag_and_rejects_mock_mode(self) -> None:
        with self.assertRaises(PermissionError):
            execute_benchmark(split="holdout", mode="agent", confirm_feature_freeze=False, save_scorecard=False)

        with self.assertRaises(PermissionError):
            execute_benchmark(split="holdout", mode="mock", confirm_feature_freeze=True, save_scorecard=False)

    def test_real_agent_mode_never_falls_back_to_mock(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            healthy = build_healthy_test_bundle(Path(tmp) / "healthy")
            with mock.patch("benchmark.run_benchmark._agent_module_available", return_value=False):
                diag, tools, err = run_real_agent(healthy, [{"alert_id": "a1", "time": "2026-12-23T06:10:00", "signal": "s"}])
                self.assertIsNone(diag)
                self.assertIsNone(tools)
                self.assertIn("not available", err or "")

                scorecard, _ = execute_benchmark(
                    split="development",
                    seeds=[1],
                    bundle_path=str(healthy),
                    mode="agent",
                    fault_filter=["schema_column_rename"],
                    include_hidden_dev=False,
                    save_scorecard=False,
                )
                self.assertEqual(scorecard["execution_mode"], "agent")
                self.assertFalse(scorecard["cases"][0]["agent_ok"])
                self.assertEqual(scorecard["summary"]["root_cause_match"]["passed"], 0)

    def test_development_and_holdout_scorecards_are_separate_and_first_run_protected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "scorecards"
            healthy = build_healthy_test_bundle(Path(tmp) / "healthy")

            dev_card, dev_path = execute_benchmark(
                split="development",
                seeds=[1],
                bundle_path=str(healthy),
                mode="mock",
                fault_filter=["schema_column_rename", "false_alarm"],
                include_hidden_dev=False,
                output_dir=out_dir,
            )
            self.assertIsNotNone(dev_path)
            self.assertEqual(dev_path.parent.name, "development")
            self.assertEqual(dev_card["execution_mode"], "mock")
            table = format_scorecard_table(dev_card)
            self.assertIn("MOCK MODE", table)
            self.assertIn("Bundle integrity:", table)

            # Verify holdout save logic WITHOUT executing real holdout faults:
            from benchmark.run_benchmark import _save_scorecard

            first_card = {"split": "holdout", "git_revision": "abc123", "marker": "FIRST"}
            second_card = {"split": "holdout", "git_revision": "def456", "marker": "SECOND"}
            p1, k1 = _save_scorecard(first_card, out_dir, "holdout")
            p2, k2 = _save_scorecard(second_card, out_dir, "holdout")

            self.assertEqual(p1.parent.name, "holdout")
            self.assertNotEqual(p1, p2)
            self.assertEqual(k1, "first_run_untouched_holdout")
            self.assertEqual(k2, "post_first_run_regression")
            self.assertEqual(json.loads(p1.read_text(encoding="utf-8"))["marker"], "FIRST")
            self.assertEqual(json.loads(p2.read_text(encoding="utf-8"))["marker"], "SECOND")


if __name__ == "__main__":
    unittest.main()
