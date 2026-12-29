// HOLMES × MORIARTY — Investigation Studio Controller
import { renderCausalSvg, renderPipelineSvg } from "/graph.js";
import { humanizeId, modeLabel, statusLabel } from "/labels.js";
import {
  esc,
  renderEvidenceTab,
  renderLeftPane,
  renderMemoryPage,
  renderRevisionPanel,
  renderRightPane,
  renderTimelinePanel,
  statusBadge,
} from "/panels.js";

const appEl = document.getElementById("app");
const toastEl = document.getElementById("toast");

const state = {
  route: "investigation", // "investigation" | "memory"
  cases: [],
  caseId: null,
  runId: "run-1",
  view: null,
  revisionDiff: null,
  loading: true,
  error: null,

  // Workspace layout
  centerTab: "pipeline", // "pipeline" | "timeline" | "causal" | "evidence" | "revisions"
  rightTab: "findings",  // "findings" | "hypotheses" | "impact" | "budget"
  collapseLeft: false,
  collapseRight: false,
  drawerOpen: false,

  // Selections & filters
  selectedComponent: null,
  selectedEdgeId: null,
  selectedAlertKey: null,
  selectedEvidenceId: null,
  evidenceCategory: "all",
  evidenceQuery: "",
  evidenceComponentFilter: "",
  expandedEvidenceIds: new Set(),
  overlayMode: "incident", // "incident" | "dependency" | "blast"

  // Timeline replay
  timelineLane: "all",
  replayIndex: null,
  replayPlaying: false,
  replayTimer: null,

  // Memory & playbooks
  memoryTab: "incidents",
  memoryItems: [],
  memoryQuery: "",
  memorySimilarTo: "",
  memoryStatus: "all",
  playbooks: [],

  // Graph zoom states
  pipelineZoom: { tx: 0, ty: 0, scale: 1, initialized: false },
  causalZoom: { tx: 0, ty: 0, scale: 1, initialized: false },
};

let activeGraphApi = null;

function showToast(msg) {
  toastEl.textContent = msg;
  toastEl.classList.add("show");
  clearTimeout(showToast._t);
  showToast._t = setTimeout(() => toastEl.classList.remove("show"), 2200);
}

async function fetchJson(url) {
  const res = await fetch(url);
  if (!res.ok) {
    let msg = `HTTP ${res.status}`;
    try {
      const body = await res.json();
      msg = body?.error?.message || body?.detail?.message || msg;
    } catch { /* ignore */ }
    throw new Error(msg);
  }
  return res.json();
}

function stopReplay() {
  state.replayPlaying = false;
  if (state.replayTimer) {
    clearInterval(state.replayTimer);
    state.replayTimer = null;
  }
}

async function loadCases() {
  const data = await fetchJson("/api/cases");
  state.cases = data.cases || [];
}

async function loadInvestigation(caseId, runId = "run-1") {
  stopReplay();
  state.loading = true;
  state.error = null;
  state.caseId = caseId;
  state.runId = runId;
  state.centerTab = "pipeline";
  state.rightTab = "findings";
  state.selectedComponent = null;
  state.selectedEdgeId = null;
  state.selectedAlertKey = null;
  state.selectedEvidenceId = null;
  state.evidenceComponentFilter = "";
  state.replayIndex = null;
  state.revisionDiff = null;
  state.pipelineZoom = { tx: 0, ty: 0, scale: 1, initialized: false };
  state.causalZoom = { tx: 0, ty: 0, scale: 1, initialized: false };
  render();

  try {
    state.view = await fetchJson(`/api/cases/${encodeURIComponent(caseId)}/runs/${encodeURIComponent(runId)}/investigation`);
    state.replayIndex = Math.max(0, (state.view.events || []).length - 1);
    const first = state.view.diagnosis?.first_affected_component;
    if (first && !["unknown", "none"].includes(first.toLowerCase())) {
      state.selectedComponent = first;
    }
    if ((state.view.review?.available_revisions || []).length >= 2) {
      state.revisionDiff = await fetchJson(`/api/cases/${encodeURIComponent(caseId)}/runs/${encodeURIComponent(runId)}/revisions/compare`);
    }
    window.history.replaceState({}, "", `/incidents/${encodeURIComponent(caseId)}/investigation`);
  } catch (err) {
    state.error = err.message;
  } finally {
    state.loading = false;
    render();
  }
}

