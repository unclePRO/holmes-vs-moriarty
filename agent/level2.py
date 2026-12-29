"""Run HOLMES Level 2 end-to-end against one incident bundle into an isolated folder.

Flow (LEVEL2_PLAN.md v3.2):
    bundle (read-only) -> Level 1 diagnosis + trace -> R1 propose() -> R2 build_package() -> HTML report

Outputs written strictly outside the read-only bundle:
    <out>/diagnosis.json
    <out>/trace.json
    <out>/proposal.json
    <out>/package.json
    <out>/report.html
    <out>/integrity.json

Never silently falls back to stubs: pass ``--use-stubs`` explicitly while Roles 1 & 2 are pending.
"""
from __future__ import annotations

import argparse
import importlib
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from agent.main import main as level1_main
from agent.safety.selftest import bundle_hash, integrity_result
from benchmark.eval_reports import get_git_revision, render_error_html
from report.render_html import render as render_l1_html


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def _load_attr(module_name: str, attr: str) -> Callable[..., Any] | None:
    try:
        mod = importlib.import_module(module_name)
    except ModuleNotFoundError as exc:
        if exc.name and (exc.name == module_name or module_name.startswith(exc.name + ".")):
            return None
        raise
    return getattr(mod, attr, None)


def _resolve_handlers(use_stubs: bool):
    if use_stubs:
        from tests.r3_eval import stubs

        return stubs.propose, stubs.build_package, None, "stubs"

    propose_fn = _load_attr("agent.remediation", "propose")
    build_pkg_fn = _load_attr("agent.approval", "build_package")
    render_approval_fn = _load_attr("report.render_approval", "render")
    if propose_fn is None or build_pkg_fn is None:
        missing = []
        if propose_fn is None:
            missing.append("agent.remediation.propose")
        if build_pkg_fn is None:
            missing.append("agent.approval.build_package")
        raise RuntimeError(
            f"Missing real Level 2 module(s): {', '.join(missing)}. "
            "Wait for Roles 1 & 2 to merge, or pass --use-stubs explicitly for harness testing."
        )
    return propose_fn, build_pkg_fn, render_approval_fn, "real"


