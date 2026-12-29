from copy import deepcopy

import pytest

from agent.remediation import fix_gate, propose, remediation_confidence


def diagnosis(**updates):
    return {
        "incident_id": "synthetic-alert",
        "status": "diagnosed",
        "failure_domain": "api_dependency",
        "first_affected_component": "shipment_import",
        "confidence": {"level": "high"},
        "verifier": {"dropped": 0},
        "claims": [{"type": "cause", "evidence": [{"call_id": 1, "quote": "provider unavailable"}]}],
        **updates,
    }


def trace():
    return {"tool_calls": [{"call_id": 1, "ok": True, "output": "provider unavailable"}]}


@pytest.mark.parametrize(("status", "action", "proof", "patch", "target", "intent", "level", "score"), [
    ("false_alarm", "none", "not_provable", "not_applicable", False, False, "low", 0.0),
    ("inconclusive", "investigate", "not_provable", "not_applicable", False, False, "low", 0.0),
    ("diagnosed", "wait", "not_provable", "not_applicable", False, False, "medium", 0.65),
    ("diagnosed", "escalate", "not_provable", "not_applicable", False, False, "medium", 0.65),
    ("diagnosed", "code_change", "failed", "passed", True, True, "low", 0.3),
    ("diagnosed", "code_change", "not_provable", "passed", True, True, "low", 0.3),
    ("diagnosed", "code_change", "passed", "failed", True, True, "low", 0.3),
    ("diagnosed", "code_change", "passed", "passed", False, True, "low", 0.3),
    ("diagnosed", "code_change", "passed", "passed", True, False, "medium", 0.65),
    ("diagnosed", "code_change", "passed", "skipped_redacted", True, True, "medium", 0.65),
    ("diagnosed", "code_change", "passed", "passed", True, True, "high", 0.9),
])
def test_confidence_table(status, action, proof, patch, target, intent, level, score):
    value = remediation_confidence(status, action, verified=True, reviewed=True, target=target,
                                   proof=proof, patch=patch, intent=intent)
    assert (value["level"], value["score"]) == (level, score)
    assert value["reasons"]


@pytest.mark.parametrize(("update", "options"), [
    ({"status": "inconclusive"}, {}),
    ({"confidence": {"level": "low"}}, {}),
    ({}, {"level": "low"}),
    ({"verifier": {"dropped": 1}}, {}),
    ({}, {"reviewed": False}),
    ({}, {"target": False}),
    ({}, {"applied": True}),
])
def test_each_gate_condition(update, options):
    settings = {"level": "medium", "reviewed": True, "target": True, "applied": False}
    assert fix_gate(diagnosis(), "code_change", **settings)["passed"]
    assert not fix_gate(diagnosis(**update), "code_change", **(settings | options))["passed"]


@pytest.mark.parametrize(("status", "action", "actionable"), [
    ("diagnosed", "wait", True),
    ("false_alarm", "none", False),
    ("inconclusive", "investigate", False),
])
def test_shapes_and_immutability(tmp_path, status, action, actionable):
    inputs = diagnosis(status=status), trace()
    before = deepcopy(inputs)
    proposal = propose(*inputs, tmp_path)
    assert set(proposal) == {
        "incident_id", "actionable", "action_type", "summary", "rationale", "target", "patch",
        "patch_applies", "applied", "remediation_confidence", "prerequisites", "expected_impact",
        "risks", "alternatives", "affected_components", "validation", "rollback", "ladder",
        "fix_proof", "evidence", "remediation_calls", "gate",
    }
    assert proposal["action_type"] == action
    assert proposal["actionable"] is actionable
    assert proposal["applied"] is False
    assert inputs == before


@pytest.mark.parametrize(("data", "reads"), [
    ({}, trace()),
    (diagnosis(), {}),
    (diagnosis(failure_domain="unreviewed"), trace()),
    (diagnosis(), {"tool_calls": [{"call_id": 1, "ok": True, "output": "different evidence"}]}),
])
def test_unsupported_inputs_investigate(tmp_path, data, reads):
    proposal = propose(data, reads, tmp_path)
    assert proposal["action_type"] == "investigate"
    assert proposal["gate"]["reasons"] and proposal["gate"]["next_evidence"]


def test_a_change_that_cannot_be_proven_goes_to_its_owner(tmp_path):
    proposal = propose(diagnosis(failure_domain="sql_transform"), trace(), tmp_path)
    assert proposal["action_type"] == "escalate" and proposal["patch"] is None
    assert proposal["fix_proof"]["result"] == "not_provable"


