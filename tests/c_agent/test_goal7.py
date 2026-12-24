import json

import pytest

from agent.core.alert_grouping import primary_alert
from agent.core.bundle_tools import RoleDTools
from agent.core.llm_client import PracticeOfflineClient
from agent.core.loop import investigate
from benchmark.scoring import score_root_cause
from faults.base import copy_healthy_bundle, get_catalog_fault
from report.render_html import render
from tests.c_agent.test_goal6 import healthy, run


@pytest.mark.parametrize(("fault", "group_size"), [
    ("grouped_alert_chain", 2),
    ("unrelated_simultaneous_alerts", 1),
])
def test_grouping_requires_observed_causal_link(healthy, tmp_path, fault, group_size):
    bundle = copy_healthy_bundle(healthy, tmp_path / "bundle")
    get_catalog_fault(fault).inject(bundle, 1)
    tools = RoleDTools(bundle)
    alerts, source = tools.alerts()
    primary = primary_alert(alerts)
    result, trace = investigate(
        primary, PracticeOfflineClient(), tools, alert_read=source,
        other_alerts=tuple(alert for alert in alerts if alert is not primary),
    )
    assert result["status"] == "diagnosed"
    assert len(result["alert_group"]) == group_size
    assert len(trace["alert_links"]) == group_size - 1
    assert len(trace["ungrouped_alert_ids"]) == 2 - group_size


def test_missing_lineage_keeps_unconfirmed_components_unknown(healthy, tmp_path):
    bundle = copy_healthy_bundle(healthy, tmp_path / "bundle")
    get_catalog_fault("schema_column_rename").inject(bundle, 1)
    (bundle / "lineage.json").unlink()
    diagnosis, _ = run(bundle)
    assert diagnosis["status"] == "diagnosed"
    assert diagnosis["first_affected_component"] == "unknown"
    assert diagnosis["impact"]["affected"] == []
    assert diagnosis["severity_justification"]["sla"] == "unknown"
    assert "No dependency map" in render(diagnosis)


def test_inconclusive_scoring_does_not_require_cause_keywords():
    expected = {"is_real": True, "domain": "other", "requires_inconclusive": True,
                "cause_keywords": ["unobservable cause keyword"]}
    honest = {
        "status": "inconclusive", "failure_domain": "other",
        "root_cause": "Undetermined", "missing_evidence": ["A current-run execution record."], "claims": [],
    }
    assert score_root_cause(honest, expected)["passed"]
    assert not score_root_cause({**honest, "missing_evidence": [" "]}, expected)["passed"]
    assert not score_root_cause({**honest, "claims": [{"type": "cause"}]}, expected)["passed"]
    assert not score_root_cause({**honest, "status": "diagnosed"}, expected)["passed"]


def test_masked_evidence_is_verified_and_rendered_as_text(healthy, tmp_path):
    bundle = copy_healthy_bundle(healthy, tmp_path / "bundle")
    content = "<b>harmless fixture</b> contact=person@example.test password=fake-fixture-secret"
    (bundle / "logs" / "dashboard.log").write_text(content + "\n")
    tools = RoleDTools(bundle)
    result = tools.call("read_logs", {"file": "logs/dashboard.log", "n": 1})
    output = result["output"]
    assert result["ok"]
    assert "person@example.test" not in output
    assert "fake-fixture-secret" not in output
    claims = [{"id": "real", "type": "other", "statement": output, "evidence": [
        {"call_id": result["call_id"], "quote": output, "why_it_supports": "The tool returned this line."}
    ]}]
    assert tools.verify_claims(claims, [result])["dropped"] == 0
    forged = json.loads(json.dumps(claims))
    forged[0]["evidence"][0]["quote"] = "text absent from the tool result"
    assert tools.verify_claims(forged, [result])["dropped"] == 1
    html = render({"incident_id": "fixture", "claims": claims})
    assert "&lt;b&gt;harmless fixture&lt;/b&gt;" in html
    assert "<b>harmless fixture</b>" not in html
    assert "fake-fixture-secret" not in html


def test_practice_gemini_review_uses_filtered_evidence(healthy, tmp_path, monkeypatch):
    from google.genai import types
    from agent.core.llm_client import GeminiClient

    bundle = copy_healthy_bundle(healthy, tmp_path / "bundle")
    get_catalog_fault("api_pagination_truncation").inject(bundle, 1)
    tools = RoleDTools(bundle)
    alerts, source = tools.alerts()
    client = GeminiClient("dummy-test-key", "synthetic-test-model", practice=True)
    client.force_practice_review = True

    def generate(*, model, contents, config):
        review = json.loads(contents)
        assert model == "synthetic-test-model"
        assert config.response_mime_type == "application/json"
        assert review["competing_mechanisms"][0]["domain"] == "api_dependency"
        assert any("has_more=true" in ref["quote"] for ref in review["excerpts"])
        assert "labels" not in review
        response = types.Content(role="model", parts=[types.Part.from_text(text='{"hypotheses":[]}')])
        return types.GenerateContentResponse(
            candidates=[types.Candidate(content=response)],
            usage_metadata=types.GenerateContentResponseUsageMetadata(total_token_count=77),
        )

    monkeypatch.setattr(client.client.models, "generate_content", generate)
    diagnosis, trace = investigate(alerts[0], client, tools, alert_read=source)
    assert diagnosis["status"] == "diagnosed"
    assert diagnosis["budget"]["tokens"] == 77
    assert diagnosis["verifier"]["dropped"] == 0
    assert trace["mode"] == "gemini"
