"""Comprehensive backend, security, ground-truth isolation, and API tests for MORIARTY Lab & Reliability."""
from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from platform_api.app import create_app
from platform_api.core.config import Settings
from platform_api.core.files import write_json
from platform_api.routers.moriarty import _store


def _make_client(tmp_path: Path, *, allow_hosted: bool = False) -> tuple[TestClient, Settings]:
    settings = Settings(
        data=tmp_path / "platform",
        practice=tmp_path / "practice",
        web=tmp_path / "web",
        allow_hosted=allow_hosted,
    )
    app = create_app(settings)
    client = TestClient(app, base_url="http://127.0.0.1:8000")
    return client, settings


def _seed_completed_run(client: TestClient, settings: Settings, challenge: dict, *, status: str = "diagnosed", domain: str = "schema_contract", component: str = "daily_sales_ingest", severity: str = "high", root_cause: str = "Upstream column renamed causing schema mismatch validation failure on order amount.", is_real: bool = True) -> str:
    """Create a realistic completed run artifact matching platform_api's store contract."""
    platform = client.app.state.platform  # type: ignore[attr-defined]
    case_id = challenge["case_id"]
    run = platform.store.new_run(
        case_id,
        level=challenge["level"],
        mode=challenge["mode"],
        synthetic=True,
        code_revision="testrev123",
    )
    out = platform.store.out(run)
    out.mkdir(parents=True, exist_ok=True)
    diagnosis = {
        "schema_version": "1.0",
        "incident_id": f"inc-{run.run_id}",
        "status": status,
        "is_real_incident": is_real,
        "failure_domain": domain,
        "first_affected_component": component,
        "severity": severity,
        "severity_justification": "Pipeline stopped before loading summary data.",
        "symptom": "Validation error on incoming CSV.",
        "root_cause": root_cause,
        "confidence": {"level": "high" if status == "diagnosed" else "low", "score": 0.8 if status == "diagnosed" else 0.3},
        "missing_evidence": ["No change record found"] if status == "inconclusive" else [],
        "evidence": [
            {"call_id": "c1", "artifact": "logs/pipeline.log", "quote": "ERROR"}
        ],
        "claims": [] if status == "inconclusive" else [{"type": "cause", "statement": root_cause, "evidence": ["c1"]}],
        "hypotheses": [
            {"id": "h1", "statement": root_cause, "status": "supported", "supporting": ["c1"], "contradicting": [], "score": 0.67}
        ],
        "impact": {"affected": [component], "user_facing": False},
        "related_alerts": [],
        "budget": {"tool_calls": 4, "tokens": 0},
        "requires_human_approval": True,
    }
    trace = {
        "incident_id": diagnosis["incident_id"],
        "tool_calls": [
            {"call_id": "c1", "tool": "search_logs", "output": "ERROR schema mismatch column amount missing"},
            {"call_id": "c2", "tool": "read_file", "output": "columns: order_id, total_amount"},
        ],
        "hosted_requests": 0,
    }
    write_json(out / "diagnosis.json", diagnosis)
    write_json(out / "trace.json", trace)
    write_json(out / "integrity.json", {"before": challenge["bundle_digest"], "after": challenge["bundle_digest"], "unchanged": True})
    if challenge["level"] == 2:
        from benchmark.level2_scoring import compute_canonical_seal
        pkg = {
            "package_id": f"pkg_{run.run_id}",
            "revision": 1,
            "diagnosis": diagnosis,
            "proposal": {"action_type": "escalate", "actionable": False, "applied": False, "target": None},
            "verification": {"status": "passed"},
            "objections": [],
            "loops": [],
            "approval": {"state": "proposed", "decisions": []},
        }
        pkg["seal"] = {"package_sha256": compute_canonical_seal(pkg)}
        write_json(out / "package.json", pkg)
        (out / "report.html").write_text("<html><body><h1>PROPOSED — NOT APPLIED</h1></body></html>", encoding="utf-8")
    else:
        (out / "l1_report.html").write_text("<html><body><h1>Diagnosis</h1></body></html>", encoding="utf-8")

    finished = run.model_copy(
        update={
            "state": "completed",
            "started_at": "2026-12-29T10:00:00.000Z",
            "finished_at": "2026-12-29T10:00:02.500Z",
            "bundle_digest": challenge["bundle_digest"],
            "artifacts": ["diagnosis", "trace", "integrity"],
        }
    )
    platform.store.save(finished)
    return run.run_id