async function loadMemory() {
  const params = new URLSearchParams();
  if (state.memoryQuery.trim()) params.set("q", state.memoryQuery.trim());
  if (state.memorySimilarTo) params.set("similar_to", state.memorySimilarTo);
  if (state.memoryStatus && state.memoryStatus !== "all") params.set("status", state.memoryStatus);
  const [memData, pbData] = await Promise.all([
    fetchJson(`/api/memory/incidents?${params.toString()}`),
    state.playbooks.length ? Promise.resolve({ items: state.playbooks }) : fetchJson("/api/memory/playbooks"),
  ]);
  state.memoryItems = memData.items || [];
  state.playbooks = pbData.items || [];
}

function renderTopbar() {
  const v = state.view;
  const budget = v?.budget;
  return `
    <header class="topbar">
      <div class="topbar-left">
        <div class="brand">
          <div class="brand-badge">H×M</div>
          <div>
            <span class="brand-title">HOLMES × MORIARTY</span>
            <span class="brand-sub">Incident Intelligence Platform</span>
          </div>
        </div>
        <nav class="nav-pills" aria-label="Primary navigation">
          <button class="nav-pill${state.route === "investigation" ? " active" : ""}" data-action="nav" data-route="investigation">Investigation</button>
          <button class="nav-pill${state.route === "memory" ? " active" : ""}" data-action="nav" data-route="memory">Memory &amp; Playbooks</button>
        </nav>
        ${state.cases.length ? `
          <select class="case-select" data-action="switch-case" aria-label="Select incident case">
            ${state.cases.map((c) => `
              <option value="${esc(c.case_id)}" data-run="${esc(c.run_id)}"${c.case_id === state.caseId ? " selected" : ""}>
                ${esc(c.title)} · ${esc(statusLabel(c.status))}
              </option>
            `).join("")}
          </select>
        ` : ""}
      </div>
      <div class="topbar-right">
        ${v && state.route === "investigation" ? `
          <span class="meta-chip" title="Generated synthetic incident bundle for safe evaluation.">Synthetic</span>
          <span class="meta-chip replay" title="Events are replayed from recorded artifacts; no live tool execution is simulated.">◉ Replay</span>
          <span class="meta-chip status-${esc(v.status)}">${esc(statusLabel(v.status))}</span>
          <span class="meta-chip">${esc(modeLabel(budget?.mode))} · ${budget?.tool_calls_used ?? "?"} calls</span>
          <button class="icon-btn${state.collapseLeft ? "" : " active"}" data-action="toggle-left" title="Toggle left pane">◧</button>
          <button class="icon-btn${state.collapseRight ? "" : " active"}" data-action="toggle-right" title="Toggle right pane">◨</button>
        ` : ""}
      </div>
    </header>
  `;
}

