import json

import pytest

from agent import tools
from agent.core.practice_evidence import INPUT_HEADER, usable_result
from agent.main import main
from benchmark.build_practice_bundles import build_practice_dataset
from benchmark.scoring import compute_bundle_manifest


def test_only_deliberate_header_sampling_is_usable_when_truncated():
    sampled = {
        "ok": True,
        "flags": [],
        "tool": "read_file_head",
        "args": INPUT_HEADER,
        "truncated": True,
        "output": "order_id,amt,customer_email,created_at",
    }
    assert usable_result(sampled)
    assert not usable_result({**sampled, "output": sampled["output"] + "\n[TRUNCATED]"})
    assert not usable_result({**sampled, "args": {"path": "incident.json", "n": 1}})


@pytest.mark.skipif(not hasattr(tools, "ToolRegistry"), reason="Requires the Member D branch tools")
def test_role_d_investigates_an_ab_practice_bundle(tmp_path, monkeypatch, capsys):
    out_dir = tmp_path / "practice"
    build_practice_dataset(out_dir=out_dir, labels_out=tmp_path / "practice_metadata" / "labels.json")
    bundle = out_dir / "practice_01_schema_mismatch"
    before = compute_bundle_manifest(bundle)
    trace_dir = tmp_path / "traces"
    monkeypatch.setenv("TRACE_DIR", str(trace_dir))
    output = tmp_path / "diagnosis.json"
    report = tmp_path / "report.html"

    assert main(["--offline", "--bundle", str(bundle), "--output", str(output), "--report", str(report)]) == 0
    assert "tools=role_d" in capsys.readouterr().err
    diagnosis = json.loads(output.read_text())
    assert diagnosis["status"] == "diagnosed"
    assert diagnosis["failure_domain"] == "schema_contract"
    assert diagnosis["verifier"]["results"][0]["status"] == "verified"
    assert diagnosis["verifier"]["dropped"] == 0
    html = report.read_text()
    assert "Dependency view" in html
    assert "missing_required_columns" in html
    assert "source_csv" in html
    trace = json.loads((trace_dir / f"{diagnosis['incident_id']}.json").read_text())
    assert trace["alert_read"]["args"]["path"] == "incident.json"
    assert trace["playbooks"] == ["generic", "schema_contract"]
    assert trace["report_lineage"]["tool"] == "lineage"
    assert diagnosis["budget"]["tool_calls"] == len(trace["tool_calls"]) + 1
    results = {item["call_id"]: item for item in trace["tool_calls"]}
    for citation in diagnosis["claims"][0]["evidence"]:
        assert citation["quote"] in results[citation["call_id"]]["output"]
    assert len({citation["call_id"] for citation in diagnosis["claims"][0]["evidence"]}) == 3
    hypotheses = {item["name"]: item for item in diagnosis["hypotheses"]}
    assert hypotheses["missing_required_columns"]["score"] == 0.75
    assert hypotheses["upstream_extract_failure"]["status"] == "ruled_out"
    assert hypotheses["validation_timeout"]["status"] == "ruled_out"
    assert compute_bundle_manifest(bundle) == before


def test_gemini_missing_column_finding_uses_exact_tool_citations(monkeypatch):
    from agent.core.llm_client import GeminiClient
    from agent.core.practice_evidence import PRACTICE_TOOLS
    from google.genai import types

    client = GeminiClient("dummy-test-key", "synthetic-test-model", practice=True)
    client.start({"alert_id": "demo", "signal": "Schema mismatch"})
    answer = json.dumps({
        "hypothesis": "missing_required_columns",
        "evidence": [{"call_id": 2, "quote": "The amount column was listed."}],
    })
    reply = types.GenerateContentResponse(candidates=[
        types.Candidate(content=types.Content(role="model", parts=[types.Part.from_text(text=answer)]))
    ])
    monkeypatch.setattr(client.client.models, "generate_content", lambda **kwargs: reply)

    outputs = {
        "check_schema": json.dumps({"sales_raw": {"columns": [{"name": "amount"}]}}, indent=2),
        "read_file_head": "amt",
        "read_logs": "2026-12-23T06:00:04 ERROR validate Column 'amount' not found in source",
    }
    results = [
        {"call_id": call_id, "tool": name, "args": PRACTICE_TOOLS[name][1], "output": output,
         "ok": True, "truncated": name == "read_file_head", "flags": []}
        for call_id, (name, output) in enumerate(outputs.items(), start=2)
    ]
    _, finding = client.step({}, results, [])
    assert finding["hypothesis"] == "missing_required_columns"
    assert len(finding["evidence"]) == 3
    output_by_id = {result["call_id"]: result["output"] for result in results}
    for citation in finding["evidence"]:
        assert citation["quote"] in output_by_id[citation["call_id"]]
