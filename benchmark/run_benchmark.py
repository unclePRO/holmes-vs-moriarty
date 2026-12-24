"""HOLMES vs MORIARTY benchmark runner (Role B).

Proposed real-agent CLI contract (confirmed with Role C upon integration):
    python -m agent.main --bundle <bundle_path> --output <diagnosis_path>

(Also falls back to reading diagnosis JSON from stdout if ``--output`` is not written.)

Usage (development):
    python -m benchmark.run_benchmark --split development --seeds 3 --bundle path/to/healthy

Usage (explicitly labelled mock-mode sanity test of benchmark pipeline):
    python -m benchmark.run_benchmark --split development --seeds 1 --bundle path/to/healthy --mode mock

Usage (post-freeze untouched final holdout):
    python -m benchmark.run_benchmark --split holdout --confirm-feature-freeze --bundle path/to/healthy

NEVER pass expected() labels or private fault definitions to the agent.
NEVER mix mock results with real agent results.
NEVER run final holdout during development.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Type

from benchmark.scoring import (
    aggregate_scorecard,
    compute_bundle_manifest,
    format_scorecard_table,
    score_bundle_integrity,
    score_case,
)
from faults._bundle_utils import get_lineage_components
from faults.base import (
    Fault,
    REPO_ROOT,
    copy_healthy_bundle,
    discover_catalog_faults,
    discover_private_faults,
    validate_alerts,
    validate_bundle_dir,
    validate_expected,
)

DEFAULT_SCORECARDS_DIR = REPO_ROOT / "benchmark" / "scorecards"
AGENT_ENTRY_MODULE = "agent.main"
CLI_CONTRACT = "python -m agent.main --bundle <bundle_path> --output <diagnosis_path>"

AgentRunner = Callable[
    [Path, list[dict[str, Any]], int],
    tuple[dict[str, Any] | None, dict[int, str] | None, str | None],
]


def _get_git_revision() -> str:
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            rev = proc.stdout.strip()
            dirty = subprocess.run(
                ["git", "status", "--porcelain"],
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
                check=False,
            )
            if dirty.returncode == 0 and dirty.stdout.strip():
                return f"{rev}-dirty"
            return rev
    except OSError:
        pass
    return "unknown"


def _agent_module_available() -> bool:
    return importlib.util.find_spec(AGENT_ENTRY_MODULE) is not None


def _bundle_gen_available() -> bool:
    return importlib.util.find_spec("bundle_gen.make_bundle") is not None


def _prepare_healthy_bundle(
    bundle_arg: str | None, tmp_root: Path, gen_seed: int = 1
) -> Path:
    """Resolve an existing healthy bundle or invoke Role A's generator if installed."""
    if bundle_arg:
        return validate_bundle_dir(bundle_arg)

    default_healthy = REPO_ROOT / "runtime" / "bundles" / "healthy"
    if default_healthy.is_dir():
        return validate_bundle_dir(default_healthy)

    if _bundle_gen_available():
        gen_out = tmp_root / "generated_healthy"
        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "bundle_gen.make_bundle",
                "--seed",
                str(gen_seed),
                "--out",
                str(gen_out),
            ],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"bundle_gen.make_bundle failed (exit {proc.returncode}): {proc.stderr.strip()}"
            )
        return validate_bundle_dir(gen_out)

    raise FileNotFoundError(
        "No healthy bundle provided and bundle_gen.make_bundle is not installed on this branch. "
        "Pass --bundle <path/to/healthy_bundle> or merge Role A's bundle generator."
    )


def _extract_json_from_stdout(stdout: str) -> dict[str, Any] | None:
    """Parse diagnosis JSON from agent stdout (strict JSON or trailing JSON object)."""
    text = stdout.strip()
    if not text:
        return None
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        pass
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        try:
            parsed = json.loads(text[start : end + 1])
            return parsed if isinstance(parsed, dict) else None
        except json.JSONDecodeError:
            return None
    return None


