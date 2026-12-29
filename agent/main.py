"""Run HOLMES against an incident bundle or the packaged mock demo."""
import argparse
import json
import os
from pathlib import Path
import re
import sys

from jsonschema.exceptions import ValidationError
from report.render_html import render

from agent.core.alert_grouping import primary_alert
from agent.core.bundle_tools import RoleDTools
from agent.core.budget import Budget
from agent.core.diagnostic_evidence import payload
from agent.core.llm_client import make_client
from agent.core.loop import investigate
from agent.core.mock_tools import DEMO_BUNDLE, MockToolRegistry


def _read_alerts(bundle: Path):
    return json.loads((bundle / "incident.json").read_text(encoding="utf-8"))


def _write_output(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True, help="Path to an incident bundle")
    parser.add_argument("--output", type=Path, help="Write diagnosis JSON to this file")
    parser.add_argument("--report", type=Path, help="Render Member A's HTML report alongside the diagnosis")
    parser.add_argument("--mock-tools", action="store_true", help="Use mock tools with a copy of the packaged demo")
    parser.add_argument("--synthetic", action="store_true", help="Confirm this practice bundle is synthetic before using Gemini")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--offline", action="store_true", help="Run the local investigation without an LLM API")
    mode.add_argument("--gemini", action="store_true", help="Require a configured Gemini client")
    args = parser.parse_args(argv)
    from dotenv import load_dotenv

    load_dotenv(dotenv_path=".env")  # Limits apply in offline mode too. Exported variables win.
    try:
        bundle = args.bundle.resolve()
        mock = args.mock_tools or bundle == DEMO_BUNDLE.resolve()
        selected_mode = os.environ.get("HOLMES_MODE", "auto" if mock else "offline")
        if args.offline:
            selected_mode = "offline"
        elif args.gemini:
            selected_mode = "gemini"
        if selected_mode not in {"offline", "gemini"} and not (mock and selected_mode == "auto"):
            raise ValueError("HOLMES_MODE must be offline or gemini for practice bundles.")
        if not mock and selected_mode == "gemini" and not (args.synthetic or os.getenv("HOLMES_SYNTHETIC") == "1"):
            raise ValueError("Confirm synthetic data with --synthetic or HOLMES_SYNTHETIC=1 before using Gemini.")
        alert_read = None
        if mock:
            alerts = _read_alerts(DEMO_BUNDLE)
            if _read_alerts(bundle) != alerts:
                raise ValueError("Mock tools require the packaged synthetic demo alert.")
            tools = MockToolRegistry()
        else:
            tools = RoleDTools(bundle, budget=Budget(used=1))
            alerts, alert_read = tools.alerts()
        client = make_client(selected_mode == "offline", require_gemini=selected_mode == "gemini", practice=not mock)
        tool_mode = "synthetic_mock" if mock else "role_d"
        print(f"HOLMES | client={client.label} | tools={tool_mode}", file=sys.stderr)
        primary = primary_alert(alerts, None if mock else tools.bundle_layout())
        diagnosis, trace = investigate(
            primary, client, tools, alert_read=alert_read,
            other_alerts=tuple(alert for alert in alerts if alert is not primary),
        )
        trace["tool_mode"] = tool_mode
        if "stop_reason" in trace:
            print(trace["stop_reason"], file=sys.stderr)
        incident_id = diagnosis["incident_id"]
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", incident_id):
            raise ValueError("The alert ID cannot be used as a trace filename.")
        trace_path = Path(os.getenv("TRACE_DIR", "traces")) / f"{incident_id}.json"
        paths = [path.resolve() for path in (args.output, args.report, trace_path) if path is not None]
        if len(set(paths)) != len(paths):
            raise ValueError("Choose separate paths for the diagnosis, report and trace.")
        if any(path.is_relative_to(bundle) for path in paths):
            raise ValueError("Choose output paths outside the read-only bundle.")
        if args.report:
            lineage = None
            if not mock:
                trace["report_lineage"] = next(
                    (result for result in trace["tool_calls"] if result["tool"] == "lineage"), None,
                )
                lineage = payload(trace["report_lineage"])
            _write_output(args.report, render(diagnosis, lineage))
        serialized = json.dumps(diagnosis, indent=2)
        if args.output:
            _write_output(args.output, serialized + "\n")
        _write_output(trace_path, json.dumps(trace, indent=2) + "\n")
        print(serialized)
    except (OSError, ValueError, ValidationError, RuntimeError, ImportError) as error:
        print(f"HOLMES failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
