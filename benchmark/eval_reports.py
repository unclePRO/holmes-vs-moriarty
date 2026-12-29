"""Unseen evaluation reporting, failure bucketing, and blind-output scoring (Role 3).

Supports:
- Failure bucketing: ``missed_clue`` vs ``wrong_attribution`` vs ``smart_inconclusive``
  vs ``runner_error`` vs ``correct`` (without leaking ground-truth labels into reports).
- Isolated per-case artifacts under ``<out>/cases/<case_id>/``:
  ``diagnosis.json``, ``trace.json``, and standalone ``report.html`` (or error card).
- Standalone private ``index.html`` evaluation dashboard (zero JS, zero external URLs,
  fully HTML-escaped).
- ``--from-outputs <dir> --mapping <map.json>`` workflow to score and render previously
  returned blind investigation outputs without re-running the agent.
- Immutable first-run holdout storage (``"x"`` exclusive create mode) with exact Git
  revision and evaluator digest provenance.
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from benchmark.scoring import (
    aggregate_scorecard,
    score_bundle_integrity,
    score_case,
)
from report.render_html import render as render_l1_html

STRIPPED_ENV_PREFIXES = ("HOLMES_EXPECTED", "FAULT_", "HOLDOUT_")
_DEFAULT_CAUSAL_PATTERNS = (
    r"missing column|schema mismatch|column .* missing|renamed column",
    r"invalid config|config(?:uration)? mismatch|dry[_-]?run|wrong .* project",
    r"permission denied|access denied|authentication failed|403|401",
    r"quota exceeded|resourceexhausted|503|bad gateway|502|connection refused|timeout|timed out",
    r"duplicate (?:key|row|record)|null values?|corrupt",
    r"where .* amount\s*>|changed query|filter|commit|diff --git",
    r"file not found|missing source|no such file",
)
_CAUSAL_RE = re.compile("|".join(f"(?:{p})" for p in _DEFAULT_CAUSAL_PATTERNS), re.IGNORECASE)


def strip_holdout_env(env: Mapping[str, str] | None = None) -> dict[str, str]:
    """Return a copy of ``env`` with expected/fault/holdout variables removed."""
    source = os.environ if env is None else env
    return {
        k: v
        for k, v in source.items()
        if not k.upper().startswith(STRIPPED_ENV_PREFIXES)
    }


def get_git_revision(cwd: Path | None = None) -> str:
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        rev = proc.stdout.strip()
        return rev if proc.returncode == 0 and rev else "unknown"
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"


def compute_evaluator_digest(paths: list[Path] | None = None) -> str:
    """Compute a deterministic SHA-256 digest over the core evaluator files."""
    if paths is None:
        root = Path(__file__).resolve().parents[1]
        paths = [
            root / "benchmark" / "scoring.py",
            root / "benchmark" / "level2_scoring.py",
            root / "benchmark" / "eval_reports.py",
        ]
    h = hashlib.sha256()
    for p in sorted(paths, key=lambda x: str(x)):
        h.update(p.name.encode("utf-8"))
        if p.is_file():
            h.update(p.read_bytes())
        else:
            h.update(b"<missing>")
    return h.hexdigest()


def write_immutable_json(path: Path, data: Any) -> Path:
    """Write JSON using exclusive create mode (``'x'``) so first-run results cannot be overwritten."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "x", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
        f.write("\n")
    return path


def save_unseen_scorecard(
    scorecard: dict[str, Any],
    output_dir: Path,
    *,
    run_label: str = "round3",
) -> tuple[Path, str]:
    """Save full scorecard immutably on first run; label later runs as regression."""
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    rev = str(scorecard.get("git_revision", "unknown")).replace("/", "_")
    holdout_dir = output_dir / "holdout"
    holdout_dir.mkdir(parents=True, exist_ok=True)
    first_run = holdout_dir / f"first_run_{run_label}.json"
    if not first_run.exists():
        scorecard["run_kind"] = f"first_run_untouched_{run_label}"
        write_immutable_json(first_run, scorecard)
        return first_run, scorecard["run_kind"]

    scorecard["run_kind"] = f"post_first_run_regression_{run_label}"
    reg_path = holdout_dir / f"regression_{run_label}_{ts}_{rev}.json"
    reg_path.write_text(json.dumps(scorecard, indent=2) + "\n", encoding="utf-8")
    return reg_path, scorecard["run_kind"]