function renderCenterPane(view) {
  const tab = state.centerTab;
  let bodyHtml = "";

  if (tab === "pipeline") {
    const p = view.pipeline;
    bodyHtml = `
      <div class="graph-wrap">
        <div class="graph-toolbar">
          <div class="graph-toolbar-group">
            <button class="filter-chip${state.overlayMode === "incident" ? " active" : ""}" data-action="overlay" data-mode="incident">Incident overlay</button>
            <button class="filter-chip${state.overlayMode === "dependency" ? " active" : ""}" data-action="overlay" data-mode="dependency">Dependency only</button>
            <button class="filter-chip${state.overlayMode === "blast" ? " active" : ""}" data-action="overlay" data-mode="blast">Potential blast radius</button>
          </div>
          <div class="graph-toolbar-group">
            <button class="icon-btn" data-action="graph-zoom-out" aria-label="Zoom out">−</button>
            <button class="icon-btn" data-action="graph-zoom-in" aria-label="Zoom in">+</button>
            <button class="icon-btn" data-action="graph-fit">Fit view</button>
          </div>
        </div>
        ${p.limitation ? `<div class="notice-banner" style="margin:8px 10px 0;">${esc(p.limitation)}</div>` : ""}
        ${p.has_cycles ? `<div class="notice-banner info" style="margin:8px 10px 0;">Cycle detected in recorded lineage; rendered with fallback layer ordering.</div>` : ""}
        <div id="graph-canvas" class="graph-canvas"></div>
        <div class="graph-legend">
          <span><span class="legend-dot" style="background:var(--status-red);"></span>First affected</span>
          <span><span class="legend-dot" style="background:var(--status-amber);"></span>Affected / Potential reach</span>
          <span><span class="legend-dot" style="background:var(--status-green);"></span>Explicitly healthy</span>
          <span><span class="legend-dot" style="background:var(--status-gray);"></span>Unknown</span>
          <span class="dim" style="margin-left:auto;">Lineage source: <span class="mono">${esc(p.lineage_source)}</span></span>
        </div>
      </div>
    `;
  } else if (tab === "timeline") {
    bodyHtml = renderTimelinePanel(view, state);
  } else if (tab === "causal") {
    bodyHtml = `
      <div class="graph-wrap">
        <div class="graph-toolbar">
          <div class="graph-toolbar-group">
            <span class="muted" style="font-size:11.5px;">${esc(view.causal_graph.note)}</span>
          </div>
          <div class="graph-toolbar-group">
            <button class="icon-btn" data-action="graph-zoom-out">−</button>
            <button class="icon-btn" data-action="graph-zoom-in">+</button>
            <button class="icon-btn" data-action="graph-fit">Fit view</button>
          </div>
        </div>
        <div id="graph-canvas" class="graph-canvas"></div>
        <div class="graph-legend">
          <span><span class="legend-dot" style="background:var(--status-green);"></span>Supports</span>
          <span><span class="legend-dot" style="background:var(--status-red);"></span>Contradicts</span>
          <span><span class="legend-dot" style="background:var(--status-amber);"></span>Observed effect</span>
          <span><span class="legend-dot" style="background:var(--status-purple);"></span>Missing evidence</span>
        </div>
      </div>
    `;
  } else if (tab === "evidence") {
    bodyHtml = `<div style="padding:12px;overflow-y:auto;height:100%;">${renderEvidenceTab(view, state)}</div>`;
  } else {
    bodyHtml = renderRevisionPanel(view, state.revisionDiff);
  }

  return `
    <div class="pane-header">
      <div class="stage-tabs">
        <button class="stage-tab${tab === "pipeline" ? " active" : ""}" data-action="center-tab" data-tab="pipeline">Pipeline Twin</button>
        <button class="stage-tab${tab === "timeline" ? " active" : ""}" data-action="center-tab" data-tab="timeline">Time Machine</button>
        <button class="stage-tab${tab === "causal" ? " active" : ""}" data-action="center-tab" data-tab="causal">Causal Graph</button>
        <button class="stage-tab${tab === "evidence" ? " active" : ""}" data-action="center-tab" data-tab="evidence">Evidence (${view.evidence.length})</button>
        <button class="stage-tab${tab === "revisions" ? " active" : ""}" data-action="center-tab" data-tab="revisions">Revisions</button>
      </div>
    </div>
    <div style="flex:1;min-height:0;display:flex;flex-direction:column;">${bodyHtml}</div>
  `;
}

