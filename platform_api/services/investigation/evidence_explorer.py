"""Evidence Explorer normalizer.

Transforms ``ToolEnvelope`` records from ``trace.json`` (including ``alert_read``
and ``tool_calls``) into stable, masked ``EvidenceItem`` objects and links them
to diagnostic claims, components, and timeline events.
"""
from __future__ import annotations

import json
import re
from typing import Any

from platform_api.services.investigation.ids import make_claim_id, make_evidence_id
from platform_api.services.investigation.masking import safe_locator, safe_text, safe_value
from platform_api.services.investigation.models import (
    ClaimItem,
    EvidenceCategory,
    EvidenceCitationRef,
    EvidenceItem,
)

_PREVIEW_LIMIT = 420
_LOG_TIME_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?)\b")


def classify_evidence(tool: str, args: dict[str, Any]) -> EvidenceCategory:
    t = (tool or "").lower()
    path = str(args.get("path") or args.get("file") or "").lower()
    if path.endswith("incident.json") or "alert" in path:
        return "alerts"
    if t == "read_logs":
        return "logs"
    if t in {"git_log", "git_show"} or path.endswith(".diff"):
        return "code_diff"
    if t == "read_config" or path.endswith((".yaml", ".yml", ".ini", ".toml", ".env")):
        return "config"
    if t == "check_schema" or "schema" in path:
        return "schema"
    if t in {"read_metrics", "read_runs"} or "metric" in path or "run" in path:
        return "metrics_runs"
    if t == "run_sql" or path.endswith((".csv", ".parquet", ".json")):
        return "data_observations"
    if t == "lineage":
        return "lineage"
    if t == "search_past_incidents":
        return "past_incidents"
    if t == "list_files":
        return "listing"
    return "other"


def _locator_for(tool: str, args: dict[str, Any]) -> str:
    for key in ("path", "file", "table", "component", "rev", "commit", "query"):
        if args.get(key):
            return safe_locator(args[key])
    return tool or "unknown"


def _first_timestamp(text: str) -> str | None:
    match = _LOG_TIME_RE.search(text or "")
    return match.group(1) if match else None


def _inventory_map(trace: dict[str, Any]) -> dict[int, dict[str, Any]]:
    inv = trace.get("evidence_inventory")
    if not isinstance(inv, dict):
        return {}
    mapping: dict[int, dict[str, Any]] = {}
    for entry in inv.get("artifacts") or []:
        if isinstance(entry, dict) and isinstance(entry.get("call_id"), int):
            mapping[entry["call_id"]] = entry
    return mapping


def _detect_components(text: str, locator: str, known_components: list[str]) -> list[str]:
    if not known_components:
        return []
    haystack = f"{locator}\n{text[:4000]}".lower()
    matched: list[str] = []
    for comp in known_components:
        token = comp.lower()
        if token and token not in {"unknown", "none"} and re.search(rf"(?<![\w-]){re.escape(token)}(?![\w-])", haystack):
            matched.append(comp)
    return matched


