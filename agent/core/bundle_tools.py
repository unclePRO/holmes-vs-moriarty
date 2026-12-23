"""Connect the investigation loop to Member D's read-only registry."""
import json

from agent.core.practice_evidence import PRACTICE_TOOLS, usable_result


class RoleDTools:
    def __init__(self, bundle):
        from agent import tools

        if not hasattr(tools, "BundleAdapter") or not hasattr(tools, "ToolRegistry"):
            raise ValueError("Member D's BundleAdapter and ToolRegistry are missing. Use a checkout with origin/role-d's tools.")
        self.registry = tools.ToolRegistry(tools.BundleAdapter(bundle))

    def alerts(self) -> tuple[list[dict], dict]:
        envelope = self.registry.call("read_file_head", path="incident.json", n=500)
        if not envelope["ok"] or envelope["truncated"] or envelope["flags"]:
            raise ValueError("Member D's tools could not safely read a complete incident.json.")
        alerts = json.loads(envelope["output"])
        if not isinstance(alerts, list) or len(alerts) != 1:
            raise ValueError("Goal 4 requires a practice bundle with exactly one alert.")
        return alerts, envelope

    def call(self, name: str, args: dict) -> dict:
        spec = PRACTICE_TOOLS.get(name)
        if spec is None or args != spec[1]:
            # Obtain the standard failure envelope without dispatching an unapproved read.
            return self.registry.call("unavailable_practice_tool", requested_tool=name)
        return self.registry.call(name, **args)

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
