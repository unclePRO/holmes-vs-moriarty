"""Verify evidence authenticity and report deterministic support limitations."""
from __future__ import annotations

import re
from typing import Any, Iterable

_GENERIC = {"error", "failed", "failure", "unknown", "warning", "warn", "see logs", "n/a"}
_STOP_WORDS = {
    "a", "an", "and", "are", "as", "at", "because", "by", "cause", "caused",
    "claim", "current", "during", "for", "from", "has", "have", "in", "into",
    "is", "it", "of", "on", "or", "reported", "shows", "that", "the", "this",
    "to", "was", "were", "with",
}
_MECHANISM = re.compile(
    r"(?i)\b(?:missing column|schema mismatch|invalid config(?:uration)?|"
    r"permission denied|access denied|quota exceeded|bad gateway|dns resolution|"
    r"duplicate (?:key|row|record)|null values?|renamed column|"
    r"changed (?:query|transform|code)|invalid (?:query|transform)|"
    r"connection refused|authentication failed)\b|"
    r"\bcolumn\b.{0,80}\bmissing\b|\bmissing\b.{0,80}\bcolumn\b"
)
_SYMPTOM = re.compile(
    r"(?i)\b(?:timed? out|timeout|failed|failure|error|unavailable|stale|"
    r"zero rows|no rows|alert fired|status=failed)\b"
)
_RUN_ID = re.compile(r"(?i)\b(?:run[_ -]?id\s*[=:]?\s*)([A-Za-z0-9._-]+)")
_OUTCOME = {
    "healthy": re.compile(r"(?i)\b(?:status=success|completed successfully|run succeeded|healthy)\b"),
    "failed": re.compile(r"(?i)\b(?:status=failed|run failed|operation failed|permission denied|timed? out)\b"),
}
_CATEGORIES = {
    "cause": ["current-run logs", "configuration", "schema or source data", "dependency health", "relevant code or deployment changes"],
    "symptom": ["current-run logs", "run history", "metrics"],
    "impact": ["downstream logs", "metrics", "lineage"],
    "other": ["current-run logs", "run history", "configuration or schema as applicable"],
}


def _records(
    tool_results: Iterable[dict[str, Any]] | None,
    audit_records: Iterable[dict[str, Any]] | None,
) -> dict[int, dict[str, Any]]:
    collected: dict[int, dict[str, Any]] = {}
    for record in list(tool_results or []) + list(audit_records or []):
        if isinstance(record, dict) and isinstance(record.get("call_id"), int):
            collected[record["call_id"]] = record
    return collected


def _generic(quote: str) -> bool:
    words = re.findall(r"\w+", quote.lower())
    return not words or len(words) < 3 or quote.strip().lower() in _GENERIC


def _terms(text: str) -> set[str]:
    return {word for word in re.findall(r"[a-z0-9_]+", text.lower())
            if len(word) > 2 and word not in _STOP_WORDS}


def _historical(record: dict[str, Any]) -> bool:
    args = record.get("args") if isinstance(record.get("args"), dict) else {}
    source = str(args.get("file") or args.get("path") or "")
    return record.get("tool") == "search_past_incidents" or source.startswith("past_incidents/")


