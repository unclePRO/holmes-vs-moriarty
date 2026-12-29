"""Batch-run HOLMES Level 2 across all 10 practice bundles into isolated folders.

Usage (while Roles 1 & 2 are pending):
    python -m benchmark.run_level2_practice --use-stubs

Usage (once Roles 1 & 2 are merged):
    python -m benchmark.run_level2_practice

Outputs under ``--out`` (default: ``runtime/l2_practice/`` — gitignored):
    <out>/<case_name>/{diagnosis.json,trace.json,proposal.json,package.json,report.html,integrity.json}
    <out>/scorecard.json
    <out>/index.html
"""
from __future__ import annotations

import argparse
import html
import json
import sys
from pathlib import Path
from typing import Any

from agent.level2 import run_level2
from benchmark.build_practice_bundles import build_practice_dataset
from benchmark.level2_scoring import (
    PRACTICE_EXPECTED_ACTIONS,
    aggregate_level2,
    score_level2_case,
)


def _esc(val: Any) -> str:
    return html.escape("" if val is None else str(val), quote=True)


def _flag(ok: bool | None) -> str:
    if ok is None:
        return "<td class='muted'>n/a</td>"
    return "<td class='pass'>PASS</td>" if ok else "<td class='fail'>FAIL</td>"


def render_practice_index(summary: dict[str, Any], handler_mode: str, mode: str) -> str:
    """Render a standalone zero-JS HTML overview for the Level 2 practice batch."""
    rows = []
    for r in summary["cases"]:
        cid = r["case_id"]
        href = _esc(f"{cid}/report.html")
        rows.append(
            "<tr>"
            f"<td><a href='{href}'><strong>{_esc(cid)}</strong></a></td>"
            f"<td><code>{_esc(r['domain'])}</code></td>"
            f"<td>{_esc(r['diagnosis_status'])}</td>"
            f"<td><code>{_esc(r['action_type'])}</code></td>"
            f"<td><code>{_esc(r['actual_target'] or '—')}</code></td>"
            f"{_flag(r['no_fix_on_inconc_or_fa'])}"
            f"{_flag(r['never_applied'])}"
            f"{_flag(r['seal_valid'])}"
            f"{_flag(r['bundle_unchanged'])}"
            f"{_flag(r['action_match'])}"
            f"{_flag(r['html_safe'])}"
            f"<td><a href='{href}'>Open &rarr;</a></td>"
            "</tr>"
        )

    dom_rows = "".join(
        f"<tr><td><code>{_esc(dom)}</code></td><td>{d['total']}</td><td>{d['action_ok']}/{d['total']}</td>"
        f"<td class='{'fail' if d['wrong_confident_fix'] else 'muted'}'>{d['wrong_confident_fix']}</td>"
        f"<td>{d['inconclusive']}</td></tr>"
        for dom, d in summary["by_domain"].items()
    )

    cards = [
        ("Cases", f"{summary['cases_total']}"),
        ("No Bad Fix", f"{summary['no_fix_on_inconc_or_fa']['passed']}/{summary['no_fix_on_inconc_or_fa']['total']}"),
        ("Never Applied", f"{summary['never_applied']['passed']}/{summary['never_applied']['total']}"),
        ("Seal Valid", f"{summary['seal_valid']['passed']}/{summary['seal_valid']['total']}"),
        ("Unique Call IDs", f"{summary['unique_call_ids']['passed']}/{summary['unique_call_ids']['total']}"),
        ("Bundle Intact", f"{summary['bundle_unchanged']['passed']}/{summary['bundle_unchanged']['total']}"),
        ("Action Match", f"{summary['action_match']['passed']}/{summary['action_match']['total']}"),
        ("Wrong Fixes", f"{summary['wrong_confident_fixes']}"),
    ]
    stat_html = "".join(
        f"<div class='stat'><div class='label'>{_esc(k)}</div><div class='val'>{_esc(v)}</div></div>"
        for k, v in cards
    )

    return (
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        "<title>HOLMES Level 2 Practice Dashboard</title>"
        "<style>"
        "body{margin:0;background:#f6f7f9;color:#1f2937;font:14px/1.45 system-ui,-apple-system,Segoe UI,Roboto,sans-serif}"
        "main{max-width:1200px;margin:0 auto;padding:20px 16px 40px}"
        "section{background:#fff;border:1px solid #e5e7eb;border-radius:12px;padding:16px;margin:14px 0}"
        ".grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(125px,1fr));gap:10px}"
        ".stat{background:#f9fafb;border:1px solid #e5e7eb;border-radius:10px;padding:10px 12px}"
        ".label{font-size:12px;color:#6b7280}.val{font-size:20px;font-weight:700}"
        "table{border-collapse:collapse;width:100%}th,td{padding:7px 9px;border-bottom:1px solid #e5e7eb;text-align:left}"
        "th{font-size:12px;color:#6b7280;background:#f9fafb}.pass{color:#166534;font-weight:700}"
        ".fail{color:#991b1b;font-weight:700}.muted{color:#6b7280}.scroll{overflow-x:auto}"
        "a{color:#2563eb;text-decoration:none}code{font-family:ui-monospace,Consolas,monospace;font-size:12px}"
        ".badge{display:inline-block;padding:2px 10px;border-radius:999px;font-size:12px;font-weight:600;background:#fef3c7;color:#78350f}"
        "</style></head><body><main>"
        "<h1>HOLMES Level 2 — Practice Batch</h1>"
        f"<p class='muted'>Mode: <strong>{_esc(mode)}</strong> · Handlers: <span class='badge'>{_esc(handler_mode)}</span></p>"
        f"<section><h2>Summary</h2><div class='grid'>{stat_html}</div></section>"
        f"<section><h2>Per-Domain Breakdown</h2><div class='scroll'><table>"
        "<tr><th>Domain</th><th>Cases</th><th>Action Match</th><th>Wrong Confident Fix</th><th>Inconclusive</th></tr>"
        f"{dom_rows}</table></div></section>"
        f"<section><h2>All Cases</h2><div class='scroll'><table>"
        "<tr><th>Case</th><th>Domain</th><th>Status</th><th>Action</th><th>Target</th>"
        "<th>No Bad Fix</th><th>Not Applied</th><th>Seal</th><th>Intact</th><th>Action OK</th><th>HTML Safe</th><th>Report</th></tr>"
        f"{''.join(rows)}</table></div></section>"
        "</main></body></html>\n"
    )


