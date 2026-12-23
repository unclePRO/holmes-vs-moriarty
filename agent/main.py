"""Run HOLMES against a synthetic practice bundle or the packaged mock demo."""
import argparse
import json
import os
from pathlib import Path
import re
import sys

from jsonschema.exceptions import ValidationError

from agent.core.bundle_tools import RoleDTools
from agent.core.llm_client import make_client
from agent.core.loop import investigate
from agent.core.mock_tools import DEMO_BUNDLE, MockToolRegistry


def _read_alerts(bundle: Path):
    return json.loads((bundle / "incident.json").read_text(encoding="utf-8"))


def _write_json(path: Path, payload: dict, bundle: Path) -> None:
    if path.resolve().is_relative_to(bundle):
        raise ValueError("Choose an output path outside the read-only bundle.")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True, help="Path to a synthetic incident bundle")
    parser.add_argument("--output", type=Path, help="Write diagnosis JSON to this file")
    parser.add_argument("--mock-tools", action="store_true", help="Use mock tools with a copy of the packaged demo")
    parser.add_argument("--synthetic", action="store_true", help="Confirm this practice bundle is synthetic before using Gemini")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--offline", action="store_true", help="Run the local investigation without an LLM API")
    mode.add_argument("--gemini", action="store_true", help="Require a configured Gemini client")
    args = parser.parse_args(argv)
    try:
        bundle = args.bundle.resolve()
        mock = args.mock_tools or bundle == DEMO_BUNDLE.resolve()
        client = make_client(args.offline, require_gemini=args.gemini, practice=not mock)
        if not mock and client.label == "gemini" and not args.synthetic:
            raise ValueError("Use --synthetic only if the practice bundle is safe to send to Gemini.")
        alert_read = None
        if mock:
            alerts = _read_alerts(DEMO_BUNDLE)
            if _read_alerts(bundle) != alerts:
                raise ValueError("Mock tools require the packaged synthetic demo alert.")
            tools = MockToolRegistry()
        else:
            tools = RoleDTools(bundle)
            alerts, alert_read = tools.alerts()
        tool_mode = "synthetic_mock" if mock else "role_d"
        print(f"HOLMES | client={client.label} | tools={tool_mode}", file=sys.stderr)
        diagnosis, trace = investigate(alerts[0], client, tools, alert_read=alert_read)
        trace["tool_mode"] = tool_mode
        if "stop_reason" in trace:
            print(trace["stop_reason"], file=sys.stderr)
        incident_id = diagnosis["incident_id"]
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", incident_id):
            raise ValueError("The alert ID cannot be used as a trace filename.")
        trace_path = Path(os.getenv("TRACE_DIR", "traces")) / f"{incident_id}.json"
        if args.output and args.output.resolve() == trace_path.resolve():
            raise ValueError("Choose separate paths for the diagnosis and trace.")
        if args.output:
            _write_json(args.output, diagnosis, bundle)
        _write_json(trace_path, trace, bundle)
        print(json.dumps(diagnosis, indent=2))
    except (OSError, ValueError, ValidationError, RuntimeError, ImportError) as error:
        print(f"HOLMES failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