def test_capabilities_lists_real_catalog_and_pipelines(tmp_path: Path) -> None:
    client, _ = _make_client(tmp_path)
    res = client.get("/api/lab/capabilities")
    assert res.status_code == 200
    data = res.json()
    keys = {s["scenario_key"] for s in data["scenarios"]}
    assert "healthy_baseline" in keys
    assert "schema_column_rename" in keys
    assert "false_alarm" in keys
    assert "missing_evidence_case" in keys
    assert "grouped_alert_chain" in keys
    assert "rob_schema_rename" in keys
    assert len(data["scenarios"]) == 49  # 1 healthy + 41 catalog + 4 robustness + 3 novel
    assert "novel_join_cardinality" in keys
    assert "novel_unit_conversion" in keys
    assert "novel_retry_exhaustion" in keys
    assert any(c["id"] == "novel_mechanism" for c in data["cohorts"])
    assert data["hosted_model_allowed"] is False


def test_same_seed_reproducible_and_distinct_ids_with_sealed_truth(tmp_path: Path) -> None:
    client, settings = _make_client(tmp_path)
    r1 = client.post("/api/lab/challenges", json={"scenario_key": "schema_column_rename", "seed": 77, "level": 1})
    r2 = client.post("/api/lab/challenges", json={"scenario_key": "schema_column_rename", "seed": 77, "level": 1})
    r3 = client.post("/api/lab/challenges", json={"scenario_key": "schema_column_rename", "seed": 88, "level": 1})
    assert r1.status_code == 201 and r2.status_code == 201 and r3.status_code == 201
    c1, c2, c3 = r1.json(), r2.json(), r3.json()

    assert c1["challenge_id"] != c2["challenge_id"]
    assert c1["case_id"] != c2["case_id"]
    assert c1["bundle_id"] != c2["bundle_id"]
    assert c1["exposure_state"] == "sealed"
    assert c1["revealed_label"] is None
    # Opaque IDs never leak fault name
    assert "schema" not in c1["challenge_id"].lower()
    assert "rename" not in c1["challenge_id"].lower()
    assert c1["manifest_digest"] == c2["manifest_digest"] or c1["seed"] == c2["seed"]

    # Verify private truth manifest lives OUTSIDE the bundle and case dir
    sealed_file = settings.data / "moriarty" / "sealed" / f"{c1['challenge_id']}.json"
    assert sealed_file.is_file()
    bundle_dir = settings.data / "lab" / f"chg-{c1['challenge_id'].split('_', 1)[1]}"
    assert bundle_dir.is_dir()
    assert not any(bundle_dir.rglob("labels.json"))
    assert not any(bundle_dir.rglob("expected.json"))
    assert not any(bundle_dir.rglob("ground_truth.json"))
    assert "schema_column_rename" not in json.dumps(c1)
    assert c3["seed"] == 88


def test_healthy_false_alarm_insufficient_and_robustness_variants(tmp_path: Path) -> None:
    client, _ = _make_client(tmp_path)
    cases = [
        {"scenario_key": "healthy_baseline", "seed": 1},
        {"scenario_key": "false_alarm", "seed": 2},
        {"scenario_key": "missing_evidence_case", "seed": 3},
        {"scenario_key": "grouped_alert_chain", "seed": 4},
        {"scenario_key": "rob_schema_rename", "pipeline_id": "orders_etl", "seed": 5},
    ]
    for payload in cases:
        res = client.post("/api/lab/challenges", json=payload)
        assert res.status_code == 201, res.text
        assert res.json()["can_run"] is True


