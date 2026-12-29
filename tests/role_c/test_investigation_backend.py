"""Comprehensive backend & API tests for Role C Investigation Studio (Goals 1–6)."""
from __future__ import annotations

import json
from pathlib import Path
import threading
import urllib.error
import urllib.request

import pytest

from platform_api.dev_server import create_server
from platform_api.services.investigation.adapter import build_investigation_view
from platform_api.services.investigation.memory import IncidentMemoryStore, compute_fingerprint, view_to_memory_record
from platform_api.services.investigation.playbooks import list_playbooks
from platform_api.services.investigation.revision_diff import compare_revisions
from platform_api.services.investigation.service import InvestigationService

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = ROOT / "traces" / "samples"


def _load_sample(name: str) -> tuple[dict, dict]:
    folder = SAMPLES / name
    diag = json.loads((folder / "diagnosis.json").read_text(encoding="utf-8"))
    trace_file = next(p for p in sorted(folder.glob("*.json")) if p.name != "diagnosis.json")
    trace = json.loads(trace_file.read_text(encoding="utf-8"))
    return diag, trace


def test_all_real_sample_traces_normalize_cleanly():
    svc = InvestigationService(trace_roots=[SAMPLES])
    cases = svc.list_cases()
    assert len(cases) == 10
    for c in cases:
        view = svc.get_investigation(c.case_id, c.run_id)
        assert view is not None
        assert view.schema_version == "1.0.0"
        assert view.execution_mode == "recorded_replay"
        assert view.status in {"diagnosed", "false_alarm", "inconclusive"}
        assert len(view.evidence) >= 1
        assert len(view.events) >= 1
        # No raw host absolute path leaks
        serialized = view.model_dump_json()
        assert "/Users/" not in serialized


def test_diagnosed_grouped_alerts_and_digital_twin():
    diag, trace = _load_sample("practice_06_grouped_alerts")
    view = build_investigation_view(
        case_id="practice_06_grouped_alerts",
        run_id="run-1",
        diagnosis=diag,
        trace=trace,
    )
    assert view.status == "diagnosed"
    assert len(view.alerts) == 2
    assert {a.role for a in view.alerts} == {"primary", "grouped_secondary"}
    assert view.pipeline.lineage_available is True
    assert len(view.pipeline.nodes) >= 2
    assert len(view.pipeline.edges) >= 1
    first_nodes = [n for n in view.pipeline.nodes if n.is_first_affected]
    assert len(first_nodes) == 1
    assert first_nodes[0].component_id == diag["first_affected_component"]
    # Three-lane clock separation: tool reads explicitly mark time unavailable
    investigator_reads = [e for e in view.events if e.lane == "investigator" and e.event_type == "evidence_read"]
    assert investigator_reads
    assert all(e.time_display == "time unavailable" for e in investigator_reads)


def test_false_alarm_not_painted_as_incident():
    diag, trace = _load_sample("practice_04_false_alarm")
    view = build_investigation_view(case_id="fa", run_id="run-1", diagnosis=diag, trace=trace)
    assert view.status == "false_alarm"
    assert not any(n.is_first_affected for n in view.pipeline.nodes)
    assert not any(n.is_observed_affected for n in view.pipeline.nodes)


def test_inconclusive_missing_evidence_and_no_invented_proof():
    diag, trace = _load_sample("practice_05_missing_evidence")
    view = build_investigation_view(case_id="inc", run_id="run-1", diagnosis=diag, trace=trace)
    assert view.status == "inconclusive"
    assert "inconclusive" in view.causal_graph.note.lower()
    assert not any(n.kind == "root_cause" for n in view.causal_graph.nodes)


def test_unrelated_alerts_stay_ungrouped():
    diag, trace = _load_sample("practice_09_unrelated_alerts")
    view = build_investigation_view(case_id="unrel", run_id="run-1", diagnosis=diag, trace=trace)
    assert any(a.role == "ungrouped" for a in view.alerts)
    assert any(g.kind == "ungrouped" for g in view.alert_groups)


def test_cross_bundle_alert_id_collision_prevention():
    d1, t1 = _load_sample("practice_01_schema_mismatch")
    d2, t2 = _load_sample("practice_02_pipeline_failure")
    v1 = build_investigation_view(case_id="bundle-a", run_id="run-1", diagnosis=d1, trace=t1)
    v2 = build_investigation_view(case_id="bundle-b", run_id="run-1", diagnosis=d2, trace=t2)
    assert v1.alerts[0].alert_id == v2.alerts[0].alert_id == "a1-1"
    assert v1.alerts[0].alert_key != v2.alerts[0].alert_key
    assert v1.evidence[0].evidence_id != v2.evidence[0].evidence_id


