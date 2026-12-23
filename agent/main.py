"""Run the HOLMES investigation against the supplied synthetic demo bundle."""
import argparse
import json
import os
from pathlib import Path
import sys

from jsonschema.exceptions import ValidationError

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
    parser.add_argument("--bundle", type=Path, required=True, help="Path to the synthetic demo bundle")
    parser.add_argument("--output", type=Path, help="Write diagnosis JSON to this file")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--offline", action="store_true", help="Force the offline mock client")
    mode.add_argument("--gemini", action="store_true", help="Require a configured Gemini client")
    args = parser.parse_args(argv)
    try:
        bundle = args.bundle.resolve()
        demo_alerts = _read_alerts(DEMO_BUNDLE)
        if _read_alerts(bundle) != demo_alerts:
            raise ValueError("HOLMES currently accepts only the packaged synthetic demo alert.")
        client = make_client(args.offline, require_gemini=args.gemini)
        print(f"HOLMES | client={client.label} | tools=synthetic_mock", file=sys.stderr)
        diagnosis, trace = investigate(demo_alerts[0], client, MockToolRegistry())
        if "stop_reason" in trace:
            print(trace["stop_reason"], file=sys.stderr)
        trace_path = Path(os.getenv("TRACE_DIR", "traces")) / f"{diagnosis['incident_id']}.json"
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