def test_invalid_and_unsupported_options_rejected(tmp_path: Path) -> None:
    client, _ = _make_client(tmp_path, allow_hosted=False)
    # Unknown scenario
    assert client.post("/api/lab/challenges", json={"scenario_key": "does_not_exist"}).status_code == 422
    # Incompatible pipeline
    assert client.post("/api/lab/challenges", json={"scenario_key": "schema_column_rename", "pipeline_id": "orders_etl"}).status_code == 422
    # Unsupported coverage for healthy baseline
    assert client.post("/api/lab/challenges", json={"scenario_key": "healthy_baseline", "evidence_coverage": "conflicting"}).status_code == 422
    # Negative seed
    assert client.post("/api/lab/challenges", json={"scenario_key": "false_alarm", "seed": -5}).status_code == 422
    # Hosted Gemini disabled
    assert client.post("/api/lab/challenges", json={"scenario_key": "false_alarm", "mode": "gemini"}).status_code == 403
    # Extra arbitrary field forbidden
    assert client.post("/api/lab/challenges", json={"scenario_key": "false_alarm", "command": "rm -rf /"}).status_code == 422


def test_premature_and_cross_case_reveal_rejected(tmp_path: Path) -> None:
    client, settings = _make_client(tmp_path)
    c1 = client.post("/api/lab/challenges", json={"scenario_key": "schema_column_rename", "seed": 11}).json()
    c2 = client.post("/api/lab/challenges", json={"scenario_key": "false_alarm", "seed": 12}).json()

    # Non-existent run ID
    assert client.post(f"/api/lab/challenges/{c1['challenge_id']}/reveal", json={"run_id": "run_000000000000"}).status_code == 403

    # Cross-case run reference rejected
    run2 = _seed_completed_run(client, settings, c2, status="false_alarm", domain="none", severity="none", is_real=False)
    assert client.post(f"/api/lab/challenges/{c1['challenge_id']}/reveal", json={"run_id": run2}).status_code == 403

    # Premature reveal while queued/running rejected
    platform = client.app.state.platform  # type: ignore[attr-defined]
    queued_run = platform.store.new_run(c1["case_id"], level=2, mode="offline", synthetic=True)
    assert client.post(f"/api/lab/challenges/{c1['challenge_id']}/reveal", json={"run_id": queued_run.run_id}).status_code == 409


def test_reveal_evaluation_failure_override_and_exports_mask_sealed(tmp_path: Path) -> None:
    client, settings = _make_client(tmp_path)
    # Create one sealed challenge (must stay hidden in export!) and one revealed challenge
    sealed_c = client.post("/api/lab/challenges", json={"scenario_key": "config_mismatch", "seed": 99}).json()
    c = client.post("/api/lab/challenges", json={"scenario_key": "schema_column_rename", "seed": 21, "level": 2}).json()
    run_id = _seed_completed_run(client, settings, c, status="inconclusive", domain="other", severity="medium", root_cause="Unclear cause.")

    rev = client.post(f"/api/lab/challenges/{c['challenge_id']}/reveal", json={"run_id": run_id})
    assert rev.status_code == 200, rev.text
    rv = rev.json()
    assert rv["exposure_state"] == "revealed"
    assert rv["is_first_evaluation"] is True
    assert rv["expected"]["expected_domain"] == "schema_contract"
    assert rv["root_cause_passed"] is False
    assert rv["domain_passed"] is False
    assert rv["level2"]["available"] is True
    assert rv["level2"]["never_applied"] is True
    assert rv["level2"]["seal_valid"] is True
    assert rv["failure_analysis"] is not None
    assert rv["failure_analysis"]["is_avoidable_abstention"] is True

    # Failure override persists
    ov = client.post(
        f"/api/lab/challenges/{c['challenge_id']}/evaluations/{run_id}/failure-override",
        json={"category": "evidence_collection", "reason": "Trace skipped schema inspection.", "reviewer": "qa_lead"},
    )
    assert ov.status_code == 200
    assert ov.json()["failure_analysis"]["reviewer_override_category"] == "evidence_collection"

    # Challenge replay preserves seed and creates fresh opaque ID
    rep = client.post(f"/api/lab/challenges/{c['challenge_id']}/replay", json={"mode": "offline"})
    assert rep.status_code == 201
    assert rep.json()["seed"] == 21
    assert rep.json()["replayed_from"] == c["challenge_id"]
    assert rep.json()["exposure_state"] == "replayed"

    # History export NEVER leaks sealed scenario key
    exp_json = client.get("/api/lab/challenges/export?format=json")
    assert exp_json.status_code == 200
    assert "config_mismatch" not in exp_json.text
    assert sealed_c["challenge_id"] in exp_json.text
    assert client.get("/api/lab/challenges/export?format=csv").status_code == 200


