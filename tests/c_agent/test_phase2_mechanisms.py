import json

import pytest

from agent.core.diagnostic_evidence import Cause, Reads, citation, time_of
from agent.core.evidence_collection import inventory
from agent.core.mechanisms import assess_mechanisms
from tests.c_agent.test_phase2_inventory import envelope


@pytest.mark.parametrize("test_outcome,observed,expected", [
    ("falsified", "live", "ruled_out"),
    ("falsified", "disabled", "unresolved"),
    ("unknown", "live", "unresolved"),
])
def test_familiar_symptom_has_a_different_grounded_mechanism(test_outcome, observed, expected):
    alert = {"time": "2026-04-17T03:10:00"}
    run = {"run_id": "n"}
    when = time_of("2026-04-17T03:02:00")
    pipeline = envelope(1, "logs/collector.log", "The receiver wrote no receipts.", "read_logs")
    config = envelope(2, "config/receiver.json", "wrong destination", "read_config")
    runtime = envelope(3, "logs/destination.log", "receiver published to standby", "read_logs")
    check = {"run_id": "n", "component": "receiver", "mechanism": "publication disabled",
             "outcome": test_outcome, "required_for_failure": "disabled", "observed": observed}
    evidence = envelope(4, "logs/test.jsonl", json.dumps(check), "read_logs")
    reads = Reads(pipeline=pipeline, config=config, runtime=runtime, check=evidence)
    familiar = Cause("infra_config", "receiver", "Publication disabled", [citation(pipeline, pipeline["output"], "Symptom")],
                     when, "indirect_support")
    alternate = Cause("infra_config", "receiver", "Wrong destination", [
        citation(item, item["output"], "Destination evidence") for item in (config, runtime)
    ], when)
    viable, details = assess_mechanisms([familiar, alternate], inventory(reads, {}, run, alert), reads, alert, run)
    assert details[0]["status"] == expected
    assert details[1]["sufficient"]
    assert viable == ([alternate] if expected == "ruled_out" else [familiar, alternate])