def _collect_tool_text(tool_outputs: dict[int, str] | list[dict[str, Any]] | None) -> str:
    if not tool_outputs:
        return ""
    if isinstance(tool_outputs, dict):
        return "\n".join(str(v) for v in tool_outputs.values())
    parts: list[str] = []
    for rec in tool_outputs:
        if isinstance(rec, dict) and rec.get("ok") is not False:
            parts.append(str(rec.get("output", "")))
    return "\n".join(parts)


def _dim_passed(dims: dict[str, Any], *keys: str) -> bool | None:
    for k in keys:
        if k in dims and isinstance(dims[k], dict):
            return dims[k].get("passed")
    return None


def classify_failure_bucket(
    scored_case: dict[str, Any],
    *,
    expected: dict[str, Any] | None = None,
    tool_outputs: dict[int, str] | list[dict[str, Any]] | None = None,
) -> str:
    """Classify one scored Level 1 case into an actionable diagnostic bucket.

    Buckets:
    - ``runner_error``: crash, timeout, or missing diagnosis
    - ``smart_inconclusive``: honest inconclusive when expected, or refused without guessing
    - ``correct``: root cause, domain, component, and false-alarm checks passed
    - ``missed_clue``: causal indicator keywords/mechanisms were never observed in tool outputs
    - ``wrong_attribution``: causal clue appeared in tool outputs, but agent picked wrong cause/domain
    - ``false_alarm_error``: real incident dismissed as false alarm or healthy incident flagged real
    """
    if scored_case.get("agent_error"):
        return "runner_error"

    dims = scored_case.get("dimensions") or {}
    rc = _dim_passed(dims, "root_cause", "root_cause_match")
    dom = _dim_passed(dims, "failure_domain", "failure_domain_accuracy")
    comp = _dim_passed(dims, "component", "component_match")
    fa = _dim_passed(dims, "false_alarm", "false_alarm_correctness")

    diag_status = scored_case.get("diagnosis_status")
    req_inconc = bool((expected or {}).get("requires_inconclusive"))
    if diag_status == "inconclusive" and req_inconc and rc is True:
        return "smart_inconclusive"

    if fa is False:
        return "false_alarm_error"
    if rc is True and dom is True and (comp is not False):
        return "correct"

    observed = _collect_tool_text(tool_outputs)
    expected_keywords = [
        str(k).lower()
        for k in ((expected or {}).get("root_cause_keywords") or [])
        if str(k).strip()
    ]
    saw_clue = False
    if observed:
        lower = observed.lower()
        if expected_keywords:
            hits = sum(1 for kw in expected_keywords if kw in lower)
            saw_clue = hits >= 1
        else:
            saw_clue = bool(_CAUSAL_RE.search(observed))

    if diag_status == "inconclusive" and not saw_clue:
        return "missed_clue"
    if saw_clue:
        return "wrong_attribution"
    return "missed_clue"