function renderBottomDrawer(view) {
  const b = view.budget;
  return `
    <footer class="bottom-drawer">
      <div class="drawer-bar" data-action="toggle-drawer" role="button" tabindex="0" aria-expanded="${state.drawerOpen}">
        <div style="display:flex;align-items:center;gap:12px;flex-wrap:wrap;">
          <strong>${state.drawerOpen ? "▾" : "▸"} Tool Activity &amp; Budget</strong>
          <span class="muted mono">${view.evidence.length} recorded tool calls</span>
          <span class="muted">Limit: ${b.tool_calls_limit ?? "unknown"}</span>
          <span class="muted">Remaining: ${b.tool_calls_remaining ?? "unknown"}</span>
          ${view.security_flags?.length ? `<span class="badge badge-red">⚠ ${view.security_flags.length} security flag(s)</span>` : ""}
        </div>
        <span class="dim">${b.stopped_reason ? esc(b.stopped_reason) : "Click to inspect masked tool envelopes"}</span>
      </div>
      ${state.drawerOpen ? `
        <div class="drawer-content">
          <table class="table">
            <thead><tr><th>Call</th><th>Tool</th><th>Category</th><th>Locator</th><th>Status</th><th>Action</th></tr></thead>
            <tbody>
              ${view.evidence.map((ev) => `
                <tr>
                  <td class="mono">#${ev.call_id}</td>
                  <td class="mono">${esc(ev.tool)}</td>
                  <td>${esc(ev.category.replaceAll("_", " "))}</td>
                  <td class="mono muted">${esc(ev.locator)}</td>
                  <td>${statusBadge(ev.ok ? (ev.truncated ? "partial" : "ok") : "failed")}</td>
                  <td><button class="citation-link" data-action="jump-evidence" data-ev-id="${esc(ev.evidence_id)}">Open →</button></td>
                </tr>
              `).join("")}
            </tbody>
          </table>
        </div>
      ` : ""}
    </footer>
  `;
}

function render() {
  const wsClass = [
    "workspace",
    state.collapseLeft ? "collapse-left" : "",
    state.collapseRight ? "collapse-right" : "",
  ].filter(Boolean).join(" ");

  if (state.route === "memory") {
    appEl.classList.remove("workspace-locked");
    appEl.innerHTML = renderTopbar() + renderMemoryPage(state);
    bindEvents();
    return;
  }
  appEl.classList.add("workspace-locked");

  if (state.loading) {
    appEl.innerHTML = `${renderTopbar()}<div class="boot-screen"><div class="boot-mark">H×M</div><p>Loading investigation artifacts…</p></div>`;
    bindEvents();
    return;
  }

  if (state.error || !state.view) {
    appEl.innerHTML = `${renderTopbar()}<div class="page-container"><div class="empty-state"><strong>Unable to load investigation</strong><p>${esc(state.error || "No authorized cases found.")}</p></div></div>`;
    bindEvents();
    return;
  }

  const v = state.view;
  appEl.innerHTML = `
    ${renderTopbar()}
    <main class="${wsClass}">
      <aside class="pane pane-left">
        <div class="pane-header"><span class="pane-title">Case &amp; Topology</span></div>
        <div class="pane-body">${renderLeftPane(v, state)}</div>
      </aside>
      <section class="pane">${renderCenterPane(v)}</section>
      <aside class="pane pane-right">${renderRightPane(v, state)}</aside>
    </main>
    ${renderBottomDrawer(v)}
  `;

  bindEvents();

  // Mount interactive SVG graphs
  const canvas = document.getElementById("graph-canvas");
  if (canvas && state.centerTab === "pipeline") {
    activeGraphApi = renderPipelineSvg(canvas, v.pipeline, {
      selectedComponent: state.selectedComponent,
      selectedEdgeId: state.selectedEdgeId,
      overlayMode: state.overlayMode,
      zoomState: state.pipelineZoom,
      onSelectNode: (node) => {
        state.selectedComponent = node.component_id;
        state.selectedEdgeId = null;
        state.rightTab = "findings";
        render();
      },
      onSelectEdge: (edge) => {
        state.selectedEdgeId = edge.edge_id;
        state.selectedComponent = null;
        state.rightTab = "findings";
        render();
      },
    });
  } else if (canvas && state.centerTab === "causal") {
    activeGraphApi = renderCausalSvg(canvas, v.causal_graph, {
      zoomState: state.causalZoom,
      onSelectCausalNode: (cnode) => {
        if (cnode.kind === "component" && cnode.ref_id) {
          state.selectedComponent = cnode.ref_id;
          state.rightTab = "findings";
          render();
        } else if ((cnode.kind === "evidence" || cnode.kind === "counterevidence") && cnode.ref_id) {
          state.selectedEvidenceId = cnode.ref_id;
          state.centerTab = "evidence";
          render();
        } else if (cnode.kind === "hypothesis") {
          state.rightTab = "hypotheses";
          render();
        } else {
          showToast(cnode.label);
        }
      },
    });
  } else {
    activeGraphApi = null;
  }
}

