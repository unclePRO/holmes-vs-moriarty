import json

import pytest

from agent.core import reinvestigate
from agent.core.budget import Budget
from agent.core.bundle_tools import RoleDTools
from agent.core.llm_client import PracticeOfflineClient
from agent.core.loop import investigate
from agent.tools import BundleAdapter, ToolRegistry
from benchmark.build_practice_bundles import build_practice_dataset


@pytest.fixture
def original(tmp_path):
    root = tmp_path / "bundles"
    build_practice_dataset(out_dir=root, labels_out=tmp_path / "fixture-labels.json")
    bundle = next(root.glob("practice_03*"))
    tools = RoleDTools(bundle, budget=Budget(used=1))
    alerts, alert_read = tools.alerts()
    _, trace = investigate(alerts[0], PracticeOfflineClient(), tools, alert_read=alert_read)
    return bundle, trace


def test_registry_already_has_requested_offset(tmp_path):
    registry = ToolRegistry(BundleAdapter(tmp_path), start_call_id=17)
    assert registry.call("list_files")["call_id"] == 17


def test_two_send_backs_preserve_calls_and_citations(original):
    bundle, trace = original
    for n in (2, 4):
        before = json.dumps(trace["tool_calls"])
        length = len(trace["tool_calls"])
        diagnosis, merged = reinvestigate(bundle, trace, [{"tool": "read_runs", "args": {"n": n}}])
        assert json.dumps(trace["tool_calls"]) == before
        assert json.dumps(merged["tool_calls"][:length]) == before
        calls = {call["call_id"]: call for call in merged["tool_calls"]}
        assert len(calls) == len(merged["tool_calls"])
        assert all(call["call_id"] > max(item["call_id"] for item in trace["tool_calls"])
                   for call in merged["tool_calls"][length:])
        supplemental = merged["reinvestigation"]["extra_call_ids"]
        assert [calls[call]["args"] for call in supplemental] == [{"n": n}]
        assert all(calls[call]["ok"] for call in supplemental)
        inventory = merged["evidence_inventory"]["artifacts"]
        assert any(artifact["call_id"] in supplemental for artifact in inventory)
        for claim in diagnosis["claims"]:
            for ref in claim["evidence"]:
                assert ref["quote"] in calls[ref["call_id"]]["output"]
        trace = merged


def test_extra_calls_have_separate_allowance(original, monkeypatch):
    bundle, trace = original
    monkeypatch.setenv("MAX_TOOL_CALLS", "1")
    _, merged = reinvestigate(bundle, trace, [{"tool": "read_runs", "args": {"n": 3}}])
    assert len(merged["reinvestigation"]["extra_call_ids"]) == 1


@pytest.mark.parametrize("requests", [
    [{"tool": "write_file", "args": {"path": "file"}}],
    [{"tool": "read_runs", "args": {"n": 1}}] * 7,
])
def test_invalid_read_requests_rejected(original, requests):
    bundle, trace = original
    with pytest.raises(ValueError):
        reinvestigate(bundle, trace, requests)