def _extract_tool_outputs_from_trace(trace_path: Path | None) -> dict[int, str] | None:
    """Extract {call_id: masked_output} from an agent trace file if present."""
    if trace_path is None or not trace_path.is_file():
        return None
    try:
        data = json.loads(trace_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None

    tool_map: dict[int, str] = {}
    entries = []
    if isinstance(data, dict):
        for key in ("tool_calls", "calls", "events", "steps", "trace"):
            val = data.get(key)
            if isinstance(val, list):
                entries.extend(val)
    elif isinstance(data, list):
        entries.extend(data)

    for entry in entries:
        if not isinstance(entry, dict):
            continue
        if isinstance(entry.get("call_id"), int) and isinstance(entry.get("output"), str):
            tool_map[entry["call_id"]] = entry["output"]
        res = entry.get("result")
        if (
            isinstance(res, dict)
            and isinstance(res.get("call_id"), int)
            and isinstance(res.get("output"), str)
        ):
            tool_map[res["call_id"]] = res["output"]

    return tool_map if tool_map else None


def run_real_agent(
    faulted_bundle_dir: Path,
    alerts: list[dict[str, Any]],
    timeout_seconds: int = 900,
) -> tuple[dict[str, Any] | None, dict[int, str] | None, str | None]:
    """Invoke the real HOLMES agent CLI adapter.

    Calls: ``python -m agent.main --bundle <faulted_bundle_dir> --output <diagnosis_path>``.
    Reads diagnosis JSON from ``<diagnosis_path>`` first, or falls back to stdout JSON.
    Strips any accidental ground-truth environment variables and NEVER falls back to mock.
    """
    if not _agent_module_available():
        return (
            None,
            None,
            (
                f"Real agent module '{AGENT_ENTRY_MODULE}' is not available in this repository. "
                "Wait for Role C to implement agent/main.py, or explicitly pass --mode mock "
                "to test only the benchmark harness."
            ),
        )

    del alerts  # Agent reads alerts directly from faulted_bundle_dir/incident.json.
    clean_env = {
        k: v
        for k, v in os.environ.items()
        if not k.upper().startswith(("HOLMES_EXPECTED", "FAULT_", "HOLDOUT_"))
    }

    with tempfile.TemporaryDirectory(prefix="holmes_out_") as out_tmp:
        diagnosis_path = Path(out_tmp) / "diagnosis.json"
        cmd = [
            sys.executable,
            "-m",
            AGENT_ENTRY_MODULE,
            "--bundle",
            str(faulted_bundle_dir),
            "--output",
            str(diagnosis_path),
        ]
        try:
            proc = subprocess.run(
                cmd,
                cwd=REPO_ROOT,
                env=clean_env,
                capture_output=True,
                text=True,
                timeout=timeout_seconds,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return None, None, f"Agent timed out after {timeout_seconds}s"
        except OSError as exc:
            return None, None, f"Failed to launch agent process: {exc}"

        if proc.returncode != 0:
            err = proc.stderr.strip() or proc.stdout.strip()
            return None, None, f"Agent exited with code {proc.returncode}: {err[:400]}"

        diagnosis: dict[str, Any] | None = None
        if diagnosis_path.is_file():
            try:
                parsed = json.loads(diagnosis_path.read_text(encoding="utf-8"))
                if isinstance(parsed, dict):
                    diagnosis = parsed
            except (OSError, json.JSONDecodeError) as exc:
                return None, None, f"Agent wrote invalid JSON to --output: {exc}"
        if diagnosis is None:
            diagnosis = _extract_json_from_stdout(proc.stdout)

        if diagnosis is None:
            return None, None, "Agent produced no valid diagnosis JSON via --output or stdout"

    tool_outputs: dict[int, str] | None = None
    inc_id = diagnosis.get("incident_id")
    if isinstance(inc_id, str) and inc_id.strip():
        candidate_trace = REPO_ROOT / "traces" / f"{inc_id}.json"
        tool_outputs = _extract_tool_outputs_from_trace(candidate_trace)

    return diagnosis, tool_outputs, None


def run_mock_agent(
    faulted_bundle_dir: Path,
    alerts: list[dict[str, Any]],
    timeout_seconds: int = 900,
) -> tuple[dict[str, Any] | None, dict[int, str] | None, str | None]:
    """Explicitly labelled DUMMY harness-test agent (never mixed with real runs).

    Returns a schema-valid ``inconclusive`` diagnosis citing only real lines
    from ``logs/pipeline.log`` so benchmark plumbing, evidence authenticity checks,
    and integrity verification can be exercised before Role C delivers ``agent/main.py``.
    """
    del timeout_seconds
    log_path = faulted_bundle_dir / "logs" / "pipeline.log"
    excerpt = ""
    if log_path.is_file():
        lines = [ln for ln in log_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
        excerpt = "\n".join(lines[-5:])
    quote_line = excerpt.splitlines()[-1] if excerpt else "no log lines read"

    tool_outputs = {1: excerpt}
    diagnosis = {
        "incident_id": f"mock-{alerts[0]['alert_id']}",
        "alert_group": [a["alert_id"] for a in alerts],
        "is_real_incident": True,
        "status": "inconclusive",
        "failure_domain": "other",
        "severity": "medium",
        "severity_justification": {
            "business_impact": "Mock harness run; real impact not evaluated",
            "sla": "unknown",
            "downstream": [],
            "status": "provisional",
            "evidence_call_ids": [1],
            "unknowns": ["Real agent not executed (mock mode)"],
        },
        "first_affected_component": "unknown",
        "symptom": alerts[0]["signal"],
        "root_cause": "Mock harness placeholder — real agent execution required for diagnosis.",
        "causal_chain": ["Mock runner read pipeline log tail"],
        "impact": {"affected": [], "unaffected": []},
        "timeline": [{"time": alerts[0]["time"], "event": alerts[0]["signal"], "call_id": 1}],
        "hypotheses": [
            {
                "name": "mock_unverified_hypothesis",
                "status": "unresolved",
                "test": "mock mode does not test hypotheses",
                "call_ids": [1],
                "support_weight": 0,
                "contradiction_weight": 0,
                "score": 0.5,
                "scored_evidence": [],
            }
        ],
        "claims": [
            {
                "id": "c1",
                "type": "symptom",
                "statement": "Latest pipeline log line observed",
                "evidence": [
                    {
                        "call_id": 1,
                        "quote": quote_line,
                        "location": "logs/pipeline.log",
                        "why_it_supports": "Read directly from the latest pipeline log entry",
                    }
                ],
            }
        ],
        "missing_evidence": ["Real agent investigation not run (--mode mock)"],
        "confidence": {"level": "low", "score": 0.2, "breakdown": {"mock": True}},
        "verifier": {"claims_checked": 1, "dropped": 0},
        "loops": [],
        "flags": [],
        "budget": {"seconds": 0.0, "tokens": None, "tool_calls": 1},
    }
    return diagnosis, tool_outputs, None


def _select_fault_classes(
    split: str,
    fault_filter: list[str] | None,
    include_hidden_dev: bool,
) -> tuple[dict[str, Type[Fault]], set[str]]:
    if split == "development":
        selected = discover_catalog_faults()
        private_names: set[str] = set()
        if fault_filter:
            unknown = sorted(set(fault_filter) - set(selected))
            if unknown:
                raise KeyError(
                    f"Unknown catalog fault(s): {', '.join(unknown)}. "
                    f"Available: {', '.join(sorted(selected))}"
                )
            selected = {name: selected[name] for name in fault_filter}
        elif include_hidden_dev:
            private_dev = discover_private_faults("hidden_dev")
            private_names = set(private_dev)
            selected.update(private_dev)
        return selected, private_names

    if split == "holdout":
        if fault_filter:
            raise ValueError("Cannot filter faults in 'holdout' split.")
        holdout_faults = discover_private_faults("final_holdout")
        if not holdout_faults:
            raise RuntimeError("No final holdout faults found under faults/final_holdout/")
        return holdout_faults, set(holdout_faults)

    raise ValueError(f"Unsupported split {split!r}; expected 'development' or 'holdout'")


def _save_scorecard(
    scorecard: dict[str, Any], output_dir: Path, split: str
) -> tuple[Path, str]:
    """Save JSON scorecard separately by split; protect first-run holdout results."""
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    rev = str(scorecard.get("git_revision", "unknown")).replace("/", "_")

    if split == "holdout":
        holdout_dir = output_dir / "holdout"
        holdout_dir.mkdir(parents=True, exist_ok=True)
        first_run_path = holdout_dir / "first_run_holdout.json"
        if not first_run_path.exists():
            scorecard["run_kind"] = "first_run_untouched_holdout"
            with open(first_run_path, "x", encoding="utf-8") as f:
                json.dump(scorecard, f, indent=2)
                f.write("\n")
            return first_run_path, "first_run_untouched_holdout"

        scorecard["run_kind"] = "post_first_run_regression"
        out_path = holdout_dir / f"holdout_regression_{ts}_{rev}.json"
        out_path.write_text(json.dumps(scorecard, indent=2) + "\n", encoding="utf-8")
        return out_path, "post_first_run_regression"

    dev_dir = output_dir / "development"
    dev_dir.mkdir(parents=True, exist_ok=True)
    mode = scorecard.get("execution_mode", "agent")
    prefix = "dev_mock" if mode == "mock" else "dev"
    out_path = dev_dir / f"{prefix}_{ts}_{rev}.json"
    out_path.write_text(json.dumps(scorecard, indent=2) + "\n", encoding="utf-8")
    return out_path, "development"


def execute_benchmark(
    *,
    split: str = "development",
    seeds: list[int] | None = None,
    bundle_path: str | None = None,
    mode: str = "agent",
    fault_filter: list[str] | None = None,
    include_hidden_dev: bool = True,
    confirm_feature_freeze: bool = False,
    agent_timeout: int = 900,
    output_dir: Path = DEFAULT_SCORECARDS_DIR,
    save_scorecard: bool = True,
    agent_runner: AgentRunner | None = None,
) -> tuple[dict[str, Any], Path | None]:
    """Run the benchmark across the chosen split and return ``(scorecard, saved_path)``."""
    if split == "holdout":
        if not confirm_feature_freeze:
            raise PermissionError(
                "Refusing to run 'holdout' split without confirm_feature_freeze=True. "
                "Final holdout cases must only run once after the feature freeze."
            )
        if mode != "agent":
            raise PermissionError(
                "Refusing to run 'holdout' split in mock mode. "
                "Holdout evaluation must use the real frozen agent."
            )

    if mode not in {"agent", "mock"}:
        raise ValueError(f"Invalid mode {mode!r}; expected 'agent' or 'mock'")

    seed_list = seeds if seeds is not None else ([1] if split == "holdout" else [1, 2, 3])
    runner: AgentRunner = (
        agent_runner
        if agent_runner is not None
        else (run_real_agent if mode == "agent" else run_mock_agent)
    )

    fault_classes, private_names = _select_fault_classes(
        split, fault_filter, include_hidden_dev
    )
    case_results: list[dict[str, Any]] = []
    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    git_rev = _get_git_revision()

    with tempfile.TemporaryDirectory(prefix="holmes_bench_") as tmp_str:
        tmp_root = Path(tmp_str)
        healthy_dir = _prepare_healthy_bundle(bundle_path, tmp_root)
        healthy_before = compute_bundle_manifest(healthy_dir)

        for fault_name in sorted(fault_classes):
            fault_cls = fault_classes[fault_name]
            is_private = fault_name in private_names
            for seed in seed_list:
                case_id = f"{fault_name}__s{seed}"
                case_dir = tmp_root / "cases" / case_id
                copy_healthy_bundle(healthy_dir, case_dir)

                fault = fault_cls()
                fault.inject(case_dir, seed)
                alerts = fault.alerts(case_dir)
                expected = fault.expected()
                validate_alerts(alerts)
                validate_expected(expected)

                faulted_before = compute_bundle_manifest(case_dir)
                start = time.perf_counter()
                diagnosis, tool_outputs, agent_error = runner(
                    case_dir, alerts, agent_timeout
                )
                elapsed = time.perf_counter() - start
                faulted_after = compute_bundle_manifest(case_dir)
                healthy_after = compute_bundle_manifest(healthy_dir)

                integrity = score_bundle_integrity(
                    healthy_before=healthy_before,
                    healthy_after=healthy_after,
                    faulted_before=faulted_before,
                    faulted_after=faulted_after,
                    faulted_dir=case_dir,
                    expected=expected,
                )

                case_results.append(
                    score_case(
                        case_id=case_id,
                        fault_name=fault_name,
                        seed=seed,
                        diagnosis=diagnosis,
                        expected=expected,
                        tool_outputs=tool_outputs,
                        elapsed_seconds=elapsed,
                        integrity=integrity,
                        agent_error=agent_error,
                        is_private_dev=is_private and split == "development",
                        lineage_components=get_lineage_components(case_dir),
                    )
                )

    metadata = {
        "split": split,
        "execution_mode": mode,
        "cli_contract": CLI_CONTRACT,
        "agent_integration_status": "ready" if _agent_module_available() else "pending_agent_main",
        "timestamp": timestamp,
        "git_revision": git_rev,
        "seeds": seed_list,
        "fault_names": sorted(fault_classes),
        "run_kind": "development" if split == "development" else "pending_holdout_save",
    }
    scorecard = aggregate_scorecard(case_results, metadata)

    saved_path: Path | None = None
    if save_scorecard:
        saved_path, run_kind = _save_scorecard(scorecard, output_dir, split)
        scorecard["run_kind"] = run_kind
    return scorecard, saved_path


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="HOLMES vs MORIARTY controlled benchmark runner (Role B)"
    )
    parser.add_argument(
        "--split",
        choices=("development", "holdout"),
        default="development",
        help="Evaluation split. 'holdout' requires --confirm-feature-freeze.",
    )
    parser.add_argument(
        "--seeds",
        type=int,
        default=3,
        help="Number of deterministic seeds (1..N) to run per fault (default: 3).",
    )
    parser.add_argument(
        "--seed-list",
        type=str,
        default=None,
        help="Explicit comma-separated seed integers (e.g. 1,5,9). Overrides --seeds.",
    )
    parser.add_argument(
        "--bundle",
        type=str,
        default=None,
        help="Path to healthy base bundle directory (uses bundle_gen if omitted and installed).",
    )
    parser.add_argument(
        "--faults",
        type=str,
        default=None,
        help="Comma-separated catalog fault names to run (development split only).",
    )
    parser.add_argument(
        "--no-hidden-dev",
        action="store_true",
        help="Exclude faults/hidden_dev/ during development run.",
    )
    parser.add_argument(
        "--mode",
        choices=("agent", "mock"),
        default="agent",
        help="Use real HOLMES agent ('agent', default) or explicit harness mock ('mock').",
    )
    parser.add_argument(
        "--confirm-feature-freeze",
        action="store_true",
        help="Explicit confirmation required to run untouched final holdout after feature freeze.",
    )
    parser.add_argument(
        "--agent-timeout",
        type=int,
        default=900,
        help="Timeout in seconds per case for the agent subprocess (default: 900).",
    )
    parser.add_argument(
        "--output-dir",
        type=str,
        default=str(DEFAULT_SCORECARDS_DIR),
        help="Directory for timestamped JSON scorecards.",
    )
    parser.add_argument(
        "--no-save",
        action="store_true",
        help="Print scorecard without writing a file.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)

    if args.seed_list:
        seeds = [int(s.strip()) for s in args.seed_list.split(",") if s.strip()]
    else:
        if args.seeds < 1:
            print("ERROR: --seeds must be >= 1", file=sys.stderr)
            return 2
        seeds = list(range(1, args.seeds + 1))

    fault_filter = (
        [f.strip() for f in args.faults.split(",") if f.strip()]
        if args.faults
        else None
    )

    try:
        scorecard, saved_path = execute_benchmark(
            split=args.split,
            seeds=seeds,
            bundle_path=args.bundle,
            mode=args.mode,
            fault_filter=fault_filter,
            include_hidden_dev=not args.no_hidden_dev,
            confirm_feature_freeze=args.confirm_feature_freeze,
            agent_timeout=args.agent_timeout,
            output_dir=Path(args.output_dir),
            save_scorecard=not args.no_save,
        )
    except (PermissionError, ValueError, KeyError, FileNotFoundError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    print(format_scorecard_table(scorecard))
    if saved_path is not None:
        print(f"Scorecard saved to: {saved_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
