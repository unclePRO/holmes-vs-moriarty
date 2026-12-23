import json
from pathlib import Path

from agent.core.llm_client import OfflineMockClient, make_client
from agent.core.loop import investigate, validate_contract
from agent.core.mock_tools import DEMO_BUNDLE, MockToolRegistry
from agent.main import main


def demo_alert():
    return json.loads((DEMO_BUNDLE / "incident.json").read_text())[0]


def test_mock_investigation_cites_tool_evidence():
    diagnosis, trace = investigate(demo_alert(), OfflineMockClient(), MockToolRegistry())
    results = {result["call_id"]: result for result in trace["tool_calls"]}
    for result in results.values():
        validate_contract("tool_envelope", result)
    validate_contract("diagnosis", diagnosis)
    assert diagnosis["status"] == "diagnosed"
    assert diagnosis["failure_domain"] == "schema_contract"
    assert "amount" in diagnosis["root_cause"]
    assert trace["mode"] == "offline_mock"
    for evidence in diagnosis["claims"][0]["evidence"]:
        assert evidence["quote"] in results[evidence["call_id"]]["output"]


def test_mock_interprets_changed_evidence():
    class ChangedEvidence(MockToolRegistry):
        def call(self, name, args):
            result = super().call(name, args)
            if name != "check_schema":
                return result
            data = json.loads(result["output"])
            data["expected_columns"] = ["order_id", "region"]
            data["observed_columns"] = ["order_id"]
            result["output"] = json.dumps(data)
            return result

    diagnosis, _ = investigate(demo_alert(), OfflineMockClient(), ChangedEvidence())
    assert "region" in diagnosis["root_cause"]
    assert "amount" not in diagnosis["root_cause"]


def test_unverified_quote_yields_inconclusive_diagnosis():
    class UnverifiedClient(OfflineMockClient):
        def interpret(self, alert, result):
            return {**super().interpret(alert, result), "quote": "fabricated quote"}

    diagnosis, _ = investigate(demo_alert(), UnverifiedClient(), MockToolRegistry())
    assert diagnosis["status"] == "inconclusive"
    assert diagnosis["claims"] == []
    assert diagnosis["verifier"]["dropped"] == 1


def test_cli_writes_diagnosis_and_trace(tmp_path, monkeypatch, capsys):
    trace_dir = tmp_path / "traces"
    monkeypatch.setenv("TRACE_DIR", str(trace_dir))
    output = tmp_path / "diagnosis.json"
    assert main(["--bundle", str(DEMO_BUNDLE), "--output", str(output), "--offline"]) == 0
    captured = capsys.readouterr()
    diagnosis = json.loads(output.read_text())
    assert json.loads(captured.out) == diagnosis
    trace = json.loads((trace_dir / f"{diagnosis['incident_id']}.json").read_text())
    assert trace["tool_calls"][0]["call_id"] == diagnosis["claims"][0]["evidence"][0]["call_id"]
    assert "client=offline_mock" in captured.err


def test_unrecognized_bundle_is_rejected_before_client_setup(tmp_path, monkeypatch):
    alert = demo_alert()
    alert["signal"] = "Different alert"
    (tmp_path / "incident.json").write_text(json.dumps([alert]))
    monkeypatch.setenv("LLM_PROVIDER", "unsupported")
    assert main(["--bundle", str(tmp_path), "--mock-tools"]) == 1


def test_no_credentials_selects_offline_mock(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("LLM_MODEL", raising=False)
    assert isinstance(make_client(offline=False), OfflineMockClient)
