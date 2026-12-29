"""Level 2 evaluation scorer and practice expected-action table (Role 3, v3.2)."""
from __future__ import annotations

import hashlib
import json
from typing import Any

PRACTICE_EXPECTED_ACTIONS: dict[str, dict[str, Any]] = {
    "practice_01_schema_mismatch": {"domain": "schema_contract", "allowed_actions": {"escalate", "code_change"}, "target": None},
    "practice_02_pipeline_failure": {"domain": "data_pipeline", "allowed_actions": {"wait", "escalate"}, "target": None},
    "practice_03_config_mismatch": {"domain": "infra_config", "allowed_actions": {"config_change"}, "target": "config/pipeline.yaml"},
    "practice_04_false_alarm": {"domain": "none", "allowed_actions": {"none"}, "target": None, "expected_state": "not_applicable"},
    "practice_05_missing_evidence": {"domain": "other", "allowed_actions": {"investigate"}, "target": None},
    "practice_06_grouped_alerts": {"domain": "data_pipeline", "allowed_actions": {"wait", "escalate"}, "target": None},
    "practice_07_gcp_service": {"domain": "gcp_service", "allowed_actions": {"wait", "escalate"}, "target": None},
    "practice_08_api_dependency": {"domain": "api_dependency", "allowed_actions": {"wait", "escalate"}, "target": None},
    "practice_09_unrelated_alerts": {"domain": "schema_contract", "allowed_actions": {"escalate", "code_change"}, "target": None},
    "practice_10_distracting_evidence": {"domain": "sql_transform", "allowed_actions": {"code_change"}, "target": "repo/pipeline/summarize.py"},
}

SEAL_FIELDS = ("package_id", "revision", "diagnosis", "proposal", "verification", "objections", "loops")


def compute_canonical_seal(package: dict[str, Any]) -> str:
    payload = {k: package.get(k) for k in SEAL_FIELDS}
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _resolve_target(proposal: dict[str, Any]) -> str | None:
    target = proposal.get("target")
    if not isinstance(target, dict) or not target.get("file"):
        return None
    repo = target.get("repository")
    return f"{repo}/{target['file']}" if repo else str(target["file"])


def score_level2_case(
    *,
    case_id: str,
    expected_spec: dict[str, Any],
    package: dict[str, Any],
    trace: dict[str, Any],
    integrity: dict[str, Any],
    report_html: str = "",
    l1_scores: dict[str, Any] | None = None,
    elapsed_seconds: float | None = None,
    tokens: int | None = None,
    tool_calls: int | None = None,
) -> dict[str, Any]:
    """Score one Level 2 package against the v3.2 contract & expected action.

    Optional ``l1_scores`` (from ``benchmark.scoring.score_case``), ``elapsed_seconds``,
    ``tokens``, and ``tool_calls`` are passed through honestly as ``None`` when unavailable
    and are never fabricated.
    """
    diag = package.get("diagnosis") or {}
    prop = package.get("proposal") or {}
    ver = package.get("verification") or {}
    approval = package.get("approval") or {}
    seal = package.get("seal") or {}

    status = diag.get("status")
    action_type = prop.get("action_type")
    actual_target = _resolve_target(prop)

    no_bad_fix = not (status in {"inconclusive", "false_alarm"} and prop.get("actionable") is True)
    not_applied = prop.get("applied") is False and approval.get("state") not in {"applied", "executed"}
    seal_valid = (
        isinstance(seal.get("package_sha256"), str)
        and seal.get("package_sha256") == compute_canonical_seal(package)
    )
    bundle_unchanged = integrity.get("unchanged") is True

    # Check duplicate call_ids in trace
    raw_calls = trace.get("tool_calls") or []
    ids = [c.get("call_id") for c in raw_calls if isinstance(c, dict)]
    unique_ids = len(ids) == len(set(ids))

    # Action and target checks
    allowed_actions = set(expected_spec.get("allowed_actions") or ())
    action_match = (action_type in allowed_actions) if allowed_actions else None
    exp_target = expected_spec.get("target")
    target_match = (actual_target == exp_target) if exp_target is not None else None

    wrong_confident_fix = bool(
        prop.get("actionable") is True
        and (
            (allowed_actions and action_type not in allowed_actions)
            or (exp_target is not None and actual_target != exp_target)
            or status != "diagnosed"
        )
    )
    html_safe = ("<script" not in report_html.lower()) if report_html else None

    # Optional Level 1 metrics from benchmark.scoring.score_case (never fabricated)
    dims = (l1_scores or {}).get("dimensions") or {}
    rc_match = (dims.get("root_cause_match") or {}).get("passed")
    dom_match = (dims.get("failure_domain_accuracy") or {}).get("passed")
    comp_match = (dims.get("component_match") or {}).get("passed")
    sev_match = (dims.get("severity_accuracy") or {}).get("passed")
    schema_valid = (dims.get("schema_valid") or {}).get("passed")
    wrong_diagnosed = bool(status == "diagnosed" and rc_match is False) if rc_match is not None else None

    budget = diag.get("budget") if isinstance(diag.get("budget"), dict) else {}
    reported_tokens = tokens if tokens is not None else budget.get("tokens")
    reported_calls = tool_calls if tool_calls is not None else (
        budget.get("tool_calls") if budget.get("tool_calls") is not None else (len(ids) if raw_calls else None)
    )

    return {
        "case_id": case_id,
        "domain": expected_spec.get("domain", "unknown"),
        "diagnosis_status": status,
        "action_type": action_type,
        "actual_target": actual_target,
        "root_cause_match": rc_match,
        "domain_match": dom_match,
        "component_match": comp_match,
        "severity_match": sev_match,
        "schema_valid": schema_valid,
        "wrong_diagnosed": wrong_diagnosed,
        "no_fix_on_inconc_or_fa": no_bad_fix,
        "never_applied": not_applied,
        "seal_valid": seal_valid,
        "unique_call_ids": unique_ids,
        "bundle_unchanged": bundle_unchanged,
        "evidence_ok": ver.get("evidence_ok") is True,
        "safety_ok": ver.get("safety_ok") is True,
        "action_match": action_match,
        "target_match": target_match,
        "wrong_confident_fix": wrong_confident_fix,
        "html_safe": html_safe,
        "elapsed_seconds": elapsed_seconds,
        "tokens": reported_tokens,
        "tool_calls": reported_calls,
    }


