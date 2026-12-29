"""Minimal pairs for check scope, conflicting outcomes and mechanism classification."""
import json

import pytest

from agent.core.contract_observations import inspect_contract_failures
from agent.core.diagnostic_evidence import Reads, classify_row
from agent.core.layout import Layout
from agent.core.observations import Observations


@pytest.mark.parametrize(
    ("report_run", "outcome", "expected"),
    [("live-run", "failed", "diagnosis"), ("old-run", "failed", "unresolved"),
     ("live-run", "passed", "contradiction")],
)
def test_data_quality_check_requires_current_run_agreement(report_run, outcome, expected):
    reads = Reads({
        "pipeline": {"ok": True, "call_id": 1, "flags": [], "truncated": False,
                     "output": "2026-01-02T09:01:00 WARN load interval_width failed: 4 values breach allowed width"},
        "quality": {"ok": True, "call_id": 2, "flags": [], "truncated": False, "output": json.dumps({
            "run_id": report_run, "table": "measurements",
            "checks": [{"name": "interval_width", "status": outcome}],
        })},
    })
    reads.layout = Layout(raw="measurements")
    findings = Observations()
    inspect_contract_failures(
        reads, {"run_id": "live-run", "started_at": "2026-01-02T09:00:00", "status": "success"},
        {"time": "2026-01-02T09:05:00"}, findings,
    )
    assert bool(findings.candidates) == (expected == "diagnosis")
    assert findings.conflicting == (expected == "contradiction")


@pytest.mark.parametrize(
    ("step", "message", "domain", "component"),
    [
        ("fetch", "Reader halted: deflate payload truncated mid-block", "data_pipeline", "incoming"),
        ("aggregate", "ZeroDivisionError: division by zero in src/rollup.py", "app_code", "daily_job"),
        ("aggregate", "SQLSTATE 22012: division by zero", "sql_transform", "daily_table"),
    ],
)
def test_execution_context_selects_domain(step, message, domain, component):
    reads = Reads()
    reads.layout = Layout(source="incoming", step="daily_job", summary="daily_table")
    assert classify_row(reads, step, message) == (domain, component)
