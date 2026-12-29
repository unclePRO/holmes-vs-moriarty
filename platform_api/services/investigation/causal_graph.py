"""Causal Graph & Hypothesis Board normalizer.

Maps ``diagnosis.hypotheses``, ``scored_evidence``, ``missing_evidence``,
``first_affected_component``, and ``impact`` strictly from recorded outputs.
Never invents competing hypotheses, causal links, or calibrated confidence %.
"""
from __future__ import annotations

from typing import Any

from platform_api.services.investigation.ids import make_causal_node_id, make_hypothesis_id
from platform_api.services.investigation.masking import safe_text
from platform_api.services.investigation.models import (
    CausalEdge,
    CausalGraph,
    CausalNode,
    EvidenceItem,
    HypothesisDisplayStatus,
    HypothesisItem,
    ScoredEvidenceItem,
)

_HYP_STATUS_MAP: dict[str, HypothesisDisplayStatus] = {
    "survived": "supported",
    "supported": "supported",
    "ruled_out": "contradicted",
    "contradicted": "contradicted",
    "unresolved": "not_verified",
    "proposed": "proposed",
    "unavailable": "unavailable",
}


def normalize_hypotheses(
    case_id: str,
    run_id: str,
    diagnosis: dict[str, Any],
    evidence_by_call: dict[int, EvidenceItem],
) -> list[HypothesisItem]:
    items: list[HypothesisItem] = []
    for idx, raw in enumerate(diagnosis.get("hypotheses") or []):
        if not isinstance(raw, dict):
            continue
        name = safe_text(raw.get("name") or f"hypothesis_{idx + 1}")
        raw_status = str(raw.get("status") or "unresolved")
        display_status = _HYP_STATUS_MAP.get(raw_status.lower(), "not_verified")
        call_ids = [c for c in (raw.get("call_ids") or []) if isinstance(c, int)]
        ev_ids = [evidence_by_call[c].evidence_id for c in call_ids if c in evidence_by_call]

        scored: list[ScoredEvidenceItem] = []
        for s in raw.get("scored_evidence") or []:
            if not isinstance(s, dict):
                continue
            scids = [c for c in (s.get("call_ids") or []) if isinstance(c, int)]
            sevs = [evidence_by_call[c].evidence_id for c in scids if c in evidence_by_call]
            scored.append(
                ScoredEvidenceItem(
                    call_ids=scids,
                    evidence_ids=sevs,
                    observation=safe_text(s.get("observation") or ""),
                    classification=str(s.get("classification") or "ambiguous"),
                )
            )

        raw_score = raw.get("score")
        items.append(
            HypothesisItem(
                hypothesis_id=make_hypothesis_id(case_id, run_id, name, idx),
                name=name,
                raw_status=raw_status,
                display_status=display_status,
                test=safe_text(raw.get("test") or ""),
                call_ids=call_ids,
                evidence_ids=sorted(set(ev_ids)),
                support_weight=float(raw.get("support_weight") or 0.0),
                contradiction_weight=float(raw.get("contradiction_weight") or 0.0),
                recorded_score=float(raw_score) if isinstance(raw_score, (int, float)) else None,
                scored_evidence=scored,
            )
        )
    return items


