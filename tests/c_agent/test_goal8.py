"""Independent synthetic pipelines. No evaluator fixtures or answer files."""
import json
from pathlib import Path

import pytest

from agent.core.bundle_tools import RoleDTools
from agent.core.llm_client import OfflineMockClient
from agent.core.loop import investigate
from agent.main import main
from benchmark.scoring import compute_bundle_manifest


def write(root, relative, content):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(content, indent=2) if not isinstance(content, str) else content)
    return path


def fixture(root, mechanism, variant, *, opposition=False, missing=False):
    job, source, table, service = (
        ("orchid_relay", "wicker", "loom", "spectrometer") if variant == 1
        else ("quartz_feeder", "cask", "prism", "catalogue")
    )
    device = service if mechanism == "timeout" else job
    check = "vane_angle" if variant == 1 else "rim_vibration"
    current, stamp = f"r-{variant}-2", "2026-04-17T03:03:00"
    sample = f"data/incoming/{source}.{'csv' if variant == 1 else 'tsv'}"
    signal = f"{job}: sequence advanced sideways" if variant == 1 else f"unexpected divergence in {job}"
    write(root, "incident.json", {"alerts": [
        {"alert_id": "inspection", "time": stamp, "signal": signal, "source": "observer"}
    ]})
    write(root, "lineage.json", {"components": [
        {"id": "detached_job", "type": "pipeline"}, {"id": job, "type": "pipeline"},
        {"id": source, "type": "file"}, {"id": table, "type": "table"}, {"id": service, "type": "api"},
    ], "edges": [{"from": source, "to": job}, {"from": service, "to": job}, {"from": job, "to": table}]})
    succeeded = mechanism == "quality"
    run = {"pipeline": job, "run_id": current, "started_at": "2026-04-17T03:01:00",
           "finished_at": "2026-04-17T03:01:20", "status": "success" if succeeded else "failed",
           "rows_in": 8, "rows_out": 8 if succeeded else 0, "failed_checks": [check]}
    if mechanism in {"schema", "datatype"}:
        run["failed_input"] = sample
    write(root, "runs/records.json", [run, dict(run, pipeline="detached_job", run_id="unrelated",
                                              started_at="2026-04-17T03:02:00", status="success")])
    write(root, "logs/aaa-unrelated.log", "2026-04-17T03:01:10 ERROR process archive rejected\n")
    write(root, f"logs/{job}.log", f"2026-04-17T03:01:10 WARN relay {signal}\n")
    write(root, "data/incoming/aaa-decoy.csv", "piece,count\nlookalike,48\n")
    write(root, "config/aaa-decoy.yaml", "unrelated: false\n")
    if mechanism in {"schema", "datatype"}:
        write(root, "tables/schema.json", {"tables": {
            "decoy": {"columns": [{"name": "unrelated"}]},
            table: {"source_path": sample, "columns": [
                {"name": "marker", "type": "TEXT"}, {"name": "tally", "type": "INTEGER"},
            ]},
        }})
        if not missing:
            text = "marker,unexpected\nblue,89\n" if mechanism == "schema" else "marker,tally\nblue,cobalt\n"
            write(root, sample, text if variant == 1 else text.replace(",", "\t"))
    else:
        limit = 31 if variant == 1 else 57
        op = "gte" if mechanism == "watermark" else "eq" if mechanism == "configuration" else "lte"
        value = limit - 9 if op == "gte" else limit + 9
        policy = {"checks": [{"component": device, "kind": mechanism, "name": check, "operator": op,
                              "limit": limit, "unit": "seconds" if mechanism == "timeout" else "units"}]}
        if not missing:
            if variant == 1:
                write(root, f"config/{job}.json", policy)
            else:
                import yaml

                write(root, f"config/{job}.yaml", yaml.safe_dump(policy))
        reading = {"component": device, "check": check, "run_id": current, "value": value,
                   "unit": policy["checks"][0]["unit"]}
        data = [reading, {**reading, "run_id": "unrelated", "value": limit}]
        if opposition:
            data.append({**reading, "value": limit})
        path = f"changes/{job}-state.json" if mechanism == "watermark" else f"metrics/{job}-samples.json"
        write(root, path, {"measurements": data})
    return root


