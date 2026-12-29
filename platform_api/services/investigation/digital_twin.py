"""Interactive Pipeline Digital Twin normalizer.

Uses ONLY explicit recorded lineage from ``trace.report_lineage`` or an
untruncated ``lineage`` tool call (matching ``agent/approval/review.py``).
Never infers missing dependency edges from component name similarity.
"""
from __future__ import annotations

from collections import deque
import json
from typing import Any

from platform_api.services.investigation.ids import make_edge_id, make_node_id
from platform_api.services.investigation.masking import safe_text
from platform_api.services.investigation.models import (
    EvidenceItem,
    PipelineEdge,
    PipelineGraph,
    PipelineNode,
)

_TYPE_ROLE_HINTS = {
    "file": "source",
    "source": "source",
    "api": "source",
    "gcs": "source",
    "bucket": "source",
    "table": "storage",
    "job": "transform",
    "transform": "transform",
    "pipeline": "transform",
    "query": "transform",
    "sql": "transform",
    "dashboard": "output",
    "report": "output",
    "view": "output",
    "mart": "output",
}

_STATUS_LABELS = {
    "first_affected": "First Affected",
    "observed_degraded": "Observed Affected",
    "evidenced_healthy": "Verified Healthy",
    "unknown": "Unknown",
}


def extract_lineage(trace: dict[str, Any]) -> tuple[dict[str, Any] | None, str, int | None]:
    """Extract whole, un-truncated lineage JSON matching ``agent.approval.review._lineage``."""
    candidates: list[tuple[str, Any]] = []
    if isinstance(trace.get("report_lineage"), dict):
        candidates.append(("trace.report_lineage", trace["report_lineage"]))
    for call in trace.get("tool_calls") or []:
        if isinstance(call, dict) and call.get("tool") == "lineage":
            candidates.append(("trace.tool_calls", call))

    for source_name, call in candidates:
        if not call.get("ok") or call.get("truncated"):
            continue
        raw_output = call.get("output")
        if not raw_output:
            continue
        try:
            parsed = raw_output if isinstance(raw_output, dict) else json.loads(raw_output)
        except (TypeError, ValueError):
            continue
        if isinstance(parsed, dict) and (parsed.get("components") or parsed.get("edges") or parsed.get("nodes")):
            cid = call.get("call_id") if isinstance(call.get("call_id"), int) else None
            return parsed, source_name, cid
    return None, "unavailable", None


def _compute_layers(comp_ids: list[str], adj: dict[str, list[str]], indeg: dict[str, int]) -> tuple[dict[str, int], bool]:
    """Deterministic topological layering; falls back cleanly on cycles."""
    queue = deque(sorted(c for c in comp_ids if indeg.get(c, 0) == 0))
    layer: dict[str, int] = {c: 0 for c in queue}
    visited: set[str] = set()

    while queue:
        curr = queue.popleft()
        visited.add(curr)
        for nxt in sorted(adj.get(curr, [])):
            layer[nxt] = max(layer.get(nxt, 0), layer[curr] + 1)
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                queue.append(nxt)

    has_cycles = len(visited) < len(comp_ids)
    if has_cycles:
        max_layer = max(layer.values(), default=-1)
        for c in sorted(comp_ids):
            if c not in layer:
                layer[c] = max_layer + 1
    return layer, has_cycles


def _reachable(start: str, adj: dict[str, list[str]]) -> set[str]:
    if not start or start not in adj:
        return set()
    seen: set[str] = set()
    queue = deque(adj.get(start, []))
    while queue:
        node = queue.popleft()
        if node in seen or node == start:
            continue
        seen.add(node)
        for nxt in adj.get(node, []):
            if nxt not in seen:
                queue.append(nxt)
    return seen