def build_causal_graph(
    case_id: str,
    run_id: str,
    diagnosis: dict[str, Any],
    hypotheses: list[HypothesisItem],
    evidence_by_call: dict[int, EvidenceItem],
) -> CausalGraph:
    """Build a deterministic layered causal graph from recorded evidence links only."""
    nodes: list[CausalNode] = []
    edges: list[CausalEdge] = []
    node_ids: set[str] = set()

    def add_node(kind: str, key: str, label: str, detail: str, status: str, layer: int, row: int, ref_id: str | None = None) -> str:
        nid = make_causal_node_id(case_id, run_id, kind, key)
        if nid not in node_ids:
            node_ids.add(nid)
            nodes.append(
                CausalNode(
                    id=nid,
                    kind=kind,  # type: ignore[arg-type]
                    label=safe_text(label, max_len=72),
                    detail=safe_text(detail),
                    status=status,
                    ref_id=ref_id,
                    layer=layer,
                    x=round(layer * 270.0 + 36.0, 1),
                    y=round(row * 108.0 + 50.0, 1),
                )
            )
        return nid

    def add_edge(src: str, dst: str, relation: str, label: str, ev_ids: list[str]) -> None:
        eid = f"ce:{len(edges):03d}:{src[-6:]}-{dst[-6:]}"
        edges.append(
            CausalEdge(
                id=eid,
                source=src,
                target=dst,
                relation=relation,  # type: ignore[arg-type]
                label=label,
                evidence_ids=sorted(set(ev_ids)),
            )
        )

    ev_row = 0
    miss_row = 0
    hyp_row = 0
    sym_row = 0

    first_comp = str(diagnosis.get("first_affected_component") or "").strip()
    diag_status = str(diagnosis.get("status") or "inconclusive")
    root_cause_text = safe_text(diagnosis.get("root_cause") or "")
    symptom_text = safe_text(diagnosis.get("symptom") or "")

    # Center outcome node
    root_nid: str | None = None
    if diag_status == "diagnosed" and root_cause_text:
        root_nid = add_node(
            "root_cause",
            "root_cause",
            f"Root cause ({diagnosis.get('failure_domain', 'unknown')})",
            root_cause_text,
            "supported",
            layer=2,
            row=0,
        )
    elif diag_status == "false_alarm":
        root_nid = add_node(
            "root_cause",
            "false_alarm",
            "False alarm (no incident)",
            root_cause_text or "Evidence indicates no genuine incident occurred.",
            "evidenced_healthy",
            layer=2,
            row=0,
        )

    # First affected component node
    comp_nid: str | None = None
    if first_comp and first_comp.lower() not in {"unknown", "none"}:
        comp_nid = add_node(
            "component",
            first_comp,
            first_comp,
            "First affected component recorded in diagnosis.",
            "first_affected" if diag_status == "diagnosed" else "unknown",
            layer=2,
            row=2 if root_nid else 0,
            ref_id=first_comp,
        )
        if root_nid:
            add_edge(root_nid, comp_nid, "observed_effect", "first affected", [])

    # Hypotheses + scored evidence / counterevidence
    for hyp in hypotheses:
        h_nid = add_node(
            "hypothesis",
            hyp.hypothesis_id,
            hyp.name,
            hyp.test,
            hyp.display_status,
            layer=1,
            row=hyp_row,
            ref_id=hyp.hypothesis_id,
        )
        hyp_row += 1
        if hyp.display_status == "supported" and root_nid:
            add_edge(h_nid, root_nid, "supports", "survived scoring", hyp.evidence_ids)
        elif hyp.display_status == "not_verified" and comp_nid:
            add_edge(h_nid, comp_nid, "suspected_effect", "unresolved", hyp.evidence_ids)

        for se in hyp.scored_evidence[:4]:
            is_contra = "contradiction" in se.classification
            kind = "counterevidence" if is_contra else "evidence"
            rel = "contradicts" if is_contra else "supports"
            ref_ev = se.evidence_ids[0] if se.evidence_ids else None
            ev_key = f"{hyp.hypothesis_id}:{se.classification}:{se.observation[:40]}"
            e_nid = add_node(
                kind,
                ev_key,
                se.observation[:58] or se.classification,
                se.observation,
                se.classification,
                layer=0,
                row=ev_row,
                ref_id=ref_ev,
            )
            ev_row += 1
            add_edge(e_nid, h_nid, rel, se.classification.replace("_", " "), se.evidence_ids)

    # Missing evidence
    for m_text in diagnosis.get("missing_evidence") or []:
        m_nid = add_node(
            "missing_evidence",
            str(m_text),
            str(m_text)[:58],
            str(m_text),
            "missing",
            layer=1,
            row=hyp_row + miss_row,
        )
        miss_row += 1
        target = comp_nid or root_nid
        if target:
            add_edge(m_nid, target, "missing_for", "needed evidence", [])

    # Observed symptom & downstream affected components
    if symptom_text:
        s_nid = add_node(
            "symptom",
            "primary_symptom",
            symptom_text[:60],
            symptom_text,
            "observed_degraded",
            layer=3,
            row=sym_row,
        )
        sym_row += 1
        if comp_nid:
            add_edge(comp_nid, s_nid, "observed_effect", "observed symptom", [])
        elif root_nid:
            add_edge(root_nid, s_nid, "observed_effect", "observed symptom", [])

    impact = diagnosis.get("impact") if isinstance(diagnosis.get("impact"), dict) else {}
    for affected in impact.get("affected") or []:
        ac = str(affected).strip()
        if not ac or ac == first_comp or ac.lower() in {"unknown", "none"}:
            continue
        a_nid = add_node(
            "symptom",
            f"affected:{ac}",
            f"Affected: {ac}",
            f"Downstream component recorded as impacted: {ac}",
            "observed_degraded",
            layer=3,
            row=sym_row,
            ref_id=ac,
        )
        sym_row += 1
        if comp_nid:
            add_edge(comp_nid, a_nid, "observed_effect", "propagated", [])

    note = (
        "No causal proof chain asserted because diagnosis is inconclusive."
        if diag_status == "inconclusive"
        else "Links are constructed strictly from recorded diagnosis and trace outputs."
    )
    return CausalGraph(nodes=nodes, edges=edges, note=note)
