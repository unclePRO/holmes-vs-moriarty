"""Deterministic, case-scoped stable identifier helpers.

Identifiers never depend on render order or randomness, and always scope
bundle-local IDs (such as ``alert_id`` or ``call_id``) under ``case_id`` and
``run_id`` so repeated IDs across separate bundles never collide.
"""
from __future__ import annotations

import hashlib
import re

_NON_SLUG = re.compile(r"[^a-z0-9]+")


def slug(value: str, fallback: str = "item", max_len: int = 40) -> str:
    """Lowercase ASCII slug suitable for URL/DOM-safe identifiers."""
    cleaned = _NON_SLUG.sub("-", (value or "").strip().lower()).strip("-")
    if not cleaned:
        return fallback
    return cleaned[:max_len].strip("-") or fallback


def short_hash(*parts: object, length: int = 10) -> str:
    """Deterministic SHA-256 prefix over canonical string parts."""
    digest = hashlib.sha256("\x1f".join("" if p is None else str(p) for p in parts).encode("utf-8"))
    return digest.hexdigest()[:length]


def make_node_id(case_id: str, component_id: str) -> str:
    return f"node:{slug(case_id, max_len=24)}:{slug(component_id, 'unknown', max_len=36)}:{short_hash(case_id, component_id, length=6)}"


def make_edge_id(case_id: str, source: str, target: str, relation: str = "feeds") -> str:
    return f"edge:{slug(case_id, max_len=20)}:{short_hash(case_id, source, target, relation, length=10)}"


def make_evidence_id(case_id: str, run_id: str, call_id: int | str) -> str:
    return f"ev:{slug(case_id, max_len=20)}:{slug(run_id, max_len=16)}:c{call_id}:{short_hash(case_id, run_id, call_id, length=6)}"


def make_alert_key(case_id: str, run_id: str, alert_id: str) -> str:
    return f"alert:{slug(case_id, max_len=20)}:{slug(run_id, max_len=16)}:{slug(alert_id, 'alert', max_len=24)}:{short_hash(case_id, run_id, alert_id, length=6)}"


def make_event_id(case_id: str, run_id: str, lane: str, seq: int, salt: str = "") -> str:
    return f"evt:{slug(case_id, max_len=16)}:{slug(lane, 'sys', max_len=10)}:{seq:04d}:{short_hash(case_id, run_id, lane, seq, salt, length=6)}"


def make_hypothesis_id(case_id: str, run_id: str, name: str, index: int) -> str:
    return f"hyp:{slug(case_id, max_len=16)}:{index:02d}:{short_hash(case_id, run_id, name, index, length=8)}"


def make_claim_id(case_id: str, run_id: str, raw_id: str) -> str:
    return f"clm:{slug(case_id, max_len=16)}:{slug(raw_id, 'claim', max_len=20)}:{short_hash(case_id, run_id, raw_id, length=6)}"


def make_causal_node_id(case_id: str, run_id: str, kind: str, key: str) -> str:
    return f"cn:{slug(kind, max_len=12)}:{short_hash(case_id, run_id, kind, key, length=10)}"


def make_memory_id(case_id: str, run_id: str) -> str:
    return f"mem:{slug(case_id, max_len=24)}:{short_hash(case_id, run_id, length=10)}"
