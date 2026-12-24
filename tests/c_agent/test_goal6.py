import json
from pathlib import Path
import subprocess
import sys

import pytest

from agent.core.bundle_tools import RoleDTools
from agent.core.confidence import confidence
from agent.core.llm_client import PracticeOfflineClient
from agent.core.loop import investigate
from benchmark.scoring import compute_bundle_manifest
from faults.base import copy_healthy_bundle, get_catalog_fault


@pytest.fixture(scope="module")
def healthy(tmp_path_factory):
    bundle = tmp_path_factory.mktemp("goal6") / "healthy"
    subprocess.run([sys.executable, "-m", "bundle_gen.make_bundle", "--seed", "1", "--out", str(bundle)],
                   stdout=subprocess.DEVNULL, check=True)
    return bundle


def run(bundle):
    before = compute_bundle_manifest(bundle)
    tools = RoleDTools(bundle)
    alerts, source = tools.alerts()
    diagnosis, trace = investigate(alerts[0], PracticeOfflineClient(), tools, alert_read=source)
    assert compute_bundle_manifest(bundle) == before
    by_id = {item["call_id"]: item["output"] for item in trace["tool_calls"]}
    for claim in diagnosis["claims"]:
        for ref in claim["evidence"]:
            assert ref["quote"] in by_id[ref["call_id"]]
    return diagnosis, trace


@pytest.mark.parametrize(("fault", "domain", "component"), [
    ("missing_source_file", "data_pipeline", "source_csv"),
    ("schema_column_rename", "schema_contract", "source_csv"),
    ("bad_sql_commit", "sql_transform", "sales_summary"),
    ("gcp_service_quota_outage", "gcp_service", "source_csv"),
    ("auth_permission_failure", "auth_connectivity", "cloud_sql_sales"),
    ("config_mismatch", "infra_config", "ingest_sales"),
    ("api_dependency_outage", "api_dependency", "email_verify_api"),
    ("data_quality_failure", "data_quality", "sales_raw"),
    ("app_code_bug", "app_code", "ingest_sales"),
])
def test_all_nine_domains_use_grounded_causal_chains(healthy, tmp_path, fault, domain, component):
    bundle = copy_healthy_bundle(healthy, tmp_path / "fault")
    get_catalog_fault(fault).inject(bundle, 1)
    diagnosis, trace = run(bundle)
    assert diagnosis["status"] == "diagnosed"
    assert diagnosis["failure_domain"] == domain
    assert diagnosis["first_affected_component"] == component
    assert trace["playbooks"][-1] == domain
    assert len(diagnosis["causal_chain"]) >= 2
    assert all(step in {claim["statement"] for claim in diagnosis["claims"]} for step in diagnosis["causal_chain"])
    assert diagnosis["severity_justification"]["unknowns"]
    assert set(diagnosis["impact"]["affected"]).isdisjoint(diagnosis["impact"]["potential"])


@pytest.mark.parametrize(("fault", "status"), [
    ("false_alarm", "false_alarm"),
    ("missing_evidence_case", "inconclusive"),
])
def test_health_requires_positive_evidence(healthy, tmp_path, fault, status):
    bundle = copy_healthy_bundle(healthy, tmp_path / "fault")
    get_catalog_fault(fault).inject(bundle, 1)
    diagnosis, _ = run(bundle)
    assert diagnosis["status"] == status
    if status == "false_alarm":
        assert diagnosis["severity"] == "none"
        assert len(diagnosis["claims"][0]["evidence"]) == 3
    else:
        assert diagnosis["severity"] != "none"
        assert diagnosis["missing_evidence"]


def test_unknown_mechanism_uses_other_and_competing_causes_are_inconclusive(healthy, tmp_path):
    bundle = copy_healthy_bundle(healthy, tmp_path / "fault")
    get_catalog_fault("schema_column_rename").inject(bundle, 1)
    log = bundle / "logs" / "pipeline.log"
    original = log.read_text()
    row = next(line for line in original.splitlines() if " ERROR validate " in line)
    timeout = row.split(" ERROR ", 1)[0] + " ERROR validate validation timed out"
    log.write_text(original.replace(row, row + "\n" + timeout))
    diagnosis, _ = run(bundle)
    assert diagnosis["status"] == "inconclusive"
    assert "Competing" in diagnosis["missing_evidence"][0]
    assert not any(claim["type"] == "cause" for claim in diagnosis["claims"])

    log.write_text(original.replace(row, timeout))
    path = bundle / "runs" / "pipeline_runs.json"
    runs = json.loads(path.read_text())
    runs[-1]["error"] = "validation timed out"
    path.write_text(json.dumps(runs))
    diagnosis, trace = run(bundle)
    assert diagnosis["status"] == "diagnosed"
    assert diagnosis["failure_domain"] == "other"
    assert "generic" in trace["playbooks"]


def test_confidence_weights_and_penalties():
    score = confidence(independent_sources=2, ruled_out_share=0.5, timeline=True, direct=True,
                       contradiction=True, dropped=True)
    assert score["score"] == 0.625
    assert score["level"] == "medium"
    missing_time = confidence(independent_sources=1, ruled_out_share=0, timeline=False, direct=True,
                              contradiction=False, dropped=False)
    assert missing_time["score"] == 0.20
    assert missing_time["level"] == "low"
