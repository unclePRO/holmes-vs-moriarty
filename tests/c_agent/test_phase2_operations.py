import json

import pytest

from tests.c_agent.test_goal8 import diagnose, fixture, write


@pytest.mark.parametrize("mode,counters,domain", [
    ("identity", {"input": 41, "output": 36}, "data_pipeline"),
    ("filter", {"input": 45, "excluded": 13, "output": 28}, "sql_transform"),
    ("aggregate", {"input": 28, "groups": 12, "output": 13}, "sql_transform"),
    ("expected", {"output": 12}, "data_pipeline"),
])
def test_declared_delivery_with_independent_terminal_outcome(tmp_path, monkeypatch, mode, counters, domain):
    monkeypatch.setenv("MAX_TOOL_CALLS", "20")
    bundle = set_up(tmp_path, mode, counters)
    diagnosis, trace = diagnose(bundle)
    assert diagnosis["status"] == "diagnosed", trace["reasoning"]
    assert diagnosis["failure_domain"] == domain


@pytest.mark.parametrize("mode,counters,opposition,expected", [
    ("filter", {"input": 61, "excluded": 13, "output": 48}, False, "passed"),
    ("aggregate", {"input": 61, "groups": 13, "output": 13}, False, "passed"),
    ("filter", {"input": 61, "excluded": 13, "output": 47}, True, "contradictory"),
    ("identity", {"input": 61, "output": 48}, False, "violated"),
])
def test_legitimate_or_ambiguous_differences_do_not_confirm(tmp_path, monkeypatch, mode, counters, opposition, expected):
    monkeypatch.setenv("MAX_TOOL_CALLS", "20")
    bundle = set_up(tmp_path, mode, counters, linked=False, opposition=opposition)
    diagnosis, trace = diagnose(bundle)
    assert diagnosis["status"] == "inconclusive"
    assert any(item["status"] == expected for item in trace["observations"] if item["kind"] == "reconciliation")


def set_up(root, mode, counters, linked=True, opposition=False):
    fixture(root, "quality", 1, missing=True)
    job, check = "orchid_relay", "receipt_accounting"
    run_path = root / "runs/records.json"
    records = json.loads(run_path.read_text())
    records[0].update(status="failed" if linked else "success", failed_component=job,
                      failed_checks=[check] if linked else [])
    write(root, "runs/records.json", records)
    write(root, "config/publish.json", {"reconciliation": [
        {"check": check, "component": job, "mode": mode, "expected": 17},
    ]})
    for path in (root / "metrics").glob("*.json"):
        path.unlink()
    measurement = {"check": check, "component": job, "run_id": "r-1-2", **counters}
    readings = [measurement, {**measurement, "run_id": "previous", "output": 2000}]
    if opposition:
        readings.append({**measurement, "output": counters["input"] - counters["excluded"]})
    write(root, "metrics/receipt.json", {"measurements": readings})
    return root


@pytest.mark.parametrize("domain,measurement", [
    ("auth_connectivity", {"operation": "authorize", "decision": "denied"}),
    ("gcp_service", {"operation": "resource_quota", "platform": "gcp", "decision": "rejected",
                     "requested": 23, "available": 17}),
    ("api_dependency", {"operation": "dependency_response", "status_code": 503}),
    ("infra_config", {"setting": "receipt_accounting", "effective": "preview"}),
])
def test_runtime_mechanism_requires_current_run_link(tmp_path, monkeypatch, domain, measurement):
    monkeypatch.setenv("MAX_TOOL_CALLS", "20")
    for linked in (True, False):
        bundle = set_up(tmp_path / str(linked), "identity", {}, linked=linked)
        policy = {"runtime_settings": [{"name": "receipt_accounting", "component": "orchid_relay",
                                        "expected": "publish", "deployed": "preview"}]}
        write(bundle, "config/publish.json", policy)
        row = {"component": "orchid_relay", "check": "receipt_accounting", "run_id": "r-1-2", **measurement}
        write(bundle, "metrics/receipt.json", [row])
        diagnosis, trace = diagnose(bundle)
        assert diagnosis["status"] == ("diagnosed" if linked else "inconclusive"), trace["reasoning"]
        if linked:
            assert diagnosis["failure_domain"] == domain


def test_code_failure_requires_exactly_deployed_change():
    from agent.core.diagnostic_evidence import Reads
    from agent.core.grounding import evaluate_cause
    from agent.core.observations import Observations
    from agent.core.operational_reasoning import inspect_operations
    from agent.core.evidence_collection import inventory
    from tests.c_agent.test_phase2_inventory import envelope

    path, code, revision = "jobs/assemble.py", "selected = releases[slot]", "a" * 40
    run = {"run_id": "r12", "status": "failed", "revision": revision, "failed_component": "kettle",
           "failed_checks": ["selection"], "started_at": "2026-04-17T03:01:00"}
    fault = {"component": "kettle", "check": "selection", "run_id": "r12", "operation": "execute_code",
             "outcome": "failed", "file": path, "source_line": code, "revision": revision}
    alert = {"time": "2026-04-17T03:30:00", "signal": "assembly incomplete"}
    for commit in (revision, "b" * 40):
        diff = {**envelope(3, "repo", f"+++ b/{path}\n+{code}", "git_show"), "args": {"commit": commit}}
        reads = Reads(runs=envelope(1, "runs", json.dumps([run]), "read_runs"),
                      pipeline=envelope(2, "logs/kettle.jsonl", json.dumps(fault), "read_logs"),
                      **{"diff-0": diff})
        found = Observations()
        inspect_operations(inventory(reads, {}, run, alert), run, found, reads)
        assert bool(found.candidates) == (commit == revision)
        if found.candidates:
            assert found.candidates[0].domain == "app_code"
            assert evaluate_cause(found.candidates[0], reads, alert).confirmed


