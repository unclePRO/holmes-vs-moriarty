from __future__ import annotations

import time

from fastapi.testclient import TestClient

from bundle_gen.make_bundle import build
from faults.base import copy_healthy_bundle, get_catalog_fault
from platform_api.app import create_app
from platform_api.core.config import Settings


def test_role_d_remediation_trust_and_simulation(tmp_path):
    practice = tmp_path / "practice"
    healthy = tmp_path / "healthy"
    build(healthy, 1)
    bundle = practice / "supported"
    get_catalog_fault("schema_column_rename").inject(copy_healthy_bundle(healthy, bundle), 1)
    false_bundle = practice / "false_alarm"
    get_catalog_fault("false_alarm").inject(copy_healthy_bundle(healthy, false_bundle), 1)

    with TestClient(create_app(Settings(data=tmp_path / "data", practice=practice, web=tmp_path / "web")),
                    base_url="http://127.0.0.1:8000") as client:
        case = None
        job = None
        for bundle in client.get("/api/bundles").json():
            candidate = client.post("/api/cases", json={"bundle_id": bundle["bundle_id"]}).json()
            candidate_job = client.post(f"/api/cases/{candidate['case_id']}/runs", json={"mode": "offline", "level": 2}).json()
            for _ in range(600):
                candidate_job = client.get(f"/api/jobs/{candidate_job['job_id']}").json()
                if candidate_job["state"] not in {"queued", "running"}:
                    break
                time.sleep(0.05)
            candidate_case = client.get(f"/api/cases/{candidate['case_id']}").json()
            if candidate_case["latest_run"]["diagnosis_status"] == "diagnosed":
                case, job = candidate, candidate_job
                break
        assert case is not None and job["state"] == "completed"
        run_id = job["run_id"]

        remediation = client.get(f"/api/cases/{case['case_id']}/runs/{run_id}/remediation")
        assert remediation.status_code == 200
        view = remediation.json()
        assert view["proposal_id"]
        assert view["applied"] is False
        assert "approve" in view["allowed_actions"]

        trust = client.get(f"/api/cases/{case['case_id']}/runs/{run_id}/trust")
        assert trust.status_code == 200
        assert trust.json()["human_oversight"]["applied"] is False
        assert "production_outcome" in trust.json()["verification_scope"]

        result = client.post(f"/api/cases/{case['case_id']}/runs/{run_id}/simulate",
                             json={"proposal_id": view["proposal_id"], "revision": view["revision"]})
        assert result.status_code == 200
        assert result.json()["applied"] is False
        assert result.json()["checks"]
        assert client.post(f"/api/cases/{case['case_id']}/runs/{run_id}/simulate",
                           json={"revision": view["revision"] + 1}).status_code == 409
        assert client.post(f"/api/cases/{case['case_id']}/runs/{run_id}/simulate",
                           json={"check_categories": ["arbitrary_code"]}).status_code == 422
        assert client.get(f"/api/cases/{case['case_id']}/runs/{run_id}/revisions").status_code == 200
        assert client.get(f"/api/cases/{case['case_id']}/runs/{run_id}/dossier").status_code == 200

        rejected = client.post(f"/api/cases/{case['case_id']}/runs/{run_id}/review",
                               json={"decision": "reject", "reviewer": "Local reviewer",
                                     "reason": "Needs owner confirmation", "seen": view["seal"]["package_sha256"]})
        assert rejected.status_code == 200
        assert rejected.json()["run"]["approval_state"] == "rejected"

        found_false = False
        for bundle in client.get("/api/bundles").json():
            candidate = client.post("/api/cases", json={"bundle_id": bundle["bundle_id"]}).json()
            false_job = client.post(f"/api/cases/{candidate['case_id']}/runs", json={"level": 2}).json()
            for _ in range(600):
                false_job = client.get(f"/api/jobs/{false_job['job_id']}").json()
                if false_job["state"] not in {"queued", "running"}:
                    break
                time.sleep(0.05)
            false_run = client.get(f"/api/cases/{candidate['case_id']}").json()["latest_run"]
            if false_run["diagnosis_status"] == "false_alarm":
                false_view = client.get(
                    f"/api/cases/{candidate['case_id']}/runs/{false_run['run_id']}/remediation").json()
                assert false_view["gate"]["status"] == "not_applicable"
                assert "send_back" not in false_view["allowed_actions"]
                found_false = True
                break
        assert found_false


def test_checking_the_fix_again_is_a_fresh_check(tmp_path):
    practice, healthy = tmp_path / "practice", tmp_path / "healthy"
    build(healthy, 1)
    get_catalog_fault("bad_sql_commit").inject(copy_healthy_bundle(healthy, practice / "one"), 1)
    with TestClient(create_app(Settings(data=tmp_path / "data", practice=practice, web=tmp_path / "web")), base_url="http://127.0.0.1:8000") as client:
        case = client.post("/api/cases", json={"bundle_id": client.get("/api/bundles").json()[0]["bundle_id"]}).json()["case_id"]
        job = client.post(f"/api/cases/{case}/runs", json={"level": 2}).json()
        while client.get(f"/api/jobs/{job['job_id']}").json()["state"] in {"queued", "running"}:
            time.sleep(0.05)
        base = f"/api/cases/{case}/runs/{job['run_id']}"
        check = lambda: {row["kind"]: row["status"] for row in client.post(f"{base}/simulate", json={}).json()["checks"]}  # noqa: E731
        assert check()["package_integrity"] == check()["patch_applicability"] == "pass"
        evidence = client.app.state.platform.store.files(case, job["run_id"]).bundle / "logs" / "pipeline.log"
        evidence.write_text(evidence.read_text(encoding="utf-8") + "changed later\n", encoding="utf-8")
        assert check()["package_integrity"] == "fail"
        assert client.get(f"{base}/revisions/compare-fix?base=1&target=1").json()["proposal_changes"] == {}