def diagnose(root, client=None):
    before = compute_bundle_manifest(root)
    tools = RoleDTools(root)
    alerts, source = tools.alerts()
    diagnosis, trace = investigate(alerts[0], client or OfflineMockClient(), tools, alert_read=source)
    assert compute_bundle_manifest(root) == before
    outputs = {item["call_id"]: item["output"] for item in trace["tool_calls"]}
    for claim in diagnosis["claims"]:
        for ref in claim["evidence"]:
            assert ref["quote"] in outputs[ref["call_id"]]
    return diagnosis, trace


@pytest.mark.parametrize("variant", [1, 2])
@pytest.mark.parametrize(("mechanism", "domain"), [
    ("configuration", "infra_config"), ("timeout", "api_dependency"), ("watermark", "data_pipeline"),
    ("schema", "schema_contract"), ("datatype", "schema_contract"), ("quality", "data_quality"),
])
def test_independent_structural_variants(tmp_path, mechanism, variant, domain):
    diagnosis, trace = diagnose(fixture(tmp_path, mechanism, variant))
    assert diagnosis["status"] == "diagnosed", (diagnosis["missing_evidence"], trace["observations"])
    assert diagnosis["failure_domain"] == domain
    assert diagnosis["is_real_incident"]
    assert diagnosis["verifier"]["dropped"] == 0
    assert trace["grounding"]["confirmed"]


def test_missing_policy_and_conflicting_readings_reduce_confidence(tmp_path):
    clean, _ = diagnose(fixture(tmp_path / "full", "configuration", 1))
    incomplete, _ = diagnose(fixture(tmp_path / "missing", "configuration", 1, missing=True))
    opposing, trace = diagnose(fixture(tmp_path / "conflicting", "configuration", 1, opposition=True))
    for diagnosis in (incomplete, opposing):
        assert diagnosis["status"] == "inconclusive"
        assert diagnosis["confidence"]["score"] < clean["confidence"]["score"]
        assert not any(claim["type"] == "cause" for claim in diagnosis["claims"])
    assert any(record["status"] == "contradictory" for record in trace["observations"])


def test_low_budget_applies_to_discovery(tmp_path, monkeypatch):
    root = fixture(tmp_path / "bundle", "quality", 1)
    monkeypatch.setenv("MAX_TOOL_CALLS", "1")
    monkeypatch.setenv("TRACE_DIR", str(tmp_path / "traces"))
    output = tmp_path / "diagnosis.json"
    assert main(["--offline", "--bundle", str(root), "--output", str(output)]) == 0
    assert json.loads(output.read_text())["budget"]["tool_calls"] == 1



def test_alert_links_depend_on_observed_components_not_alert_source():
    from agent.core.alert_grouping import group_alerts
    from agent.core.diagnostic_evidence import Cause, Reads, time_of
    from agent.core.layout import Layout

    reads = Reads({"dashboard": {
        "call_id": 5, "ok": True, "truncated": False,
        "tool": "read_logs", "args": {}, "flags": [],
        "output": "2026-04-17T03:01:20 WARN mural publication stale",
    }})
    reads.layout = Layout(dashboard="mural", names=frozenset({"mural", "sculpture"}))
    primary = {"alert_id": "primary", "time": "2026-04-17T03:01:10"}
    linked = {"alert_id": "linked", "time": "2026-04-17T03:02:00",
              "signal": "mural is stale", "source": "new-observer"}
    unrelated = {**linked, "alert_id": "other", "signal": "sculpture is stale"}
    cause = Cause("other", "upstream", "Observed cause", [], time_of(primary["time"]))
    group, links = group_alerts(primary, (linked, unrelated), cause, ["mural"], reads)
    assert group == ["primary", "linked"]
    assert links == [{"alert_id": "linked", "call_id": 5}]


