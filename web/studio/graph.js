// Interactive SVG Graph Engine for Pipeline Digital Twin & Causal Graph.
// Features centered auto-fit layout, pan/zoom/reset, connected-edge highlighting,
// keyboard accessibility, and an integrated minimap overlay.
import { humanizeId } from "/labels.js";

const SVG_NS = "http://www.w3.org/2000/svg";

function el(tag, attrs = {}, text = null) {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v !== null && v !== undefined) node.setAttribute(k, String(v));
  }
  if (text !== null) node.textContent = text;
  return node;
}

const NODE_STYLE = {
  first_affected: { fill: "#2b151a", stroke: "#f87171", badge: "● FIRST AFFECTED", text: "#fca5a5", glow: true },
  observed_degraded: { fill: "#2b2110", stroke: "#fbbf24", badge: "▲ AFFECTED", text: "#fde68a", glow: false },
  evidenced_healthy: { fill: "#0f2922", stroke: "#34d399", badge: "✓ HEALTHY", text: "#6ee7b7", glow: false },
  unknown: { fill: "#172033", stroke: "#64748b", badge: "? UNKNOWN", text: "#cbd5e1", glow: false },
  supported: { fill: "#0f2922", stroke: "#34d399", badge: "✓ SUPPORTED", text: "#6ee7b7", glow: false },
  contradicted: { fill: "#2b151a", stroke: "#f87171", badge: "✕ RULED OUT", text: "#fca5a5", glow: false },
  not_verified: { fill: "#2b2110", stroke: "#fbbf24", badge: "▲ UNVERIFIED", text: "#fde68a", glow: false },
  missing: { fill: "#221a38", stroke: "#a78bfa", badge: "○ MISSING", text: "#ddd6fe", glow: false },
  direct_support: { fill: "#0f2922", stroke: "#34d399", badge: "SUPPORT", text: "#6ee7b7", glow: false },
  indirect_support: { fill: "#122624", stroke: "#2dd4bf", badge: "INDIRECT", text: "#99f6e4", glow: false },
  direct_contradiction: { fill: "#2b151a", stroke: "#f87171", badge: "CONTRA", text: "#fca5a5", glow: false },
  indirect_contradiction: { fill: "#27181d", stroke: "#fb7185", badge: "CONTRA", text: "#fecdd3", glow: false },
  ambiguous: { fill: "#172033", stroke: "#94a3b8", badge: "AMBIGUOUS", text: "#cbd5e1", glow: false },
};

function attachPanZoom(canvas, viewport, state, onTransform) {
  let dragging = false;
  let sx = 0, sy = 0, ox = 0, oy = 0;

  const apply = () => {
    viewport.setAttribute("transform", `translate(${state.tx} ${state.ty}) scale(${state.scale})`);
    if (onTransform) onTransform();
  };

  canvas.addEventListener("pointerdown", (e) => {
    if (e.target.closest(".graph-node") || e.target.closest(".graph-edge")) return;
    dragging = true;
    sx = e.clientX;
    sy = e.clientY;
    ox = state.tx;
    oy = state.ty;
    canvas.classList.add("dragging");
  });

  window.addEventListener("pointermove", (e) => {
    if (!dragging) return;
    state.tx = ox + (e.clientX - sx);
    state.ty = oy + (e.clientY - sy);
    apply();
  });

  window.addEventListener("pointerup", () => {
    if (!dragging) return;
    dragging = false;
    canvas.classList.remove("dragging");
  });

  canvas.addEventListener("wheel", (e) => {
    e.preventDefault();
    const factor = e.deltaY < 0 ? 1.12 : 0.89;
    const rect = canvas.getBoundingClientRect();
    const mx = e.clientX - rect.left;
    const my = e.clientY - rect.top;
    const prev = state.scale;
    const next = Math.max(0.42, Math.min(2.2, prev * factor));
    // Zoom anchored around pointer position
    state.tx = mx - (mx - state.tx) * (next / prev);
    state.ty = my - (my - state.ty) * (next / prev);
    state.scale = next;
    apply();
  }, { passive: false });

  apply();
  return apply;
}