def bucket_summary(rows: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {
        "correct": 0,
        "smart_inconclusive": 0,
        "missed_clue": 0,
        "wrong_attribution": 0,
        "false_alarm_error": 0,
        "runner_error": 0,
    }
    for row in rows:
        bucket = row.get("failure_bucket") or "runner_error"
        counts[bucket] = counts.get(bucket, 0) + 1
    return counts


def render_error_html(case_id: str, error_message: str) -> str:
    """Render a standalone, XSS-safe, zero-JS error card when a case crashes or times out."""
    cid = html.escape(case_id)
    err = html.escape(error_message)
    return (
        "<!doctype html>\n"
        "<html lang=\"en\">\n"
        "<head>\n"
        "<meta charset=\"utf-8\">\n"
        f"<title>HOLMES Error Report - {cid}</title>\n"
        "<style>"
        "body{font-family:system-ui,-apple-system,sans-serif;margin:2rem;color:#1f2937;background:#f9fafb;}"
        ".card{background:#fff;border:1px solid #fca5a5;border-left:5px solid #dc2626;border-radius:8px;padding:1.25rem;max-width:760px;}"
        "pre{background:#fef2f2;padding:0.75rem;border-radius:6px;overflow-x:auto;white-space:pre-wrap;}"
        ".badge{display:inline-block;padding:0.15rem 0.5rem;border-radius:999px;background:#fee2e2;color:#991b1b;font-size:0.85rem;font-weight:600;}"
        "</style>\n"
        "</head>\n"
        "<body>\n"
        "<div class=\"card\">\n"
        f"<span class=\"badge\">ERROR</span>\n"
        f"<h1>Case: {cid}</h1>\n"
        "<p>Investigation did not complete cleanly. No diagnosis or remediation was fabricated.</p>\n"
        f"<pre>{err}</pre>\n"
        "</div>\n"
        "</body>\n"
        "</html>\n"
    )


def _metric_cell(scorecard: dict[str, Any], *keys: str) -> str:
    metrics = scorecard.get("summary") or scorecard.get("dimensions") or scorecard.get("metrics") or {}
    for key in keys:
        bucket = metrics.get(key)
        if isinstance(bucket, dict):
            passed = bucket.get("passed", 0)
            total = bucket.get("total", bucket.get("applicable", 0))
            if total:
                return f"{passed}/{total} ({(100.0 * passed / total):.1f}%)"
    return "n/a"


def render_eval_index(
    scorecard: dict[str, Any],
    case_rows: list[dict[str, Any]],
    *,
    title: str = "HOLMES Evaluation Dashboard",
) -> str:
    """Render a standalone, zero-JS, XSS-escaped overview dashboard linking to ``cases/<id>/report.html``."""
    esc_title = html.escape(title)
    git_rev = html.escape(str(scorecard.get("git_revision", "unknown")))
    run_kind = html.escape(str(scorecard.get("run_kind", "unknown")))
    mode = html.escape(str(scorecard.get("execution_mode", "unknown")))
    ts = html.escape(str(scorecard.get("timestamp", "")))
    buckets = bucket_summary(case_rows)

    wrong_diagnosed = sum(
        1
        for r in case_rows
        if r.get("diagnosis_status") == "diagnosed"
        and _dim_passed(r.get("dimensions") or {}, "root_cause", "root_cause_match") is False
    )

    by_domain: dict[str, dict[str, int]] = {}
    for r in case_rows:
        dom = str(r.get("expected_domain") or r.get("domain") or r.get("diagnosis_domain") or "unknown")
        entry = by_domain.setdefault(dom, {"total": 0, "rc_ok": 0, "wrong_diagnosed": 0, "inconclusive": 0})
        entry["total"] += 1
        rc_p = _dim_passed(r.get("dimensions") or {}, "root_cause", "root_cause_match")
        if rc_p is True:
            entry["rc_ok"] += 1
        if r.get("diagnosis_status") == "diagnosed" and rc_p is False:
            entry["wrong_diagnosed"] += 1
        if r.get("diagnosis_status") == "inconclusive":
            entry["inconclusive"] += 1

    domain_rows_html = []
    for dom, d in sorted(by_domain.items()):
        domain_rows_html.append(
            f"<tr><td>{html.escape(dom)}</td>"
            f"<td>{d['rc_ok']}/{d['total']}</td>"
            f"<td>{d['wrong_diagnosed']}</td>"
            f"<td>{d['inconclusive']}</td></tr>"
        )

    case_rows_html = []
    for r in case_rows:
        cid = str(r.get("case_id", ""))
        esc_cid = html.escape(cid)
        href = f"cases/{html.escape(cid, quote=True)}/report.html"
        status = html.escape(str(r.get("diagnosis_status") or "error"))
        dom = html.escape(str(r.get("diagnosis_domain") or "-"))
        sev = html.escape(str(r.get("diagnosis_severity") or "-"))
        conf = html.escape(str(r.get("confidence_level") or "-"))
        bucket = html.escape(str(r.get("failure_bucket") or "-"))
        rc_pass = _dim_passed(r.get("dimensions") or {}, "root_cause", "root_cause_match")
        badge = "PASS" if rc_pass is True else ("FAIL" if rc_pass is False else "N/A")
        cls = "pass" if rc_pass is True else ("fail" if rc_pass is False else "na")
        case_rows_html.append(
            f"<tr>"
            f"<td><a href=\"{href}\">{esc_cid}</a></td>"
            f"<td>{status}</td>"
            f"<td>{dom}</td>"
            f"<td>{sev}</td>"
            f"<td>{conf}</td>"
            f"<td><span class=\"badge {cls}\">{badge}</span></td>"
            f"<td>{bucket}</td>"
            f"</tr>"
        )

    summary_cards = [
        ("Root cause", _metric_cell(scorecard, "root_cause", "root_cause_match")),
        ("Domain", _metric_cell(scorecard, "failure_domain", "failure_domain_accuracy")),
        ("Component", _metric_cell(scorecard, "component", "component_match")),
        ("Severity", _metric_cell(scorecard, "severity", "severity_accuracy")),
        ("False alarm", _metric_cell(scorecard, "false_alarm", "false_alarm_correctness")),
        ("Evidence validity", _metric_cell(scorecard, "evidence_validity")),
        ("Schema valid", _metric_cell(scorecard, "schema_valid")),
        ("Integrity", _metric_cell(scorecard, "bundle_integrity")),
        ("Wrong diagnosed", str(wrong_diagnosed)),
    ]
    cards_html = "".join(
        f"<div class=\"kpi\"><div class=\"k\">{html.escape(k)}</div><div class=\"v\">{html.escape(v)}</div></div>"
        for k, v in summary_cards
    )

    return (
        "<!doctype html>\n"
        "<html lang=\"en\">\n"
        "<head>\n"
        "<meta charset=\"utf-8\">\n"
        f"<title>{esc_title}</title>\n"
        "<style>"
        "body{font-family:system-ui,-apple-system,sans-serif;margin:2rem;color:#111827;background:#f9fafb;}"
        ".meta{color:#4b5563;font-size:0.9rem;margin-bottom:1.25rem;}"
        ".kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:0.75rem;margin-bottom:1.5rem;}"
        ".kpi{background:#fff;border:1px solid #e5e7eb;border-radius:8px;padding:0.75rem;}"
        ".kpi .k{font-size:0.78rem;color:#6b7280;text-transform:uppercase;letter-spacing:0.03em;}"
        ".kpi .v{font-size:1.15rem;font-weight:700;margin-top:0.2rem;}"
        "table{width:100%;border-collapse:collapse;background:#fff;border:1px solid #e5e7eb;margin-bottom:1.5rem;}"
        "th,td{text-align:left;padding:0.5rem 0.65rem;border-bottom:1px solid #e5e7eb;font-size:0.9rem;}"
        "th{background:#f3f4f6;font-weight:600;}"
        ".badge{display:inline-block;padding:0.1rem 0.45rem;border-radius:999px;font-size:0.78rem;font-weight:600;}"
        ".pass{background:#dcfce7;color:#166534;}"
        ".fail{background:#fee2e2;color:#991b1b;}"
        ".na{background:#e5e7eb;color:#374151;}"
        "a{color:#1d4ed8;text-decoration:none;}a:hover{text-decoration:underline;}"
        "</style>\n"
        "</head>\n"
        "<body>\n"
        f"<h1>{esc_title}</h1>\n"
        f"<div class=\"meta\">Revision: <code>{git_rev}</code> &middot; Run kind: <code>{run_kind}</code> &middot; Mode: <code>{mode}</code> &middot; Timestamp: <code>{ts}</code></div>\n"
        f"<div class=\"kpis\">{cards_html}</div>\n"
        "<h2>Failure Buckets</h2>\n"
        "<table><thead><tr><th>Correct</th><th>Smart Inconclusive</th><th>Missed Clue</th><th>Wrong Attribution</th><th>False Alarm Error</th><th>Runner Error</th></tr></thead>"
        f"<tbody><tr><td>{buckets['correct']}</td><td>{buckets['smart_inconclusive']}</td><td>{buckets['missed_clue']}</td><td>{buckets['wrong_attribution']}</td><td>{buckets['false_alarm_error']}</td><td>{buckets['runner_error']}</td></tr></tbody></table>\n"
        "<h2>Per-Domain Breakdown</h2>\n"
        "<table><thead><tr><th>Domain</th><th>Root Cause</th><th>Wrong Diagnosed</th><th>Inconclusive</th></tr></thead>"
        f"<tbody>{''.join(domain_rows_html) or '<tr><td colspan=\"4\">No cases</td></tr>'}</tbody></table>\n"
        "<h2>Cases</h2>\n"
        "<table><thead><tr><th>Case</th><th>Status</th><th>Domain</th><th>Severity</th><th>Confidence</th><th>Root Cause</th><th>Bucket</th></tr></thead>"
        f"<tbody>{''.join(case_rows_html) or '<tr><td colspan=\"7\">No cases</td></tr>'}</tbody></table>\n"
        "</body>\n"
        "</html>\n"
    )


def _load_tool_outputs(trace_obj: dict[str, Any] | None) -> dict[int, str]:
    outputs: dict[int, str] = {}
    if not isinstance(trace_obj, dict):
        return outputs
    for call in trace_obj.get("tool_calls") or []:
        if isinstance(call, dict) and isinstance(call.get("call_id"), int):
            outputs[call["call_id"]] = str(call.get("output", ""))
    return outputs


def _safe_render_l1(diagnosis: dict[str, Any]) -> str:
    sanitized = dict(diagnosis)
    if sanitized.get("severity_justification") is None:
        sanitized["severity_justification"] = {}
    return render_l1_html(sanitized, None)


def score_from_outputs(
    *,
    outputs_dir: Path,
    mapping_path: Path,
    labels_path: Path,
    out_dir: Path,
    run_label: str = "blind",
    title: str = "HOLMES Blind Evaluation Dashboard",
) -> dict[str, Any]:
    """Score previously returned blind investigation outputs and emit isolated HTML reports + ``index.html``.

    Expected ``mapping.json``: ``{"<blind_id>": "<case_id>", ...}`` (or reverse mapping via ``blind_to_case`` key).
    Expected ``labels.json``: ``{"<case_id>": {<expected contract dict>}, ...}``.
    Each blind output folder ``<outputs_dir>/<blind_id>/`` may contain ``diagnosis.json`` and ``trace.json``.
    """
    raw_map = json.loads(mapping_path.read_text(encoding="utf-8"))
    mapping: dict[str, str] = raw_map.get("blind_to_case", raw_map) if isinstance(raw_map, dict) else {}
    labels: dict[str, dict[str, Any]] = json.loads(labels_path.read_text(encoding="utf-8"))

    out_dir.mkdir(parents=True, exist_ok=True)
    cases_dir = out_dir / "cases"
    cases_dir.mkdir(parents=True, exist_ok=True)

    case_results: list[dict[str, Any]] = []
    for blind_id, case_id in sorted(mapping.items()):
        expected = labels.get(case_id)
        if not isinstance(expected, dict):
            raise KeyError(f"Missing expected label for mapped case_id {case_id!r}")

        src_dir = outputs_dir / blind_id
        case_out = cases_dir / case_id
        case_out.mkdir(parents=True, exist_ok=True)

        diag_file = src_dir / "diagnosis.json"
        trace_file = src_dir / "trace.json"
        diagnosis: dict[str, Any] | None = None
        trace_obj: dict[str, Any] | None = None
        agent_error: str | None = None

        if not diag_file.is_file():
            agent_error = f"missing diagnosis.json for blind output {blind_id!r}"
        else:
            try:
                diagnosis = json.loads(diag_file.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                agent_error = f"unreadable diagnosis.json: {exc}"

        if trace_file.is_file():
            try:
                trace_obj = json.loads(trace_file.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                trace_obj = None

        if diagnosis is not None:
            (case_out / "diagnosis.json").write_text(json.dumps(diagnosis, indent=2) + "\n", encoding="utf-8")
            report_html = _safe_render_l1(diagnosis)
        else:
            report_html = render_error_html(case_id, agent_error or "unknown error")

        if trace_obj is not None:
            (case_out / "trace.json").write_text(json.dumps(trace_obj, indent=2) + "\n", encoding="utf-8")
        (case_out / "report.html").write_text(report_html, encoding="utf-8")

        tool_outputs = _load_tool_outputs(trace_obj)
        integrity = {
            "passed": None,
            "bundle_unchanged": None,
            "note": "scored_from_returned_outputs_only",
        }
        scored = score_case(
            case_id=case_id,
            fault_name=str(expected.get("fault_name") or case_id),
            seed=int(expected.get("seed") or 1),
            diagnosis=diagnosis,
            expected=expected,
            tool_outputs=tool_outputs if tool_outputs else None,
            elapsed_seconds=None,
            integrity=integrity,
            agent_error=agent_error,
        )
        # Attach summary fields for dashboard rendering (kept local/private)
        scored["expected_domain"] = expected.get("domain") or expected.get("failure_domain")
        scored["diagnosis_status"] = diagnosis.get("status") if isinstance(diagnosis, dict) else None
        scored["diagnosis_domain"] = diagnosis.get("failure_domain") if isinstance(diagnosis, dict) else None
        scored["diagnosis_severity"] = diagnosis.get("severity") if isinstance(diagnosis, dict) else None
        conf = diagnosis.get("confidence") if isinstance(diagnosis, dict) else None
        scored["confidence_level"] = conf.get("level") if isinstance(conf, dict) else None
        scored["failure_bucket"] = classify_failure_bucket(
            scored, expected=expected, tool_outputs=tool_outputs
        )
        case_results.append(scored)

    metadata = {
        "split": "blind_from_outputs",
        "execution_mode": "from_outputs",
        "git_revision": get_git_revision(),
        "evaluator_digest": compute_evaluator_digest(),
        "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "run_label": run_label,
        "run_kind": f"pending_{run_label}_save",
    }
    scorecard = aggregate_scorecard(case_results, metadata)
    scorecard["failure_buckets"] = bucket_summary(case_results)
    saved_path, run_kind = save_unseen_scorecard(scorecard, out_dir, run_label=run_label)
    scorecard["run_kind"] = run_kind

    index_html = render_eval_index(scorecard, case_results, title=title)
    index_path = out_dir / "index.html"
    index_path.write_text(index_html, encoding="utf-8")

    # Aggregate-only summary safe to inspect without revealing case details
    aggregate_safe = {
        "run_kind": run_kind,
        "git_revision": metadata["git_revision"],
        "evaluator_digest": metadata["evaluator_digest"],
        "timestamp": metadata["timestamp"],
        "cases_total": len(case_results),
        "summary": scorecard.get("summary"),
        "efficiency": scorecard.get("efficiency"),
        "failure_buckets": scorecard["failure_buckets"],
    }
    agg_path = out_dir / f"aggregate_{run_label}.json"
    agg_path.write_text(json.dumps(aggregate_safe, indent=2) + "\n", encoding="utf-8")

    return {
        "scorecard_path": str(saved_path),
        "aggregate_path": str(agg_path),
        "index_path": str(index_path),
        "run_kind": run_kind,
        "cases_total": len(case_results),
        "failure_buckets": scorecard["failure_buckets"],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from-outputs", type=Path, required=True, help="Directory containing blind output folders.")
    parser.add_argument("--mapping", type=Path, required=True, help="JSON file mapping blind IDs to case IDs.")
    parser.add_argument("--labels", type=Path, required=True, help="Private ground-truth labels JSON (local only).")
    parser.add_argument("--out", type=Path, required=True, help="Private output directory for scorecard, cases/, and index.html.")
    parser.add_argument("--run-label", default="round3", help="Label used for immutable first-run filenames.")
    parser.add_argument("--title", default="HOLMES Unseen Evaluation Dashboard", help="HTML dashboard title.")
    args = parser.parse_args(argv)

    result = score_from_outputs(
        outputs_dir=args.from_outputs,
        mapping_path=args.mapping,
        labels_path=args.labels,
        out_dir=args.out,
        run_label=args.run_label,
        title=args.title,
    )
    print(
        f"HOLMES Eval Reports OK | run_kind={result['run_kind']} "
        f"| cases={result['cases_total']} "
        f"| buckets={result['failure_buckets']} "
        f"| index={result['index_path']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
