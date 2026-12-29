// Investigation Studio Panel Renderers (HTML escaped, XSS-safe).
import { domainLabel, humanizeId, modeLabel, outcomeLabel, statusLabel, toolLabel } from "/labels.js";

export function esc(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

export function statusBadge(status) {
  const s = String(status || "unknown").toLowerCase();
  const label = statusLabel(s);
  if (s === "diagnosed" || s === "first_affected" || s === "critical" || s === "high" || s === "contradicted" || s === "ruled_out") {
    return `<span class="badge badge-red">● ${esc(label)}</span>`;
  }
  if (s === "inconclusive" || s === "observed_degraded" || s === "medium" || s === "not_verified" || s === "unresolved" || s === "warn" || s === "partial") {
    return `<span class="badge badge-amber">▲ ${esc(label)}</span>`;
  }
  if (s === "false_alarm" || s === "evidenced_healthy" || s === "supported" || s === "survived" || s === "ok" || s === "success" || s === "low") {
    return `<span class="badge badge-green">✓ ${esc(label)}</span>`;
  }
  if (s === "missing") {
    return `<span class="badge badge-purple">○ ${esc(label)}</span>`;
  }
  return `<span class="badge badge-gray">? ${esc(label)}</span>`;
}

export function renderLeftPane(view, state) {
  const d = view.diagnosis;
  const groups = view.alert_groups || [];
  const nodes = view.pipeline?.nodes || [];
  return `
    <div class="section-block">
      <div class="section-label"><span>Incident Overview</span>${statusBadge(d.status)}</div>
      <div class="summary-card">
        <div class="summary-title">${esc(view.title)}</div>
        <div class="muted" style="font-size:11.5px;">${esc(d.symptom || "No symptom recorded.")}</div>
        <div class="summary-meta-grid">
          <div class="kv-box"><div class="kv-label">Domain</div><div class="kv-val" style="font-family:var(--font-sans);">${esc(domainLabel(d.failure_domain))}</div></div>
          <div class="kv-box"><div class="kv-label">Severity</div><div class="kv-val" style="font-family:var(--font-sans);">${esc(humanizeId(d.severity))}</div></div>
          <div class="kv-box"><div class="kv-label">First Affected</div><div class="kv-val" style="font-family:var(--font-sans);">${esc(humanizeId(d.first_affected_component))}</div></div>
          <div class="kv-box"><div class="kv-label">Evidence</div><div class="kv-val" style="font-family:var(--font-sans);">${view.evidence.length} calls</div></div>
        </div>
      </div>
    </div>

    <div class="section-block">
      <div class="section-label"><span>Alert Groups (${view.alerts.length})</span><span class="dim">${groups.length} group(s)</span></div>
      ${groups.length ? groups.map((g) => `
        <div class="card" style="padding:8px;margin-bottom:6px;">
          <div class="card-head" style="margin-bottom:4px;">
            <span style="font-weight:700;font-size:11.5px;">${esc(g.label)}</span>
            <span class="badge ${g.kind === "ungrouped" ? "badge-gray" : "badge-amber"}">${g.kind === "ungrouped" ? "independent" : "correlated"}</span>
          </div>
          <div class="dim" style="font-size:10.5px;margin-bottom:5px;">${esc(g.reason)}</div>
          ${g.alert_keys.map((ak) => {
            const a = view.alerts.find((x) => x.alert_key === ak);
            if (!a) return "";
            const sel = state.selectedAlertKey === a.alert_key ? " selected" : "";
            return `
              <button class="list-item${sel}" data-action="select-alert" data-alert-key="${esc(a.alert_key)}" style="margin-bottom:4px;">
                <div class="list-item-row">
                  <span class="list-item-title mono">${esc(a.alert_id)}</span>
                  <span class="dim" style="font-size:10px;">${esc(a.role.replaceAll("_", " "))}</span>
                </div>
                <div class="list-item-sub">${esc((a.signal || "").slice(0, 88))}</div>
              </button>`;
          }).join("")}
        </div>
      `).join("") : `<div class="empty-state" style="padding:12px;">No alerts recorded.</div>`}
    </div>

    <div class="section-block">
      <div class="section-label"><span>Pipeline Components (${nodes.length})</span></div>
      ${nodes.length ? nodes.map((n) => `
        <button class="list-item${state.selectedComponent === n.component_id ? " selected" : ""}" data-action="select-component" data-component="${esc(n.component_id)}">
          <div class="list-item-row">
            <span class="list-item-title">${esc(humanizeId(n.component_id))}</span>
            ${statusBadge(n.status)}
          </div>
          <div class="list-item-sub">${esc(humanizeId(n.type))} · Layer ${n.layer} · ${(n.evidence_ids || []).length} evidence</div>
        </button>
      `).join("") : `<div class="empty-state" style="padding:12px;">No components recorded.</div>`}
    </div>
  `;
}

export function renderTimelinePanel(view, state) {
  const all = view.events || [];
  const laneFilter = state.timelineLane || "all";
  const filtered = laneFilter === "all" ? all : all.filter((e) => e.lane === laneFilter);
  const maxIdx = Math.max(0, filtered.length - 1);
  const cursor = Math.min(state.replayIndex ?? maxIdx, maxIdx);
  const current = filtered[cursor];

  const lanes = [
    { key: "incident", title: "Incident Clock", sub: "Alerts & observed events" },
    { key: "investigator", title: "Investigator", sub: "Recorded sequence (time unavailable)" },
    { key: "review", title: "Review Clock", sub: "Approval & send-back loops" },
  ];

  const visibleCount = filtered.length ? cursor + 1 : 0;

  return `
    <div style="display:flex;flex-direction:column;height:100%;">
      <div class="tm-controls">
        <button class="icon-btn${state.replayPlaying ? " active" : ""}" data-action="tm-toggle-play" aria-label="${state.replayPlaying ? "Pause replay" : "Play replay"}">
          ${state.replayPlaying ? "❚❚ Pause" : "▶ Play"}
        </button>
        <button class="icon-btn" data-action="tm-step" data-delta="-1" aria-label="Previous event">⟨</button>
        <button class="icon-btn" data-action="tm-step" data-delta="1" aria-label="Next event">⟩</button>
        <input class="tm-scrubber" type="range" min="0" max="${maxIdx}" value="${cursor}" data-action="tm-scrub" aria-label="Replay position" />
        <span class="mono muted" style="font-size:11px;">${visibleCount}/${filtered.length}</span>
        <select class="case-select" style="width:auto;padding:3px 6px;font-size:11px;" data-action="tm-lane" aria-label="Filter timeline lane">
          <option value="all"${laneFilter === "all" ? " selected" : ""}>All clocks</option>
          <option value="incident"${laneFilter === "incident" ? " selected" : ""}>Incident clock</option>
          <option value="investigator"${laneFilter === "investigator" ? " selected" : ""}>Investigator</option>
          <option value="review"${laneFilter === "review" ? " selected" : ""}>Review clock</option>
        </select>
      </div>
      <div style="padding:8px 12px;border-bottom:1px solid var(--border);background:rgba(15,23,42,0.45);font-size:11.5px;">
        <span class="badge badge-accent">Recorded Replay</span>
        <span class="muted" style="margin-left:6px;">
          Reconstructs visible state up to event #${current ? current.sequence : 0} without rerunning tools or altering diagnosis.
          Incident timestamps and investigator sequence order are kept strictly separate.
        </span>
      </div>
      <div style="flex:1;overflow-y:auto;">
        ${lanes.filter((l) => laneFilter === "all" || laneFilter === l.key).map((lane) => {
          const laneEvents = filtered.map((e, idx) => ({ e, idx })).filter(({ e }) => e.lane === lane.key);
          return `
            <div class="tm-lane-row">
              <div>
                <div class="tm-lane-label">${esc(lane.title)}</div>
                <div class="tm-lane-sub">${esc(lane.sub)}</div>
              </div>
              <div class="tm-events">
                ${laneEvents.length ? laneEvents.map(({ e, idx }) => {
                  const cls = [
                    "tm-event",
                    `sev-${e.severity}`,
                    idx > cursor ? "future" : "",
                    idx === cursor ? "active" : "",
                  ].filter(Boolean).join(" ");
                  return `
                    <button class="${cls}" data-action="tm-select" data-idx="${idx}" data-event-id="${esc(e.event_id)}">
                      <div class="tm-event-head">
                        <span>#${e.sequence} · ${esc(e.event_type.replaceAll("_", " "))}</span>
                        <span>${esc(e.time_display)}</span>
                      </div>
                      <div class="tm-event-summary">${esc(e.summary)}</div>
                    </button>`;
                }).join("") : `<div class="dim" style="font-size:11px;padding:4px 0;">No events recorded in this lane.</div>`}
              </div>
            </div>
          `;
        }).join("")}
      </div>
    </div>
  `;
}

export function renderEvidenceTab(view, state) {
  const all = view.evidence || [];
  const counts = {};
  for (const e of all) counts[e.category] = (counts[e.category] || 0) + 1;
  const cat = state.evidenceCategory || "all";
  const q = (state.evidenceQuery || "").trim().toLowerCase();
  const compFilter = state.evidenceComponentFilter || "";

  let filtered = all;
  if (cat !== "all") filtered = filtered.filter((e) => e.category === cat);
  if (compFilter) filtered = filtered.filter((e) => (e.component_ids || []).includes(compFilter));
  if (q) {
    filtered = filtered.filter((e) =>
      e.locator.toLowerCase().includes(q) ||
      e.tool.toLowerCase().includes(q) ||
      e.output_masked.toLowerCase().includes(q)
    );
  }

  return `
    <div class="ev-toolbar">
      <div style="display:flex;gap:6px;align-items:center;">
        <input class="search-input" type="search" placeholder="Search masked evidence, tools, or locators…" value="${esc(state.evidenceQuery || "")}" data-action="ev-search" />
        ${compFilter ? `<button class="icon-btn active" data-action="ev-clear-comp">✕ ${esc(compFilter)}</button>` : ""}
      </div>
      <div class="chip-row">
        <button class="filter-chip${cat === "all" ? " active" : ""}" data-action="ev-cat" data-cat="all">all (${all.length})</button>
        ${Object.entries(counts).sort().map(([k, v]) => `
          <button class="filter-chip${cat === k ? " active" : ""}" data-action="ev-cat" data-cat="${esc(k)}">${esc(k.replaceAll("_", " "))} (${v})</button>
        `).join("")}
      </div>
    </div>
    ${filtered.length ? filtered.map((ev) => {
      const sel = state.selectedEvidenceId === ev.evidence_id;
      const expanded = sel || state.expandedEvidenceIds?.has(ev.evidence_id);
      return `
        <div class="card" style="${sel ? "border-color:var(--accent-border);background:rgba(56,189,248,0.06);" : ""}">
          <div class="card-head">
            <div style="min-width:0;">
              <span class="mono" style="font-weight:700;color:var(--accent);">Call #${ev.call_id}</span>
              <span style="font-weight:600;margin-left:5px;">${esc(ev.tool)}</span>
              <span class="dim mono" style="font-size:11px;margin-left:5px;">${esc(ev.locator)}</span>
            </div>
            <div style="display:flex;gap:4px;flex-wrap:wrap;">
              ${ev.has_security_flag ? `<span class="badge badge-red">⚠ flagged</span>` : ""}
              ${ev.truncated ? `<span class="badge badge-amber">truncated</span>` : ""}
              <span class="badge ${ev.ok ? "badge-green" : "badge-red"}">${ev.ok ? "observed" : "failed"}</span>
            </div>
          </div>
          <div class="dim" style="font-size:11px;display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
            <span>Category: ${esc(ev.category.replaceAll("_", " "))} · ${ev.line_count} lines · ${esc(ev.evidence_id)}</span>
            <span style="display:flex;gap:5px;">
              <button class="icon-btn" style="padding:2px 7px;font-size:10.5px;" data-action="copy-citation" data-ev-id="${esc(ev.evidence_id)}">Copy citation</button>
              <button class="icon-btn" style="padding:2px 7px;font-size:10.5px;" data-action="ev-toggle" data-ev-id="${esc(ev.evidence_id)}">${expanded ? "Collapse" : "Inspect"}</button>
            </span>
          </div>
          ${ev.flags?.length ? `<div class="notice-banner" style="margin:6px 0 0;padding:5px 8px;font-size:10.5px;">Security flag(s): ${esc(ev.flags.join(", "))}</div>` : ""}
          ${expanded ? `<pre class="code-block">${esc(ev.output_masked || "(empty output)")}</pre>` : `<pre class="code-block" style="max-height:92px;">${esc(ev.output_preview || "(empty output)")}</pre>`}
        </div>
      `;
    }).join("") : `<div class="empty-state">No observed evidence matches the current filter.</div>`}
  `;
}

export function renderRightPane(view, state) {
  const d = view.diagnosis;
  const tab = state.rightTab || "findings";
  const selNode = (view.pipeline?.nodes || []).find((n) => n.component_id === state.selectedComponent);
  const selEdge = (view.pipeline?.edges || []).find((e) => e.edge_id === state.selectedEdgeId);

  const tabsHtml = `
    <div class="stage-tabs" style="gap:2px;">
      <button class="stage-tab${tab === "findings" ? " active" : ""}" style="padding:4px 8px;font-size:11px;" data-action="right-tab" data-tab="findings">Findings</button>
      <button class="stage-tab${tab === "hypotheses" ? " active" : ""}" style="padding:4px 8px;font-size:11px;" data-action="right-tab" data-tab="hypotheses">Hypotheses (${view.hypotheses.length})</button>
      <button class="stage-tab${tab === "impact" ? " active" : ""}" style="padding:4px 8px;font-size:11px;" data-action="right-tab" data-tab="impact">Impact</button>
      <button class="stage-tab${tab === "budget" ? " active" : ""}" style="padding:4px 8px;font-size:11px;" data-action="right-tab" data-tab="budget">Budget</button>
    </div>
  `;

  let body = "";
  if (tab === "findings") {
    body = `
      ${selNode ? `
        <div class="card" style="border-color:var(--accent-border);">
          <div class="card-head">
            <span class="card-title">${esc(humanizeId(selNode.component_id))}</span>
            ${statusBadge(selNode.status)}
          </div>
          <div class="card-body">${esc(selNode.status_reason)}</div>
          ${selNode.description ? `<div class="dim" style="font-size:11px;margin-top:4px;">${esc(selNode.description)}</div>` : ""}
          ${selNode.business_impact ? `<div style="font-size:11px;margin-top:4px;color:#fde68a;">Impact note: ${esc(selNode.business_impact)}</div>` : ""}
          <div class="dim mono" style="font-size:10px;margin-top:4px;">ID: ${esc(selNode.component_id)}</div>
          <div style="margin-top:7px;">
            <button class="icon-btn active" style="padding:3px 8px;font-size:11px;" data-action="filter-ev-by-comp" data-component="${esc(selNode.component_id)}">Filter evidence (${(selNode.evidence_ids || []).length})</button>
            <button class="icon-btn" style="padding:3px 8px;font-size:11px;" data-action="clear-selection">Clear</button>
          </div>
        </div>
      ` : ""}

      ${selEdge ? `
        <div class="card" style="border-color:var(--accent-border);">
          <div class="card-head"><span class="card-title">Edge Provenance</span><span class="badge badge-accent">${esc(selEdge.relation)}</span></div>
          <div class="card-body mono" style="font-size:11.5px;">${esc(selEdge.source_component)} → ${esc(selEdge.target_component)}</div>
          <div class="dim" style="font-size:11px;margin-top:3px;">Source: ${esc(selEdge.provenance)} · Observed propagation: ${selEdge.is_observed_propagation ? "yes" : "no"}</div>
        </div>
      ` : ""}

      <div class="card">
        <div class="card-head">
          <span class="card-title">Decision Summary</span>
          ${statusBadge(d.status)}
        </div>
        ${d.status === "inconclusive" ? `<div class="notice-banner" style="margin:5px 0;">Justified abstention — evidence did not establish a single root cause.</div>` : ""}
        ${d.status === "false_alarm" ? `<div class="notice-banner good" style="margin:5px 0;">False alarm — observed evidence indicates no genuine incident occurred.</div>` : ""}
        <div class="card-body">${esc(d.root_cause || "No root cause statement recorded.")}</div>
        <div class="dim" style="font-size:10.5px;margin-top:6px;">
          Grounding: ${view.grounding.admissible === true ? "admissible" : view.grounding.admissible === false ? "not admissible" : "unknown"} ·
          Verifier: ${view.verifier.claims_checked ?? "?"} checked / ${view.verifier.dropped ?? "?"} dropped
        </div>
        <div class="dim" style="font-size:10px;margin-top:3px;">${esc(view.verifier.note)}</div>
      </div>

      ${d.missing_evidence?.length ? `
        <div class="card" style="border-color:rgba(167,139,250,0.4);">
          <div class="card-head"><span class="card-title">Missing Evidence (${d.missing_evidence.length})</span><span class="badge badge-purple">○ gaps</span></div>
          <ul style="margin:0;padding-left:16px;font-size:11.5px;color:var(--text-secondary);">
            ${d.missing_evidence.map((m) => `<li style="margin-bottom:3px;">${esc(m)}</li>`).join("")}
          </ul>
        </div>
      ` : ""}

      <div class="section-label" style="margin-top:10px;"><span>Verified Claims (${view.claims.length})</span></div>
      ${view.claims.length ? view.claims.map((c) => `
        <div class="card">
          <div class="card-head">
            <span class="badge ${c.type === "cause" ? "badge-red" : "badge-gray"}">${esc(c.type)}</span>
            <span class="badge ${c.citation_verified === true ? "badge-green" : c.citation_verified === false ? "badge-red" : "badge-gray"}">${c.citation_verified === true ? "citation ok" : c.citation_verified === false ? "unresolved" : "no cite"}</span>
          </div>
          <div class="card-body">${esc(c.statement)}</div>
          <div style="margin-top:5px;">
            ${c.evidence.map((ref) => `
              <button class="citation-link" data-action="jump-evidence" data-ev-id="${esc(ref.evidence_id || "")}" ${ref.evidence_id ? "" : "disabled"}>
                ↳ ${ref.call_id != null ? `call #${ref.call_id}` : "unresolved"} ${ref.location ? `(${esc(ref.location)})` : ""}
              </button>
            `).join("")}
          </div>
        </div>
      `).join("") : `<div class="empty-state" style="padding:12px;">No claims recorded.</div>`}
    `;
  } else if (tab === "hypotheses") {
    body = `
      <div class="notice-banner info" style="margin-bottom:8px;font-size:11px;">
        Scores are recorded heuristic rubric values from HOLMES — <strong>not</strong> calibrated real-world probabilities.
      </div>
      ${view.hypotheses.length ? view.hypotheses.map((h) => `
        <div class="card">
          <div class="card-head">
            <span class="card-title" style="font-size:12px;">${esc(h.name)}</span>
            ${statusBadge(h.display_status)}
          </div>
          <div class="dim" style="font-size:11px;margin-bottom:5px;">Raw status: <span class="mono">${esc(h.raw_status)}</span> · Support ${h.support_weight} / Contra ${h.contradiction_weight} · Rubric ${h.recorded_score ?? "n/a"}</div>
          <div class="card-body" style="font-size:11.5px;margin-bottom:5px;">${esc(h.test)}</div>
          ${h.scored_evidence?.length ? `<div style="border-top:1px solid var(--border);padding-top:5px;margin-top:5px;">
            ${h.scored_evidence.map((se) => `
              <div style="font-size:11px;margin-bottom:4px;">
                ${statusBadge(se.classification)}
                <span class="muted" style="margin-left:4px;">${esc(se.observation)}</span>
                ${se.evidence_ids.map((eid) => `<button class="citation-link" data-action="jump-evidence" data-ev-id="${esc(eid)}">↳ ev</button>`).join("")}
              </div>
            `).join("")}
          </div>` : ""}
        </div>
      `).join("") : `<div class="empty-state">No candidate hypotheses recorded for this investigation.</div>`}
    `;
  } else if (tab === "impact") {
    const imp = view.impact;
    body = `
      <div class="card">
        <div class="card-head"><span class="card-title">SLA & Severity</span><span class="badge ${imp.sla_status === "unknown" ? "badge-gray" : "badge-amber"}">SLA: ${esc(imp.sla_status)}</span></div>
        <div class="card-body">${esc(imp.business_impact || "No explicit business impact summary recorded.")}</div>
        <div class="dim" style="font-size:10.5px;margin-top:5px;">${esc(imp.business_value_note)}</div>
      </div>
      <div class="card">
        <div class="card-head"><span class="card-title">Measured Impact (${imp.measured.length})</span><span class="badge badge-red">observed</span></div>
        ${imp.measured.length ? `<ul style="margin:0;padding-left:16px;font-size:11.5px;">${imp.measured.map((m) => `<li>${esc(m)}</li>`).join("")}</ul>` : `<div class="dim">No measured component impact recorded.</div>`}
      </div>
      <div class="card">
        <div class="card-head"><span class="card-title">Potential Downstream Reach (${imp.potential_downstream.length})</span><span class="badge badge-amber">potential</span></div>
        ${imp.potential_downstream.length ? `<div class="chip-row">${imp.potential_downstream.map((c) => `<button class="filter-chip" data-action="select-component" data-component="${esc(c)}">${esc(c)}</button>`).join("")}</div>` : `<div class="dim">None beyond observed scope (or lineage unavailable).</div>`}
      </div>
      <div class="card">
        <div class="card-head"><span class="card-title">Verified Unaffected (${imp.unaffected_verified.length})</span><span class="badge badge-green">checked</span></div>
        ${imp.unaffected_verified.length ? `<div class="chip-row">${imp.unaffected_verified.map((c) => `<span class="badge badge-green">${esc(c)}</span>`).join("")}</div>` : `<div class="dim">No components explicitly verified unaffected.</div>`}
      </div>
      <div class="card">
        <div class="card-head"><span class="card-title">Unknowns (${imp.unknowns.length})</span><span class="badge badge-gray">unknown</span></div>
        ${imp.unknowns.length ? `<ul style="margin:0;padding-left:16px;font-size:11.5px;color:var(--text-muted);">${imp.unknowns.map((u) => `<li>${esc(u)}</li>`).join("")}</ul>` : `<div class="dim">No unknowns recorded.</div>`}
      </div>
    `;
  } else {
    const b = view.budget;
    const callPct = b.tool_calls_used != null && b.tool_calls_limit ? Math.min(100, Math.round((b.tool_calls_used / b.tool_calls_limit) * 100)) : null;
    const tokPct = b.tokens_reported != null && b.tokens_limit ? Math.min(100, Math.round((b.tokens_reported / b.tokens_limit) * 100)) : null;
    body = `
      <div class="card">
        <div class="card-head"><span class="card-title">Execution Provenance</span><span class="badge badge-accent">${esc(modeLabel(b.mode))}</span></div>
        <div class="summary-meta-grid">
          <div class="kv-box"><div class="kv-label">Evidence Access</div><div class="kv-val" style="font-family:var(--font-sans);">Read-Only Verified</div></div>
          <div class="kv-box"><div class="kv-label">Termination</div><div class="kv-val" style="font-family:var(--font-sans);">${esc(humanizeId(b.termination_status))}</div></div>
          <div class="kv-box"><div class="kv-label">Hosted Reqs</div><div class="kv-val">${b.hosted_requests ?? "Unknown"}</div></div>
          <div class="kv-box"><div class="kv-label">Usage Reported</div><div class="kv-val" style="font-family:var(--font-sans);">${b.usage_reported == null ? "Unknown" : b.usage_reported ? "Yes" : "No"}</div></div>
        </div>
        ${b.provider_fallback ? `<div class="notice-banner" style="margin-top:8px;">Provider fallback occurred: ${esc(b.fallback_reason || "reason not recorded")}</div>` : ""}
        ${b.stopped_reason ? `<div class="notice-banner info" style="margin-top:8px;">Stopped reason: ${esc(b.stopped_reason)}</div>` : ""}
      </div>
      <div class="card">
        <div class="card-head"><span class="card-title">Tool Calls</span><span class="mono">${b.tool_calls_used ?? "?"} / ${b.tool_calls_limit ?? "?"}</span></div>
        ${callPct != null ? `<div class="meter"><div class="meter-fill ${callPct >= 95 ? "danger" : callPct >= 75 ? "warn" : "good"}" style="width:${callPct}%"></div></div>` : `<div class="dim" style="font-size:11px;">Configured limit unavailable in artifact.</div>`}
        <div class="dim" style="font-size:11px;">Remaining: ${b.tool_calls_remaining ?? "unknown"}</div>
      </div>
      <div class="card">
        <div class="card-head"><span class="card-title">Reported Tokens</span><span class="mono">${b.tokens_reported ?? "unknown"} / ${b.tokens_limit ?? "?"}</span></div>
        ${tokPct != null ? `<div class="meter"><div class="meter-fill" style="width:${tokPct}%"></div></div>` : `<div class="dim" style="font-size:11px;">Token limit unavailable.</div>`}
        <div class="dim" style="font-size:11px;">Duration: ${b.seconds_elapsed != null ? `${b.seconds_elapsed}s` : "unknown"} (limit ${b.seconds_limit != null ? `${b.seconds_limit}s` : "unknown"})</div>
      </div>
    `;
  }

  return `<div class="pane-header">${tabsHtml}</div><div class="pane-body">${body}</div>`;
}

export function renderMemoryPage(state) {
  const items = state.memoryItems || [];
  const cases = state.cases || [];
  const playbooks = state.playbooks || [];
  const mode = state.memoryTab || "incidents";

  return `
    <div class="page-container">
      <div class="page-header">
        <div>
          <h1>Incident Memory &amp; Playbooks</h1>
          <p>Fingerprint-indexed history of authorized past investigations and read-only diagnostic playbooks. Similarity is a candidate lead, never proof.</p>
        </div>
        <div class="nav-pills">
          <button class="nav-pill${mode === "incidents" ? " active" : ""}" data-action="mem-tab" data-tab="incidents">Incident Memory (${items.length})</button>
          <button class="nav-pill${mode === "playbooks" ? " active" : ""}" data-action="mem-tab" data-tab="playbooks">Playbook Explorer (${playbooks.length})</button>
        </div>
      </div>

      ${mode === "incidents" ? `
        <div class="card" style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-bottom:14px;">
          <input class="search-input" style="flex:1;min-width:220px;" type="search" placeholder="Search symptoms, domains, components, mechanisms…" value="${esc(state.memoryQuery || "")}" data-action="mem-search" />
          <select class="case-select" data-action="mem-similar">
            <option value="">Compare against case… (none)</option>
            ${cases.map((c) => `<option value="${esc(c.case_id)}"${state.memorySimilarTo === c.case_id ? " selected" : ""}>Similar to: ${esc(c.title)}</option>`).join("")}
          </select>
          <select class="case-select" style="width:auto;" data-action="mem-status">
            <option value="all"${(state.memoryStatus || "all") === "all" ? " selected" : ""}>All statuses</option>
            <option value="diagnosed"${state.memoryStatus === "diagnosed" ? " selected" : ""}>Diagnosed</option>
            <option value="false_alarm"${state.memoryStatus === "false_alarm" ? " selected" : ""}>False alarm</option>
            <option value="inconclusive"${state.memoryStatus === "inconclusive" ? " selected" : ""}>Inconclusive</option>
          </select>
        </div>
        <div class="two-col">
          ${items.length ? items.map((rec) => `
            <div class="card">
              <div class="card-head">
                <span class="card-title">${esc(rec.title)}</span>
                <div style="display:flex;gap:5px;align-items:center;">
                  ${rec.similarity_score != null ? `<span class="badge badge-accent">match ${(rec.similarity_score * 100).toFixed(0)}%</span>` : ""}
                  ${statusBadge(rec.status)}
                </div>
              </div>
              <div class="dim mono" style="font-size:10.5px;margin-bottom:6px;">
                ${esc(domainLabel(rec.failure_domain))} · ${esc(humanizeId(rec.first_affected_component))} · ${esc(rec.fingerprint.signature)}
              </div>
              <div class="card-body" style="font-size:11.5px;margin-bottom:6px;">${esc(rec.root_cause_summary || rec.symptom)}</div>
              ${rec.match_explanations?.length ? `
                <div style="background:var(--bg-input);border:1px solid var(--border);border-radius:6px;padding:6px 8px;margin-bottom:6px;">
                  ${rec.match_explanations.map((ex) => `
                    <div style="font-size:11px;margin-bottom:2px;">
                      <strong style="color:var(--accent);">+${(ex.weight * 100).toFixed(0)}%</strong>
                      <span class="mono">${esc(ex.feature)}</span>: ${esc(ex.matched_value)} — <span class="muted">${esc(ex.reason)}</span>
                    </div>
                  `).join("")}
                </div>
              ` : ""}
              <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;font-size:10.5px;">
                <span class="badge badge-gray">${esc(outcomeLabel(rec.recorded_outcome))}</span>
                <button class="icon-btn" style="padding:3px 8px;font-size:11px;" data-action="open-case" data-case-id="${esc(rec.case_id)}" data-run-id="${esc(rec.run_id)}">Open investigation →</button>
              </div>
            </div>
          `).join("") : `<div class="empty-state" style="grid-column:1/-1;">No authorized prior incidents match your filters.</div>`}
        </div>
      ` : `
        <div class="two-col">
          ${playbooks.map((p) => `
            <div class="card">
              <div class="card-head">
                <span class="card-title">${esc(p.name)}</span>
                <span class="badge ${p.kind === "diagnostic" ? "badge-accent" : "badge-purple"}">${esc(p.kind)}</span>
              </div>
              <div class="dim mono" style="font-size:10.5px;margin-bottom:5px;">${esc(p.provenance)} · class: ${esc(p.failure_class)}</div>
              <div class="card-body" style="font-size:11.5px;margin-bottom:6px;">${esc(p.description)}</div>
              ${p.allowed_tools?.length ? `<div class="chip-row" style="margin-bottom:6px;">${p.allowed_tools.map((t) => `<span class="badge badge-gray">${esc(toolLabel(t))}</span>`).join("")}</div>` : ""}
              ${p.typical_hypotheses?.length ? `<div class="dim" style="font-size:11px;">${p.typical_hypotheses.length} typical hypothesis template(s) · ${p.error_signature_count} signature(s) · ${p.clue_count} clue(s)</div>` : ""}
            </div>
          `).join("")}
        </div>
      `}
    </div>
  `;
}

export function renderRevisionPanel(view, diff) {
  const revs = view.review?.available_revisions || [];
  if (!diff && revs.length < 2) {
    return `
      <div class="empty-state" style="margin:18px;">
        <div style="font-weight:700;color:var(--text-primary);margin-bottom:5px;">Single revision recorded</div>
        <div>No follow-up reinvestigation revisions have been recorded for this case yet.</div>
        <div class="dim" style="font-size:11px;margin-top:6px;">When a reviewer requests reinvestigation, revision comparisons appear here automatically while preserving the original record.</div>
      </div>
    `;
  }
  if (!diff) return `<div class="empty-state" style="margin:18px;">Loading revision comparison…</div>`;
  return `
    <div style="padding:12px;overflow-y:auto;height:100%;">
      <div class="notice-banner info">Comparing Revision ${diff.base_revision} → Revision ${diff.target_revision}. Original artifacts remain immutable.</div>
      <div class="two-col">
        <div class="card">
          <div class="card-head"><span class="card-title">Diagnosis Changes (${diff.diagnosis_changes.length})</span><span class="badge badge-amber">changed</span></div>
          ${diff.diagnosis_changes.length ? diff.diagnosis_changes.map((c) => `
            <div style="margin-bottom:6px;font-size:11.5px;">
              <div class="mono" style="font-weight:700;">${esc(c.field)}</div>
              <div class="muted">Before: ${esc(JSON.stringify(c.before))}</div>
              <div style="color:var(--status-green);">After: ${esc(JSON.stringify(c.after))}</div>
            </div>
          `).join("") : `<div class="dim">No diagnosis field changes.</div>`}
        </div>
        <div class="card">
          <div class="card-head"><span class="card-title">Evidence Diff</span><span class="badge badge-accent">${diff.evidence_unchanged_count} unchanged</span></div>
          <div style="font-size:11.5px;margin-bottom:6px;"><strong>Added (${diff.evidence_added.length}):</strong> ${diff.evidence_added.map((e) => `<span class="badge badge-green">${esc(e.tool)}</span>`).join(" ") || "none"}</div>
          <div style="font-size:11.5px;"><strong>Removed (${diff.evidence_removed.length}):</strong> ${diff.evidence_removed.map((e) => `<span class="badge badge-red">${esc(e.tool)}</span>`).join(" ") || "none"}</div>
        </div>
      </div>
    </div>
  `;
}