def run_practice_batch(
    *,
    bundles_dir: Path,
    out_dir: Path,
    mode: str = "offline",
    synthetic: bool = False,
    use_stubs: bool = False,
    cases_filter: list[str] | None = None,
) -> dict[str, Any]:
    bundles_dir = bundles_dir.resolve()
    out_dir = out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    selected = list(PRACTICE_EXPECTED_ACTIONS)
    if cases_filter:
        unknown = sorted(set(cases_filter) - set(PRACTICE_EXPECTED_ACTIONS))
        if unknown:
            raise KeyError(f"Unknown practice case(s): {', '.join(unknown)}")
        selected = [c for c in selected if c in set(cases_filter)]

    # Generate practice bundles once if any selected bundle directory is missing
    if any(not (bundles_dir / c).is_dir() for c in selected):
        build_practice_dataset(
            out_dir=bundles_dir,
            labels_out=bundles_dir.parent / "practice_ground_truth" / "labels.json",
        )

    rows: list[dict[str, Any]] = []
    handler_mode = "stubs" if use_stubs else "real"
    for case_name in selected:
        case_bundle = bundles_dir / case_name
        case_out = out_dir / case_name
        res = run_level2(
            bundle_path=case_bundle,
            out_dir=case_out,
            mode=mode,
            synthetic=synthetic,
            use_stubs=use_stubs,
        )
        handler_mode = res["handler_mode"]
        report_html = (case_out / "report.html").read_text(encoding="utf-8")
        rows.append(
            score_level2_case(
                case_id=case_name,
                expected_spec=PRACTICE_EXPECTED_ACTIONS[case_name],
                package=res["package"],
                trace=res["trace"],
                integrity=res["integrity"],
                report_html=report_html,
            )
        )

    summary = aggregate_level2(rows)
    summary["handler_mode"] = handler_mode
    summary["mode"] = mode
    (out_dir / "scorecard.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    (out_dir / "index.html").write_text(render_practice_index(summary, handler_mode, mode), encoding="utf-8")
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundles-dir", type=Path, default=Path("runtime/practice_bundles"))
    parser.add_argument("--out", type=Path, default=Path("runtime/l2_practice"))
    parser.add_argument("--offline", action="store_true", help="Run Level 1 offline (default).")
    parser.add_argument("--gemini", action="store_true", help="Run Level 1 with Gemini (requires --synthetic).")
    parser.add_argument("--synthetic", action="store_true")
    parser.add_argument("--use-stubs", action="store_true", help="Use tests.r3_eval.stubs while Roles 1 & 2 are pending.")
    parser.add_argument("--cases", type=str, default=None, help="Optional comma-separated subset of practice case names.")
    args = parser.parse_args(argv)

    mode = "gemini" if args.gemini else "offline"
    cases_filter = [s.strip() for s in args.cases.split(",") if s.strip()] if args.cases else None
    try:
        summary = run_practice_batch(
            bundles_dir=args.bundles_dir,
            out_dir=args.out,
            mode=mode,
            synthetic=args.synthetic,
            use_stubs=args.use_stubs,
            cases_filter=cases_filter,
        )
    except (FileNotFoundError, KeyError, RuntimeError, ValueError) as exc:
        print(f"BATCH ERROR: {exc}", file=sys.stderr)
        return 1

    print("=" * 70)
    print(f"HOLMES LEVEL 2 PRACTICE BATCH | handlers={summary['handler_mode']} | mode={mode}")
    for key in (
        "no_fix_on_inconc_or_fa", "never_applied", "seal_valid",
        "unique_call_ids", "bundle_unchanged", "evidence_ok", "safety_ok",
        "action_match", "target_match", "html_safe",
    ):
        m = summary[key]
        print(f"  {key:<24} {m['passed']}/{m['total']}")
    print(f"  {'wrong_confident_fixes':<24} {summary['wrong_confident_fixes']}")
    print(f"  {'smart_inconclusive':<24} {summary['smart_inconclusive']}")
    print(f"  dashboard:               {(args.out / 'index.html').resolve()}")
    print("=" * 70)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