def normalize_evidence(
    case_id: str,
    run_id: str,
    trace: dict[str, Any],
    known_components: list[str] | None = None,
) -> tuple[list[EvidenceItem], dict[int, EvidenceItem]]:
    """Build masked ``EvidenceItem`` records from authorized trace tool calls."""
    components = known_components or []
    inv_map = _inventory_map(trace)
    raw_calls: list[dict[str, Any]] = []

    alert_read = trace.get("alert_read")
    if isinstance(alert_read, dict) and isinstance(alert_read.get("call_id"), int):
        raw_calls.append(alert_read)

    for entry in trace.get("tool_calls") or []:
        if isinstance(entry, dict) and isinstance(entry.get("call_id"), int):
            raw_calls.append(entry)

    # Deduplicate by call_id while keeping deterministic order.
    seen: dict[int, dict[str, Any]] = {}
    for entry in raw_calls:
        cid = entry["call_id"]
        if cid not in seen:
            seen[cid] = entry

    items: list[EvidenceItem] = []
    by_call_id: dict[int, EvidenceItem] = {}

    for call_id in sorted(seen):
        entry = seen[call_id]
        tool = str(entry.get("tool") or "unknown")
        args = safe_value(entry.get("args") if isinstance(entry.get("args"), dict) else {})
        output_raw = entry.get("output")
        if isinstance(output_raw, (dict, list)):
            output_text = safe_text(json.dumps(output_raw, indent=2))
        else:
            output_text = safe_text(output_raw or "")

        ok = bool(entry.get("ok", False))
        truncated = bool(entry.get("truncated", False))
        flags = [safe_text(f) for f in (entry.get("flags") or []) if f]
        inv_entry = inv_map.get(call_id)
        inv_status = str(inv_entry.get("status")) if inv_entry and inv_entry.get("status") else None

        if not ok:
            availability = "observed_failed"
        elif truncated or inv_status == "partial":
            availability = "observed_partial"
        else:
            availability = "observed"

        locator = _locator_for(tool, args)
        ev_id = make_evidence_id(case_id, run_id, call_id)
        item = EvidenceItem(
            evidence_id=ev_id,
            call_id=call_id,
            tool=tool,
            category=classify_evidence(tool, args),
            args=args,
            locator=locator,
            ok=ok,
            truncated=truncated,
            availability=availability,
            inventory_status=inv_status,
            output_masked=output_text,
            output_preview=output_text[:_PREVIEW_LIMIT] + ("…" if len(output_text) > _PREVIEW_LIMIT else ""),
            line_count=len(output_text.splitlines()) if output_text else 0,
            char_count=len(output_text),
            flags=flags,
            has_security_flag=any("injection" in f.lower() or "quarantine" in f.lower() for f in flags),
            component_ids=_detect_components(output_text, locator, components),
            timestamp=_first_timestamp(output_text),
        )
        items.append(item)
        by_call_id[call_id] = item

    return items, by_call_id


def normalize_claims(
    case_id: str,
    run_id: str,
    diagnosis: dict[str, Any],
    evidence_by_call: dict[int, EvidenceItem],
    known_components: list[str] | None = None,
) -> list[ClaimItem]:
    """Normalize claims and cross-link every citation to real ``EvidenceItem`` IDs."""
    components = known_components or []
    claims: list[ClaimItem] = []

    for idx, raw in enumerate(diagnosis.get("claims") or []):
        if not isinstance(raw, dict):
            continue
        raw_id = str(raw.get("id") or f"claim-{idx + 1}")
        claim_id = make_claim_id(case_id, run_id, raw_id)
        statement = safe_text(raw.get("statement") or "")
        refs: list[EvidenceCitationRef] = []
        matched_components: set[str] = set(_detect_components(statement, "", components))

        for ev in raw.get("evidence") or []:
            if not isinstance(ev, dict):
                continue
            call_id = ev.get("call_id") if isinstance(ev.get("call_id"), int) else None
            ev_item = evidence_by_call.get(call_id) if call_id is not None else None
            quote = safe_text(ev.get("quote") or "")
            resolved = bool(ev_item and ev_item.ok)
            ref = EvidenceCitationRef(
                call_id=call_id,
                evidence_id=ev_item.evidence_id if ev_item else None,
                quote=quote,
                location=safe_locator(ev["location"]) if ev.get("location") else (ev_item.locator if ev_item else None),
                why_it_supports=safe_text(ev.get("why_it_supports") or ""),
                claim_id=claim_id,
                resolved=resolved,
            )
            refs.append(ref)
            if ev_item is not None:
                if claim_id not in ev_item.claim_ids:
                    ev_item.claim_ids.append(claim_id)
                matched_components.update(ev_item.component_ids)

        claims.append(
            ClaimItem(
                claim_id=claim_id,
                raw_id=raw_id,
                type=str(raw.get("type") or "other"),
                statement=statement,
                citation_verified=all(r.resolved for r in refs) if refs else None,
                evidence=refs,
                component_ids=sorted(matched_components),
            )
        )

    return claims
