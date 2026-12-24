import pytest

from tests.c_agent.test_goal6 import healthy, run
from faults.base import copy_healthy_bundle, get_catalog_fault


@pytest.mark.parametrize(("fault", "expected_severity"), [
    ("api_html_200_response", "high"),
    ("commented_out_config", "high"),
    ("api_pagination_truncation", "medium"),
    ("dry_run_enabled", "high"),
    ("wrong_gcp_project", "high"),
])
def test_severity_distinguishes_blocked_publication_from_partial_delivery(
    healthy, tmp_path, fault, expected_severity,
):
    bundle = copy_healthy_bundle(healthy, tmp_path / "bundle")
    get_catalog_fault(fault).inject(bundle, 1)
    diagnosis, trace = run(bundle)
    assert diagnosis["status"] == "diagnosed"
    assert diagnosis["is_real_incident"] is True
    assert diagnosis["severity"] == expected_severity
    assert diagnosis["verifier"]["dropped"] == 0
    assert "revenue_dashboard" in diagnosis["severity_justification"]["downstream"]
    sources = {result["call_id"] for result in trace["tool_calls"]}
    assert set(diagnosis["severity_justification"]["evidence_call_ids"]) <= sources
    assert diagnosis["severity_justification"]["status"] == "provisional"


def test_observability_incident_does_not_force_an_underlying_cause(healthy, tmp_path):
    bundle = copy_healthy_bundle(healthy, tmp_path / "bundle")
    get_catalog_fault("missing_evidence_case").inject(bundle, 1)
    diagnosis, _ = run(bundle)
    assert diagnosis["is_real_incident"] is True
    assert diagnosis["status"] == "inconclusive"
    assert diagnosis["severity"] == "medium"
    assert diagnosis["confidence"]["level"] == "low"
    assert diagnosis["severity_justification"]["status"] == "provisional"
    assert diagnosis["impact"]["affected"] == []
    assert all(claim["type"] != "cause" for claim in diagnosis["claims"])


def test_publication_evidence_has_to_match_the_run_partition():
    from agent.core.diagnostic_evidence import missing_publication

    run = {"summary_day": "2026-12-22"}
    assert missing_publication("2026-12-23T06:06:00 WARN dashboard missing summary day=2026-12-22", run)
    assert not missing_publication("2026-12-23T06:06:00 WARN dashboard missing summary day=2026-12-21", run)
    assert not missing_publication("2026-12-23T06:06:00 WARN dashboard no stale partitions", run)


def test_provider_failure_is_distinct_from_diagnosis_disagreement(healthy, tmp_path):
    from agent.core.bundle_tools import RoleDTools
    from agent.core.llm_client import PracticeOfflineClient, ProviderError
    from agent.core.loop import investigate

    bundle = copy_healthy_bundle(healthy, tmp_path / "bundle")
    get_catalog_fault("schema_column_rename").inject(bundle, 1)
    tools = RoleDTools(bundle)
    alerts, alert_read = tools.alerts()

    class FailedProvider(PracticeOfflineClient):
        label = "gemini"
        force_practice_review = True

        def review_practice(self, alert, domain, candidates, health):
            raise ProviderError("Gemini request failed (HTTP 429).")

    class Disagreement(FailedProvider):
        def review_practice(self, alert, domain, candidates, health):
            return "other"

    diagnosis, trace = investigate(alerts[0], FailedProvider(), tools, alert_read=alert_read)
    assert diagnosis["status"] == "inconclusive" and trace["failure_kind"] == "api_error"
    diagnosis, trace = investigate(alerts[0], Disagreement(), tools, alert_read=alert_read)
    assert diagnosis["status"] == "inconclusive" and trace["failure_kind"] == "diagnosis_disagreement"


def test_hosted_benchmark_stops_on_api_error_without_scoring_unattempted_cases(tmp_path, monkeypatch):
    import json
    from scripts import benchmark_synthetic_modes

    def rejected_request(bundle, timeout, mode):
        assert mode == "gemini"
        return None, None, "Synthetic provider rejection", "api_error"

    monkeypatch.setattr(benchmark_synthetic_modes, "_run_agent", rejected_request)
    output = tmp_path / "scorecard.json"
    assert benchmark_synthetic_modes.main([
        "--mode", "gemini", "--faults", "false_alarm,missing_evidence_case",
        "--seeds", "1", "--pause-seconds", "0", "--output", str(output),
    ]) == 1
    record = json.loads(output.read_text())
    assert (record["scheduled_cases"], record["attempted_cases"], record["case_count"]) == (2, 1, 0)
    assert record["api_errors"] == 1 and record["diagnosis_failures"] == 0
