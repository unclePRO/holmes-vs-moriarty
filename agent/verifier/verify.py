"""Claim-level evidence authenticity checks for a diagnosis."""
from __future__ import annotations

import re
from typing import Any, Iterable

_GENERIC = {"error", "failed", "failure", "unknown", "warning", "warn", "see logs", "n/a"}


def _records(tool_results: Iterable[dict[str, Any]] | None, audit_records: Iterable[dict[str, Any]] | None) -> dict[int, dict[str, Any]]:
    collected: dict[int, dict[str, Any]] = {}
    for record in list(tool_results or []) + list(audit_records or []):
        if isinstance(record, dict) and isinstance(record.get("call_id"), int):
            collected[record["call_id"]] = record
    return collected


def _generic(quote: str) -> bool:
    words = re.findall(r"\w+", quote.lower())
    return not words or len(words) < 3 or quote.strip().lower() in _GENERIC


def verify_claims(claims: Iterable[dict[str, Any]], tool_results: Iterable[dict[str, Any]] | None = None,
                  audit_records: Iterable[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Verify quoted evidence existence, not semantic or causal truth.

    Results distinguish a real quoted observation from relevance/strength.  A
    caller should exclude unsupported observations from scoring.
    """
    available = _records(tool_results, audit_records)
    seen: set[tuple[int, str]] = set(); results: list[dict[str, Any]] = []
    for claim in claims:
        claim_id = str(claim.get("id", "")); issues: list[str] = []; valid = 0; weak = False
        evidence = claim.get("evidence")
        if not isinstance(evidence, list) or not evidence:
            issues.append("missing_evidence")
        else:
            for item in evidence:
                if not isinstance(item, dict): issues.append("invalid_evidence"); continue
                call_id, quote = item.get("call_id"), item.get("quote")
                if not isinstance(call_id, int) or call_id not in available:
                    issues.append("unknown_call_id"); continue
                if not isinstance(quote, str) or not quote.strip():
                    issues.append("empty_quote"); continue
                output = str(available[call_id].get("output", ""))
                if quote not in output:
                    issues.append("quote_not_found"); continue
                key = (call_id, " ".join(quote.lower().split()))
                if key in seen:
                    issues.append("duplicate_observation"); continue
                seen.add(key); valid += 1
                if _generic(quote): weak = True; issues.append("generic_evidence")
        status = "unsupported" if valid == 0 else "weak" if weak else "verified"
        results.append({"id": claim_id, "status": status, "issues": list(dict.fromkeys(issues)),
                        "verified_evidence": valid,
                        "note": "Quote existence is verified; causal relevance remains a human/agent judgement."})
    return {"claims_checked": len(results), "dropped": sum(item["status"] == "unsupported" for item in results), "results": results}


def verify_diagnosis(diagnosis: dict[str, Any], tool_results: Iterable[dict[str, Any]] | None = None,
                     audit_records: Iterable[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Verify the claims portion of a schema-shaped diagnosis without mutating it."""
    claims = diagnosis.get("claims", []) if isinstance(diagnosis, dict) else []
    return verify_claims(claims if isinstance(claims, list) else [], tool_results, audit_records)