function buildMinimap(container, nodes, nodeW, nodeH, edges, byId, selectedComponent, getBounds, zoomState) {
  const mm = document.createElement("div");
  mm.className = "graph-minimap";
  mm.setAttribute("aria-hidden", "true");
  const svg = el("svg", { width: "100%", height: "100%", viewBox: "0 0 148 88" });
  mm.appendChild(svg);

  const b = getBounds();
  const pad = 16;
  const bw = Math.max(100, b.maxX - b.minX);
  const bh = Math.max(100, b.maxY - b.minY);
  const ms = Math.min((148 - pad) / bw, (88 - pad) / bh);
  const ox = (148 - bw * ms) / 2 - b.minX * ms;
  const oy = (88 - bh * ms) / 2 - b.minY * ms;

  for (const edge of edges) {
    const s = byId.get(edge.source);
    const t = byId.get(edge.target);
    if (!s || !t) continue;
    svg.appendChild(el("line", {
      x1: (s.x + nodeW) * ms + ox,
      y1: (s.y + nodeH / 2) * ms + oy,
      x2: t.x * ms + ox,
      y2: (t.y + nodeH / 2) * ms + oy,
      stroke: edge.is_observed_propagation ? "#f87171" : "#475569",
      "stroke-width": 1,
      opacity: 0.75,
    }));
  }

  for (const node of nodes) {
    const st = NODE_STYLE[node.status] || NODE_STYLE.unknown;
    svg.appendChild(el("rect", {
      x: node.x * ms + ox,
      y: node.y * ms + oy,
      width: Math.max(8, nodeW * ms),
      height: Math.max(5, nodeH * ms),
      rx: 2,
      fill: node.component_id === selectedComponent ? "#38bdf8" : st.stroke,
      opacity: 0.85,
    }));
  }

  const vpRect = el("rect", {
    fill: "rgba(56,189,248,0.08)",
    stroke: "#38bdf8",
    "stroke-width": 1,
    rx: 2,
  });
  svg.appendChild(vpRect);
  container.appendChild(mm);

  return () => {
    const rect = container.getBoundingClientRect();
    const vx = (-zoomState.tx / zoomState.scale) * ms + ox;
    const vy = (-zoomState.ty / zoomState.scale) * ms + oy;
    const vw = ((rect.width || 680) / zoomState.scale) * ms;
    const vh = ((rect.height || 380) / zoomState.scale) * ms;
    vpRect.setAttribute("x", String(Math.max(1, vx)));
    vpRect.setAttribute("y", String(Math.max(1, vy)));
    vpRect.setAttribute("width", String(Math.min(146, Math.max(10, vw))));
    vpRect.setAttribute("height", String(Math.min(86, Math.max(10, vh))));
  };
}

