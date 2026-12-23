"""Read-only synthetic implementation of the tools.call interface."""
import json
from pathlib import Path

DEMO_BUNDLE = Path(__file__).with_name("demo_bundle")
TOOL_NAME = "check_schema"
TABLE_NAME = "sales_raw"


class MockToolRegistry:
    def __init__(self):
        self._next_call_id = 1

    def call(self, name: str, args: dict) -> dict:
        available = name == TOOL_NAME and args == {"table": TABLE_NAME}
        output = (
            json.dumps({
                "component": "daily_sales_ingest.validate",
                "expected_columns": ["order_id", "amount"],
                "observed_columns": ["order_id", "amt"],
                "validation_status": "failed",
            })
            if available else "Demo tool or arguments unavailable."
        )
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