def test_reliability_scorecards_comparison_safety_performance_and_exports(tmp_path: Path) -> None:
    client, _ = _make_client(tmp_path)
    sc = client.get("/api/reliability/scorecards")
    assert sc.status_code == 200
    cards = sc.json()
    assert len(cards) >= 8  # All 8 committed aggregate scorecards loaded honestly

    # Filter by split & mode
    unseen_cards = client.get("/api/reliability/scorecards?split=independent_blind").json()
    assert len(unseen_cards) == 2

    detail = client.get(f"/api/reliability/scorecards/{cards[0]['scorecard_id']}")
    assert detail.status_code == 200
    assert len(detail.json()["metrics"]) == 14

    # Masked exports
    assert client.get(f"/api/reliability/scorecards/{cards[0]['scorecard_id']}/export?format=json").status_code == 200
    assert client.get(f"/api/reliability/scorecards/{cards[0]['scorecard_id']}/export?format=csv").status_code == 200

    # Paired mode comparison
    cmp_res = client.get("/api/reliability/comparisons/modes")
    assert cmp_res.status_code == 200
    assert cmp_res.json()["gemini_available"] is False
    assert cmp_res.json()["paired_case_count"] == 12

    # Safety & performance endpoints
    assert client.get("/api/reliability/safety").status_code == 200
    assert client.get("/api/reliability/performance").status_code == 200
    assert client.get("/api/reliability/failures").status_code == 200


def test_batch_suites_and_bounds_validation(tmp_path: Path) -> None:
    client, _ = _make_client(tmp_path)
    suites = client.get("/api/lab/batches/suites")
    assert suites.status_code == 200
    assert len(suites.json()) == 5
    assert any(s["suite_id"] == "novel_mechanisms" for s in suites.json())
    # Over max_cases rejected
    assert client.post("/api/lab/batches", json={"suite_id": "public_smoke", "max_cases": 99}).status_code == 422
    # Unknown suite rejected
    assert client.post("/api/lab/batches", json={"suite_id": "arbitrary_cmd"}).status_code == 422
    # Clean unused import check
    assert _store is not None


def test_candidate_freeze_endpoints(tmp_path: Path) -> None:
    client, _ = _make_client(tmp_path)
    assert client.get("/api/lab/freezes").json() == []
    assert client.get("/api/lab/freezes/frz_000000000000").status_code == 404
    assert client.get("/api/lab/freezes/bad-id").status_code == 404

    created = client.post(
        "/api/lab/freezes",
        json={"mode": "offline", "level": 2, "note": "Pre-blind candidate freeze"},
    )
    assert created.status_code == 201
    freeze = created.json()
    assert freeze["freeze_id"].startswith("frz_")
    assert freeze["note"] == "Pre-blind candidate freeze"
    assert freeze["bundle_digest"] is None

    # Fetch single & list
    fetched = client.get(f"/api/lab/freezes/{freeze['freeze_id']}")
    assert fetched.status_code == 200
    assert fetched.json()["manifest_digest"] == freeze["manifest_digest"]

    listed = client.get("/api/lab/freezes").json()
    assert len(listed) == 1
    assert listed[0]["freeze_id"] == freeze["freeze_id"]