def test_missing_lineage_partial_trace_missing_budget_and_masking():
    diag = {
        "incident_id": "edge-1",
        "alert_group": ["a1"],
        "is_real_incident": True,
        "status": "diagnosed",
        "failure_domain": "auth_connectivity",
        "severity": "high",
        "severity_justification": {
            "business_impact": "Contact ops@example.com failed with api_key=sk-1234567890abcdef",
            "sla": "unknown",
            "downstream": ["sales_mart"],
            "status": "provisional",
            "evidence_call_ids": [99],  # malformed / unresolved citation
            "unknowns": [],
        },
        "first_affected_component": "ingest_job",
        "symptom": "Auth failure",
        "root_cause": "Secret token expired at /Users/alice/secret/key.pem",
        "causal_chain": [],
        "hypotheses": [],
        "claims": [
            {
                "id": "c1",
                "type": "cause",
                "statement": "Token failed",
                "evidence": [{"call_id": 99, "quote": "missing", "why_it_supports": "test"}],
            }
        ],
        "missing_evidence": [],
        "confidence": {"level": "low", "score": 0.4, "breakdown": {}},
        "verifier": {"claims_checked": 1, "dropped": 0},
        "budget": {"seconds": 1.2, "tokens": 0, "tool_calls": 2},
    }
    trace = {
        "tool_calls": [
            {
                "call_id": 1,
                "tool": "read_logs",
                "args": {"path": "logs/app.log"},
                "ok": True,
                "output": "password=supersecret postgres://admin:pass@db/prod",
                "truncated": True,
                "flags": ["possible_injection:logs/app.log:4"],
            }
        ]
    }
    view = build_investigation_view(case_id="edge-1", run_id="run-1", diagnosis=diag, trace=trace)
    assert view.pipeline.lineage_available is False
    assert view.pipeline.limitation is not None
    assert view.budget.tool_calls_limit is None
    assert view.budget.tool_calls_remaining is None
    assert "lineage" in view.missing_fields
    assert view.evidence[0].has_security_flag is True
    assert view.evidence[0].availability == "observed_partial"
    assert view.claims[0].citation_verified is False
    assert any("could not be resolved" in w for w in view.warnings)
    dumped = view.model_dump_json()
    assert "supersecret" not in dumped
    assert "sk-1234567890abcdef" not in dumped
    assert "ops@example.com" not in dumped
    assert "/Users/alice/" not in dumped


def test_lineage_cycle_handled_gracefully():
    diag = {
        "incident_id": "cyc",
        "status": "diagnosed",
        "failure_domain": "data_pipeline",
        "first_affected_component": "a",
        "severity": "medium",
        "symptom": "loop",
        "root_cause": "cycle test",
        "impact": {"affected": ["b"], "unaffected": ["c"]},
    }
    trace = {
        "report_lineage": {
            "tool": "lineage",
            "ok": True,
            "output": json.dumps(
                {
                    "components": [{"id": "a"}, {"id": "b"}, {"id": "c"}],
                    "edges": [{"from": "a", "to": "b"}, {"from": "b", "to": "a"}],
                }
            ),
        },
        "tool_calls": [],
    }
    view = build_investigation_view(case_id="cyc", run_id="run-1", diagnosis=diag, trace=trace)
    assert view.pipeline.has_cycles is True
    assert "c" in view.pipeline.disconnected_components
    statuses = {n.component_id: n.status for n in view.pipeline.nodes}
    assert statuses["a"] == "first_affected"
    assert statuses["b"] == "observed_degraded"
    assert statuses["c"] == "evidenced_healthy"


def test_provider_fallback_metadata_preserved():
    diag, trace = _load_sample("practice_01_schema_mismatch")
    view = build_investigation_view(
        case_id="fb",
        run_id="run-1",
        diagnosis=diag,
        trace={**trace, "hosted_requests": 2, "hosted_responses_validated": 1, "model_directed_reads": 1},
        manifest={"provider_fallback": True, "fallback_reason": "timeout", "mode": "gemini"},
    )
    assert view.budget.hosted_requests == 2
    assert view.budget.provider_fallback is True
    assert view.budget.fallback_reason == "timeout"


