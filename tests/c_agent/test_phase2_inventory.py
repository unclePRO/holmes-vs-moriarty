"""Independent structural cases with names absent from the practice fixtures."""

import json

from agent.core.diagnostic_evidence import Reads
from agent.core.diagnostic_inventory import reason_from_inventory
from agent.core.evidence_collection import inventory
from agent.core.observations import Observations


def envelope(call_id, path, output, tool="read_file_head"):
    return {"call_id": call_id, "tool": tool, "args": {"path": path, "n": 16},
            "ok": True, "truncated": False, "flags": [], "output": output}


def inspect(sample, *, table="nebula", path="data/incoming/nebula.csv", failed=True, extra_schema=None):
    schema = {"tables": {table: {"source_path": path, "columns": [
        {"name": "event_id", "type": "integer", "nullable": False},
        {"name": "event_date", "type": "date", "nullable": False},
    ]}}}
    if extra_schema:
        schema["tables"].update(extra_schema)
    run = {"run_id": "r-9", "status": "failed" if failed else "success",
           "failed_input": path if failed else None, "started_at": "2026-04-17T03:00:00"}
    reads = Reads(tables=envelope(1, "tables/schema.json", json.dumps(schema), "read_config"),
                  **{"sample-data": envelope(2, path, sample)},
                  runs=envelope(3, "runs", json.dumps([run]), "read_runs"))
    alert = {"time": "2026-04-17T03:30:00", "signal": "unexpected delivery"}
    report = inventory(reads, {}, run, alert)
    found = Observations()
    reason_from_inventory(reads, report, run, alert, found)
    return found


def test_unfamiliar_table_invalid_date_is_causal_only_with_failed_input():
    sample = "event_id,event_date\n7,not-a-date"
    found = inspect(sample)
    assert any(row["status"] == "violated" for row in found.records)
    assert len(found.candidates) == 1
    assert found.candidates[0].domain == "schema_contract"
    assert {ref["call_id"] for ref in found.candidates[0].evidence} == {1, 2, 3}
    healthy = inspect(sample, failed=False)
    assert healthy.records and not healthy.candidates


def test_bad_width_and_integer_are_observed_without_guessing_a_cause():
    for sample in ("event_id,event_date\n8,2026-04-17,extra", "event_id,event_date\nnope,2026-04-17"):
        found = inspect(sample, failed=False)
        assert found.records and not found.candidates


def test_healthy_rows_and_unlinked_schema_do_not_produce_findings():
    assert not inspect("event_id,event_date\n8,2026-04-17").records
    unlinked = inspect("event_id,event_date\n8,invalid", table="orbit",
                       path="data/incoming/elsewhere.csv")
    assert unlinked.records  # An explicit source path is safe even when names differ.


def test_ambiguous_filename_does_not_infer_schema_relationship():
    found = inspect("event_id,event_date\n8,invalid", path="data/incoming/not-nebula.csv",
                    extra_schema={"other": {"source_path": "data/incoming/not-nebula.csv",
                                            "columns": [{"name": "extra", "type": "integer"}]}})
    assert not found.records and not found.candidates