def test_structured_alert_link_needs_an_affected_component():
    from agent.core.alert_grouping import group_alerts
    from agent.core.diagnostic_evidence import Cause, Reads, time_of
    from tests.c_agent.test_phase2_inventory import envelope

    event = {"component": "cradle", "outcome": "partial", "time": "2026-04-17T03:01:20"}
    reads = Reads(receipts=envelope(2, "logs/output.jsonl", json.dumps(event), "read_logs"))
    primary = {"alert_id": "p"}
    other = {"alert_id": "q", "signal": "cradle is short of deliveries", "time": "2026-04-17T03:02:00"}
    cause = Cause("data_pipeline", "relay", "delivery gap", [], time_of("2026-04-17T03:01:00"))
    assert group_alerts(primary, [other], cause, [], reads)[0] == ["p"]
    assert group_alerts(primary, [other], cause, ["cradle"], reads)[1] == [{"alert_id": "q", "call_id": 2}]


def test_two_distinct_mechanisms_in_one_domain_stay_unresolved(tmp_path, monkeypatch):
    monkeypatch.setenv("MAX_TOOL_CALLS", "20")
    bundle = set_up(tmp_path, "identity", {"input": 21, "output": 18})
    rules_file = bundle / "config/publish.json"
    rules = json.loads(rules_file.read_text())
    rules["reconciliation"].append({**rules["reconciliation"][0], "check": "acknowledgement"})
    rules_file.write_text(json.dumps(rules))
    metrics_file = bundle / "metrics/receipt.json"
    metrics = json.loads(metrics_file.read_text())
    metrics["measurements"].append({**metrics["measurements"][0], "check": "acknowledgement", "output": 19})
    metrics_file.write_text(json.dumps(metrics))
    run_file = bundle / "runs/records.json"
    runs = json.loads(run_file.read_text())
    runs[0]["failed_checks"].append("acknowledgement")
    run_file.write_text(json.dumps(runs))
    diagnosis, trace = diagnose(bundle)
    assert diagnosis["status"] == "inconclusive"
    assert trace["reasoning"]["abstention"]["competing"]
    assert len(trace["reasoning"]["mechanisms"]) == 2


def test_failed_unfamiliar_quality_report_cannot_identify_its_own_cause(tmp_path, monkeypatch):
    monkeypatch.setenv("MAX_TOOL_CALLS", "20")
    bundle = fixture(tmp_path, "quality", 1, missing=True)
    write(bundle, "metrics/quality_checks.json", {"checks": [
        {"name": "packet_shape", "status": "failed", "component": "orchid_relay", "run_id": "r-1-2"},
        {"name": "packet_shape", "status": "passed", "component": "orchid_relay", "run_id": "older"},
    ]})
    diagnosis, trace = diagnose(bundle)
    assert diagnosis["status"] == "inconclusive" and diagnosis["is_real_incident"]
    assert any(item["kind"] == "quality_report" for item in trace["reasoning"]["symptoms"])
    assert not trace["reasoning"]["mechanisms"]


@pytest.mark.parametrize("observed,linked,expected", [(17, False, "inconclusive"), (16, True, "diagnosed")])
def test_executed_dedup_relationship_without_config(tmp_path, monkeypatch, observed, linked, expected):
    monkeypatch.setenv("MAX_TOOL_CALLS", "20")
    bundle = set_up(tmp_path, "identity", {"input": 41, "output": observed, "distinct_keys": 17}, linked=linked)
    (bundle / "config/publish.json").unlink()
    plan = {"event": "transform_plan", "operation": "deduplicate", "component": "orchid_relay",
            "check": "receipt_accounting", "run_id": "r-1-2"}
    write(bundle, "logs/execution-plan.jsonl", json.dumps(plan))
    diagnosis, trace = diagnose(bundle)
    assert diagnosis["status"] == expected, trace["reasoning"]
    if linked:
        assert diagnosis["failure_domain"] == "sql_transform"
    else:
        assert any(item["kind"] == "reconciliation" and item["status"] == "passed"
                   for item in trace["observations"])


def test_undeclared_transform_counts_do_not_imply_a_fault(tmp_path, monkeypatch):
    monkeypatch.setenv("MAX_TOOL_CALLS", "20")
    bundle = set_up(tmp_path, "identity", {"input": 70, "output": 18, "distinct_keys": 17})
    (bundle / "config/publish.json").unlink()
    diagnosis, trace = diagnose(bundle)
    assert diagnosis["status"] == "inconclusive"
    assert not any(item["kind"] == "reconciliation" for item in trace["observations"])


def test_disagreeing_executed_and_declared_relationships_require_abstention(tmp_path, monkeypatch):
    monkeypatch.setenv("MAX_TOOL_CALLS", "20")
    bundle = set_up(tmp_path, "identity", {"input": 41, "output": 17, "distinct_keys": 17})
    plan = {"event": "transform_plan", "operation": "deduplicate", "component": "orchid_relay",
            "check": "receipt_accounting", "run_id": "r-1-2"}
    write(bundle, "logs/execution-plan.jsonl", json.dumps(plan))
    diagnosis, trace = diagnose(bundle)
    assert diagnosis["status"] == "inconclusive"
    assert trace["reasoning"]["contradictions"]
