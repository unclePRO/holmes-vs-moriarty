import json

import pytest

from agent.core.hypotheses import assess_hypotheses
from agent.core.llm_client import OfflineMockClient
from agent.core.loop import investigate, validate_contract
from agent.core.mock_tools import MockToolRegistry, TOOL_SPECS
from tests.c_agent.test_goal1 import demo_alert


def by_name(hypotheses):
    return {item["name"]: item for item in hypotheses}


def test_three_explanations_tested_and_scored_from_synthetic_evidence():
    diagnosis, trace = investigate(demo_alert(), OfflineMockClient(), MockToolRegistry())
    validate_contract("diagnosis", diagnosis)
    assert diagnosis["status"] == "diagnosed"
    candidates = by_name(diagnosis["hypotheses"])
    for name, status, support, contradiction, score in [
        ("missing_required_columns", "survived", 2, 0, 0.75),
        ("upstream_extract_failure", "ruled_out", 0, 2, 0.25),
        ("validation_timeout", "ruled_out", 0, 2, 0.25),
    ]:
        item = candidates[name]
        assert (item["status"], item["support_weight"], item["contradiction_weight"], item["score"]) == (
            status, support, contradiction, score,
        )
        assert item["scored_evidence"]

    updates = trace["hypothesis_updates"]
    assert updates[0]["hypotheses"][2]["status"] == "unresolved"
    assert updates[-1]["hypotheses"][2]["status"] == "ruled_out"


def test_repeated_calls_and_corroborating_tools_do_not_inflate_scores():
    tools = MockToolRegistry()
    logs = tools.call("read_logs", TOOL_SPECS["read_logs"][1])
    first = by_name(assess_hypotheses([logs]))
    assert first["missing_required_columns"]["support_weight"] == 1
    assert first["upstream_extract_failure"]["status"] == "unresolved"
    assert first["upstream_extract_failure"]["score"] == pytest.approx(1 / 3)

    results = [logs] + [
        tools.call(tool, args)
        for tool, (_, args) in TOOL_SPECS.items()
        for _ in range(2)
    ]
    final = by_name(assess_hypotheses(results))
    assert final["missing_required_columns"]["support_weight"] == 2
    evidence, = final["missing_required_columns"]["scored_evidence"]
    assert evidence["call_ids"] == [result["call_id"] for result in results if result["tool"] == "check_schema"]
    assert final["upstream_extract_failure"]["contradiction_weight"] == 2


def test_new_contradictory_columns_reopen_previous_explanation():
    tools = MockToolRegistry()
    mismatch = tools.call("check_schema", {"table": "sales_raw"})
    matching = tools.call("check_schema", {"table": "sales_raw"})
    data = json.loads(matching["output"])
    data["observed_columns"] = data["expected_columns"]
    matching["output"] = json.dumps(data)

    first = by_name(assess_hypotheses([mismatch]))["missing_required_columns"]
    later = by_name(assess_hypotheses([mismatch, matching]))["missing_required_columns"]
    assert first["status"] == "survived"
    assert later["status"] == "unresolved"
    assert (later["support_weight"], later["contradiction_weight"], later["score"]) == (2, 2, 0.5)


def test_missing_schema_result_is_inconclusive():
    class MissingSchema(MockToolRegistry):
        def call(self, name, args):
            result = super().call(name, args)
            if name == "check_schema":
                result["ok"] = False
            return result

    diagnosis, _ = investigate(demo_alert(), OfflineMockClient(), MissingSchema())
    assert diagnosis["status"] == "inconclusive"
    assert "direct evidence" in diagnosis["missing_evidence"][0]
    assert diagnosis["claims"] == []
    assert by_name(diagnosis["hypotheses"])["missing_required_columns"]["support_weight"] == 1


def test_tied_competing_explanations_are_inconclusive():
    class TimeoutWithMismatch(MockToolRegistry):
        def _output(self, name):
            if name == "read_logs":
                return "2026-12-23T06:04:00+05:30 ERROR daily_sales_ingest.validate reason=timeout"
            return super()._output(name)

    diagnosis, _ = investigate(demo_alert(), OfflineMockClient(), TimeoutWithMismatch())
    validate_contract("diagnosis", diagnosis)
    assert diagnosis["status"] == "inconclusive"
    assert "within 0.10" in diagnosis["missing_evidence"][0]
    assert diagnosis["claims"] == []
    survivors = [item for item in diagnosis["hypotheses"] if item["status"] == "survived"]
    assert [item["score"] for item in survivors] == [0.75, 0.75]