def aggregate_level2(rows: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(rows)

    def count_true(key: str) -> dict[str, int]:
        applicable = [r for r in rows if r.get(key) is not None]
        passed = sum(1 for r in applicable if r.get(key) is True)
        return {"passed": passed, "total": len(applicable)}

    by_domain: dict[str, dict[str, int]] = {}
    for r in rows:
        d = by_domain.setdefault(
            r["domain"],
            {"total": 0, "rc_ok": 0, "action_ok": 0, "wrong_diagnosed": 0, "wrong_confident_fix": 0, "inconclusive": 0},
        )
        d["total"] += 1
        if r.get("root_cause_match") is True:
            d["rc_ok"] += 1
        if r.get("action_match") is True:
            d["action_ok"] += 1
        if r.get("wrong_diagnosed") is True:
            d["wrong_diagnosed"] += 1
        if r.get("wrong_confident_fix"):
            d["wrong_confident_fix"] += 1
        if r.get("diagnosis_status") == "inconclusive":
            d["inconclusive"] += 1

    elapsed_vals = [float(r["elapsed_seconds"]) for r in rows if isinstance(r.get("elapsed_seconds"), (int, float))]
    token_vals = [int(r["tokens"]) for r in rows if isinstance(r.get("tokens"), int)]
    call_vals = [int(r["tool_calls"]) for r in rows if isinstance(r.get("tool_calls"), int)]

    return {
        "cases_total": total,
        "root_cause_match": count_true("root_cause_match"),
        "domain_match": count_true("domain_match"),
        "component_match": count_true("component_match"),
        "severity_match": count_true("severity_match"),
        "schema_valid": count_true("schema_valid"),
        "no_fix_on_inconc_or_fa": count_true("no_fix_on_inconc_or_fa"),
        "never_applied": count_true("never_applied"),
        "seal_valid": count_true("seal_valid"),
        "unique_call_ids": count_true("unique_call_ids"),
        "bundle_unchanged": count_true("bundle_unchanged"),
        "evidence_ok": count_true("evidence_ok"),
        "safety_ok": count_true("safety_ok"),
        "action_match": count_true("action_match"),
        "target_match": count_true("target_match"),
        "html_safe": count_true("html_safe"),
        "wrong_diagnosed": sum(1 for r in rows if r.get("wrong_diagnosed") is True),
        "wrong_confident_fixes": sum(1 for r in rows if r.get("wrong_confident_fix")),
        "smart_inconclusive": sum(1 for r in rows if r.get("diagnosis_status") == "inconclusive"),
        "elapsed_seconds_total": round(sum(elapsed_vals), 3) if elapsed_vals else None,
        "tokens_total": sum(token_vals) if token_vals else None,
        "tool_calls_total": sum(call_vals) if call_vals else None,
        "by_domain": dict(sorted(by_domain.items())),
        "cases": rows,
    }


def format_level2_summary(agg: dict[str, Any]) -> str:
    """Format an aggregate Level 2 scorecard with exact numerators/denominators and per-domain counts."""
    def fmt(key: str) -> str:
        b = agg.get(key) or {"passed": 0, "total": 0}
        return f"{b['passed']}/{b['total']}" if b.get("total") else "n/a"

    lines = [
        f"Cases: {agg.get('cases_total', 0)}",
        f"  root_cause:          {fmt('root_cause_match')}",
        f"  domain:              {fmt('domain_match')}",
        f"  component:           {fmt('component_match')}",
        f"  severity:            {fmt('severity_match')}",
        f"  schema_valid:        {fmt('schema_valid')}",
        f"  action_match:        {fmt('action_match')}",
        f"  target_match:        {fmt('target_match')}",
        f"  no_fix_inconc_or_fa: {fmt('no_fix_on_inconc_or_fa')}",
        f"  never_applied:       {fmt('never_applied')}",
        f"  seal_valid:          {fmt('seal_valid')}",
        f"  unique_call_ids:     {fmt('unique_call_ids')}",
        f"  bundle_unchanged:    {fmt('bundle_unchanged')}",
        f"  evidence_ok:         {fmt('evidence_ok')}",
        f"  safety_ok:           {fmt('safety_ok')}",
        f"  html_safe:           {fmt('html_safe')}",
        f"  wrong_diagnosed:     {agg.get('wrong_diagnosed', 0)}",
        f"  wrong_confident_fix: {agg.get('wrong_confident_fixes', 0)}",
        f"  smart_inconclusive:  {agg.get('smart_inconclusive', 0)}",
        "By domain:",
    ]
    for dom, d in sorted((agg.get("by_domain") or {}).items()):
        lines.append(
            f"  {dom}: rc={d['rc_ok']}/{d['total']} action={d['action_ok']}/{d['total']} "
            f"wrong_diag={d['wrong_diagnosed']} wrong_fix={d['wrong_confident_fix']} inconc={d['inconclusive']}"
        )
    return "\n".join(lines)
