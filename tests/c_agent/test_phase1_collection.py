import json

from agent.core.diagnostic_evidence import Reads
from agent.core.evidence_collection import inventory
from tests.c_agent.test_goal8 import diagnose, fixture, write


def test_discovery_reads_deploy_history_quality_and_scoped_logs(tmp_path, monkeypatch):
    monkeypatch.setenv("MAX_TOOL_CALLS", "30")
    root = fixture(tmp_path, "quality", 1)
    created = {
        "config/nested/orchid_relay.yaml": "mode: rehearsal",
        "logs/receipts/orchid_relay.log": (
            "2026-04-17T03:01:12 WARN orchid_relay reports an uneven delivery\n"
            "2026-04-17T03:01:13 INFO orchid_relay verified its receipt"
        ),
        "changes/change_history.json": [{"component": "orchid_relay", "time": "2026-04-17T03:01:02",
                                         "type": "deploy", "description": "Promoted configuration"}],
        "metrics/quality_checks.json": {"checks": [
            {"component": "orchid_relay", "name": "unfamiliar", "status": "failed", "run_id": "r-1-2"},
            {"component": "orchid_relay", "name": "unfamiliar", "status": "passed", "run_id": "r-1-1"},
        ]},
        "past_incidents/archive.json": {"component": "orchid_relay", "condition": "different symptom"},
        "tables/distinct.json": {"columns": [{"name": "batch_size", "type": "integer"}]},
        "tables/summary.tsv": "shipment\tvolume\nquarterly\t21",
        "config/broken.json": "{no closing brace",
    }
    for path, content in created.items():
        write(root, path, content)
    _, trace = diagnose(root)
    inventory_data = trace["evidence_inventory"]
    artifacts = {item["source"]: item["status"] for item in inventory_data["artifacts"] if item["call_id"]}
    assert set(created) <= artifacts.keys()
    assert artifacts["config/broken.json"] == "malformed"
    observations = inventory_data["observations"]
    quality = {item["value"]["status"]: item["scope"] for item in observations
               if item["source"] == "metrics/quality_checks.json"}
    assert quality == {"failed": "current", "passed": "outside_run"}
    levels = {item["value"]["condition"] for item in observations if item["source"] == "logs/receipts/orchid_relay.log"}
    assert levels == {"WARN", "INFO"}
    assert any(item["source"] == "past_incidents/archive.json" and item["scope"] == "outside_run" for item in observations)
    outputs = {item["call_id"]: item["output"] for item in trace["tool_calls"]}
    assert all(item["evidence"]["quote"] in outputs[item["evidence"]["call_id"]] for item in observations)


def test_duplicate_and_truncated_envelopes_remain_distinguishable():
    row = {"component": "feeder", "run_id": "run", "value": 13}
    envelope = {"tool": "read_metrics", "args": {"name": "quality.json"},
                "ok": True, "flags": [], "truncated": False, "call_id": 1,
                "output": "# quality.json\n" + json.dumps([row, row, {**row, "value": 20}])}
    reads = Reads(first=envelope, duplicate={**envelope, "call_id": 2},
                  clipped={**envelope, "call_id": 3, "truncated": True, "output": "[TRUNCATED]"},
                  missing={**envelope, "call_id": 4, "ok": False, "output": ""})
    result = inventory(reads, {}, {"run_id": "run"}, {"time": "2026-04-17T03:03:00"})
    assert [item["value"]["value"] for item in result["observations"]] == [13, 20]
    assert [item["status"] for item in result["artifacts"]] == ["complete", "complete", "partial", "unavailable"]