def test_model_request_reserves_output_and_respects_deadline(monkeypatch):
    from agent.core.budget import Budget

    monkeypatch.setenv("MAX_TOKENS_PER_INCIDENT", "500")
    budget = Budget()
    assert budget.model_capacity(0, "x" * 200) is None
    assert budget.model_calls == 0
    reservation = budget.model_capacity(0, "x" * 100)
    assert reservation is not None and reservation[0] == 144
    assert budget.model_capacity(0, "another review") is None


def test_alerts_link_to_observed_non_dashboard_dependents():
    from agent.core.alert_grouping import group_alerts
    from agent.core.diagnostic_evidence import Cause, Reads, time_of
    from agent.core.layout import Layout

    reads = Reads({"log-0": {
        "call_id": 7, "ok": True, "truncated": False, "tool": "read_logs",
        "args": {"file": "logs/loom.log"}, "flags": [],
        "output": "2026-04-17T03:01:20 WARN receipt settlement stalled",
    }})
    reads.layout = Layout(names=frozenset({"loom", "cask"}))
    primary = {"alert_id": "primary", "time": "2026-04-17T03:01:10"}
    related = {"alert_id": "linked", "time": "2026-04-17T03:02:00", "signal": "loom settlement stalled"}
    unrelated = {**related, "alert_id": "other", "signal": "cask settlement stalled"}
    cause = Cause("other", "upstream", "Observed cause", [], time_of(primary["time"]))
    assert group_alerts(primary, (related, unrelated), cause, ["loom", "cask"], reads) == (
        ["primary", "linked"], [{"alert_id": "linked", "call_id": 7}],
    )


def test_unscoped_multi_pipeline_bundle_does_not_pick_first_job(tmp_path):
    bundle = fixture(tmp_path, "quality", 1)
    incident = bundle / "incident.json"
    data = json.loads(incident.read_text())
    data["alerts"][0]["signal"] = "Something appears unusual"
    incident.write_text(json.dumps(data))
    diagnosis, trace = diagnose(bundle)
    assert diagnosis["status"] == "inconclusive"
    assert not trace["grounding"]["confirmed"]


def test_same_schema_read_twice_is_one_source():
    from agent.core.grounding import source_identity

    assert source_identity({"tool": "check_schema", "args": {"table": "one"}}) == source_identity(
        {"tool": "read_file_head", "args": {"path": "tables/schema.json"}}
    )


def test_unfamiliar_failed_metric_establishes_incident_without_cause(tmp_path):
    root = fixture(tmp_path, "quality", 1, missing=True)
    metric = next((root / "metrics").glob("*.json"))
    payload = json.loads(metric.read_text())
    payload["measurements"][0]["status"] = "failed"
    metric.write_text(json.dumps(payload))
    diagnosis, trace = diagnose(root)
    assert diagnosis["is_real_incident"]
    assert diagnosis["status"] == "inconclusive"
    assert any(item["status"] == "reported_failure" for item in trace["observations"])
    assert any(claim["id"] == "anomaly-observation" for claim in diagnosis["claims"])
    assert not any(claim["type"] == "cause" for claim in diagnosis["claims"])


def test_json_line_telemetry_can_corroborate_a_timeout(tmp_path):
    root = fixture(tmp_path, "timeout", 2)
    metric = next((root / "metrics").glob("*.json"))
    data = json.loads(metric.read_text())["measurements"]
    metric.unlink()
    write(root, "logs/telemetry-receipts.log", "\n".join(json.dumps(row) for row in data))
    diagnosis, _ = diagnose(root)
    assert diagnosis["status"] == "diagnosed"
    assert diagnosis["failure_domain"] == "api_dependency"
