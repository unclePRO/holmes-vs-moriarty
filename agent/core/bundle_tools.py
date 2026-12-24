"""Connect the investigation loop to Member D's read-only registry."""
import json

from agent.core.practice_evidence import PRACTICE_TOOLS, usable_result
from agent.core.quality_tools import QUALITY_READS
import re


class RoleDTools:
    def __init__(self, bundle):
        from agent import tools

        if not hasattr(tools, "BundleAdapter") or not hasattr(tools, "ToolRegistry"):
            raise ValueError("Member D's BundleAdapter and ToolRegistry are missing. Use a checkout with origin/role-d's tools.")
        self.registry = tools.ToolRegistry(tools.BundleAdapter(bundle))
        self._observed_revision = None

    def alerts(self) -> tuple[list[dict], dict]:
        envelope = self.registry.call("read_file_head", path="incident.json", n=500)
        if not envelope["ok"] or envelope["truncated"] or envelope["flags"]:
            raise ValueError("Member D's tools could not safely read a complete incident.json.")
        alerts = json.loads(envelope["output"])
        if not isinstance(alerts, list) or len(alerts) != 1:
            raise ValueError("HOLMES currently requires a practice bundle with exactly one alert.")
        return alerts, envelope

    def call(self, name: str, args: dict) -> dict:
        approved = (name, args) in QUALITY_READS.values() or (
            name in PRACTICE_TOOLS and args == PRACTICE_TOOLS[name][1]
        )
        if name == "git_show":
            approved = bool(self._observed_revision) and args == {"commit": self._observed_revision}
        if not approved:
            return self.registry.call("unavailable_practice_tool", requested_tool=name)
        result = self.registry.call(name, **args)
        if name == "git_log" and usable_result(result):
            match = re.match(r"[0-9a-f]{40}\b", result["output"])
            self._observed_revision = match[0] if match else None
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