def _possible_contradictions(
    quote: str, source_call: int, available: dict[int, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Only flag opposite outcomes explicitly tied to the same run identifier."""
    run_id_match = _RUN_ID.search(quote)
    if not run_id_match:
        return []
    run_id = run_id_match.group(1).lower()
    quote_kind = next((name for name, pattern in _OUTCOME.items() if pattern.search(quote)), None)
    if not quote_kind:
        return []
    found = []
    for call_id, record in available.items():
        if call_id == source_call or record.get("ok") is False:
            continue
        output = str(record.get("output", ""))
        for line in output.splitlines():
            other_run = _RUN_ID.search(line)
            other_kind = next((name for name, pattern in _OUTCOME.items() if pattern.search(line)), None)
            if other_run and other_run.group(1).lower() == run_id and other_kind and other_kind != quote_kind:
                found.append({
                    "call_ids": [source_call, call_id],
                    "run_id": run_id_match.group(1),
                    "observations": [quote.strip(), line.strip()],
                    "status": "possible_contradiction",
                    "note": "The run identifier matches, but timestamp and component scope still require review.",
                })
    return found


def _feedback(
    claim: dict[str, Any], status: str, issues: list[str], valid_quotes: list[str],
    valid_refs: list[dict[str, Any]], historical: bool, contradictions: list[dict[str, Any]],
) -> dict[str, Any]:
    statement = str(claim.get("statement", ""))
    claim_type = claim.get("type") if claim.get("type") in _CATEGORIES else "other"
    claim_terms = _terms(statement)
    quote_terms = set().union(*(_terms(quote) for quote in valid_quotes)) if valid_quotes else set()
    overlap = claim_terms & quote_terms
    relevant = bool(overlap)
    symptom_only = claim_type == "cause" and bool(valid_quotes) and not any(_MECHANISM.search(quote) for quote in valid_quotes) and all(
        _SYMPTOM.search(quote) for quote in valid_quotes
    )
    if status == "unsupported":
        support = "unsupported"
    elif contradictions:
        support = "conflicted"
    elif symptom_only:
        support = "symptom_only"
    elif not relevant:
        support = "irrelevant_or_unresolved"
    else:
        support = "relevant_but_not_entailment_verified"

    gaps = []
    if status == "unsupported":
        gaps.append("No authentic, non-duplicate quoted observation was verified.")
    if not relevant:
        gaps.append("The verified quote has no clear diagnostic-term overlap with the claim.")
    if symptom_only:
        gaps.append("The evidence establishes an observed failure symptom, not the proposed cause.")
    if claim_type == "cause":
        if len(valid_quotes) < 2:
            gaps.append("The cause has fewer than two distinct observations; separate files alone do not count as independent corroboration.")
        gaps.append("Independence of the observations has not been established; distinct quotes may repeat one underlying event.")
    if historical:
        gaps.append("Historical reference evidence cannot establish the current incident's cause without current-run corroboration.")
    if contradictions:
        gaps.append("Potentially conflicting observations share a run identifier; compare timestamps and component scope.")
    if "missing_evidence_rationale" in issues:
        gaps.append("Each citation needs a short explanation of how it relates to the claim.")
    if "source_output_truncated" in issues:
        gaps.append("At least one cited tool output was truncated; inspect the remaining approved artifact context.")
    if not valid_quotes:
        gaps.append("No current, relevant observation is available for assessment.")

    return {
        "claim": statement,
        "authenticity": status,
        "relevance": "relevant" if relevant else "unresolved",
        "support_assessment": support,
        "causal_support": (
            "symptom_only" if symptom_only else
            "mechanism_observed_but_causality_unverified" if claim_type == "cause" and relevant else
            "not_assessed"
        ),
        "sufficiency": "insufficient" if gaps else "not_established",
        "distinct_observation_count": len(valid_quotes),
        "independence_assessment": "unverified",
        "supporting_evidence": valid_refs,
        "contradictory_evidence": contradictions,
        "unverified": list(dict.fromkeys(issues)),
        "why_insufficient": gaps,
        "additional_evidence_categories": _CATEGORIES[claim_type] if gaps else [],
        "temporal_scope": "historical_reference_only" if historical else "current_scope_unconfirmed",
        "component_scope": "not_resolved_by_quote_authenticity_check",
    }


def verify_claims(
    claims: Iterable[dict[str, Any]],
    tool_results: Iterable[dict[str, Any]] | None = None,
    audit_records: Iterable[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Check citations and provide conservative, non-causal support feedback.

    A verified status means that the quoted text exists in a tool result. It
    does not establish semantic entailment, component alignment, or causation.
    """
    available = _records(tool_results, audit_records)
    results: list[dict[str, Any]] = []
    for claim in claims:
        claim_id = str(claim.get("id", ""))
        issues: list[str] = []
        valid = 0
        authentic_citations = 0
        weak = False
        valid_quotes: list[str] = []
        valid_refs: list[dict[str, Any]] = []
        historical = False
        seen: set[str] = set()
        evidence = claim.get("evidence")
        if not isinstance(evidence, list) or not evidence:
            issues.append("missing_evidence")
        else:
            for item in evidence:
                if not isinstance(item, dict):
                    issues.append("invalid_evidence")
                    continue
                call_id, quote = item.get("call_id"), item.get("quote")
                if not isinstance(call_id, int) or call_id not in available:
                    issues.append("unknown_call_id")
                    continue
                if not isinstance(quote, str) or not quote.strip():
                    issues.append("empty_quote")
                    continue
                record = available[call_id]
                if record.get("ok") is False:
                    issues.append("quote_from_failed_tool_call")
                    continue
                if quote not in str(record.get("output", "")):
                    issues.append("quote_not_found")
                    continue
                authentic_citations += 1
                normalized = " ".join(quote.lower().split())
                if normalized in seen:
                    issues.append("duplicate_observation")
                    continue
                seen.add(normalized)
                valid += 1
                valid_quotes.append(quote)
                historical = historical or _historical(record)
                args = record.get("args") if isinstance(record.get("args"), dict) else {}
                valid_refs.append({
                    "call_id": call_id,
                    "tool": record.get("tool"),
                    "source_artifact": args.get("file") or args.get("path") or args.get("name"),
                    "quote": quote,
                    "historical": _historical(record),
                })
                why = item.get("why_it_supports")
                if not isinstance(why, str) or not why.strip():
                    issues.append("missing_evidence_rationale")
                if _generic(quote):
                    weak = True
                    issues.append("generic_evidence")
                if bool(record.get("truncated")):
                    issues.append("source_output_truncated")

        status = "unsupported" if valid == 0 else "weak" if weak else "verified"
        contradictions = []
        for item in evidence if isinstance(evidence, list) else []:
            if isinstance(item, dict) and isinstance(item.get("call_id"), int) and isinstance(item.get("quote"), str):
                if item["call_id"] in available:
                    contradictions.extend(_possible_contradictions(item["quote"], item["call_id"], available))
        feedback = _feedback(claim, status, issues, valid_quotes, valid_refs, historical, contradictions)
        results.append({
            "id": claim_id,
            "status": status,
            "issues": list(dict.fromkeys(issues)),
            "verified_evidence": authentic_citations,
            "note": "Quote existence is verified; semantic relevance, component/time scope, and causal support remain separate assessments.",
            "assessment": feedback,
        })
    gaps = [
        {"claim_id": item["id"], **item["assessment"]}
        for item in results if item["assessment"]["why_insufficient"]
    ]
    return {
        "claims_checked": len(results),
        "dropped": sum(item["status"] == "unsupported" for item in results),
        "results": results,
        "evidence_gaps": gaps,
    }


def verify_diagnosis(
    diagnosis: dict[str, Any],
    tool_results: Iterable[dict[str, Any]] | None = None,
    audit_records: Iterable[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Verify the claims portion of a schema-shaped diagnosis without mutating it."""
    claims = diagnosis.get("claims", []) if isinstance(diagnosis, dict) else []
    return verify_claims(claims if isinstance(claims, list) else [], tool_results, audit_records)