def test_all_practice_diagnoses_have_complete_proposals(tmp_path, monkeypatch):
    import json

    from agent.main import main as diagnose
    from benchmark.scoring import compute_bundle_manifest
    from benchmark.build_practice_bundles import build_practice_dataset

    bundles = tmp_path / "bundles"
    build_practice_dataset(out_dir=bundles, labels_out=tmp_path / "fixture-labels.json")
    cases = list(bundles.iterdir())
    assert len(cases) == 10
    expected_keys = set(propose({}, {}, tmp_path))
    for bundle in cases:
        out = tmp_path / "outputs" / bundle.name
        monkeypatch.setenv("TRACE_DIR", str(out))
        diagnosis_path = out / "diagnosis.json"
        assert diagnose(["--offline", "--bundle", str(bundle), "--output", str(diagnosis_path)]) == 0
        data = json.loads(diagnosis_path.read_text())
        reads = json.loads((out / f"{data['incident_id']}.json").read_text())
        before = deepcopy((data, reads))
        assert [loop["call_ids"] for loop in data["loops"]] == [
            [step["call_id"]] for step in reads["investigation"]["steps"]
        ]
        manifest = compute_bundle_manifest(bundle)
        proposal = propose(data, reads, bundle)
        assert compute_bundle_manifest(bundle) == manifest
        assert set(proposal) == expected_keys
        assert proposal["applied"] is False
        assert (data, reads) == before
        assert proposal["action_type"] in {
            "diagnosed": {"investigate", "wait", "escalate", "code_change", "config_change", "data_correction"},
            "false_alarm": {"none"},
            "inconclusive": {"investigate"},
        }[data["status"]]
        if bundle.name.startswith("practice_03"):
            assert proposal["target"] == {"repository": None, "file": "config/pipeline.yaml", "setting": "source.bucket"}
            assert proposal["action_type"] == "config_change" and proposal["patch_applies"] == "passed"
            assert "+  bucket: gs://acme-sales-drop/daily/" in proposal["patch"]
        if bundle.name.startswith("practice_10"):
            assert proposal["target"] == {"repository": "repo", "file": "pipeline/summarize.py", "setting": None}
            assert proposal["fix_proof"]["result"] == "passed"
            assert proposal["patch_applies"] == "passed"
            assert proposal["actionable"]
            assert proposal["remediation_confidence"]["level"] == "medium"
            assert "patch check unavailable" not in proposal["remediation_confidence"]["reasons"]
        for ref in proposal["evidence"]:
            envelopes = reads["tool_calls"] if ref["stage"] == "diagnosis" else proposal["remediation_calls"]
            assert any(ref["call_id"] == call["call_id"] and ref["quote"] in call["output"] for call in envelopes)


@pytest.mark.parametrize("quote", ["fixtureValue728411", "[REDACTED]"])
def test_proposal_refuses_nonverifiable_quotes_from_an_unmasked_trace(tmp_path, quote):
    data = diagnosis(claims=[{"type": "cause", "evidence": [{"call_id": 1, "quote": quote}]}])
    reads = {"tool_calls": [{"call_id": 1, "ok": True, "output": "password: fixtureValue728411"}]}
    proposal = propose(data, reads, tmp_path)
    assert proposal["action_type"] == "investigate"
    assert "fixtureValue728411" not in str(proposal)


def test_false_alarm_requires_verified_health_evidence(tmp_path):
    proposal = propose(diagnosis(status="false_alarm", claims=[]), trace(), tmp_path)
    assert proposal["action_type"] == "investigate"


@pytest.mark.parametrize(("overrides", "expected"), [
    ({}, "escalate"),
    ({"confidence": {"level": "low"}}, "investigate"),
    ({"verifier": {"dropped": 1}}, "investigate"),
])
def test_unproven_column_mapping_escalates_only_with_clean_diagnosis(tmp_path, overrides, expected):
    import json

    from agent.tools import BundleAdapter, ToolRegistry

    source = tmp_path / "data" / "incoming" / "routing.csv"
    source.parent.mkdir(parents=True)
    source.write_text("journey,capacity_observed\nA1,16\n", encoding="utf-8")
    schema = tmp_path / "tables" / "schema.json"
    schema.parent.mkdir()
    schema.write_text(json.dumps({"tables": {"routing": {"columns": [
        {"name": "journey", "type": "TEXT"}, {"name": "capacity", "type": "INTEGER"},
    ]}}}), encoding="utf-8")
    registry = ToolRegistry(BundleAdapter(tmp_path))
    contract = registry.call("check_schema", table="routing")
    header = registry.call("read_file_head", path="data/incoming/routing.csv", n=1)
    data = diagnosis(failure_domain="schema_contract", claims=[{
        "type": "cause", "evidence": [{"call_id": call["call_id"], "quote": call["output"]}
                                      for call in (contract, header)],
    }], **overrides)

    result = propose(data, {"tool_calls": [contract, header]}, tmp_path)

    assert result["action_type"] == expected
    assert result["actionable"] is (expected == "escalate")
    assert result["fix_proof"]["result"] == "not_provable"
    assert result["target"] is None and result["patch"] is None
    assert result["patch_applies"] == "not_applicable"
    assert result["applied"] is False
    if expected == "escalate":
        assert result["remediation_confidence"]["level"] == "medium"
        assert result["remediation_confidence"]["score"] == 0.65
        assert "source owner" in result["summary"] and "column mapping" in result["summary"]
        assert result["gate"] == {"passed": True, "reasons": [], "next_evidence": []}