export function renderPipelineSvg(container, pipeline, opts) {
  const {
    selectedComponent,
    selectedEdgeId,
    overlayMode,
    onSelectNode,
    onSelectEdge,
    zoomState,
  } = opts;

  container.innerHTML = "";
  const nodes = pipeline?.nodes || [];
  const edges = pipeline?.edges || [];

  if (!nodes.length) {
    container.innerHTML = `<div class="empty-state" style="margin:24px;">No pipeline components recorded for this investigation.</div>`;
    return { fit: () => {}, zoomIn: () => {}, zoomOut: () => {} };
  }

  const NODE_W = 212;
  const NODE_H = 82;
  const svg = el("svg", { class: "graph-svg", role: "img", "aria-label": "Interactive Pipeline Digital Twin" });
  const defs = el("defs");

  const filter = el("filter", { id: "glow-red", x: "-25%", y: "-25%", width: "150%", height: "150%" });
  filter.appendChild(el("feDropShadow", { dx: 0, dy: 0, stdDeviation: 5, "flood-color": "#f87171", "flood-opacity": 0.38 }));
  defs.appendChild(filter);

  const markers = [
    ["arrow-default", "#64748b"],
    ["arrow-obs", "#f87171"],
    ["arrow-blast", "#fbbf24"],
    ["arrow-sel", "#38bdf8"],
  ];
  for (const [id, color] of markers) {
    const m = el("marker", { id, markerWidth: 8, markerHeight: 8, refX: 7, refY: 4, orient: "auto" });
    m.appendChild(el("path", { d: "M0,1 L7,4 L0,7 Z", fill: color }));
    defs.appendChild(m);
  }
  svg.appendChild(defs);

  const viewport = el("g");
  svg.appendChild(viewport);

  const byId = new Map(nodes.map((n) => [n.node_id, n]));
  const selectedNode = nodes.find((n) => n.component_id === selectedComponent);
  const connectedIds = new Set();
  if (selectedNode) {
    connectedIds.add(selectedNode.node_id);
    for (const e of edges) {
      if (e.source === selectedNode.node_id) connectedIds.add(e.target);
      if (e.target === selectedNode.node_id) connectedIds.add(e.source);
    }
  }

  // Draw edges
  for (const edge of edges) {
    const s = byId.get(edge.source);
    const t = byId.get(edge.target);
    if (!s || !t) continue;
    const x1 = s.x + NODE_W;
    const y1 = s.y + NODE_H / 2;
    const x2 = t.x;
    const y2 = t.y + NODE_H / 2;
    const backEdge = x2 <= x1;
    const dx = Math.max(46, Math.abs(x2 - x1) * 0.45);
    const pathD = backEdge
      ? `M ${x1} ${y1} C ${x1 + 52} ${y1 - 95}, ${x2 - 52} ${y2 - 95}, ${x2} ${y2}`
      : `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`;

    const isConnected = selectedNode && (edge.source === selectedNode.node_id || edge.target === selectedNode.node_id);
    let stroke = "#4b5c75";
    let marker = "url(#arrow-default)";
    let dash = "";
    let sw = 1.9;

    if (overlayMode === "incident" && edge.is_observed_propagation) {
      stroke = "#f87171";
      marker = "url(#arrow-obs)";
      sw = 2.6;
    } else if (overlayMode === "blast" && edge.is_potential_propagation) {
      stroke = "#fbbf24";
      marker = "url(#arrow-blast)";
      dash = "6 4";
      sw = 2.4;
    }

    if (edge.edge_id === selectedEdgeId) {
      stroke = "#38bdf8";
      marker = "url(#arrow-sel)";
      sw = 3.2;
    }

    const dimmed = selectedNode && !isConnected && edge.edge_id !== selectedEdgeId && overlayMode === "dependency";
    const gEdge = el("g", { class: `graph-edge${dimmed ? " dimmed" : ""}` });
    gEdge.appendChild(el("path", { d: pathD, fill: "none", stroke: "transparent", "stroke-width": 16 }));
    gEdge.appendChild(el("path", {
      d: pathD,
      fill: "none",
      stroke,
      "stroke-width": sw,
      "stroke-dasharray": dash || null,
      "marker-end": marker,
    }));
    gEdge.addEventListener("click", (ev) => {
      ev.stopPropagation();
      onSelectEdge(edge);
    });
    viewport.appendChild(gEdge);
  }

  // Draw nodes
  for (const node of nodes) {
    let styleKey = overlayMode === "dependency" ? "unknown" : node.status;
    if (overlayMode === "blast" && node.is_potential_blast_radius && !node.is_first_affected && !node.is_observed_affected) {
      styleKey = "observed_degraded";
    }
    const st = NODE_STYLE[styleKey] || NODE_STYLE.unknown;
    const isSelected = node.component_id === selectedComponent;
    const isDimmed = selectedNode && overlayMode === "dependency" && !connectedIds.has(node.node_id);

    const g = el("g", {
      class: `graph-node${isSelected ? " selected" : ""}${isDimmed ? " dimmed" : ""}`,
      transform: `translate(${node.x} ${node.y})`,
      tabindex: "0",
      role: "button",
      "aria-label": `${humanizeId(node.component_id)}, status ${node.status_label}`,
    });

    g.appendChild(el("rect", {
      width: NODE_W,
      height: NODE_H,
      rx: 11,
      fill: st.fill,
      stroke: isSelected ? "#38bdf8" : st.stroke,
      "stroke-width": isSelected ? 2.5 : 1.6,
      "stroke-dasharray": (overlayMode === "blast" && node.is_potential_blast_radius && !node.is_observed_affected && !node.is_first_affected) ? "6 3" : null,
      filter: st.glow && overlayMode !== "dependency" ? "url(#glow-red)" : null,
    }));

    const badgeText = overlayMode === "dependency"
      ? (node.role || "COMPONENT").toUpperCase()
      : (overlayMode === "blast" && node.is_potential_blast_radius && !node.is_first_affected && !node.is_observed_affected)
        ? "◌ POTENTIAL REACH"
        : st.badge;

    g.appendChild(el("text", {
      x: 13,
      y: 22,
      fill: st.text,
      "font-size": 9.8,
      "font-weight": 700,
      "letter-spacing": "0.06em",
    }, badgeText));

    const prettyLabel = humanizeId(node.component_id);
    const label = prettyLabel.length > 22 ? prettyLabel.slice(0, 21) + "…" : prettyLabel;
    g.appendChild(el("text", {
      x: 13,
      y: 46,
      fill: "#f8fafc",
      "font-size": 13.5,
      "font-weight": 700,
    }, label));

    const evCount = (node.evidence_ids || []).length;
    g.appendChild(el("text", {
      x: 13,
      y: 66,
      fill: "#94a3b8",
      "font-size": 10.8,
    }, `${humanizeId(node.type)} · ${evCount} evidence`));

    g.addEventListener("click", (ev) => {
      ev.stopPropagation();
      onSelectNode(node);
    });
    g.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter" || ev.key === " ") {
        ev.preventDefault();
        onSelectNode(node);
      }
    });

    viewport.appendChild(g);
  }

  container.appendChild(svg);

  // Subtle interaction hint
  const hint = document.createElement("div");
  hint.className = "graph-hint";
  hint.textContent = "Drag to pan · Scroll to zoom · Click node or edge to inspect";
  container.appendChild(hint);

  const getBounds = () => ({
    minX: Math.min(...nodes.map((n) => n.x)),
    minY: Math.min(...nodes.map((n) => n.y)),
    maxX: Math.max(...nodes.map((n) => n.x + NODE_W)),
    maxY: Math.max(...nodes.map((n) => n.y + NODE_H)),
  });

  const updateMinimap = buildMinimap(container, nodes, NODE_W, NODE_H, edges, byId, selectedComponent, getBounds, zoomState);

  const fit = () => {
    const rect = container.getBoundingClientRect();
    const w = Math.max(260, rect.width || 740);
    const h = Math.max(220, rect.height || 460);
    const b = getBounds();
    const gw = Math.max(120, b.maxX - b.minX);
    const gh = Math.max(120, b.maxY - b.minY);
    const padX = 56;
    const padY = 64;
    const scale = Math.max(0.45, Math.min(1.25, Math.min((w - padX) / gw, (h - padY) / gh)));
    zoomState.scale = scale;
    zoomState.tx = (w - gw * scale) / 2 - b.minX * scale;
    zoomState.ty = (h - gh * scale) / 2 - b.minY * scale;
    viewport.setAttribute("transform", `translate(${zoomState.tx} ${zoomState.ty}) scale(${zoomState.scale})`);
    updateMinimap();
  };

  if (!zoomState.initialized) {
    fit();
    zoomState.initialized = true;
    requestAnimationFrame(fit);
  } else {
    updateMinimap();
  }

  const apply = attachPanZoom(container, viewport, zoomState, updateMinimap);

  return {
    fit,
    zoomIn: () => { zoomState.scale = Math.min(2.2, zoomState.scale * 1.15); apply(); },
    zoomOut: () => { zoomState.scale = Math.max(0.42, zoomState.scale * 0.87); apply(); },
  };
}