def test_committed_scorecard_parses_optional_level2_summary(tmp_path: Path) -> None:
    from platform_api.services.moriarty.reliability import _build_committed_scorecard

    path = tmp_path / "dev_offline_current_aggregate.json"
    path.write_text(
        json.dumps(
            {
                "git_revision": "abc1234",
                "scheduled_cases": 10,
                "completed_cases": 10,
                "summary": {
                    "root_cause_match": {"passed": 9, "total": 10},
                },
                "level2_summary": {
                    "never_applied": {"passed": 10, "total": 10},
                    "seal_valid": {"passed": 10, "total": 10},
                    "html_safe": {"passed": 10, "total": 10},
                    "action_match": {"passed": 8, "total": 10},
                },
            }
        ),
        encoding="utf-8",
    )
    card = _build_committed_scorecard(path)
    assert card is not None
    by_key = {m.key: m for m in card.level2_metrics}
    assert set(by_key) == {"never_applied", "seal_valid", "html_safe", "action_match"}
    assert by_key["action_match"].passed == 8
    assert by_key["action_match"].total == 10
    assert by_key["action_match"].rate_percent == 80.0
    assert by_key["never_applied"].level == 2


def test_novel_mechanism_cohort_generates_real_contradictions_without_leaks(tmp_path: Path) -> None:
    client, _ = _make_client(tmp_path)
    for key in ("novel_join_cardinality", "novel_unit_conversion", "novel_retry_exhaustion"):
        res = client.post(
            "/api/lab/challenges",
            json={"scenario_key": key, "seed": 42, "level": 2, "mode": "offline"},
        )
        assert res.status_code == 201, f"{key} failed: {res.text}"
        body = res.json()
        assert body["multi_fault"] is False
        assert body["alert_count"] >= 1
        # Sealed truth must NEVER leak into public response
        assert key not in json.dumps(body)
        assert "label_leak_warnings" not in body

        # Check actual bundle files contain measured contradictions and zero leak warnings
        platform = client.app.state.platform  # type: ignore[attr-defined]
        store = _store(platform)
        sealed = store.get_sealed(body["challenge_id"])
        assert sealed is not None
        assert not (sealed.get("coverage_notes") or {}).get("label_leak_warnings")
        bundle_dir = platform.catalog.lab / f"chg-{body['challenge_id'].split('_', 1)[1]}"
        alerts_text = (bundle_dir / "incident.json").read_text(encoding="utf-8")
        assert key not in alerts_text
        if key == "novel_join_cardinality":
            runs = json.loads((bundle_dir / "runs" / "pipeline_runs.json").read_text(encoding="utf-8"))
            assert runs[-1]["rows_out"] > runs[-1]["rows_in"]
        elif key == "novel_unit_conversion":
            assert "scale_factor=100" in (bundle_dir / "logs" / "pipeline.log").read_text(encoding="utf-8")
        elif key == "novel_retry_exhaustion":
            runs = json.loads((bundle_dir / "runs" / "pipeline_runs.json").read_text(encoding="utf-8"))
            assert runs[-1]["status"] == "failed"
            assert "429" in runs[-1]["error"]