def test_memory_fingerprinting_deterministic_and_no_false_success():
    d1, t1 = _load_sample("practice_02_pipeline_failure")
    d2, t2 = _load_sample("practice_06_grouped_alerts")
    v1 = build_investigation_view(case_id="p02", run_id="r1", diagnosis=d1, trace=t1)
    v2 = build_investigation_view(case_id="p06", run_id="r1", diagnosis=d2, trace=t2)
    assert compute_fingerprint(v1).signature == compute_fingerprint(v1).signature
    store = IncidentMemoryStore()
    r1 = view_to_memory_record(v1)
    r2 = view_to_memory_record(v2)
    assert r1.outcome_verified is False
    assert r1.recorded_outcome == "outcome_not_recorded"
    store.upsert(r1)
    store.upsert(r2)
    matches = store.search(similar_to_case_id="p02", similar_to_run_id="r1")
    assert len(matches) == 1
    assert matches[0].case_id == "p06"
    assert matches[0].similarity_score is not None and matches[0].similarity_score > 0
    assert matches[0].match_explanations


def test_playbook_explorer_loads_real_yaml_playbooks():
    items = list_playbooks(include_remediation=True)
    diag = [p for p in items if p.kind == "diagnostic"]
    rem = [p for p in items if p.kind == "remediation"]
    assert len(diag) >= 8
    assert len(rem) >= 8
    assert any(p.name == "schema_contract" for p in diag)


def test_revision_comparison_engine():
    base_pkg = {
        "revision": 1,
        "approval": {"state": "pending"},
        "diagnosis": {
            "status": "inconclusive",
            "failure_domain": "other",
            "severity": "medium",
            "first_affected_component": "unknown",
            "root_cause": "Insufficient evidence",
        },
    }
    target_pkg = {
        "revision": 2,
        "approval": {"state": "pending", "question_type": "missing_evidence", "comment": "Check schema log"},
        "diagnosis": {
            "status": "diagnosed",
            "failure_domain": "schema_contract",
            "severity": "medium",
            "first_affected_component": "source_csv",
            "root_cause": "Column dropped",
        },
    }
    base_trc = {"tool_calls": [{"call_id": 1, "tool": "read_logs", "args": {"path": "logs/pipeline.log"}, "ok": True, "output": "ok"}]}
    target_trc = {
        "tool_calls": [
            {"call_id": 1, "tool": "read_logs", "args": {"path": "logs/pipeline.log"}, "ok": True, "output": "ok"},
            {"call_id": 2, "tool": "check_schema", "args": {"table": "sales"}, "ok": True, "output": "missing col"},
        ]
    }
    diff = compare_revisions(
        case_id="rev-case",
        run_id="run-1",
        base_revision=1,
        target_revision=2,
        base_package=base_pkg,
        target_package=target_pkg,
        base_trace=base_trc,
        target_trace=target_trc,
    )
    changed_fields = {c.field for c in diff.diagnosis_changes}
    unchanged_fields = {c.field for c in diff.unchanged_findings}
    assert {"status", "failure_domain", "first_affected_component", "root_cause"} <= changed_fields
    assert "severity" in unchanged_fields
    assert len(diff.evidence_added) == 1
    assert diff.evidence_unchanged_count == 1
    assert diff.review_questions


def test_dev_server_http_endpoints():
    server = create_server(host="127.0.0.1", port=0, trace_roots=[SAMPLES])
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        def fetch(path: str) -> dict:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=5) as resp:
                return json.loads(resp.read().decode("utf-8"))

        health = fetch("/api/health")
        assert health["status"] == "ok"
        cases = fetch("/api/cases")["cases"]
        assert len(cases) == 10
        inv = fetch(f"/api/cases/{cases[0]['case_id']}/runs/{cases[0]['run_id']}/investigation")
        assert inv["schema_version"] == "1.0.0"
        ev_page = fetch(f"/api/cases/{cases[0]['case_id']}/runs/{cases[0]['run_id']}/evidence?limit=3")
        assert len(ev_page["items"]) <= 3
        mem = fetch("/api/memory/incidents")
        assert mem["total"] == 10
        pbs = fetch("/api/memory/playbooks")
        assert pbs["total"] >= 16

        with pytest.raises(urllib.error.HTTPError) as exc:
            fetch("/api/cases/nonexistent/runs/run-1/investigation")
        assert exc.value.code == 404
    finally:
        server.shutdown()
        server.server_close()
