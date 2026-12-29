"""Connect the investigation loop to Member D's read-only registry."""
import json
import re

from agent.core.layout import resolve_layout, totals_query
from agent.core.practice_evidence import PRACTICE_TOOLS, usable_result
from agent.core.quality_tools import approved_reads


def _repair_quarantined(text: str):
    """Recover pretty-printed alert JSON after Member D's tripwire removed a line."""
    kept = "\n".join(line for line in text.splitlines() if "[QUARANTINED]" not in line)
    return json.loads(re.sub(r",(\s*[}\]])", r"\1", kept))


class RoleDTools:
    def __init__(self, bundle, budget=None, *, start_call_id=1):
        from agent import tools

        if not hasattr(tools, "BundleAdapter") or not hasattr(tools, "ToolRegistry"):
            raise ValueError("Member D's BundleAdapter and ToolRegistry are missing. Use a checkout with origin/role-d's tools.")
        self.registry = tools.ToolRegistry(tools.BundleAdapter(bundle), start_call_id=start_call_id)
        self._observed_revisions = set()
        self._discovered = None
        self.budget = budget
        self._table_schema = None
        self._summary_header = ""

    def alerts(self) -> tuple[list[dict], dict]:
        envelope = self.registry.call("read_file_head", path="incident.json", n=500)
        if not envelope["ok"] or envelope["truncated"]:
            raise ValueError("Member D's tools could not safely read a complete incident.json.")
        try:
            alerts = _repair_quarantined(envelope["output"]) if envelope["flags"] else json.loads(envelope["output"])
        except ValueError:
            raise ValueError("incident.json is not readable JSON after unsafe text was removed.") from None
        if isinstance(alerts, dict):
            alerts = alerts["alerts"] if isinstance(alerts.get("alerts"), list) else [alerts]
        if not isinstance(alerts, list) or not alerts:
            raise ValueError("The bundle has no alerts to investigate (incident.json is empty).")
        from agent.core.loop import validate_contract

        for alert in alerts:
            if envelope["flags"] and isinstance(alert, dict):
                alert.setdefault("signal", "[QUARANTINED] The alert text looked like an instruction and was removed.")
            validate_contract("alert", alert)
        if len({alert["alert_id"] for alert in alerts}) != len(alerts):
            raise ValueError("Alert IDs must be unique within a bundle.")
        return alerts, envelope

    def discover(self) -> dict:
        """List the bundle and read its dependency map once, then fix the approved reads."""
        if self._discovered is None:
            self._discovered = {}
            files = []
            lineage = None
            if self.budget is None or self.budget.allow_call():
                listing = self.registry.call("list_files", dir=".")
                self._discovered["listing"] = listing
                files = listing["output"].splitlines() if listing["ok"] else []
            if self.budget is None or self.budget.allow_call():
                lineage, envelope = self.lineage()
                self._discovered["lineage"] = envelope
            self.layout = resolve_layout(lineage, files)
            self.reads = approved_reads(self.layout)
        return self._discovered

    def scope(self, alert):
        discovered = self.discover()
        listing = discovered.get("listing")
        lineage = discovered.get("lineage")
        try:
            graph = json.loads(lineage["output"]) if lineage and usable_result(lineage) else {}
        except ValueError:
            graph = {}
        graph = graph if isinstance(graph, dict) else {}
        paths = listing["output"].splitlines() if listing and listing["ok"] else []
        self.layout = resolve_layout(graph, paths, alert["signal"])
        self._table_schema = None
        self._summary_header = ""
        self.reads = approved_reads(self.layout)
        return self.layout

    def bundle_layout(self):
        self.discover()
        return self.layout

    def call(self, name: str, args: dict) -> dict:
        self.discover()
        approved = (name, args) in self.reads.values() or (
            name in PRACTICE_TOOLS and args == PRACTICE_TOOLS[name][1]
        )
        if name == "git_show":
            approved = set(args) == {"commit"} and isinstance(args["commit"], str) and args["commit"] in self._observed_revisions
        if not approved:
            return self.registry.call("unavailable_practice_tool", requested_tool=name)
        result = self.registry.call(name, **args)
        if name == "git_log" and usable_result(result):
            self._observed_revisions = set(re.findall(r"(?m)^[0-9a-f]{40}(?= )", result["output"]))
        if name == "read_file_head" and usable_result(result):
            if args["path"] == "tables/schema.json":
                self._table_schema = result["output"]
            elif args["path"] == f"tables/{self.layout.summary}.csv" and result["output"]:
                self._summary_header = result["output"].splitlines()[0]
            if self._table_schema:
                self.reads = approved_reads(self.layout, totals_query(self.layout, self._table_schema, self._summary_header))
        return result

    def verify_claims(self, claims: list[dict], results: list[dict]) -> dict:
        from agent.verifier import verify_claims

        return verify_claims(claims, tool_results=[result for result in results if usable_result(result)])

    def lineage(self) -> tuple[dict | None, dict]:
        envelope = self.registry.call("lineage")
        if not usable_result(envelope):
            return None, envelope
        try:
            data = json.loads(envelope["output"])
        except ValueError:
            return None, envelope
        return (data if isinstance(data, dict) else None), envelope