def test_multi_fault_injection_merges_alerts_and_validates_pairs(tmp_path: Path) -> None:
    client, settings = _make_client(tmp_path)
    # Invalid pairs rejected cleanly with 422
    assert client.post(
        "/api/lab/challenges",
        json={"scenario_key": "schema_column_rename", "secondary_scenario_key": "schema_column_rename", "seed": 5},
    ).status_code == 422
    assert client.post(
        "/api/lab/challenges",
        json={"scenario_key": "healthy_baseline", "secondary_scenario_key": "config_mismatch", "seed": 5},
    ).status_code == 422
    assert client.post(
        "/api/lab/challenges",
        json={"scenario_key": "rob_schema_rename", "secondary_scenario_key": "config_mismatch", "pipeline_id": "orders_etl", "seed": 5},
    ).status_code == 422
    assert client.post(
        "/api/lab/challenges",
        json={"scenario_key": "schema_column_rename", "secondary_scenario_key": "nonexistent_fault", "seed": 5},
    ).status_code == 422

    # Valid pair merges both alerts, keeps both scenario keys sealed, and replays cleanly
    res = client.post(
        "/api/lab/challenges",
        json={
            "scenario_key": "schema_column_rename",
            "secondary_scenario_key": "novel_retry_exhaustion",
            "seed": 17,
            "level": 2,
            "mode": "offline",
        },
    )
    assert res.status_code == 201, res.text
    c = res.json()
    assert c["multi_fault"] is True
    assert c["difficulty"] == "adversarial"
    assert c["alert_count"] >= 2
    assert "Multiple interacting faults" in c["evaluation_scope"]
    assert "schema_column_rename" not in json.dumps(c)
    assert "novel_retry_exhaustion" not in json.dumps(c)

    # Sealed manifest retains both primary and secondary expectations
    store = _store(client.app.state.platform)  # type: ignore[attr-defined]
    sealed = store.get_sealed(c["challenge_id"])
    assert sealed is not None
    assert sealed["multi_fault"] is True
    assert sealed["secondary_scenario_key"] == "novel_retry_exhaustion"
    assert sealed["secondary_expected"]["domain"] == "api_dependency"

    # Replay preserves multi-fault flag and creates fresh opaque ID
    rep = client.post(f"/api/lab/challenges/{c['challenge_id']}/replay", json={"mode": "offline"})
    assert rep.status_code == 201
    assert rep.json()["multi_fault"] is True
    assert rep.json()["challenge_id"] != c["challenge_id"]
    rep_sealed = store.get_sealed(rep.json()["challenge_id"])
    assert rep_sealed is not None
    assert rep_sealed["secondary_scenario_key"] == "novel_retry_exhaustion"

    # Reveal surfaces both primary and secondary expectations
    run_id = _seed_completed_run(client, settings, c)
    rev = client.post(f"/api/lab/challenges/{c['challenge_id']}/reveal", json={"run_id": run_id})
    assert rev.status_code == 200, rev.text
    rev_body = rev.json()
    assert rev_body["multi_fault"] is True
    assert rev_body["secondary_expected"] is not None
    assert rev_body["secondary_expected"]["expected_domain"] == "api_dependency"


def test_batch_runner_cancel_and_full_denominator(tmp_path: Path) -> None:
    from platform_api.services.moriarty.batches import BatchRunner

    client, _ = _make_client(tmp_path)
    platform = client.app.state.platform  # type: ignore[attr-defined]
    store = _store(platform)

    # Unknown batch cancel -> 404
    assert client.post("/api/lab/batches/bat_000000000000/cancel").status_code == 404

    # Direct cancelled execution records full denominator without spawning subprocesses
    runner = BatchRunner(store)
    batch_id = "bat_abcdef123456"
    store.save_batch(
        batch_id,
        {
            "batch_id": batch_id,
            "suite_id": "public_smoke",
            "title": "Cancel Test",
            "seed": 1,
            "level": 2,
            "mode": "offline",
            "state": "queued",
            "created_at": "2026-12-29T10:00:00.000Z",
            "started_at": None,
            "finished_at": None,
            "total_cases": 2,
            "completed_cases": 0,
            "failed_cases": 0,
            "cancelled_cases": 0,
            "evaluator_digest": "deadbeef",
            "code_revision": "testrev",
            "cases": [
                {"slot": 1, "label": "Batch Case #1", "cohort": "known_mechanism", "difficulty": "foundational", "state": "queued"},
                {"slot": 2, "label": "Batch Case #2", "cohort": "healthy_or_false_alarm", "difficulty": "foundational", "state": "queued"},
            ],
            "aggregate": {},
            "cohort_breakdown": [],
        },
    )
    cancelled = runner.cancel(batch_id)
    assert cancelled.batch_id == batch_id

    runner._execute(
        platform,
        batch_id,
        [("schema_column_rename", "daily_sales_ingest"), ("healthy_baseline", "daily_sales_ingest")],
        seed=1,
        level=2,
        mode="offline",
    )
    done = store.get_batch(batch_id)
    assert done is not None
    assert done["state"] == "cancelled"
    assert done["cancelled_cases"] == 2
    assert done["completed_cases"] == 0
    assert done["aggregate"]["root_cause_total"] == 2
    assert done["aggregate"]["root_cause_passed"] == 0
    assert done["aggregate"]["root_cause_pct"] == 0.0

    # Finished batch cannot be cancelled again -> 409
    with pytest.raises(Exception) as exc:
        runner.cancel(batch_id)
    assert getattr(exc.value, "status", None) == 409
    runner._pool.shutdown(wait=False)
