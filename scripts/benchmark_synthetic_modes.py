"""Compare HOLMES modes on freshly generated, public synthetic cases only."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import sleep

from benchmark.run_benchmark import execute_benchmark
from benchmark.scoring import aggregate_scorecard
from faults.base import discover_catalog_faults

ROOT = Path(__file__).resolve().parents[1]


def _run_agent(bundle, timeout, mode):
    clean = {
        key: value for key, value in os.environ.items()
        if not key.upper().startswith(("HOLMES_EXPECTED", "FAULT_", "HOLDOUT_"))
    }
    with TemporaryDirectory(prefix="holmes-local-diagnosis-") as work:
        output = Path(work) / "diagnosis.json"
        traces = Path(work) / "traces"
        flags = ["--offline"] if mode == "offline" else ["--gemini", "--synthetic"]
        try:
            result = subprocess.run(
                [sys.executable, "-m", "agent.main", *flags, "--bundle", str(bundle), "--output", str(output)],
                cwd=ROOT, env={**clean, "TRACE_DIR": str(traces)}, capture_output=True, text=True,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            return None, None, "Agent subprocess timed out", "runner_error"
        if result.returncode or not output.is_file():
            # Subprocess output can contain bundle data. Keep the parent scorecard diagnostic bounded.
            return None, None, f"Agent subprocess failed (exit {result.returncode})", "runner_error"
        try:
            diagnosis = json.loads(output.read_text())
            trace_file, = traces.glob("*.json")
            trace = json.loads(trace_file.read_text())
            evidence = {item["call_id"]: item["output"] for item in trace["tool_calls"]}
        except (ValueError, KeyError, TypeError, OSError):
            return None, None, "Agent output or trace was unreadable", "runner_error"
        return diagnosis, evidence, None, trace.get("failure_kind")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("offline", "gemini"), required=True)
    parser.add_argument("--faults", help="Comma-separated public catalog names. Omit to run all public cases.")
    parser.add_argument("--seeds", type=int, default=1)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--pause-seconds", type=float, default=3, help="Pause between hosted requests.")
    parser.add_argument("--max-api-errors", type=int, default=1,
                        help="Stop scheduling hosted cases after this many API failures.")
    args = parser.parse_args(argv)
    if args.seeds < 1 or args.max_api_errors < 1:
        parser.error("--seeds and --max-api-errors must be positive")
    if not 0 <= args.pause_seconds <= 60:
        parser.error("--pause-seconds must be between 0 and 60")
    catalog = discover_catalog_faults()
    requested = sorted(set(args.faults.split(",")) if args.faults else catalog)
    if not requested or set(requested) - set(catalog):
        parser.error("--faults must contain public catalog names")
    plan = [(name, seed) for name in requested for seed in range(1, args.seeds + 1)]
    collected = []
    provider_errors = 0
    with TemporaryDirectory(prefix="holmes-generated-synthetic-") as work:
        healthy = Path(work) / "healthy"
        subprocess.run([sys.executable, "-m", "bundle_gen.make_bundle", "--seed", "1", "--out", str(healthy)],
                       cwd=ROOT, check=True, stdout=subprocess.DEVNULL)
        for name, seed in plan:
            failure_kind = None

            def runner(bundle, _alerts, timeout):
                nonlocal failure_kind
                diagnosis, evidence, error, failure_kind = _run_agent(bundle, timeout, args.mode)
                return diagnosis, evidence, error

            result, _ = execute_benchmark(
                split="development", mode="agent", bundle_path=str(healthy), fault_filter=[name],
                seeds=[seed], include_hidden_dev=False, agent_runner=runner, save_scorecard=False,
            )
            case, = result["cases"]
            case["failure_kind"] = failure_kind
            collected.append(case)
            print(f"{case['case_id']}: {failure_kind or case.get('diagnosis_status')}", flush=True)
            if failure_kind == "api_error":
                provider_errors += 1
            if args.mode == "gemini":
                if provider_errors >= args.max_api_errors or failure_kind == "runner_error":
                    break
                if len(collected) < len(plan):
                    sleep(args.pause_seconds)

    completed = [case for case in collected if case["failure_kind"] not in {"api_error", "runner_error"}]
    meta = {"split": "development", "execution_mode": args.mode, "fault_names": requested,
            "seeds": list(range(1, args.seeds + 1))}
    summary = aggregate_scorecard(completed, meta)
    summary.update(
        scheduled_cases=len(plan), attempted_cases=len(collected), api_errors=provider_errors,
        diagnosis_failures=sum(not c["dimensions"]["root_cause"]["passed"]
                               for c in completed if c["failure_kind"] != "invalid_model_response"),
        invalid_model_responses=sum(c["failure_kind"] == "invalid_model_response" for c in collected),
        runner_errors=sum(c["failure_kind"] == "runner_error" for c in collected),
        attempts=[{"case_id": c["case_id"], "failure_kind": c["failure_kind"],
                   "efficiency": c["efficiency"]} for c in collected],
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(f"Completed {len(completed)}/{len(plan)} planned cases. Results: {args.output}")
    return int(len(collected) != len(plan) or provider_errors > 0 or summary["runner_errors"] > 0)


if __name__ == "__main__":
    raise SystemExit(main())