function bindEvents() {
  appEl.querySelectorAll("[data-action]").forEach((node) => {
    const action = node.dataset.action;

    if (node.tagName === "SELECT") {
      node.onchange = async (e) => {
        if (action === "switch-case") {
          const opt = e.target.selectedOptions[0];
          state.route = "investigation";
          await loadInvestigation(e.target.value, opt?.dataset?.run || "run-1");
        } else if (action === "tm-lane") {
          state.timelineLane = e.target.value;
          state.replayIndex = 0;
          render();
        } else if (action === "mem-similar") {
          state.memorySimilarTo = e.target.value;
          await loadMemory();
          render();
        } else if (action === "mem-status") {
          state.memoryStatus = e.target.value;
          await loadMemory();
          render();
        }
      };
      return;
    }

    if (action === "tm-scrub") {
      node.oninput = (e) => {
        stopReplay();
        state.replayIndex = Number(e.target.value);
        render();
      };
      return;
    }

    if (action === "ev-search") {
      node.oninput = (e) => {
        state.evidenceQuery = e.target.value;
        const pos = e.target.selectionStart;
        render();
        const next = appEl.querySelector('[data-action="ev-search"]');
        if (next) { next.focus(); next.setSelectionRange(pos, pos); }
      };
      return;
    }

    if (action === "mem-search") {
      node.oninput = async (e) => {
        state.memoryQuery = e.target.value;
        const pos = e.target.selectionStart;
        await loadMemory();
        render();
        const next = appEl.querySelector('[data-action="mem-search"]');
        if (next) { next.focus(); next.setSelectionRange(pos, pos); }
      };
      return;
    }

    node.onclick = async () => {
      if (action === "nav") {
        stopReplay();
        state.route = node.dataset.route;
        if (state.route === "memory") {
          window.history.replaceState({}, "", "/memory");
          await loadMemory();
        } else if (state.caseId) {
          window.history.replaceState({}, "", `/incidents/${encodeURIComponent(state.caseId)}/investigation`);
        }
        render();
      } else if (action === "center-tab") {
        state.centerTab = node.dataset.tab;
        render();
      } else if (action === "right-tab") {
        state.rightTab = node.dataset.tab;
        render();
      } else if (action === "toggle-left") {
        state.collapseLeft = !state.collapseLeft;
        state.pipelineZoom.initialized = false;
        state.causalZoom.initialized = false;
        render();
      } else if (action === "toggle-right") {
        state.collapseRight = !state.collapseRight;
        state.pipelineZoom.initialized = false;
        state.causalZoom.initialized = false;
        render();
      } else if (action === "toggle-drawer") {
        state.drawerOpen = !state.drawerOpen;
        render();
      } else if (action === "overlay") {
        state.overlayMode = node.dataset.mode;
        render();
      } else if (action === "graph-zoom-in") {
        activeGraphApi?.zoomIn();
      } else if (action === "graph-zoom-out") {
        activeGraphApi?.zoomOut();
      } else if (action === "graph-fit") {
        activeGraphApi?.fit();
      } else if (action === "select-component") {
        state.selectedComponent = node.dataset.component;
        state.selectedEdgeId = null;
        state.rightTab = "findings";
        state.centerTab = "pipeline";
        render();
      } else if (action === "select-alert") {
        const a = state.view?.alerts.find((x) => x.alert_key === node.dataset.alertKey);
        state.selectedAlertKey = node.dataset.alertKey;
        if (a?.component) state.selectedComponent = a.component;
        if (a?.justification_evidence_ids?.length) state.selectedEvidenceId = a.justification_evidence_ids[0];
        render();
      } else if (action === "clear-selection") {
        state.selectedComponent = null;
        state.selectedEdgeId = null;
        render();
      } else if (action === "filter-ev-by-comp") {
        state.evidenceComponentFilter = node.dataset.component;
        state.centerTab = "evidence";
        render();
      } else if (action === "ev-clear-comp") {
        state.evidenceComponentFilter = "";
        render();
      } else if (action === "ev-cat") {
        state.evidenceCategory = node.dataset.cat;
        render();
      } else if (action === "ev-toggle") {
        const eid = node.dataset.evId;
        if (state.expandedEvidenceIds.has(eid)) state.expandedEvidenceIds.delete(eid);
        else state.expandedEvidenceIds.add(eid);
        render();
      } else if (action === "jump-evidence") {
        const eid = node.dataset.evId;
        if (!eid) return;
        state.selectedEvidenceId = eid;
        state.expandedEvidenceIds.add(eid);
        state.evidenceCategory = "all";
        state.evidenceQuery = "";
        state.evidenceComponentFilter = "";
        state.centerTab = "evidence";
        render();
      } else if (action === "copy-citation") {
        const ev = state.view?.evidence.find((x) => x.evidence_id === node.dataset.evId);
        if (ev) {
          const text = `[${ev.evidence_id}] call #${ev.call_id} ${ev.tool} (${ev.locator})`;
          try { await navigator.clipboard.writeText(text); } catch { /* ignore */ }
          showToast(`Copied citation for call #${ev.call_id}`);
        }
      } else if (action === "tm-select") {
        stopReplay();
        state.replayIndex = Number(node.dataset.idx);
        const evt = (state.view?.events || []).find((x) => x.event_id === node.dataset.eventId);
        if (evt?.component_ids?.length) state.selectedComponent = evt.component_ids[0];
        render();
      } else if (action === "tm-step") {
        stopReplay();
        const total = (state.view?.events || []).length;
        const delta = Number(node.dataset.delta || 0);
        state.replayIndex = Math.max(0, Math.min(total - 1, (state.replayIndex ?? 0) + delta));
        render();
      } else if (action === "tm-toggle-play") {
        if (state.replayPlaying) {
          stopReplay();
          render();
        } else {
          const total = (state.view?.events || []).length;
          if ((state.replayIndex ?? 0) >= total - 1) state.replayIndex = 0;
          state.replayPlaying = true;
          render();
          state.replayTimer = setInterval(() => {
            const len = (state.view?.events || []).length;
            if ((state.replayIndex ?? 0) >= len - 1) {
              stopReplay();
              render();
              return;
            }
            state.replayIndex = (state.replayIndex ?? 0) + 1;
            render();
          }, 700);
        }
      } else if (action === "mem-tab") {
        state.memoryTab = node.dataset.tab;
        render();
      } else if (action === "open-case") {
        state.route = "investigation";
        await loadInvestigation(node.dataset.caseId, node.dataset.runId || "run-1");
      }
    };
  });
}

async function boot() {
  try {
    await loadCases();
    const path = window.location.pathname;
    if (path.startsWith("/memory")) {
      state.route = "memory";
      await loadMemory();
      state.loading = false;
      render();
      return;
    }
    const match = path.match(/^\/incidents\/([^/]+)\/investigation/);
    const initialCase = match ? decodeURIComponent(match[1]) : (state.cases.find((c) => c.case_id === "practice_06_grouped_alerts")?.case_id || state.cases[0]?.case_id);
    if (initialCase) {
      await loadInvestigation(initialCase, "run-1");
    } else {
      state.loading = false;
      state.error = "No authorized sample traces found.";
      render();
    }
  } catch (err) {
    state.loading = false;
    state.error = err.message;
    render();
  }
}

window.addEventListener("resize", () => {
  if (activeGraphApi?.fit) activeGraphApi.fit();
});

boot();