def run_level2(
    *,
    bundle_path: Path,
    out_dir: Path,
    mode: str = "offline",
    synthetic: bool = False,
    use_stubs: bool = False,
    propose_fn: Callable[..., Any] | None = None,
    build_package_fn: Callable[..., Any] | None = None,
    render_approval_fn: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    bundle = bundle_path.resolve()
    out = out_dir.resolve()
    if not bundle.is_dir():
        raise FileNotFoundError(f"Bundle directory not found: {bundle}")
    if out == bundle or out.is_relative_to(bundle):
        raise ValueError("Output directory must be outside the read-only bundle.")

    if propose_fn is None or build_package_fn is None:
        propose_fn, build_package_fn, loaded_render, handler_mode = _resolve_handlers(use_stubs)
        if render_approval_fn is None:
            render_approval_fn = loaded_render
    else:
        handler_mode = "injected"

    out.mkdir(parents=True, exist_ok=True)
    before = bundle_hash(bundle)
    started = time.perf_counter()
    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    git_rev = get_git_revision()

    try:
        # 1. Run Level 1 into this case's own isolated folder (prevents a1-1.json overwrites)
        diag_path = out / "diagnosis.json"
        l1_report_path = out / "l1_report.html"
        prev_trace_dir = os.environ.get("TRACE_DIR")
        os.environ["TRACE_DIR"] = str(out)
        try:
            argv = ["--bundle", str(bundle), "--output", str(diag_path), "--report", str(l1_report_path)]
            argv.append("--offline" if mode == "offline" else "--gemini")
            if mode == "gemini" and synthetic:
                argv.append("--synthetic")
            rc = level1_main(argv)
        finally:
            if prev_trace_dir is None:
                os.environ.pop("TRACE_DIR", None)
            else:
                os.environ["TRACE_DIR"] = prev_trace_dir

        if rc != 0 or not diag_path.is_file():
            raise RuntimeError(f"Level 1 failed (exit={rc}) on bundle {bundle}")

        diagnosis = json.loads(diag_path.read_text(encoding="utf-8"))
        raw_trace = out / f"{diagnosis['incident_id']}.json"
        trace_path = out / "trace.json"
        if raw_trace.is_file():
            trace = json.loads(raw_trace.read_text(encoding="utf-8"))
            if raw_trace != trace_path:
                raw_trace.replace(trace_path)
        else:
            trace = {"alert_id": diagnosis["incident_id"], "tool_calls": []}
            _write_json(trace_path, trace)

        # 2. Run R1 propose()
        proposal = propose_fn(diagnosis, trace, bundle)
        _write_json(out / "proposal.json", proposal)

        # 3. Run R2 build_package()
        package = build_package_fn(diagnosis, trace, proposal, bundle, revision=1, loops=[], prior_decisions=[])
        _write_json(out / "package.json", package)

        # 4. Render standalone HTML (prefer R2's approval renderer; fall back to L1 renderer with null guard)
        if render_approval_fn is not None:
            report_html = render_approval_fn(package)
        else:
            lineage = None
            lin_file = bundle / "lineage.json"
            if lin_file.is_file():
                try:
                    lineage = json.loads(lin_file.read_text(encoding="utf-8"))
                except ValueError:
                    lineage = None
            sanitized = dict(diagnosis)
            if sanitized.get("severity_justification") is None:
                sanitized["severity_justification"] = {}
            report_html = render_l1_html(sanitized, lineage)
        (out / "report.html").write_text(report_html, encoding="utf-8")
    except Exception as exc:
        (out / "report.html").write_text(render_error_html(out.name, str(exc)), encoding="utf-8")
        integrity = integrity_result(bundle, before)
        _write_json(out / "integrity.json", integrity)
        _write_json(
            out / "provenance.json",
            {
                "git_revision": git_rev,
                "timestamp": timestamp,
                "mode": mode,
                "handler_mode": handler_mode,
                "elapsed_seconds": round(time.perf_counter() - started, 3),
                "bundle_sha256_before": before,
                "error": str(exc),
            },
        )
        raise

    # 5. Bundle integrity check + provenance record
    integrity = integrity_result(bundle, before)
    _write_json(out / "integrity.json", integrity)
    provenance = {
        "git_revision": git_rev,
        "timestamp": timestamp,
        "mode": mode,
        "handler_mode": handler_mode,
        "elapsed_seconds": round(time.perf_counter() - started, 3),
        "bundle_sha256_before": before,
    }
    _write_json(out / "provenance.json", provenance)

    return {
        "handler_mode": handler_mode,
        "out_dir": str(out),
        "diagnosis": diagnosis,
        "trace": trace,
        "proposal": proposal,
        "package": package,
        "integrity": integrity,
        "provenance": provenance,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True, help="Path to a read-only incident bundle.")
    parser.add_argument("--out", type=Path, required=True, help="Isolated output directory for this case.")
    parser.add_argument("--offline", action="store_true", help="Run Level 1 in offline mode (default).")
    parser.add_argument("--gemini", action="store_true", help="Run Level 1 with Gemini (requires --synthetic).")
    parser.add_argument("--synthetic", action="store_true", help="Confirm bundle is synthetic before calling Gemini.")
    parser.add_argument("--use-stubs", action="store_true", help="Explicitly use tests.r3_eval.stubs before Roles 1 & 2 merge.")
    args = parser.parse_args(argv)

    mode = "gemini" if args.gemini else "offline"
    try:
        result = run_level2(
            bundle_path=args.bundle,
            out_dir=args.out,
            mode=mode,
            synthetic=args.synthetic,
            use_stubs=args.use_stubs,
        )
    except (FileNotFoundError, RuntimeError, ValueError) as exc:
        print(f"LEVEL 2 ERROR: {exc}", file=sys.stderr)
        return 1

    pkg = result["package"]
    prop = result["proposal"]
    print(
        f"HOLMES Level 2 OK | handlers={result['handler_mode']} "
        f"| status={result['diagnosis']['status']} "
        f"| action={prop['action_type']} (actionable={prop['actionable']}) "
        f"| approval={pkg['approval']['state']} "
        f"| unchanged={result['integrity']['unchanged']} "
        f"| out={result['out_dir']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
