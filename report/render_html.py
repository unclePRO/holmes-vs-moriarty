#!/usr/bin/env python3
"""Render a diagnosis JSON (contracts/diagnosis.schema.json) as one standalone HTML page.

    python -m report.render_html report/samples/diagnosed.json --lineage lineage.json -o out.html
    python -m report.render_html diagnosis.json --bundle runtime/bundles/case1

No backend, no JavaScript, no external files: inline CSS and an inline SVG.
Everything that comes from the diagnosis is HTML-escaped, because quotes taken from logs
are untrusted data and could contain markup.
"""
from __future__ import annotations

import argparse
import html
import json
import sys
from pathlib import Path

STATUS_TEXT = {"diagnosed": "Diagnosed", "inconclusive": "Inconclusive", "false_alarm": "False alarm"}
CLASS_TEXT = {
    "direct_support": "direct support", "indirect_support": "indirect support",
    "direct_contradiction": "direct contradiction", "indirect_contradiction": "indirect contradiction",
    "ambiguous": "ambiguous",
}
NODE_W, NODE_H, GAP_X, GAP_Y, PAD = 140, 46, 40, 16, 10


def e(value) -> str:
    return html.escape(str(value), quote=True)


def num(value, default=0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def pct(value) -> int:
    return int(round(max(0.0, min(1.0, num(value))) * 100))


def ids(call_ids) -> str:
    return ", ".join(f"#{e(c)}" for c in (call_ids or [])) or "none"


# ---------------------------------------------------------------- dependency view

def node_states(diag: dict, lineage: dict | None):
    first = diag.get("first_affected_component", "")
    impact = diag.get("impact") or {}
    affected = set(impact.get("affected") or []) | set((diag.get("severity_justification") or {}).get("downstream") or [])
    unaffected = set(impact.get("unaffected") or [])
    return first, affected, unaffected


def layout(diag: dict, lineage: dict | None):
    """Return (nodes, edges): nodes = {id: (level, row, type)}, edges = [(a, b, kind)]."""
    first, affected, unaffected = node_states(diag, lineage)
    if lineage and lineage.get("components"):
        comps = [(c.get("id", ""), c.get("type", "")) for c in lineage["components"] if c.get("id")]
        edges = [(x["from"], x["to"], x.get("type", "data")) for x in lineage.get("edges", [])
                 if x.get("from") and x.get("to")]
        known = {c for c, _ in comps}
        for a, b, _ in edges:
            for n in (a, b):
                if n not in known:
                    comps.append((n, ""))
                    known.add(n)
        if first and first not in known:
            comps.append((first, ""))
        level = {c: 0 for c, _ in comps}
        for _ in range(len(comps)):
            changed = False
            for a, b, _ in edges:
                if level[b] < level[a] + 1 and level[a] + 1 < len(comps):
                    level[b] = level[a] + 1
                    changed = True
            if not changed:
                break
        rows, nodes = {}, {}
        for c, t in comps:
            r = rows.get(level[c], 0)
            rows[level[c]] = r + 1
            nodes[c] = (level[c], r, t)
        return nodes, edges
    # No lineage: three columns, no arrows (the order between components is not known).
    groups = [[first] if first else [], sorted(affected - {first}), sorted(unaffected - affected - {first})]
    nodes = {}
    for lvl, group in enumerate(groups):
        for r, c in enumerate(group):
            nodes[c] = (lvl, r, "")
    return nodes, []


def dependency_svg(diag: dict, lineage: dict | None) -> str:
    nodes, edges = layout(diag, lineage)
    if not nodes:
        return "<p class='muted'>No component information in this diagnosis.</p>"
    first, affected, unaffected = node_states(diag, lineage)
    # components downstream of the first affected one that the diagnosis did not confirm
    reach, stack = set(), [first]
    while stack:
        cur = stack.pop()
        for a, b, _ in edges:
            if a == cur and b not in reach:
                reach.add(b)
                stack.append(b)

    def state(n):
        if n == first:
            return "first", "first affected"
        if n in affected:
            return "affected", "affected"
        if n in unaffected:
            return "ok", "unaffected"
        if n in reach:
            return "possible", "possible impact, not confirmed"
        return "unknown", "not assessed"

    cols = max(v[0] for v in nodes.values()) + 1
    rows = max(v[1] for v in nodes.values()) + 1
    width = PAD * 2 + cols * NODE_W + (cols - 1) * GAP_X
    height = PAD * 2 + rows * NODE_H + (rows - 1) * GAP_Y
    pos = {n: (PAD + lvl * (NODE_W + GAP_X), PAD + r * (NODE_H + GAP_Y)) for n, (lvl, r, _) in nodes.items()}

    out = [f"<svg viewBox='0 0 {width} {height}' role='img' aria-label='Dependency view' "
           f"style='width:{width}px;height:{height}px;max-width:none'>",
           "<defs><marker id='arr' viewBox='0 0 8 8' refX='7' refY='4' markerWidth='7' markerHeight='7' "
           "orient='auto'><path d='M0,0 L8,4 L0,8 z' fill='#6b7280'/></marker></defs>"]
    for a, b, kind in edges:
        if a not in pos or b not in pos:
            continue
        x1, y1 = pos[a][0] + NODE_W, pos[a][1] + NODE_H / 2
        x2, y2 = pos[b][0], pos[b][1] + NODE_H / 2
        mid = (x1 + x2) / 2
        dash = " stroke-dasharray='5 4'" if kind == "service" else ""
        out.append(f"<path d='M{x1},{y1} C{mid},{y1} {mid},{y2} {x2},{y2}' fill='none' stroke='#6b7280' "
                   f"stroke-width='1.5'{dash} marker-end='url(#arr)'/>")
    for n, (lvl, r, typ) in nodes.items():
        x, y = pos[n]
        cls, label = state(n)
        sub = f"{label} · {typ}" if typ and len(label) + len(typ) + 3 <= 26 else label
        shown = n if len(n) <= 19 else n[:18] + "…"
        out.append(f"<g class='node {cls}'><title>{e(n)}: {e(label)}</title>"
                   f"<rect x='{x}' y='{y}' width='{NODE_W}' height='{NODE_H}' rx='8'/>"
                   f"<text x='{x + 10}' y='{y + 19}' class='nid'>{e(shown)}</text>"
                   f"<text x='{x + 10}' y='{y + 36}' class='nlabel'>{e(sub)}</text></g>")
    out.append("</svg>")
    legend = ("<p class='legend'><span class='dot first'></span>first affected "
              "<span class='dot affected'></span>affected <span class='dot possible'></span>possible, not confirmed "
              "<span class='dot ok'></span>unaffected <span class='dot unknown'></span>not assessed "
              "· dashed line = service dependency</p>")
    note = "" if edges else "<p class='muted'>No dependency map was available, so no arrows are drawn.</p>"
    return "<div class='scroll'>" + "".join(out) + "</div>" + legend + note


# ---------------------------------------------------------------- sections

def badge(text, kind) -> str:
    return f"<span class='badge {e(kind)}'>{e(text)}</span>"


def bar(score) -> str:
    return f"<div class='bar'><div style='width:{pct(score)}%'></div></div>"


def banner(d: dict) -> str:
    status = d.get("status")
    if status == "false_alarm":
        return ("<div class='banner ok'><b>No real incident.</b> The system was checked and looks healthy. "
                "See the evidence of health below.</div>")
    if status == "inconclusive":
        miss = "".join(f"<li>{e(m)}</li>" for m in d.get("missing_evidence") or [])
        return ("<div class='banner warn'><b>Inconclusive.</b> The evidence does not support a single cause. "
                "Treat the leading hypotheses as leads, not findings."
                + (f"<br>Missing evidence:<ul>{miss}</ul>" if miss else "") + "</div>")
    return ""


def header(d: dict) -> str:
    conf = d.get("confidence") or {}
    level = conf.get("level", "low")
    kind = {"diagnosed": "bad", "inconclusive": "warn", "false_alarm": "ok"}.get(d.get("status"), "")
    alerts = ", ".join(e(a) for a in d.get("alert_group") or []) or "none"
    return (f"<header><h1>Incident {e(d.get('incident_id', '?'))}</h1><p class='chips'>"
            f"{badge(STATUS_TEXT.get(d.get('status'), d.get('status', '?')), kind)}"
            f"{badge('domain: ' + str(d.get('failure_domain', '?')), 'neutral')}"
            f"{badge('severity: ' + str(d.get('severity', '?')), 'sev-' + str(d.get('severity', 'none')))}"
            f"{badge('confidence: ' + str(level) + ' (' + str(pct(conf.get('score'))) + '%)', 'neutral')}"
            f"</p><p class='muted'>Alerts: {alerts}</p></header>")


def summary(d: dict) -> str:
    chain = "".join(f"<li>{e(s)}</li>" for s in d.get("causal_chain") or [])
    return ("<section><h2>Summary</h2><dl>"
            f"<dt>What happened</dt><dd>{e(d.get('symptom', ''))}</dd>"
            f"<dt>Why</dt><dd>{e(d.get('root_cause', ''))}</dd>"
            f"<dt>First affected component</dt><dd>{e(d.get('first_affected_component', '') or 'unknown')}</dd></dl>"
            + (f"<h3>How it unfolded</h3><ol class='chain'>{chain}</ol>" if chain else "") + "</section>")


def hypotheses(d: dict) -> str:
    cards = []
    for h in d.get("hypotheses") or []:
        ev = "".join(
            f"<li><span class='cls {e(x.get('classification', ''))}'>"
            f"{e(CLASS_TEXT.get(x.get('classification'), x.get('classification', '')))}</span> "
            f"{e(x.get('observation', ''))} <span class='muted'>(calls {ids(x.get('call_ids'))})</span></li>"
            for x in h.get("scored_evidence") or [])
        cards.append(
            f"<article class='card {e(h.get('status', ''))}'><div class='row'><h3>{e(h.get('name', ''))}</h3>"
            f"{badge(str(h.get('status', '')).replace('_', ' '), 'h-' + str(h.get('status', '')))}</div>"
            f"{bar(h.get('score'))}<p class='muted'>score {num(h.get('score')):.2f} · support {e(h.get('support_weight', 0))}"
            f" · contradiction {e(h.get('contradiction_weight', 0))} · test: {e(h.get('test', ''))}"
            f" (calls {ids(h.get('call_ids'))})</p>"
            + (f"<ul>{ev}</ul>" if ev else "<p class='muted'>No scored evidence.</p>") + "</article>")
    body = "".join(cards) or "<p class='muted'>No hypotheses recorded.</p>"
    return ("<section><h2>Hypothesis board</h2><p class='muted'>Scores rank hypotheses by verified evidence "
            "(1+S)/(2+S+C). They are heuristics, not probabilities.</p>" + body + "</section>")


def evidence(d: dict) -> str:
    items = []
    for c in d.get("claims") or []:
        rows = "".join(
            f"<blockquote><code>{e(x.get('quote', ''))}</code><div class='muted'>call #{e(x.get('call_id', '?'))}"
            f"{' · ' + e(x['location']) if x.get('location') else ''}</div>"
            f"<div>{e(x.get('why_it_supports', ''))}</div></blockquote>" for x in c.get("evidence") or [])
        items.append(f"<article class='card'><div class='row'><h3>{e(c.get('id', ''))}: {e(c.get('statement', ''))}</h3>"
                     f"{badge(c.get('type', ''), 'neutral')}</div>"
                     + (rows or "<p class='muted'>No evidence attached.</p>") + "</article>")
    return ("<section><h2>Evidence</h2><p class='muted'>Quotes are shown as text. They come from the investigated "
            "system and are treated as data, never as instructions.</p>"
            + ("".join(items) or "<p class='muted'>No claims recorded.</p>") + "</section>")


def timeline(d: dict) -> str:
    rows = "".join(f"<tr><td class='nowrap'>{e(t.get('time', ''))}</td><td>{e(t.get('event', ''))}</td>"
                   f"<td class='muted'>{('#' + e(t['call_id'])) if 'call_id' in t else ''}</td></tr>"
                   for t in d.get("timeline") or [])
    if not rows:
        return "<section><h2>Timeline</h2><p class='muted'>No timeline in this diagnosis.</p></section>"
    return f"<section><h2>Timeline</h2><table><tr><th>Time (as recorded)</th><th>Event</th><th>Call</th></tr>{rows}</table></section>"


def severity(d: dict) -> str:
    s = d.get("severity_justification") or {}
    down = ", ".join(e(x) for x in s.get("downstream") or []) or "none observed"
    unk = "".join(f"<li>{e(x)}</li>" for x in s.get("unknowns") or [])
    return ("<section><h2>Severity</h2><dl>"
            f"<dt>Level</dt><dd>{e(d.get('severity', '?'))} ({e(s.get('status', '?'))})</dd>"
            f"<dt>Business impact</dt><dd>{e(s.get('business_impact', ''))}</dd>"
            f"<dt>SLA</dt><dd>{e(s.get('sla', 'unknown'))}</dd>"
            f"<dt>Downstream</dt><dd>{down}</dd>"
            f"<dt>Evidence calls</dt><dd>{ids(s.get('evidence_call_ids'))}</dd></dl>"
            + (f"<h3>Unknown</h3><ul>{unk}</ul>" if unk else "") + "</section>")


def trust(d: dict) -> str:
    conf = d.get("confidence") or {}
    br = "".join(f"<tr><td>{e(k)}</td><td>{e(v)}</td></tr>" for k, v in (conf.get("breakdown") or {}).items())
    ver = d.get("verifier") or {}
    flags = "".join(f"<li>{e(f.get('type', ''))} at {e(f.get('where', ''))}</li>" for f in d.get("flags") or [])
    loops = "".join(f"<li>{e(x.get('from', ''))} → {e(x.get('to', ''))}: {e(x.get('reason', ''))}</li>"
                    for x in d.get("loops") or [])
    return ("<section><h2>Confidence and checks</h2>"
            f"<p>Overall confidence {pct(conf.get('score'))}% ({e(conf.get('level', '?'))})</p>{bar(conf.get('score'))}"
            + (f"<table><tr><th>Component</th><th>Value</th></tr>{br}</table>" if br else "")
            + f"<p>Verifier: {e(ver.get('claims_checked', 0))} claims checked, {e(ver.get('dropped', 0))} dropped.</p>"
            + (f"<div class='banner warn'><b>Untrusted content flagged:</b><ul>{flags}</ul>"
               "It was treated as data and not followed.</div>" if flags else "")
            + (f"<h3>Investigation loops</h3><ul>{loops}</ul>" if loops else "") + "</section>")


def efficiency(d: dict) -> str:
    b = d.get("budget") or {}
    return ("<section><h2>Efficiency</h2><p class='stats'>"
            f"<span><b>{e(b.get('tool_calls', '?'))}</b> tool calls</span>"
            f"<span><b>{e(b.get('tokens', '?'))}</b> tokens</span>"
            f"<span><b>{e(b.get('seconds', '?'))}</b> seconds</span></p></section>")


def limitations(d: dict) -> str:
    miss = "".join(f"<li>{e(m)}</li>" for m in d.get("missing_evidence") or [])
    return ("<section><h2>Limitations</h2><ul>"
            "<li>The agent is read-only: it reports a diagnosis and changes nothing.</li>"
            "<li>Hypothesis scores and confidence are evidence-quality heuristics, not calibrated probabilities.</li>"
            "<li>Impact is limited to what the evidence and the dependency map show; possible impact is marked as such.</li></ul>"
            + (f"<h3>Missing evidence</h3><ul>{miss}</ul>" if miss else "") + "</section>")


CSS = """
:root{--bg:#f6f7f9;--card:#fff;--text:#1f2937;--muted:#6b7280;--line:#e5e7eb;--accent:#2563eb}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:15px/1.5 system-ui,-apple-system,Segoe UI,Roboto,sans-serif}
main{max-width:980px;margin:0 auto;padding:20px 16px 48px}h1{margin:0 0 6px;font-size:24px}h2{font-size:18px;margin:0 0 10px}h3{font-size:15px;margin:10px 0 6px}
section{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px 18px;margin:14px 0}header{padding:6px 0}
.muted{color:var(--muted);font-size:13px}.nowrap{white-space:nowrap}.chips{display:flex;flex-wrap:wrap;gap:6px;margin:8px 0}
.badge{display:inline-block;padding:2px 10px;border-radius:999px;font-size:12px;font-weight:600;background:#e5e7eb;color:#374151}
.badge.bad,.badge.sev-high,.badge.sev-critical,.badge.h-survived{background:#fee2e2;color:#991b1b}
.badge.warn,.badge.sev-medium,.badge.h-unresolved{background:#fef3c7;color:#92400e}
.badge.ok,.badge.sev-none,.badge.sev-low,.badge.h-ruled_out{background:#dcfce7;color:#166534}
.banner{border-radius:10px;padding:12px 14px;margin:14px 0}.banner.ok{background:#dcfce7;color:#14532d}.banner.warn{background:#fef3c7;color:#78350f}
.banner ul{margin:6px 0 0 18px;padding:0}dl{display:grid;grid-template-columns:190px 1fr;gap:6px 14px;margin:0}dt{color:var(--muted)}dd{margin:0}
.card{border:1px solid var(--line);border-radius:10px;padding:10px 14px;margin:10px 0}.card.ruled_out{opacity:.8}.row{display:flex;justify-content:space-between;gap:10px;align-items:center}
.row h3{margin:0}.bar{height:8px;background:var(--line);border-radius:6px;overflow:hidden;margin:6px 0}.bar div{height:100%;background:var(--accent)}
.cls{font-size:11px;font-weight:700;padding:1px 7px;border-radius:6px;background:#e5e7eb}.cls.direct_support,.cls.indirect_support{background:#dbeafe;color:#1e40af}
.cls.direct_contradiction,.cls.indirect_contradiction{background:#fee2e2;color:#991b1b}
blockquote{margin:8px 0;padding:6px 12px;border-left:3px solid var(--accent);background:#f9fafb}code{word-break:break-word;white-space:pre-wrap}
table{border-collapse:collapse;width:100%}th,td{text-align:left;padding:5px 8px;border-bottom:1px solid var(--line);vertical-align:top}
.chain li{margin:2px 0}.stats{display:flex;gap:28px;flex-wrap:wrap;margin:0}.stats b{font-size:22px;display:block}
.scroll{overflow-x:auto}.legend{font-size:12px;color:var(--muted)}.dot{display:inline-block;width:10px;height:10px;border-radius:3px;margin:0 4px 0 10px;border:1px solid #9ca3af}
.node rect{fill:#f3f4f6;stroke:#9ca3af;stroke-width:1.5}.node text{font:12px system-ui,sans-serif;fill:#1f2937}.node .nid{font-weight:700}.node .nlabel{fill:#4b5563;font-size:10px}
.first rect,.dot.first{fill:#fecaca;stroke:#dc2626;background:#fecaca}.affected rect,.dot.affected{fill:#fed7aa;stroke:#ea580c;background:#fed7aa}
.possible rect,.dot.possible{fill:#fef9c3;stroke:#ca8a04;stroke-dasharray:4 3;background:#fef9c3}.ok rect,.dot.ok{fill:#dcfce7;stroke:#16a34a;background:#dcfce7}.dot.unknown{background:#f3f4f6}
@media print{body{background:#fff}section{break-inside:avoid}}
@media (max-width:560px){dl{grid-template-columns:1fr}}
"""


def render(diag: dict, lineage: dict | None = None) -> str:
    parts = [header(diag), banner(diag), summary(diag),
             "<section><h2>Dependency view</h2>" + dependency_svg(diag, lineage) + "</section>",
             hypotheses(diag), evidence(diag), timeline(diag), severity(diag), trust(diag),
             efficiency(diag), limitations(diag)]
    title = f"HOLMES report: incident {e(diag.get('incident_id', ''))}"
    return ("<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width,initial-scale=1'>"
            f"<title>{title}</title><style>{CSS}</style></head><body><main>" + "".join(parts) + "</main></body></html>")


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Render a HOLMES diagnosis JSON as a standalone HTML report")
    p.add_argument("diagnosis")
    p.add_argument("-o", "--out", help="output file (default: next to the input, .html)")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--lineage", help="lineage.json for the dependency view")
    g.add_argument("--bundle", help="bundle folder; its lineage.json is used")
    a = p.parse_args(argv)
    diag = json.loads(Path(a.diagnosis).read_text(encoding="utf-8"))
    lin_path = Path(a.lineage) if a.lineage else (Path(a.bundle) / "lineage.json" if a.bundle else None)
    lineage = json.loads(lin_path.read_text(encoding="utf-8")) if lin_path and lin_path.exists() else None
    out = Path(a.out) if a.out else Path(a.diagnosis).with_suffix(".html")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(diag, lineage), encoding="utf-8")
    print(f"Report written to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