def build_pipeline_graph(
    case_id: str,
    diagnosis: dict[str, Any],
    trace: dict[str, Any],
    evidence_items: list[EvidenceItem],
) -> PipelineGraph:
    """Build the Pipeline Digital Twin from recorded lineage and evidenced overlay."""
    lineage, lineage_source, lineage_call_id = extract_lineage(trace)
    first_comp = str(diagnosis.get("first_affected_component") or "").strip()
    if first_comp.lower() in {"unknown", "none", ""}:
        first_comp = ""

    impact_obj = diagnosis.get("impact") if isinstance(diagnosis.get("impact"), dict) else {}
    affected_set = {
        str(c).strip()
        for c in (impact_obj.get("affected") or [])
        if str(c).strip() and str(c).strip().lower() not in {"unknown", "none"}
    }
    unaffected_set = {
        str(c).strip()
        for c in (impact_obj.get("unaffected") or [])
        if str(c).strip() and str(c).strip().lower() not in {"unknown", "none"}
    }
    diag_status = str(diagnosis.get("status") or "")

    ev_by_comp: dict[str, list[EvidenceItem]] = {}
    for ev in evidence_items:
        for comp in ev.component_ids:
            ev_by_comp.setdefault(comp, []).append(ev)

    lineage_ev_ids = [
        ev.evidence_id
        for ev in evidence_items
        if ev.call_id == lineage_call_id or ev.category == "lineage"
    ]
    lineage_call_ids = [lineage_call_id] if lineage_call_id is not None else []

    raw_components: dict[str, dict[str, Any]] = {}
    raw_edges: list[tuple[str, str, str]] = []
    limitation: str | None = None

    if lineage:
        for comp in lineage.get("components") or lineage.get("nodes") or []:
            if isinstance(comp, dict) and comp.get("id"):
                cid = str(comp["id"])
                raw_components[cid] = comp
            elif isinstance(comp, str) and comp.strip():
                raw_components[comp.strip()] = {"id": comp.strip()}

        for edge in lineage.get("edges") or lineage.get("dependencies") or []:
            if isinstance(edge, dict):
                src = str(edge.get("from") or edge.get("source") or "").strip()
                dst = str(edge.get("to") or edge.get("target") or "").strip()
                rel = str(edge.get("relation") or edge.get("type") or "feeds").strip()
                if src and dst:
                    raw_edges.append((src, dst, rel))
                    raw_components.setdefault(src, {"id": src})
                    raw_components.setdefault(dst, {"id": dst})
            elif isinstance(edge, (list, tuple)) and len(edge) >= 2:
                src, dst = str(edge[0]).strip(), str(edge[1]).strip()
                if src and dst:
                    raw_edges.append((src, dst, "feeds"))
                    raw_components.setdefault(src, {"id": src})
                    raw_components.setdefault(dst, {"id": dst})

        if not raw_edges:
            limitation = "Lineage lists components without explicit dependency edges; connections are not inferred."
    else:
        limitation = (
            "No complete recorded lineage was found in this trace. "
            "Showing only explicitly referenced components without inferred edges."
        )
        for comp in sorted({*([first_comp] if first_comp else []), *affected_set, *unaffected_set}):
            raw_components[comp] = {"id": comp, "type": "component"}

    if not raw_components:
        return PipelineGraph(
            lineage_available=False,
            lineage_source="unavailable",
            limitation=limitation,
        )

    comp_ids = sorted(raw_components.keys())
    adj: dict[str, list[str]] = {c: [] for c in comp_ids}
    undirected: dict[str, set[str]] = {c: set() for c in comp_ids}
    indeg: dict[str, int] = {c: 0 for c in comp_ids}
    for src, dst, _ in raw_edges:
        if src in adj and dst in indeg:
            adj[src].append(dst)
            indeg[dst] += 1
            undirected[src].add(dst)
            undirected[dst].add(src)

    layers, has_cycles = _compute_layers(comp_ids, adj, dict(indeg))
    blast_radius = _reachable(first_comp, adj) if first_comp and diag_status != "false_alarm" else set()
    disconnected = sorted(c for c in comp_ids if not undirected[c]) if raw_edges else []

    by_layer: dict[int, list[str]] = {}
    for cid in comp_ids:
        by_layer.setdefault(layers[cid], []).append(cid)

    node_id_map: dict[str, str] = {}
    nodes: list[PipelineNode] = []
    for lyr in sorted(by_layer):
        group = sorted(by_layer[lyr])
        count = len(group)
        for row_idx, cid in enumerate(group):
            meta = raw_components[cid]
            nid = make_node_id(case_id, cid)
            node_id_map[cid] = nid
            comp_type = str(meta.get("type") or "component").lower()
            role = _TYPE_ROLE_HINTS.get(comp_type, "component")
            is_first = cid == first_comp and diag_status == "diagnosed"
            is_observed = cid in affected_set and diag_status != "false_alarm"
            is_healthy = cid in unaffected_set
            is_potential = cid in blast_radius

            if is_first:
                status = "first_affected"
                reason = "Identified by diagnosis as the first affected component."
            elif is_observed:
                status = "observed_degraded"
                reason = "Recorded in diagnosis impact.affected as observed impacted."
            elif is_healthy:
                status = "evidenced_healthy"
                reason = "Explicitly recorded in diagnosis impact.unaffected."
            else:
                status = "unknown"
                reason = (
                    "Within potential downstream reach of first affected component, not verified affected."
                    if is_potential
                    else "No explicit health or failure check recorded for this component."
                )

            comp_evs = ev_by_comp.get(cid, [])
            x = round(lyr * 280.0 + 40.0, 1)
            y = round((row_idx - (count - 1) / 2.0) * 145.0 + 210.0, 1)
            nodes.append(
                PipelineNode(
                    node_id=nid,
                    component_id=cid,
                    label=safe_text(meta.get("label") or cid.replace("_", " ")),
                    type=comp_type,
                    role=role,
                    layer=lyr,
                    x=x,
                    y=y,
                    status=status,
                    status_label=_STATUS_LABELS[status],
                    status_reason=reason,
                    is_first_affected=is_first,
                    is_observed_affected=is_observed,
                    is_potential_blast_radius=is_potential,
                    is_explicitly_healthy=is_healthy,
                    criticality=safe_text(meta["criticality"]) if meta.get("criticality") else None,
                    location=safe_text(meta["location"]) if meta.get("location") else None,
                    description=safe_text(meta["description"]) if meta.get("description") else None,
                    expected_behavior=safe_text(meta["expected_behavior"]) if meta.get("expected_behavior") else None,
                    business_impact=safe_text(meta["business_impact"]) if meta.get("business_impact") else None,
                    evidence_ids=[e.evidence_id for e in comp_evs],
                    call_ids=[e.call_id for e in comp_evs if e.call_id is not None],
                )
            )

    edges: list[PipelineEdge] = []
    seen_edges: set[tuple[str, str, str]] = set()
    for src, dst, rel in raw_edges:
        if (src, dst, rel) in seen_edges:
            continue
        seen_edges.add((src, dst, rel))
        if src not in node_id_map or dst not in node_id_map:
            continue
        src_active = src == first_comp or src in affected_set
        dst_observed = dst in affected_set
        is_obs_prop = bool(diag_status == "diagnosed" and src_active and dst_observed)
        is_pot_prop = bool(diag_status == "diagnosed" and (src == first_comp or src in blast_radius) and dst in blast_radius)
        edges.append(
            PipelineEdge(
                edge_id=make_edge_id(case_id, src, dst, rel),
                source=node_id_map[src],
                target=node_id_map[dst],
                source_component=src,
                target_component=dst,
                relation=rel,
                provenance=lineage_source,
                is_observed_propagation=is_obs_prop,
                is_potential_propagation=is_pot_prop,
                evidence_ids=lineage_ev_ids,
                call_ids=lineage_call_ids,
            )
        )

    return PipelineGraph(
        lineage_available=bool(lineage),
        lineage_source=lineage_source,
        limitation=limitation,
        has_cycles=has_cycles,
        disconnected_components=disconnected,
        nodes=nodes,
        edges=edges,
    )
