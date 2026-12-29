"""Minimal pairs for typed proposals and bounded, iterative evidence selection."""
import json

import pytest

from agent.core.llm_client import PracticeOfflineClient
from tests.c_agent.test_goal8 import diagnose, write


JOB = "weft_loom"
CHECK = "phase_spacing"


def make_bundle(root, *, governed=False, measured=11, opposing=False, terminal="failed", linked=True):
    run_id = "current-weft"
    write(root, "incident.json", [{"alert_id": "weft-alert", "source": "monitor",
                                  "time": "2026-04-02T09:05:00", "signal": f"{JOB} geometry changed"}])
    write(root, "lineage.json", {"components": [{"id": JOB, "type": "pipeline"}], "edges": []})
    current = {"pipeline": JOB, "run_id": run_id, "started_at": "2026-04-02T09:00:00",
               "finished_at": "2026-04-02T09:00:30", "status": terminal, "rows_in": 4,
               "rows_out": 0 if terminal == "failed" else 4,
               "failed_component": JOB, "failed_checks": [CHECK] if linked else ["unrelated_check"]}
    write(root, "runs/records.json", [current])
    event = {"component": JOB, "run_id": run_id, "check": CHECK, "effective": measured,
             "timestamp": "2026-04-02T09:00:05"}
    events = [event, {**event, "effective": 8}] if opposing else [event]
    write(root, "logs/pipeline.log", "\n".join(json.dumps(row) for row in events))
    write(root, "logs/dashboard.log", "2026-04-02T09:00:35 WARN dashboard status unavailable")
    spec = {"component": JOB, "check": CHECK, "expected": 8}
    if governed:
        spec["comparison"] = "equal"
    write(root, "config/pipeline.json", {"checks": [spec]})
    return root


def proposal(packet, proof=False):
    result = {"domain": "api_dependency", "component": JOB, "mechanism": "Phase spacing differs",
              "supports": [], "contradicts": [], "explanation": "Compare runtime with its declaration.",
              "uncertainty": "Need proof of the declared boundary.", "missing": []}
    observed = next(item["id"] for item in packet["excerpts"] if '"effective": 11' in item["quote"])
    result["supports"].append(observed)
    if proof:
        declared = next(item["id"] for item in packet["excerpts"] if '"expected": 8' in item["quote"])
        result["supports"].append(declared)
        result["proof"] = {"declaration": declared, "measurement": observed, "check": CHECK}
    else:
        result["missing"].append({"category": "configuration", "condition": "Find the phase spacing declaration.",
                                  "operation": "config"})
    return result


class Review(PracticeOfflineClient):
    label = "gemini"

    def __init__(self):
        self.packets = []

    def advise_practice(self, packet, attempts):
        self.packets.append(packet)
        attempts.append("valid")
        return [proposal(packet, proof=len(self.packets) == 2)]


def test_model_proposal_drives_approved_read_and_becomes_verified_cause(tmp_path):
    bundle = make_bundle(tmp_path)
    offline, _ = diagnose(bundle)
    assert offline["status"] == "inconclusive"
    client = Review()
    diagnosis, trace = diagnose(bundle, client)
    assert len(client.packets) == 2
    assert diagnosis["status"] == "diagnosed"
    assert diagnosis["failure_domain"] == "infra_config"
    assert CHECK in diagnosis["root_cause"]
    assert trace["gemini_review"]["changed_diagnosis"] is True
    assert trace["decision_provenance"] == "locally_verified_model_hypothesis"
    followup, = trace["gemini_review"]["follow_up_call_ids"]
    read, = [item for item in trace["tool_calls"] if item["call_id"] == followup]
    assert (read["tool"], read["args"]) == ("read_config", {"path": "config/pipeline.json"})
    assert any(item["status"] == "supported" for item in trace["gemini_review"]["verification"])
    assert diagnosis["budget"]["tool_calls"] <= 12


@pytest.mark.parametrize(("changes", "status"), [
    ({}, "diagnosed"),
    ({"measured": 8}, "inconclusive"),
    ({"opposing": True}, "inconclusive"),
    ({"linked": False}, "inconclusive"),
    ({"terminal": "success"}, "inconclusive"),
])
def test_offline_contract_minimal_pairs(tmp_path, changes, status):
    bundle = make_bundle(tmp_path, governed=True, **changes)
    # A neutral alert mentioning the expected value prompts an approved settings read.
    write(bundle, "incident.json", [{"alert_id": "weft-alert", "source": "monitor",
                                    "time": "2026-04-02T09:05:00", "signal": f"{JOB} expected geometry changed"}])
    diagnosis, trace = diagnose(bundle)
    assert diagnosis["status"] == status
    if changes.get("opposing"):
        assert any(item["status"] == "conflicting" for item in trace["evidence_inventory"]["causal_hypotheses"])
