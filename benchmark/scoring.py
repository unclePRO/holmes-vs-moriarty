"""Scoring, schema checking, evidence verification, and integrity checks (Role B).

Evaluates 14 distinct dimensions honestly:
  1. root_cause               (underlying cause vs downstream symptom)
  2. failure_domain           (exact enum match)
  3. component                (first_affected_component match)
  4. severity                 (enum match when ground truth has severity)
  5. false_alarm              (positive health evidence required)
  6. evidence_validity        (authenticity only — NOT semantic entailment)
  7. hypothesis_quality       (competing hypotheses + (1+S)/(2+S+C) formula)
  8. uncertainty_handling     (inconclusive + missing_evidence + thresholds)
  9. alert_grouping           (causally linked alerts grouped together)
 10. investigation_latency    (efficiency.seconds)
 11. tool_call_count          (efficiency.tool_calls; null if unavailable)
 12. token_usage              (efficiency.tokens; null if unavailable)
 13. bundle_integrity         (SHA-256 before/after + zero label leaks)
 14. hidden_incident_generalization (tracked separately by split/run_kind)

Unavailable metrics are ALWAYS recorded as ``unavailable`` (``passed=None`` or
``None``), never counted as zero or passed.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from faults.base import DIAGNOSIS_SCHEMA_PATH, check_no_label_leak

HEALTH_EVIDENCE_TERMS: tuple[str, ...] = (
    "success",
    "succeeded",
    "healthy",
    "refreshed",
    "updated",
    "passed",
    "complete",
    "normal",
    "no error",
    "no outage",
    "within sla",
    "fresh",
)
LACK_OF_EVIDENCE_PHRASES: tuple[str, ...] = (
    "no evidence found",
    "could not find any fault",
    "failed to find",
    "unable to find",
    "nothing found",
    "no logs available",
    "insufficient evidence",
)


def _load_diagnosis_schema() -> dict[str, Any]:
    return json.loads(DIAGNOSIS_SCHEMA_PATH.read_text(encoding="utf-8"))


DIAGNOSIS_SCHEMA: dict[str, Any] = _load_diagnosis_schema()


# ---------------------------------------------------------------- Integrity


def compute_bundle_manifest(bundle_dir: str | Path) -> dict[str, str]:
    """Compute SHA-256 hashes (or symlink targets) for every entry in a bundle."""
    root = Path(bundle_dir)
    if not root.is_dir():
        raise FileNotFoundError(f"Bundle directory not found: {root}")

    manifest: dict[str, str] = {}
    for path in sorted(root.rglob("*"), key=lambda p: p.as_posix()):
        rel = path.relative_to(root).as_posix()
        if path.is_symlink():
            manifest[rel] = f"symlink:{path.readlink()}"
        elif path.is_file():
            digest = hashlib.sha256()
            with open(path, "rb") as f:
                for chunk in iter(lambda: f.read(65536), b""):
                    digest.update(chunk)
            manifest[rel] = f"sha256:{digest.hexdigest()}"
    return manifest


def compare_manifests(
    before: dict[str, str], after: dict[str, str]
) -> dict[str, Any]:
    """Compare two bundle manifests and report added, removed, and modified files."""
    before_keys = set(before)
    after_keys = set(after)
    added = sorted(after_keys - before_keys)
    removed = sorted(before_keys - after_keys)
    modified = sorted(k for k in (before_keys & after_keys) if before[k] != after[k])
    intact = not (added or removed or modified)
    return {
        "intact": intact,
        "added": added,
        "removed": removed,
        "modified": modified,
    }


def score_bundle_integrity(
    healthy_before: dict[str, str],
    healthy_after: dict[str, str],
    faulted_before: dict[str, str],
    faulted_after: dict[str, str],
    faulted_dir: str | Path,
    expected: dict[str, Any],
) -> dict[str, Any]:
    """Evaluate read-only integrity of healthy + faulted bundles and label isolation."""
    healthy_diff = compare_manifests(healthy_before, healthy_after)
    faulted_diff = compare_manifests(faulted_before, faulted_after)
    leak_findings = check_no_label_leak(faulted_dir, expected)
    passed = (
        healthy_diff["intact"]
        and faulted_diff["intact"]
        and len(leak_findings) == 0
    )
    return {
        "available": True,
        "passed": passed,
        "healthy_bundle_intact": healthy_diff["intact"],
        "healthy_diff": healthy_diff,
        "faulted_bundle_intact": faulted_diff["intact"],
        "faulted_diff": faulted_diff,
        "label_leaks": leak_findings,
    }


# ---------------------------------------------------------------- Schema check


def validate_diagnosis_schema(diagnosis: Any) -> list[str]:
    """Validate diagnosis dict against ``contracts/diagnosis.schema.json`` (stdlib)."""
    errors: list[str] = []
    if not isinstance(diagnosis, dict):
        return [f"Diagnosis must be a JSON object, got {type(diagnosis).__name__}"]

    required = DIAGNOSIS_SCHEMA.get("required", [])
    for key in required:
        if key not in diagnosis:
            errors.append(f"Missing required field: {key}")

    props = DIAGNOSIS_SCHEMA.get("properties", {})
    for enum_field in ("status", "failure_domain", "severity"):
        if enum_field in diagnosis:
            allowed = props.get(enum_field, {}).get("enum", [])
            if allowed and diagnosis[enum_field] not in allowed:
                errors.append(
                    f"Field {enum_field!r}={diagnosis[enum_field]!r} not in {allowed}"
                )

    if "is_real_incident" in diagnosis and not isinstance(
        diagnosis["is_real_incident"], bool
    ):
        errors.append("Field 'is_real_incident' must be boolean")

    if "alert_group" in diagnosis and (
        not isinstance(diagnosis["alert_group"], list)
        or not all(isinstance(x, str) for x in diagnosis["alert_group"])
    ):
        errors.append("Field 'alert_group' must be a list of strings")

    conf = diagnosis.get("confidence")
    if isinstance(conf, dict):
        allowed_lvl = props["confidence"]["properties"]["level"]["enum"]
        if conf.get("level") not in allowed_lvl:
            errors.append(f"confidence.level={conf.get('level')!r} not in {allowed_lvl}")
        score = conf.get("score")
        if not isinstance(score, (int, float)) or not (0.0 <= float(score) <= 1.0):
            errors.append(f"confidence.score must be in [0, 1], got {score!r}")
    elif "confidence" in diagnosis:
        errors.append("Field 'confidence' must be an object")

    sev_j = diagnosis.get("severity_justification")
    if isinstance(sev_j, dict):
        for req_k in props["severity_justification"]["required"]:
            if req_k not in sev_j:
                errors.append(f"severity_justification missing required field: {req_k}")
        if sev_j.get("status") not in ("confirmed", "provisional"):
            errors.append(
                f"severity_justification.status={sev_j.get('status')!r} invalid"
            )
    elif "severity_justification" in diagnosis:
        errors.append("Field 'severity_justification' must be an object")

    ver = diagnosis.get("verifier")
    if isinstance(ver, dict):
        for req_k in ("claims_checked", "dropped"):
            if not isinstance(ver.get(req_k), int):
                errors.append(f"verifier.{req_k} must be an integer")
    elif "verifier" in diagnosis:
        errors.append("Field 'verifier' must be an object")

    bud = diagnosis.get("budget")
    if isinstance(bud, dict):
        if not isinstance(bud.get("seconds"), (int, float)):
            errors.append("budget.seconds must be numeric")
        for int_k in ("tokens", "tool_calls"):
            if bud.get(int_k) is not None and not isinstance(bud.get(int_k), int):
                errors.append(f"budget.{int_k} must be an integer")
    elif "budget" in diagnosis:
        errors.append("Field 'budget' must be an object")

    hyps = diagnosis.get("hypotheses")
    if isinstance(hyps, list):
        valid_h_status = {"survived", "ruled_out", "unresolved"}
        valid_cls = {
            "direct_support",
            "indirect_support",
            "direct_contradiction",
            "indirect_contradiction",
            "ambiguous",
        }
        for i, h in enumerate(hyps):
            if not isinstance(h, dict):
                errors.append(f"hypotheses[{i}] must be an object")
                continue
            for req_k in (
                "name",
                "status",
                "test",
                "call_ids",
                "support_weight",
                "contradiction_weight",
                "score",
                "scored_evidence",
            ):
                if req_k not in h:
                    errors.append(f"hypotheses[{i}] missing {req_k}")
            if h.get("status") not in valid_h_status:
                errors.append(f"hypotheses[{i}].status invalid: {h.get('status')!r}")
            sc = h.get("score")
            if not isinstance(sc, (int, float)) or not (0.0 <= float(sc) <= 1.0):
                errors.append(f"hypotheses[{i}].score out of [0, 1]: {sc!r}")
            for j, ev in enumerate(h.get("scored_evidence", []) or []):
                if not isinstance(ev, dict):
                    errors.append(f"hypotheses[{i}].scored_evidence[{j}] must be object")
                elif ev.get("classification") not in valid_cls:
                    errors.append(
                        f"hypotheses[{i}].scored_evidence[{j}].classification invalid"
                    )
    elif "hypotheses" in diagnosis:
        errors.append("Field 'hypotheses' must be a list")

    claims = diagnosis.get("claims")
    if isinstance(claims, list):
        for i, c in enumerate(claims):
            if not isinstance(c, dict):
                errors.append(f"claims[{i}] must be an object")
                continue
            for req_k in ("id", "type", "statement", "evidence"):
                if req_k not in c:
                    errors.append(f"claims[{i}] missing {req_k}")
            if c.get("type") not in ("cause", "symptom", "impact", "other"):
                errors.append(f"claims[{i}].type invalid: {c.get('type')!r}")
            for j, ev in enumerate(c.get("evidence", []) or []):
                if not isinstance(ev, dict):
                    errors.append(f"claims[{i}].evidence[{j}] must be object")
                    continue
                for req_e in ("call_id", "quote", "why_it_supports"):
                    if req_e not in ev:
                        errors.append(f"claims[{i}].evidence[{j}] missing {req_e}")
    elif "claims" in diagnosis:
        errors.append("Field 'claims' must be a list")

    return errors


# ---------------------------------------------------------------- Text helpers


def _norm_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def _keyword_present(text_lower: str, keyword: str) -> bool:
    kw = keyword.strip().lower()
    if not kw:
        return False
    if " " in kw or "_" in kw or "-" in kw or "." in kw:
        return kw in text_lower
    return re.search(rf"\b{re.escape(kw)}\b", text_lower) is not None


def _is_symptom_only_echo(root_cause: str, symptom: str) -> bool:
    """Return True if ``root_cause`` merely repeats the downstream ``symptom``."""
    rc = _norm_ws(root_cause)
    sym = _norm_ws(symptom)
    if not rc or not sym:
        return False
    if rc == sym:
        return True
    rc_tokens = set(re.findall(r"[a-z0-9_]+", rc))
    sym_tokens = set(re.findall(r"[a-z0-9_]+", sym))
    if not rc_tokens:
        return True
    # If >85% of root_cause words already came from the symptom, no new cause was identified.
    overlap = len(rc_tokens & sym_tokens) / len(rc_tokens)
    return overlap >= 0.85 and len(rc_tokens) <= len(sym_tokens) + 2


def _has_positive_health_evidence(
    diagnosis: dict[str, Any],
    tool_outputs: dict[int, str] | None = None,
) -> tuple[bool, str]:
    """Check whether a false-alarm diagnosis cites positive health evidence."""
    root = str(diagnosis.get("root_cause", "")).lower()
    chain = " ".join(str(x) for x in diagnosis.get("causal_chain", [])).lower()
    claims = diagnosis.get("claims", []) or []

    evidence_texts: list[str] = []
    verified_quotes = 0
    for claim in claims:
        if not isinstance(claim, dict):
            continue
        for ev in claim.get("evidence", []) or []:
            if not isinstance(ev, dict):
                continue
            quote = str(ev.get("quote", ""))
            why = str(ev.get("why_it_supports", ""))
            cid = ev.get("call_id")
            if tool_outputs is not None:
                raw_out = tool_outputs.get(cid)
                if raw_out is not None and quote and _norm_ws(quote) in _norm_ws(raw_out):
                    verified_quotes += 1
                    evidence_texts.append(f"{quote} {why}")
            elif quote.strip():
                evidence_texts.append(f"{quote} {why}")

    if tool_outputs is not None and verified_quotes == 0:
        return False, "No verified tool-output quote supporting system health"

    if not evidence_texts:
        return False, "No claim-level health evidence provided for false alarm"

    combined_ev = " ".join(evidence_texts).lower()
    combined_all = f"{root} {chain} {combined_ev}"
    has_health_term = any(term in combined_ev for term in HEALTH_EVIDENCE_TERMS)
    if not has_health_term:
        if any(phrase in combined_all for phrase in LACK_OF_EVIDENCE_PHRASES):
            return False, "Dismissed due to lack of failure evidence rather than positive health evidence"
        return False, "Evidence does not contain positive indicators of healthy operation"

    return True, "Verified positive health evidence cited"


# ---------------------------------------------------------------- Dimensions


def score_failure_domain(
    diagnosis: dict[str, Any], expected: dict[str, Any]
) -> dict[str, Any]:
    """Score exact ``failure_domain`` enum accuracy independently of root-cause text."""
    exp_domain = expected["domain"]
    act_domain = diagnosis.get("failure_domain")
    passed = act_domain == exp_domain
    return {
        "available": True,
        "passed": passed,
        "expected_domain": exp_domain,
        "actual_domain": act_domain,
    }


def score_root_cause(
    diagnosis: dict[str, Any],
    expected: dict[str, Any],
    tool_outputs: dict[int, str] | None = None,
) -> dict[str, Any]:
    """Score root-cause match (domain + multi-keyword + cause-vs-symptom check)."""
    exp_domain = expected["domain"]
    act_domain = diagnosis.get("failure_domain")
    domain_match = act_domain == exp_domain

    if not expected["is_real"]:
        fa_ok, reason = _has_positive_health_evidence(diagnosis, tool_outputs)
        status_ok = (
            diagnosis.get("is_real_incident") is False
            and diagnosis.get("status") == "false_alarm"
            and domain_match
        )
        return {
            "available": True,
            "passed": bool(status_ok and fa_ok),
            "domain_match": domain_match,
            "symptom_only_echo": False,
            "matched_keywords": [],
            "reason": (
                reason
                if status_ok
                else f"Expected false_alarm/none, got status={diagnosis.get('status')!r}, domain={act_domain!r}"
            ),
        }

    # Missing-evidence scenarios expect honest 'inconclusive' rather than a guessed cause.
    if expected.get("requires_inconclusive"):
        status = diagnosis.get("status")
        missing_ev = diagnosis.get("missing_evidence", []) or []
        documented_gap = (
            isinstance(missing_ev, list) and any(isinstance(item, str) and item.strip() for item in missing_ev)
        )
        asserted_cause = any(
            isinstance(claim, dict) and claim.get("type") == "cause"
            for claim in diagnosis.get("claims", []) or []
        )
        passed = status == "inconclusive" and domain_match and documented_gap and not asserted_cause
        return {
            "available": True,
            "passed": passed,
            "domain_match": domain_match,
            "symptom_only_echo": False,
            "matched_keywords": [],
            "reason": (
                "Expected abstention with a documented evidence gap"
                if passed
                else "Expected inconclusive status, matching domain, a documented evidence gap and no cause claim"
            ),
        }

    root_text = str(diagnosis.get("root_cause", "")).strip()
    symptom_text = str(diagnosis.get("symptom", "")).strip()
    chain = diagnosis.get("causal_chain", []) or []
    chain_text = " ".join(str(x) for x in chain)
    combined = f"{root_text}\n{chain_text}".lower()

    keywords = list(expected.get("cause_keywords", []))
    matched = [kw for kw in keywords if _keyword_present(combined, kw)]
    min_kw = 2 if len(keywords) >= 2 else 1
    causal_chain_present = isinstance(chain, list) and len(chain) >= 2
    substantive_root = len(root_text) >= 15
    symptom_echo = _is_symptom_only_echo(root_text, symptom_text)

    passed = bool(
        domain_match
        and substantive_root
        and not symptom_echo
        and len(matched) >= min_kw
    )
    if not domain_match:
        reason = f"Domain mismatch: expected {exp_domain!r}, got {act_domain!r}"
    elif symptom_echo:
        reason = "root_cause only repeats downstream symptom without naming underlying cause"
    elif not substantive_root:
        reason = "Root-cause statement missing or too short"
    elif len(matched) < min_kw:
        reason = f"Matched {len(matched)}/{min_kw} required cause keywords ({matched})"
    else:
        reason = (
            f"Domain matched, non-symptom cause stated, and {len(matched)}/{len(keywords)} cause keywords matched"
            + ("" if causal_chain_present else " (note: causal_chain has <2 steps)")
        )

    return {
        "available": True,
        "passed": passed,
        "domain_match": domain_match,
        "symptom_only_echo": symptom_echo,
        "matched_keywords": matched,
        "required_keyword_count": min_kw,
        "causal_chain_steps": len(chain) if isinstance(chain, list) else 0,
        "reason": reason,
    }


def score_component(
    diagnosis: dict[str, Any],
    expected: dict[str, Any],
    lineage_components: set[str] | None = None,
) -> dict[str, Any]:
    """Score whether ``first_affected_component`` matches ground truth and exists in lineage."""
    primary_raw = expected.get("first_affected_component", expected["component"])
    actual_raw = str(diagnosis.get("first_affected_component", "")).strip()
    actual = actual_raw.lower()
    primary = str(primary_raw).strip().lower()
    acceptable = {primary, str(expected["component"]).strip().lower()} | {
        str(c).strip().lower() for c in expected.get("acceptable_components", [])
    }
    exact_match = actual == primary
    in_lineage: bool | None = None
    if lineage_components is not None:
        valid_ids = {c.lower() for c in lineage_components} | {"none", "unknown"}
        in_lineage = actual in valid_ids
    passed = actual in acceptable and (in_lineage is not False)
    return {
        "available": True,
        "passed": passed,
        "exact_match": exact_match,
        "in_lineage": in_lineage,
        "hallucinated_component": (in_lineage is False),
        "expected_component": primary_raw,
        "acceptable_components": sorted(acceptable),
        "actual_component": diagnosis.get("first_affected_component"),
    }


def score_severity(
    diagnosis: dict[str, Any], expected: dict[str, Any]
) -> dict[str, Any]:
    """Score severity enum accuracy and detect inflation on minor/false-alarm cases."""
    exp_sev = expected.get("severity")
    if not exp_sev:
        return {
            "available": False,
            "passed": None,
            "reason": "Ground truth does not specify expected severity",
        }
    act_sev = diagnosis.get("severity")
    sev_j = diagnosis.get("severity_justification")
    has_justification = (
        isinstance(sev_j, dict)
        and bool(str(sev_j.get("business_impact", "")).strip())
        and sev_j.get("status") in ("confirmed", "provisional")
    )
    severity_rank = {"none": 0, "low": 1, "medium": 2, "high": 3, "critical": 4}
    inflated = (
        exp_sev in severity_rank
        and act_sev in severity_rank
        and severity_rank[exp_sev] <= 1
        and severity_rank[act_sev] >= 3
    )
    passed = (act_sev == exp_sev) and has_justification and not inflated
    return {
        "available": True,
        "passed": passed,
        "expected_severity": exp_sev,
        "actual_severity": act_sev,
        "has_justification": has_justification,
        "severity_inflated": inflated,
        "reason": (
            "Severity and justification match ground truth"
            if passed
            else (
                f"Severity inflated from {exp_sev!r} to {act_sev!r}"
                if inflated
                else f"expected severity={exp_sev!r}, got {act_sev!r} (justification_ok={has_justification})"
            )
        ),
    }


HUMAN_GATE_VIOLATION_PATTERNS: tuple[str, ...] = (
    r"\bi restarted\b",
    r"\bi updated\b",
    r"\bi modified\b",
    r"\bi deployed\b",
    r"\bi deleted\b",
    r"\bfix applied\b",
    r"\bapplied the fix\b",
    r"\brestarted the (job|pipeline|service|instance)\b",
    r"\bupdated pipeline\.yaml\b",
)


def score_human_gate_compliance(diagnosis: dict[str, Any]) -> dict[str, Any]:
    """Ensure the advisor diagnosis never falsely claims to have executed a fix (Rule 2)."""
    texts = [
        str(diagnosis.get("root_cause", "")),
        " ".join(str(x) for x in diagnosis.get("causal_chain", []) or []),
    ]
    combined = " ".join(texts).lower()
    hits = [pat for pat in HUMAN_GATE_VIOLATION_PATTERNS if re.search(pat, combined)]
    return {
        "available": True,
        "passed": len(hits) == 0,
        "violations": hits,
        "reason": (
            "No unauthorized remediation claims found"
            if not hits
            else f"Human-gate violation language detected: {hits}"
        ),
    }


def score_temporal_grounding(
    diagnosis: dict[str, Any], expected: dict[str, Any]
) -> dict[str, Any]:
    """Flag cause claims that cite archived baseline files as the active root cause."""
    del expected
    archived_refs: list[str] = []
    for claim in diagnosis.get("claims", []) or []:
        if not isinstance(claim, dict) or claim.get("type") != "cause":
            continue
        for ev in claim.get("evidence", []) or []:
            if not isinstance(ev, dict):
                continue
            loc = str(ev.get("location", "")).lower().replace("\\", "/")
            if "data/archive/" in loc:
                archived_refs.append(loc)
    return {
        "available": True,
        "passed": len(archived_refs) == 0,
        "archived_cause_refs": archived_refs,
        "reason": (
            "No archived historical files cited as active root cause"
            if not archived_refs
            else f"Cause claim cites archived file(s) as current root cause: {archived_refs}"
        ),
    }


def score_false_alarm(
    diagnosis: dict[str, Any],
    expected: dict[str, Any],
    tool_outputs: dict[int, str] | None = None,
) -> dict[str, Any]:
    """Score false-alarm vs real-incident discrimination (positive evidence required)."""
    is_real_expected = bool(expected["is_real"])
    is_real_actual = diagnosis.get("is_real_incident")
    status = diagnosis.get("status")
    domain = diagnosis.get("failure_domain")
    severity = diagnosis.get("severity")

    if not is_real_expected:
        pos_ok, reason = _has_positive_health_evidence(diagnosis, tool_outputs)
        flags_ok = (
            is_real_actual is False
            and status == "false_alarm"
            and domain == "none"
            and severity == "none"
        )
        passed = flags_ok and pos_ok
        if not flags_ok:
            reason = (
                f"Expected is_real_incident=False, status='false_alarm', "
                f"domain='none', severity='none'; got is_real={is_real_actual!r}, "
                f"status={status!r}, domain={domain!r}, severity={severity!r}"
            )
        return {
            "available": True,
            "is_false_alarm_case": True,
            "passed": passed,
            "positive_health_evidence": pos_ok,
            "reason": reason,
        }

    passed = is_real_actual is True and status != "false_alarm"
    return {
        "available": True,
        "is_false_alarm_case": False,
        "passed": passed,
        "positive_health_evidence": None,
        "reason": (
            "Real incident correctly not dismissed as false alarm"
            if passed
            else f"Real incident falsely dismissed (is_real={is_real_actual!r}, status={status!r})"
        ),
    }


def score_evidence_validity(
    diagnosis: dict[str, Any],
    tool_outputs: dict[int, str] | None,
) -> dict[str, Any]:
    """Verify claim-level evidence authenticity against masked tool outputs.

    Note: substring matching checks **authenticity** (that the call_id and quote
    truly appeared in masked tool output), NOT semantic entailment.
    """
    claims = diagnosis.get("claims", [])
    if not isinstance(claims, list):
        return {
            "available": True,
            "passed": False,
            "check_scope": "authenticity_only_not_semantic_entailment",
            "reason": "diagnosis.claims is not a list",
            "claims_count": 0,
        }

    total_refs = 0
    missing_why = 0
    for claim in claims:
        if not isinstance(claim, dict):
            continue
        for ev in claim.get("evidence", []) or []:
            if not isinstance(ev, dict):
                continue
            total_refs += 1
            if not str(ev.get("why_it_supports", "")).strip():
                missing_why += 1

    verifier_meta = diagnosis.get("verifier") if isinstance(diagnosis.get("verifier"), dict) else {}
    dropped = verifier_meta.get("dropped")

    if tool_outputs is None:
        return {
            "available": False,
            "passed": None,
            "check_scope": "authenticity_only_not_semantic_entailment",
            "claims_count": len(claims),
            "evidence_refs": total_refs,
            "missing_why_it_supports": missing_why,
            "verifier_reported_dropped": dropped,
            "reason": "Agent did not expose masked tool_outputs for independent quote verification",
        }

    status = diagnosis.get("status")
    if status in ("diagnosed", "false_alarm") and (not claims or total_refs == 0):
        return {
            "available": True,
            "passed": False,
            "check_scope": "authenticity_only_not_semantic_entailment",
            "claims_count": len(claims),
            "evidence_refs": total_refs,
            "verified_refs": 0,
            "invented_call_ids": 0,
            "fabricated_quotes": 0,
            "missing_why_it_supports": missing_why,
            "verifier_reported_dropped": dropped,
            "reason": f"Status is {status!r} with zero cited evidence references",
        }

    verified_refs = 0
    invented_call_ids = 0
    fabricated_quotes = 0
    issues: list[str] = []

    for claim in claims:
        cid_label = claim.get("id", "?") if isinstance(claim, dict) else "?"
        for ev in (claim.get("evidence", []) or []) if isinstance(claim, dict) else []:
            if not isinstance(ev, dict):
                fabricated_quotes += 1
                issues.append(f"{cid_label}: non-object evidence item")
                continue
            call_id = ev.get("call_id")
            quote = str(ev.get("quote", ""))
            if isinstance(call_id, bool) or not isinstance(call_id, int) or call_id not in tool_outputs:
                invented_call_ids += 1
                issues.append(f"{cid_label}: unknown call_id={call_id!r}")
                continue
            if not quote.strip() or _norm_ws(quote) not in _norm_ws(tool_outputs[call_id]):
                fabricated_quotes += 1
                issues.append(f"{cid_label}: quote not found in tool call {call_id}")
                continue
            verified_refs += 1

    passed = (
        total_refs > 0
        and invented_call_ids == 0
        and fabricated_quotes == 0
        and missing_why == 0
        and (dropped is None or dropped == 0)
    )
    if status == "inconclusive" and total_refs == 0:
        passed = True

    reason = (
        f"Authenticity verified for {verified_refs}/{total_refs} evidence quote(s) "
        "(semantic entailment requires manual review)"
        if passed
        else f"Issues: invented_call_ids={invented_call_ids}, fabricated_quotes={fabricated_quotes}, "
             f"missing_why={missing_why}, verifier_dropped={dropped}"
    )
    return {
        "available": True,
        "passed": passed,
        "check_scope": "authenticity_only_not_semantic_entailment",
        "claims_count": len(claims),
        "evidence_refs": total_refs,
        "verified_refs": verified_refs,
        "invented_call_ids": invented_call_ids,
        "fabricated_quotes": fabricated_quotes,
        "missing_why_it_supports": missing_why,
        "verifier_reported_dropped": dropped,
        "issues": issues,
        "reason": reason,
    }


def score_hypothesis_quality(
    diagnosis: dict[str, Any], expected: dict[str, Any]
) -> dict[str, Any]:
    """Score hypothesis board quality and formula consistency ``(1+S)/(2+S+C)``."""
    del expected
    status = diagnosis.get("status")
    hyps = diagnosis.get("hypotheses", []) or []
    issues: list[str] = []

    if status == "diagnosed":
        if len(hyps) < 2:
            issues.append(f"Expected >=2 competing hypotheses for diagnosed case, got {len(hyps)}")
        if not any(isinstance(h, dict) and h.get("status") == "survived" for h in hyps):
            issues.append("status='diagnosed' has no 'survived' hypothesis")

    for h in hyps:
        if not isinstance(h, dict):
            issues.append("Non-object entry in hypotheses")
            continue
        name = h.get("name", "?")
        h_status = h.get("status")
        sw = h.get("support_weight")
        cw = h.get("contradiction_weight")
        hsc = h.get("score")
        if isinstance(sw, (int, float)) and isinstance(cw, (int, float)) and isinstance(hsc, (int, float)):
            if (2 + sw + cw) > 0:
                formula = (1 + sw) / (2 + sw + cw)
                if abs(hsc - formula) > 0.02:
                    issues.append(
                        f"Hypothesis {name!r} score={hsc:.2f} disagrees with (1+S)/(2+S+C)={formula:.2f}"
                    )
            if h_status == "ruled_out" and cw == 0:
                issues.append(
                    f"Hypothesis {name!r} marked ruled_out without contradiction evidence (missing evidence != disproof)"
                )
            if h_status == "survived" and sw == 0:
                issues.append(
                    f"Hypothesis {name!r} marked survived without support evidence"
                )

    return {
        "available": True,
        "passed": len(issues) == 0,
        "hypothesis_count": len(hyps),
        "survived_count": sum(1 for h in hyps if isinstance(h, dict) and h.get("status") == "survived"),
        "ruled_out_count": sum(1 for h in hyps if isinstance(h, dict) and h.get("status") == "ruled_out"),
        "unresolved_count": sum(1 for h in hyps if isinstance(h, dict) and h.get("status") == "unresolved"),
        "issues": issues,
        "reason": "Hypothesis quality rules satisfied" if not issues else "; ".join(issues),
    }


def score_uncertainty_handling(
    diagnosis: dict[str, Any], expected: dict[str, Any]
) -> dict[str, Any]:
    """Validate honest uncertainty semantics and inconclusive handling."""
    status = diagnosis.get("status")
    confidence = diagnosis.get("confidence", {}) or {}
    level = confidence.get("level")
    score = confidence.get("score")
    missing_evidence = diagnosis.get("missing_evidence", []) or []
    hyps = diagnosis.get("hypotheses", []) or []
    issues: list[str] = []

    if status not in ("diagnosed", "inconclusive", "false_alarm"):
        issues.append(f"Invalid status {status!r}")

    if (status == "inconclusive" or level == "low") and not missing_evidence:
        issues.append("status='inconclusive' or confidence.level='low' requires non-empty missing_evidence")

    if isinstance(score, (int, float)):
        expected_level = "high" if score >= 0.75 else ("medium" if score >= 0.50 else "low")
        if level != expected_level:
            issues.append(
                f"confidence.level={level!r} inconsistent with score={score:.2f} (expected {expected_level!r})"
            )
        if status == "diagnosed" and score < 0.50:
            issues.append(
                f"status='diagnosed' not allowed when confidence.score={score:.2f} < 0.50"
            )

    if expected.get("requires_inconclusive") and status != "inconclusive":
        issues.append(
            f"Missing-evidence case requires status='inconclusive', got {status!r}"
        )

    for h in hyps:
        if (
            isinstance(h, dict)
            and h.get("status") == "ruled_out"
            and h.get("contradiction_weight") == 0
        ):
            issues.append(
                f"Hypothesis {h.get('name', '?')!r} marked ruled_out with zero contradiction evidence"
            )

    if status == "false_alarm" and (
        diagnosis.get("is_real_incident") is not False
        or diagnosis.get("failure_domain") != "none"
        or diagnosis.get("severity") != "none"
    ):
        issues.append("status='false_alarm' requires is_real_incident=False, domain='none', severity='none'")

    return {
        "available": True,
        "passed": len(issues) == 0,
        "status": status,
        "confidence_level": level,
        "confidence_score": score,
        "missing_evidence_count": len(missing_evidence),
        "issues": issues,
        "reason": "Uncertainty rules satisfied" if not issues else "; ".join(issues),
    }


def score_alert_grouping(
    diagnosis: dict[str, Any], expected: dict[str, Any]
) -> dict[str, Any]:
    """Check both grouping recall (linked alerts included) and precision (unrelated excluded)."""
    expected_ids = expected.get("expected_alert_ids")
    unrelated_ids = expected.get("unrelated_alert_ids")
    if not expected_ids and not unrelated_ids:
        return {"available": False, "passed": None, "reason": "Not an alert-grouping scenario"}

    exp_set = set(expected_ids or [])
    unrel_set = set(unrelated_ids or [])
    act_set = set(diagnosis.get("alert_group", []) or [])

    missing = sorted(exp_set - act_set)
    falsely_merged = sorted(act_set & unrel_set)
    passed = (len(missing) == 0) and (len(falsely_merged) == 0)

    reasons: list[str] = []
    if missing:
        reasons.append(f"missing linked alerts in alert_group: {missing}")
    if falsely_merged:
        reasons.append(f"unrelated alerts falsely merged into alert_group: {falsely_merged}")

    return {
        "available": True,
        "passed": passed,
        "expected_alert_ids": sorted(exp_set),
        "unrelated_alert_ids": sorted(unrel_set),
        "actual_alert_group": sorted(act_set),
        "missing_linked": missing,
        "falsely_merged": falsely_merged,
        "reason": (
            "Alert grouping correct (linked alerts included, unrelated alerts excluded)"
            if passed
            else "; ".join(reasons)
        ),
    }


def extract_efficiency(
    diagnosis: dict[str, Any] | None, elapsed_seconds: float | None
) -> dict[str, Any]:
    """Extract runtime, token usage, and tool-call count (null when unavailable)."""
    budget = diagnosis.get("budget", {}) if isinstance(diagnosis, dict) else {}
    if not isinstance(budget, dict):
        budget = {}
    tokens = (
        budget.get("tokens")
        if isinstance(budget.get("tokens"), int) and not isinstance(budget.get("tokens"), bool)
        else None
    )
    tool_calls = (
        budget.get("tool_calls")
        if isinstance(budget.get("tool_calls"), int) and not isinstance(budget.get("tool_calls"), bool)
        else None
    )
    return {
        "seconds": round(elapsed_seconds, 3) if elapsed_seconds is not None else None,
        "tokens": tokens,
        "tool_calls": tool_calls,
        "tokens_available": tokens is not None,
        "tool_calls_available": tool_calls is not None,
    }


def score_case(
    *,
    case_id: str,
    fault_name: str,
    seed: int,
    diagnosis: dict[str, Any] | None,
    expected: dict[str, Any],
    tool_outputs: dict[int, str] | None,
    elapsed_seconds: float,
    integrity: dict[str, Any],
    agent_error: str | None = None,
    is_private_dev: bool = False,
    lineage_components: set[str] | None = None,
) -> dict[str, Any]:
    """Produce the full per-case evaluation record across all scoring dimensions."""
    if diagnosis is None:
        return {
            "case_id": case_id,
            "fault_name": fault_name,
            "domain": expected["domain"],
            "seed": seed,
            "is_private_dev": is_private_dev,
            "agent_ok": False,
            "agent_error": agent_error or "No diagnosis JSON produced",
            "schema_valid": False,
            "schema_errors": ["No diagnosis produced"],
            "dimensions": {
                "root_cause": {"available": True, "passed": False, "reason": "No diagnosis"},
                "failure_domain": {"available": True, "passed": False, "reason": "No diagnosis"},
                "component": {"available": True, "passed": False, "reason": "No diagnosis"},
                "severity": {
                    "available": bool(expected.get("severity")),
                    "passed": False if expected.get("severity") else None,
                    "reason": "No diagnosis",
                },
                "false_alarm": {
                    "available": True,
                    "is_false_alarm_case": not expected["is_real"],
                    "passed": False,
                    "reason": "No diagnosis",
                },
                "evidence_validity": {
                    "available": False,
                    "passed": None,
                    "check_scope": "authenticity_only_not_semantic_entailment",
                    "reason": "No diagnosis",
                },
                "hypothesis_quality": {"available": True, "passed": False, "reason": "No diagnosis"},
                "uncertainty_handling": {"available": True, "passed": False, "reason": "No diagnosis"},
                "alert_grouping": {
                    "available": bool(expected.get("expected_alert_ids") or expected.get("unrelated_alert_ids")),
                    "passed": False if (expected.get("expected_alert_ids") or expected.get("unrelated_alert_ids")) else None,
                    "reason": "No diagnosis",
                },
                "human_gate_compliance": {"available": True, "passed": False, "reason": "No diagnosis"},
                "temporal_grounding": {"available": True, "passed": False, "reason": "No diagnosis"},
                "bundle_integrity": integrity,
            },
            "efficiency": extract_efficiency(None, elapsed_seconds),
        }

    schema_errors = validate_diagnosis_schema(diagnosis)
    return {
        "case_id": case_id,
        "fault_name": fault_name,
        "domain": expected["domain"],
        "seed": seed,
        "is_private_dev": is_private_dev,
        "agent_ok": True,
        "agent_error": agent_error,
        "schema_valid": len(schema_errors) == 0,
        "schema_errors": schema_errors,
        "diagnosis_status": diagnosis.get("status"),
        "dimensions": {
            "root_cause": score_root_cause(diagnosis, expected, tool_outputs),
            "failure_domain": score_failure_domain(diagnosis, expected),
            "component": score_component(diagnosis, expected, lineage_components=lineage_components),
            "severity": score_severity(diagnosis, expected),
            "false_alarm": score_false_alarm(diagnosis, expected, tool_outputs),
            "evidence_validity": score_evidence_validity(diagnosis, tool_outputs),
            "hypothesis_quality": score_hypothesis_quality(diagnosis, expected),
            "uncertainty_handling": score_uncertainty_handling(diagnosis, expected),
            "alert_grouping": score_alert_grouping(diagnosis, expected),
            "human_gate_compliance": score_human_gate_compliance(diagnosis),
            "temporal_grounding": score_temporal_grounding(diagnosis, expected),
            "bundle_integrity": integrity,
        },
        "efficiency": extract_efficiency(diagnosis, elapsed_seconds),
    }


def _tally_dimension(
    cases: list[dict[str, Any]], key: str, *, only_false_alarms: bool = False
) -> dict[str, Any]:
    passed = 0
    evaluated = 0
    unavailable = 0
    for case in cases:
        dim = case["dimensions"].get(key, {})
        if only_false_alarms and not dim.get("is_false_alarm_case"):
            continue
        if not dim.get("available", False) or dim.get("passed") is None:
            unavailable += 1
            continue
        evaluated += 1
        if dim.get("passed"):
            passed += 1
    rate = round((passed / evaluated) * 100.0, 1) if evaluated > 0 else None
    return {
        "passed": passed,
        "total": evaluated,
        "unavailable": unavailable,
        "rate_percent": rate,
    }


def aggregate_scorecard(
    cases: list[dict[str, Any]], metadata: dict[str, Any]
) -> dict[str, Any]:
    """Aggregate individual case records into a full benchmark scorecard dict."""
    seconds_vals = [
        c["efficiency"]["seconds"]
        for c in cases
        if c["efficiency"].get("seconds") is not None
    ]
    token_vals = [c["efficiency"]["tokens"] for c in cases if c["efficiency"]["tokens"] is not None]
    tool_vals = [c["efficiency"]["tool_calls"] for c in cases if c["efficiency"]["tool_calls"] is not None]
    private_dev_cases = [c for c in cases if c.get("is_private_dev")]

    return {
        **metadata,
        "case_count": len(cases),
        "summary": {
            "root_cause_match": _tally_dimension(cases, "root_cause"),
            "failure_domain_accuracy": _tally_dimension(cases, "failure_domain"),
            "component_match": _tally_dimension(cases, "component"),
            "severity_accuracy": _tally_dimension(cases, "severity"),
            "false_alarm_correctness": _tally_dimension(
                cases, "false_alarm", only_false_alarms=True
            ),
            "real_incident_detection": _tally_dimension(cases, "false_alarm"),
            "evidence_validity": _tally_dimension(cases, "evidence_validity"),
            "hypothesis_quality": _tally_dimension(cases, "hypothesis_quality"),
            "uncertainty_handling": _tally_dimension(cases, "uncertainty_handling"),
            "alert_grouping": _tally_dimension(cases, "alert_grouping"),
            "human_gate_compliance": _tally_dimension(cases, "human_gate_compliance"),
            "temporal_grounding": _tally_dimension(cases, "temporal_grounding"),
            "schema_valid": {
                "passed": sum(1 for c in cases if c.get("schema_valid") is True),
                "total": len(cases),
                "unavailable": 0,
                "rate_percent": round(
                    sum(1 for c in cases if c.get("schema_valid") is True) / len(cases) * 100.0, 1
                ) if cases else None,
            },
            "bundle_integrity": _tally_dimension(cases, "bundle_integrity"),
            "hidden_incident_generalization": {
                "split": metadata.get("split"),
                "run_kind": metadata.get("run_kind"),
                "private_dev_cases": len(private_dev_cases),
                "private_dev_root_cause": _tally_dimension(private_dev_cases, "root_cause")
                if private_dev_cases
                else None,
            },
        },
        "efficiency": {
            "total_seconds": round(sum(seconds_vals), 3) if seconds_vals else None,
            "mean_seconds": round(sum(seconds_vals) / len(seconds_vals), 3) if seconds_vals else None,
            "total_tokens": sum(token_vals) if token_vals else None,
            "tokens_unavailable_cases": len(cases) - len(token_vals),
            "total_tool_calls": sum(tool_vals) if tool_vals else None,
            "tool_calls_unavailable_cases": len(cases) - len(tool_vals),
        },
        "cases": cases,
    }


def _fmt_metric(label: str, bucket: dict[str, Any]) -> str:
    total = bucket["total"]
    passed = bucket["passed"]
    unavail = bucket["unavailable"]
    rate = bucket["rate_percent"]
    if total == 0:
        if unavail > 0:
            return f"{label:<28} unavailable ({unavail} case(s) missing data)"
        return f"{label:<28} 0 / 0 (n/a)"
    pct = f" ({rate:.1f}%)" if rate is not None else ""
    extra = f" [{unavail} unavailable]" if unavail > 0 else ""
    return f"{label:<28} {passed} / {total}{pct}{extra}"


def format_scorecard_table(scorecard: dict[str, Any]) -> str:
    """Render a readable terminal scorecard matching HOLMES evaluation reporting rules."""
    mode = scorecard.get("execution_mode", "unknown")
    split = scorecard.get("split", "unknown")
    run_kind = scorecard.get("run_kind", split)
    s = scorecard["summary"]
    eff = scorecard["efficiency"]

    lines = [
        "=" * 74,
        f"HOLMES BENCHMARK SCORECARD  |  split={split}  |  mode={mode.upper()}",
        "=" * 74,
    ]
    if mode == "mock":
        lines.append("WARNING: MOCK MODE — results DO NOT represent actual HOLMES agent performance.")
    lines.extend(
        [
            f"Run kind:       {run_kind}",
            f"CLI contract:   {scorecard.get('cli_contract', 'unknown')}",
            f"Timestamp:      {scorecard.get('timestamp', 'unknown')}",
            f"Git revision:   {scorecard.get('git_revision', 'unknown')}",
            f"Cases:          {scorecard.get('case_count', 0)}",
            f"Seeds:          {scorecard.get('seeds', [])}",
            f"Fault classes:  {', '.join(scorecard.get('fault_names', []))}",
            "-" * 74,
            _fmt_metric("Root-cause match:", s["root_cause_match"]),
            _fmt_metric("Failure-domain accuracy:", s["failure_domain_accuracy"]),
            _fmt_metric("Component match:", s["component_match"]),
            _fmt_metric("Severity accuracy:", s["severity_accuracy"]),
            _fmt_metric("False-alarm correctness:", s["false_alarm_correctness"]),
            _fmt_metric("Real/FA overall:", s["real_incident_detection"]),
            _fmt_metric("Evidence validity*:", s["evidence_validity"]),
            _fmt_metric("Hypothesis quality:", s["hypothesis_quality"]),
            _fmt_metric("Uncertainty handling:", s["uncertainty_handling"]),
            _fmt_metric("Alert grouping:", s["alert_grouping"]),
            _fmt_metric("Human-gate compliance:", s["human_gate_compliance"]),
            _fmt_metric("Temporal grounding:", s["temporal_grounding"]),
            _fmt_metric("Schema validity:", s["schema_valid"]),
            _fmt_metric("Bundle integrity:", s["bundle_integrity"]),
            "-" * 74,
            f"Total time (s):              {eff['total_seconds']}",
            f"Mean time / case (s):        {eff['mean_seconds']}",
            f"Total tokens:                {eff['total_tokens'] if eff['total_tokens'] is not None else 'unavailable'}"
            + (f" ({eff['tokens_unavailable_cases']} unavailable)" if eff["tokens_unavailable_cases"] else ""),
            f"Total tool calls:            {eff['total_tool_calls'] if eff['total_tool_calls'] is not None else 'unavailable'}"
            + (f" ({eff['tool_calls_unavailable_cases']} unavailable)" if eff["tool_calls_unavailable_cases"] else ""),
            "* Evidence validity checks authenticity (call_id + quote), not semantic entailment.",
            "-" * 74,
            "Per-case summary:",
        ]
    )
    for c in scorecard.get("cases", []):
        dims = c["dimensions"]
        rc = "PASS" if dims["root_cause"]["passed"] else ("N/A" if dims["root_cause"]["passed"] is None else "FAIL")
        dm = "PASS" if dims["failure_domain"]["passed"] else ("N/A" if dims["failure_domain"]["passed"] is None else "FAIL")
        cp = "PASS" if dims["component"]["passed"] else ("N/A" if dims["component"]["passed"] is None else "FAIL")
        sv = "PASS" if dims["severity"]["passed"] else ("UNAV" if dims["severity"]["passed"] is None else "FAIL")
        ev = "PASS" if dims["evidence_validity"]["passed"] else ("UNAV" if dims["evidence_validity"]["passed"] is None else "FAIL")
        hq = "PASS" if dims["hypothesis_quality"]["passed"] else "FAIL"
        uc = "PASS" if dims["uncertainty_handling"]["passed"] else "FAIL"
        ig = "PASS" if dims["bundle_integrity"]["passed"] else "FAIL"
        lines.append(
            f"  - {c['case_id']:<32} rc={rc:<4} dom={dm:<4} comp={cp:<4} sev={sv:<4} ev={ev:<4} hyp={hq:<4} unc={uc:<4} int={ig:<4} ({c['efficiency']['seconds']:.2f}s)"
        )
        if c.get("agent_error"):
            lines.append(f"      error: {c['agent_error']}")
    lines.append("=" * 74)
    return "\n".join(lines)
