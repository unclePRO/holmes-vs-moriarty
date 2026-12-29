"""Incident Memory & deterministic versioned fingerprinting (Role C — C9/C10).

Strict safeguards:
- Indexes only explicitly authorized masked case summaries and evidence metadata.
- Never reads or stores MORIARTY benchmark answer keys or unrevealed labels.
- Fingerprints are similarity indicators, NOT proof of an identical root cause.
- Never claims a historical proposed fix succeeded unless an outcome is explicitly recorded.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import sqlite3
from typing import Any

from platform_api.services.investigation.ids import make_memory_id
from platform_api.services.investigation.masking import safe_text
from platform_api.services.investigation.models import (
    IncidentFingerprint,
    IncidentMemoryRecord,
    InvestigationView,
    MemoryMatchExplanation,
)

FP_VERSION = "fp-v1.0"

_STOP_WORDS = {
    "the", "and", "for", "with", "that", "this", "from", "were", "was", "are",
    "not", "but", "into", "during", "after", "before", "step", "run", "data",
    "pipeline", "reported", "component", "evidence", "failed", "observed",
}
_TOKEN_RE = re.compile(r"[a-z0-9_]{3,}")
_MECHANISM_MARKERS = {
    "schema_mismatch": ("schema", "column", "missing column", "type mismatch", "contract"),
    "file_missing": ("not found", "missing file", "no such file", "absent", "empty object"),
    "config_drift": ("config", "parameter", "threshold", "endpoint", "mismatch", "env"),
    "permission_auth": ("permission", "denied", "403", "401", "unauthorized", "credential", "iam"),
    "timeout_retry": ("timeout", "timed out", "retry", "exhausted", "deadlock", "504", "429"),
    "sql_logic": ("join", "fan-out", "duplicate", "null", "group by", "cast", "currency", "unit"),
    "api_dependency": ("api", "http", "500", "502", "503", "upstream", "rate limit"),
    "gcp_service": ("bigquery", "gcs", "pubsub", "quota", "cloud", "bucket"),
    "freshness_sla": ("stale", "sla", "freshness", "late", "delay"),
}


def _mechanism_tokens(text: str) -> list[str]:
    low = (text or "").lower()
    hits = [name for name, kws in _MECHANISM_MARKERS.items() if any(k in low for k in kws)]
    return sorted(hits)


def _content_terms(text: str, limit: int = 16) -> list[str]:
    terms: list[str] = []
    for tok in _TOKEN_RE.findall((text or "").lower()):
        if tok in _STOP_WORDS or tok.isdigit():
            continue
        if tok not in terms:
            terms.append(tok)
        if len(terms) >= limit:
            break
    return sorted(terms)


def compute_fingerprint(view: InvestigationView) -> IncidentFingerprint:
    """Compute a deterministic, versioned canonical fingerprint from an InvestigationView."""
    comp_role = "unknown"
    first_comp = view.diagnosis.first_affected_component
    for node in view.pipeline.nodes:
        if node.component_id == first_comp:
            comp_role = node.role
            break

    ev_categories = sorted({e.category for e in view.evidence if e.ok})
    combined_text = " ".join([view.diagnosis.symptom, view.diagnosis.root_cause, *view.diagnosis.causal_chain])
    mechanisms = _mechanism_tokens(combined_text)

    dep_depth = max((n.layer for n in view.pipeline.nodes), default=0)
    features = {
        "failure_domain": view.diagnosis.failure_domain,
        "status": view.diagnosis.status,
        "component_role": comp_role,
        "mechanism_markers": mechanisms,
        "evidence_categories": ev_categories,
        "lineage_depth_bucket": "none" if dep_depth == 0 else ("shallow" if dep_depth <= 2 else "deep"),
        "playbooks": sorted(set(view.playbooks_used)),
    }
    canonical = json.dumps({"v": FP_VERSION, "features": features}, sort_keys=True, separators=(",", ":"))
    sig = f"{FP_VERSION}:{hashlib.sha256(canonical.encode('utf-8')).hexdigest()[:16]}"
    return IncidentFingerprint(algorithm_version=FP_VERSION, signature=sig, features=features)


def view_to_memory_record(view: InvestigationView) -> IncidentMemoryRecord:
    """Create a masked, authorized memory summary record from an InvestigationView."""
    fp = compute_fingerprint(view)
    recorded_outcome = "outcome_not_recorded"
    outcome_verified = False
    if view.review.approval_state == "approved":
        recorded_outcome = "approved_not_applied"
    elif view.review.approval_state == "rejected":
        recorded_outcome = "rejected_by_reviewer"
    elif view.status == "false_alarm":
        recorded_outcome = "no_remediation_required_false_alarm"

    return IncidentMemoryRecord(
        memory_id=make_memory_id(view.case_id, view.run_id),
        case_id=view.case_id,
        run_id=view.run_id,
        title=view.title,
        status=view.status,
        failure_domain=view.diagnosis.failure_domain,
        severity=view.diagnosis.severity,
        first_affected_component=view.diagnosis.first_affected_component,
        symptom=safe_text(view.diagnosis.symptom, max_len=240),
        root_cause_summary=safe_text(view.diagnosis.root_cause, max_len=260),
        evidence_categories=sorted({e.category for e in view.evidence if e.ok}),
        playbooks_used=sorted(set(view.playbooks_used)),
        proposal_action_type=view.review.proposal_action_type,
        review_state=view.review.approval_state,
        recorded_outcome=recorded_outcome,
        outcome_verified=outcome_verified,
        fingerprint=fp,
    )


def score_similarity(
    query_record: IncidentMemoryRecord,
    candidate: IncidentMemoryRecord,
    terms: list[str] | None = None,
) -> tuple[float, list[MemoryMatchExplanation]]:
    """Compute explainable weighted similarity strictly from shared normalized features."""
    score = 0.0
    reasons: list[MemoryMatchExplanation] = []

    qf = query_record.fingerprint.features
    cf = candidate.fingerprint.features

    if (
        query_record.failure_domain
        and query_record.failure_domain not in {"none", "other", "unknown"}
        and query_record.failure_domain == candidate.failure_domain
    ):
        score += 0.30
        reasons.append(
            MemoryMatchExplanation(
                feature="failure_domain",
                weight=0.30,
                matched_value=candidate.failure_domain,
                reason="Both cases share the same supported failure domain.",
            )
        )

    shared_mechs = sorted(set(qf.get("mechanism_markers") or []) & set(cf.get("mechanism_markers") or []))
    if shared_mechs:
        w = round(min(0.25, 0.12 * len(shared_mechs)), 3)
        score += w
        reasons.append(
            MemoryMatchExplanation(
                feature="mechanism_markers",
                weight=w,
                matched_value=", ".join(shared_mechs),
                reason="Shared normalized mechanism evidence signature(s).",
            )
        )

    if qf.get("component_role") not in {None, "unknown"} and qf.get("component_role") == cf.get("component_role"):
        score += 0.15
        reasons.append(
            MemoryMatchExplanation(
                feature="component_role",
                weight=0.15,
                matched_value=str(cf["component_role"]),
                reason="First affected components occupy the same pipeline role.",
            )
        )

    if (
        query_record.first_affected_component not in {"", "unknown", "none"}
        and query_record.first_affected_component == candidate.first_affected_component
    ):
        score += 0.10
        reasons.append(
            MemoryMatchExplanation(
                feature="first_affected_component",
                weight=0.10,
                matched_value=candidate.first_affected_component,
                reason="Same named first affected component.",
            )
        )

    shared_evs = sorted(set(query_record.evidence_categories) & set(candidate.evidence_categories))
    if shared_evs:
        union_evs = set(query_record.evidence_categories) | set(candidate.evidence_categories)
        ratio = len(shared_evs) / max(1, len(union_evs))
        w = round(0.10 * ratio, 3)
        if w > 0:
            score += w
            reasons.append(
                MemoryMatchExplanation(
                    feature="evidence_categories",
                    weight=w,
                    matched_value=", ".join(shared_evs),
                    reason=f"Overlapping observed evidence categories ({len(shared_evs)}/{len(union_evs)}).",
                )
            )

    if query_record.status == candidate.status:
        score += 0.10
        reasons.append(
            MemoryMatchExplanation(
                feature="status",
                weight=0.10,
                matched_value=candidate.status,
                reason="Both investigations reached the same outcome status.",
            )
        )

    if terms:
        haystack = " ".join([candidate.title, candidate.symptom, candidate.root_cause_summary, candidate.failure_domain]).lower()
        matched_terms = [t for t in terms if t in haystack]
        if matched_terms:
            w = round(min(0.20, 0.08 * len(matched_terms)), 3)
            score += w
            reasons.append(
                MemoryMatchExplanation(
                    feature="query_terms",
                    weight=w,
                    matched_value=", ".join(matched_terms),
                    reason="Matched search term(s) inside masked case summary.",
                )
            )

    return round(min(1.0, score), 3), reasons


class IncidentMemoryStore:
    """Local deterministic SQLite-backed index for authorized prior incident summaries."""

    def __init__(self, db_path: str | Path = ":memory:") -> None:
        self._db_path = str(db_path)
        self._conn = sqlite3.connect(self._db_path, check_same_thread=False)
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS incident_memory (
                memory_id TEXT PRIMARY KEY,
                case_id TEXT NOT NULL,
                run_id TEXT NOT NULL,
                fingerprint_sig TEXT NOT NULL,
                failure_domain TEXT NOT NULL,
                status TEXT NOT NULL,
                payload_json TEXT NOT NULL
            )
            """
        )
        self._conn.commit()

    def upsert(self, record: IncidentMemoryRecord) -> None:
        payload = record.model_dump_json()
        self._conn.execute(
            """
            INSERT INTO incident_memory (memory_id, case_id, run_id, fingerprint_sig, failure_domain, status, payload_json)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(memory_id) DO UPDATE SET
                fingerprint_sig=excluded.fingerprint_sig,
                failure_domain=excluded.failure_domain,
                status=excluded.status,
                payload_json=excluded.payload_json
            """,
            (
                record.memory_id,
                record.case_id,
                record.run_id,
                record.fingerprint.signature,
                record.failure_domain,
                record.status,
                payload,
            ),
        )
        self._conn.commit()

    def get(self, memory_id: str) -> IncidentMemoryRecord | None:
        row = self._conn.execute(
            "SELECT payload_json FROM incident_memory WHERE memory_id = ?", (memory_id,)
        ).fetchone()
        if not row:
            return None
        return IncidentMemoryRecord.model_validate_json(row[0])

    def list_all(self) -> list[IncidentMemoryRecord]:
        rows = self._conn.execute(
            "SELECT payload_json FROM incident_memory ORDER BY case_id, run_id"
        ).fetchall()
        return [IncidentMemoryRecord.model_validate_json(r[0]) for r in rows]

    def search(
        self,
        *,
        q: str | None = None,
        domain: str | None = None,
        status: str | None = None,
        similar_to_case_id: str | None = None,
        similar_to_run_id: str | None = None,
        limit: int = 50,
    ) -> list[IncidentMemoryRecord]:
        all_records = self.list_all()
        query_rec: IncidentMemoryRecord | None = None
        if similar_to_case_id:
            for rec in all_records:
                if rec.case_id == similar_to_case_id and (not similar_to_run_id or rec.run_id == similar_to_run_id):
                    query_rec = rec
                    break

        terms = _content_terms(q or "", limit=12) if q else []
        results: list[IncidentMemoryRecord] = []

        for rec in all_records:
            if domain and domain != "all" and rec.failure_domain != domain:
                continue
            if status and status != "all" and rec.status != status:
                continue
            if query_rec and rec.memory_id == query_rec.memory_id:
                continue

            if query_rec:
                sim, explanations = score_similarity(query_rec, rec, terms=terms)
                if not explanations:
                    continue
                results.append(rec.model_copy(update={"similarity_score": sim, "match_explanations": explanations}))
            elif terms:
                haystack = " ".join(
                    [
                        rec.case_id,
                        rec.title,
                        rec.failure_domain,
                        rec.status,
                        rec.first_affected_component,
                        rec.symptom,
                        rec.root_cause_summary,
                        " ".join(rec.evidence_categories),
                        " ".join(rec.fingerprint.features.get("mechanism_markers") or []),
                        rec.fingerprint.signature,
                    ]
                ).lower()
                matched = [t for t in terms if t in haystack]
                if not matched:
                    continue
                sim = round(min(1.0, len(matched) / max(1, len(terms))), 3)
                explanations = [
                    MemoryMatchExplanation(
                        feature="query_terms",
                        weight=sim,
                        matched_value=", ".join(matched),
                        reason="Matched query term(s) in authorized case summary.",
                    )
                ]
                results.append(rec.model_copy(update={"similarity_score": sim, "match_explanations": explanations}))
            else:
                results.append(rec)

        if query_rec or terms:
            results.sort(key=lambda r: (-(r.similarity_score or 0.0), r.case_id))
        else:
            results.sort(key=lambda r: r.case_id)
        return results[: max(1, min(limit, 200))]
