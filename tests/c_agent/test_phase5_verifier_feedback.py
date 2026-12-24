from agent.core.verifier_feedback import scoped_verifier_conflicts


def test_verifier_contradiction_requires_same_component_time_and_current_run():
    conflict = {"call_ids": [1, 2], "observations": ["failed", "healthy"]}
    assessments = [{"assessment": {"contradictory_evidence": [conflict]}}]
    first = {"scope": "current", "run_id": "current", "completeness": "complete", "component": "relay",
             "timestamp": "2026-04-17T01:02:00", "source": "logs/relay.log",
             "evidence": {"call_id": 1, "quote": "failed"}}
    second = {**first, "source": "logs/receipt.log", "evidence": {"call_id": 2, "quote": "healthy"}}
    assert scoped_verifier_conflicts(assessments, {"observations": [first, second]}, {"run_id": "current"}) == [conflict]
    for change in ({"component": "other"}, {"timestamp": "2026-04-17T01:03:00"}, {"scope": "outside_run"},
                   {"source": first["source"]}):
        assert not scoped_verifier_conflicts(assessments, {"observations": [first, {**second, **change}]},
                                             {"run_id": "current"})