export function renderCausalSvg(container, causal, opts) {
  const { onSelectCausalNode, zoomState } = opts;
  container.innerHTML = "";
  const nodes = causal?.nodes || [];
  const edges = causal?.edges || [];
  if (!nodes.length) {
    container.innerHTML = `<div class="empty-state" style="margin:24px;">No causal links recorded in this diagnosis.</div>`;
    return { fit: () => {}, zoomIn: () => {}, zoomOut: () => {} };
  }

  const NODE_W = 212;
  const NODE_H = 66;
  const svg = el("svg", { class: "graph-svg", role: "img", "aria-label": "Causal Reasoning Graph" });
  const defs = el("defs");
  for (const [id, color] of [["c-sup", "#34d399"], ["c-con", "#f87171"], ["c-obs", "#fbbf24"], ["c-mis", "#a78bfa"], ["c-def", "#64748b"]]) {
    const m = el("marker", { id, markerWidth: 8, markerHeight: 8, refX: 7, refY: 4, orient: "auto" });
    m.appendChild(el("path", { d: "M0,1 L7,4 L0,7 Z", fill: color }));
    defs.appendChild(m);
  }
  svg.appendChild(defs);
  const viewport = el("g");
  svg.appendChild(viewport);
  const byId = new Map(nodes.map((n) => [n.id, n]));

  for (const edge of edges) {
    const s = byId.get(edge.source);
    const t = byId.get(edge.target);
    if (!s || !t) continue;
    const x1 = s.x + NODE_W, y1 = s.y + NODE_H / 2;
    const x2 = t.x, y2 = t.y + NODE_H / 2;
    const dx = Math.max(40, Math.abs(x2 - x1) * 0.45);
    let color = "#64748b", marker = "url(#c-def)", dash = "";
    if (edge.relation === "supports") { color = "#34d399"; marker = "url(#c-sup)"; }
    else if (edge.relation === "contradicts") { color = "#f87171"; marker = "url(#c-con)"; dash = "5 3"; }
    else if (edge.relation === "observed_effect") { color = "#fbbf24"; marker = "url(#c-obs)"; }
    else if (edge.relation === "missing_for") { color = "#a78bfa"; marker = "url(#c-mis)"; dash = "4 4"; }
    viewport.appendChild(el("path", {
      d: `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`,
      fill: "none",
      stroke: color,
      "stroke-width": 1.7,
      "stroke-dasharray": dash || null,
      "marker-end": marker,
    }));
  }

  for (const node of nodes) {
    const st = NODE_STYLE[node.status] || NODE_STYLE[node.kind === "missing_evidence" ? "missing" : "unknown"];
    const g = el("g", { class: "graph-node", transform: `translate(${node.x} ${node.y})`, tabindex: "0", role: "button" });
    g.appendChild(el("rect", {
      width: NODE_W, height: NODE_H, rx: 9,
      fill: st.fill, stroke: st.stroke, "stroke-width": 1.5,
    }));
    g.appendChild(el("text", { x: 11, y: 19, fill: st.text, "font-size": 9.2, "font-weight": 700, "letter-spacing": "0.06em" }, humanizeId(node.kind).toUpperCase()));
    const rawLbl = node.kind === "component" ? humanizeId(node.label) : node.label;
    const lbl = rawLbl.length > 26 ? rawLbl.slice(0, 25) + "…" : rawLbl;
    g.appendChild(el("text", { x: 11, y: 40, fill: "#f8fafc", "font-size": 11.6, "font-weight": 600 }, lbl));
    g.appendChild(el("text", { x: 11, y: 56, fill: "#94a3b8", "font-size": 10 }, humanizeId(node.status)));
    g.addEventListener("click", () => onSelectCausalNode(node));
    viewport.appendChild(g);
  }

  container.appendChild(svg);
  const fit = () => {
    const rect = container.getBoundingClientRect();
    const w = Math.max(260, rect.width || 740);
    const h = Math.max(220, rect.height || 460);
    const minX = Math.min(...nodes.map((n) => n.x));
    const minY = Math.min(...nodes.map((n) => n.y));
    const maxX = Math.max(...nodes.map((n) => n.x + NODE_W));
    const maxY = Math.max(...nodes.map((n) => n.y + NODE_H));
    const gw = Math.max(120, maxX - minX);
    const gh = Math.max(120, maxY - minY);
    zoomState.scale = Math.max(0.42, Math.min(1.12, Math.min((w - 52) / gw, (h - 56) / gh)));
    zoomState.tx = (w - gw * zoomState.scale) / 2 - minX * zoomState.scale;
    zoomState.ty = (h - gh * zoomState.scale) / 2 - minY * zoomState.scale;
    viewport.setAttribute("transform", `translate(${zoomState.tx} ${zoomState.ty}) scale(${zoomState.scale})`);
  };
  if (!zoomState.initialized) {
    fit();
    zoomState.initialized = true;
    requestAnimationFrame(fit);
  }
  const apply = attachPanZoom(container, viewport, zoomState);
  return {
    fit,
    zoomIn: () => { zoomState.scale = Math.min(2.2, zoomState.scale * 1.15); apply(); },
    zoomOut: () => { zoomState.scale = Math.max(0.42, zoomState.scale * 0.87); apply(); },
  };
}
