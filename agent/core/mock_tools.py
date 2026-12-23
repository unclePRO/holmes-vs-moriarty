"""Read-only synthetic implementation of the tools.call interface."""
import json
from pathlib import Path

DEMO_BUNDLE = Path(__file__).with_name("demo_bundle")
TOOL_NAME = "check_schema"
TABLE_NAME = "sales_raw"
TOOL_SPECS = {
    TOOL_NAME: ("Compare expected and observed input columns.", {"table": TABLE_NAME}),
    "read_runs": ("Read the latest synthetic pipeline run.", {"n": 1}),
    "read_logs": ("Read one synthetic validation log entry.", {"file": "logs/pipeline.log", "n": 1}),
}


class MockToolRegistry:
    def __init__(self):
        self._next_call_id = 1

    def call(self, name: str, args: dict) -> dict:
        spec = TOOL_SPECS.get(name)
        available = spec is not None and args == spec[1]
        output = self._output(name) if available else "Demo tool or arguments unavailable."
        result = {
            "call_id": self._next_call_id,
            "tool": name,
            "args": args,
            "ok": available,
            "output": output,
            "truncated": False,
            "flags": [],
        }
        self._next_call_id += 1
        return result

    def _output(self, name: str) -> str:
        if name == "read_runs":
            return json.dumps({
                "run_id": "demo-sales-run",
                "status": "failed",
                "failed_step": "daily_sales_ingest.validate",
            })
        if name == "read_logs":
            return (
                "2026-12-23T06:04:00+05:30 ERROR daily_sales_ingest.validate "
                "Input schema validation failed before loading sales_raw. reason=schema_mismatch"
            )
        return json.dumps({
            "component": "daily_sales_ingest.validate",
            "expected_columns": ["order_id", "amount"],
            "observed_columns": ["order_id", "amt"],
            "validation_status": "failed",
        })
