#!/usr/bin/env python3
"""Render an approval package as one standalone HTML page: no JavaScript, no external files, everything escaped.

    python -m report.render_approval package.json -o report.html
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from agent.approval.decisions import QUESTIONS, decision_chain_intact
from agent.approval.package import seal_status
from report.render_html import CSS, badge, dependency_svg, e, hypotheses, severity, timeline

STATE = {"proposed": ("Waiting for a decision", "warn"), "approved": ("Approved, not applied", "ok"), "rejected": ("Rejected", "bad"),
         "needs_investigation": ("Sent back", "warn"), "not_applicable": ("No action needed", "ok")}
STATUS = {"diagnosed": "Diagnosed", "inconclusive": "Inconclusive", "false_alarm": "False alarm"}
RESULT = {"passed": "ok", "failed": "bad"}
EXTRA_CSS = """
.stamp{border:2px dashed #b45309;background:#fffbeb;color:#78350f;border-radius:10px;padding:10px 14px;margin:14px 0;font-weight:700;letter-spacing:.02em}
.message{border-radius:10px;padding:10px 14px;margin:14px 0;background:#dbeafe;color:#1e3a8a;font-weight:600}
.diff{background:#0f172a;color:#e2e8f0;border-radius:10px;padding:12px 0;overflow-x:auto;font:13px/1.55 ui-monospace,Menlo,Consolas,monospace;margin:8px 0}
.diff div{padding:0 14px;white-space:pre;width:max-content;min-width:100%}.diff .add{background:#14532d}.diff .del{background:#7f1d1d}.diff .at{color:#93c5fd}
form{display:grid;gap:10px;margin-top:12px}label{display:grid;gap:4px;font-size:13px;color:var(--muted)}
input,textarea,select{font:inherit;padding:8px 10px;border:1px solid #9ca3af;border-radius:8px;background:#fff;color:var(--text);width:100%}
.buttons{display:flex;flex-wrap:wrap;gap:8px}button{font:inherit;font-weight:600;padding:9px 16px;border-radius:8px;border:1px solid #9ca3af;background:#fff;cursor:pointer;color:var(--text)}
button.approve{background:#166534;border-color:#166534;color:#fff}button.reject{border-color:#991b1b;color:#991b1b}button[disabled]{opacity:.45;cursor:not-allowed}
:target{outline:3px solid #2563eb;outline-offset:3px}a{color:#1d4ed8}.hash{font:12px ui-monospace,Menlo,Consolas,monospace;word-break:break-all}
main section{min-width:0}td,dd,li{overflow-wrap:anywhere}td .badge{white-space:nowrap}
"""


def _list(items, empty="None recorded.") -> str:
    return "<ul>" + "".join(f"<li>{item}</li>" for item in items) + "</ul>" if items else f"<p class='muted'>{e(empty)}</p>"


def _form(package, token) -> str:
    state, actionable = package["approval"]["state"], package["proposal"]["actionable"]
    if token is None or state in ("approved", "rejected", "not_applicable"):
        return ""
    blocked = "" if actionable and state == "proposed" else " disabled"
    options = "".join(f"<option value='{e(name)}'>{e(name.replace('_', ' '))}</option>" for name in QUESTIONS)
    return ("<form method='post' action='/decide' autocomplete='off'>"
            f"<input type='hidden' name='token' value='{e(token)}'><input type='hidden' name='seen' value='{e(package['seal']['package_sha256'])}'>"
            "<label>Your name (recorded, not verified)<input name='reviewer' required maxlength='120'></label>"
            "<label>Comment<textarea name='comment' rows='2' maxlength='4000'></textarea></label>"
            f"<label>If you send it back, what should be checked again?<select name='question_type'>{options}</select></label>"
            f"<div class='buttons'><button class='approve' name='decision' value='approve'{blocked}>Approve</button>"
            "<button class='reject' name='decision' value='reject'>Reject</button>"
            "<button name='decision' value='send_back'>Send back</button></div>"
            "<p class='muted'>Approving records your decision. HOLMES does not apply the change.</p></form>")


def _seal_badges(package, seal) -> str:
    seal = seal or seal_status(package)
    if not seal["package"] or seal["bundle"] is False:
        what = "package edited" if not seal["package"] else "bundle changed"
        return badge(f"seal: STALE ({what})", "bad")
    return badge("seal: VALID" if seal["bundle"] else "seal: VALID (bundle not re-checked)", "ok" if seal["bundle"] else "neutral")


def _top(package, seal, token) -> str:
    diagnosis, proposal = package["diagnosis"], package["proposal"]
    state, kind = STATE.get(package["approval"]["state"], (package["approval"]["state"], "warn"))
    trust, fix = diagnosis.get("confidence") or {}, proposal["remediation_confidence"]
    chips = [badge(state, kind), badge(STATUS.get(diagnosis.get("status"), "?"), "neutral"),
             badge(f"severity: {diagnosis.get('severity', '?')}", f"sev-{diagnosis.get('severity', 'none')}"),
             badge(f"diagnosis confidence: {trust.get('level', '?')}", "neutral")]
    if proposal["action_type"] not in ("none", "investigate"):
        chips += [badge(f"fix confidence: {fix['level']}", "neutral"),
                  badge(f"fix proof: {proposal['fix_proof']['result'].replace('_', ' ')} (local bundle only)", RESULT.get(proposal["fix_proof"]["result"], "warn")),
                  badge(f"patch applies: {proposal['patch_applies'].replace('_', ' ')}", RESULT.get(proposal["patch_applies"], "neutral"))]
    why = ""
    if proposal["gate"]["reasons"] and not proposal["actionable"] and package["approval"]["state"] != "not_applicable":
        why = "<div class='banner warn'><b>This cannot be approved.</b>" + _list([e(item) for item in proposal["gate"]["reasons"]])
        why += ("<b>What would help:</b>" + _list([e(item) for item in proposal["gate"]["next_evidence"]]) if proposal["gate"]["next_evidence"] else "") + "</div>"
    error = package["approval"].get("error")
    return (f"<header><h1>Incident {e(diagnosis.get('incident_id', '?'))}, revision {e(package['revision'])}</h1>"
            f"<p class='chips'>{''.join(chips)}{_seal_badges(package, seal)}</p></header>"
            + (f"<div class='banner warn'>{e(error)}</div>" if error else "")
            + "<section><h2>Decision</h2><dl>"
            f"<dt>What broke</dt><dd>{e(diagnosis.get('symptom', ''))}</dd><dt>Why</dt><dd>{e(diagnosis.get('root_cause', ''))}</dd>"
            f"<dt>Proposed action</dt><dd><b>{e(proposal['action_type'].replace('_', ' '))}</b>: {e(proposal['summary'])}</dd>"
            + (f"<dt>Expected result</dt><dd>{e(proposal['expected_impact'] or 'Not stated')}</dd>" if proposal["action_type"] not in ("none", "investigate") else "")
            + f"</dl>{why}{_form(package, token)}</section>")


def _change(proposal) -> str:
    if proposal["action_type"] in ("none", "investigate"):
        return ""
    target = proposal["target"] or {}
    place = "/".join(str(part) for part in (target.get("repository"), target.get("file")) if part)
    rows = []
    for row in (proposal["patch"] or "").splitlines():
        kind = "at" if row.startswith(("@@", "---", "+++")) else {"+": "add", "-": "del"}.get(row[:1], "")
        rows.append(f"<div class='{kind}'>{e(row) or ' '}</div>")
    return ("<section><h2>Change</h2><div class='stamp'>PROPOSED — NOT APPLIED</div>"
            f"<p>{e(proposal['rationale'])}</p>"
            + (f"<p>Where: <code>{e(place)}</code>" + (f", setting <code>{e(target['setting'])}</code>" if target.get("setting") else "") + "</p>" if place else "")
            + (f"<div class='diff' role='region' aria-label='Proposed diff' tabindex='0'>{''.join(rows)}</div>" if rows else "<p class='muted'>No patch. This is an action for a person.</p>")
            + "<h3>Before you act</h3>" + _list([e(item) for item in proposal["prerequisites"]]) + "</section>")


def _risk(package) -> str:
    proposal, ladder = package["proposal"], package["proposal"]["ladder"] or {}
    doubts = "<section id='objections'><h2>Reasons to doubt this</h2>" + _list([e(item) for item in package["objections"]]) + "</section>"
    if proposal["action_type"] in ("none", "investigate"):
        return doubts if package["objections"] else ""
    risks = "".join(f"<tr><td>{e(item['risk'])}</td><td>{e(item['level'])}</td><td>{e(item['mitigation'])}</td></tr>" for item in proposal["risks"])
    checks = "".join(f"<tr><td>{e(item['check'])}</td><td>{e(item['expected'])}</td></tr>" for item in proposal["validation"])
    others = [f"{e(item['action'])}: {e(item['why_not'])}" for item in proposal["alternatives"]]
    steps = "".join(f"<dt>{e(name.capitalize())}</dt><dd>{e(ladder[name])}</dd>" for name in ("contain", "correct", "prevent") if ladder.get(name))
    return (doubts + "<section><h2>Risk and proof</h2>"
            f"<p><b>Local check:</b> {e(proposal['fix_proof']['detail'] or 'None')}</p>"
            f"<p><b>Affected:</b> {e(', '.join(proposal['affected_components']) or 'not known')}</p>"
            + (f"<h3>Risks</h3><div class='scroll'><table><tr><th>Risk</th><th>Level</th><th>What reduces it</th></tr>{risks}</table></div>" if risks else "")
            + (f"<h3>Steps</h3><dl>{steps}</dl>" if steps else "")
            + (f"<h3>How to check it worked</h3><div class='scroll'><table><tr><th>Check</th><th>Expected</th></tr>{checks}</table></div>" if checks else "")
            + "<h3>How to undo it</h3>" + _list([e(item) for item in proposal["rollback"]])
            + (f"<h3>Other options</h3>{_list(others)}" if others else "") + "</section>")


def _evidence(package) -> str:
    links = package["verification"]["evidence_links"]
    claims = []
    for claim in package["diagnosis"].get("claims") or []:
        refs = " ".join(f"<a href='#ev{number}'>[{number}]</a>" for number, link in enumerate(links, 1) if link.get("used_by") == str(claim.get("id")))
        claims.append(f"{e(claim.get('statement', ''))} {refs or '<b>(no evidence)</b>'}")
    refs = " ".join(f"<a href='#ev{number}'>[{number}]</a>" for number, link in enumerate(links, 1) if link.get("used_by") == "proposal")
    if refs:
        claims.append(f"The proposed action uses {refs}")
    cards = "".join(
        f"<blockquote id='ev{number}'><b>[{number}]</b> <code>{e(link.get('quote', ''))}</code>"
        f"<div class='muted'>{e(link['location'] or 'unknown place')}{', line ' + e(link['line']) if link.get('line') else ''}"
        f" · {e(link['stage'])} call #{e(link['call_id'])} ({e(link['tool'] or 'no such call')})</div>"
        f"{badge('found in the tool output', 'ok') if link['verified'] else badge('NOT found in the tool output', 'bad')}</blockquote>"
        for number, link in enumerate(links, 1))
    return ("<section><h2>Why believe it</h2>" + _list(claims, "No claims recorded.") + "<h3>Evidence</h3>"
            "<p class='muted'>Quotes come from the investigated system. They are shown as text and never followed.</p>"
            + (cards or "<p class='muted'>No evidence cited.</p>") + "</section>")


def _checks(package) -> str:
    checks = package["verification"]
    names = {"evidence_ok": "Every quote is real and points to the right place", "safety_ok": "No secrets, planted instructions or destructive commands",
             "target_exists": "The thing to change exists", "gate_rechecked": "The fix gate was repeated and holds"}
    rows = "".join(f"<tr><td>{e(text)}</td><td>{badge('yes', 'ok') if checks[key] else badge('no', 'bad')}</td></tr>" for key, text in names.items()
                   if key == "evidence_ok" or package["proposal"]["action_type"] not in ("none", "investigate"))
    return (f"<section><h2>Checks</h2><table>{rows}</table>"
            + (f"<h3>Problems found</h3>{_list(['<code>' + e(item) + '</code>' for item in checks['issues']])}" if checks["issues"] else "") + "</section>")


def _history(package) -> str:
    loops = []
    for loop in package["loops"]:
        changes = "".join(f"<li>{e(item['field'].replace('_', ' '))}: {e(item['before'])} → {e(item['after'])}</li>" for item in loop.get("changes", []))
        loops.append(f"Revision {e(loop['revision'])}: {e(loop['reason'])}. Diagnosis <b>{e(loop['outcome'])}</b>, "
                     f"{len(loop['call_ids'])} new tool calls." + (f"<ul>{changes}</ul>" if changes else ""))
    rows = "".join(f"<tr><td class='nowrap'>{e(item['time'])}</td><td>{e(item['decision'].replace('_', ' '))}</td><td>{e(item['reviewer'])}</td>"
                   f"<td>{e(item['comment'])}</td></tr>" for item in package["approval"]["decisions"])
    broken = "" if decision_chain_intact(package) else "<div class='banner warn'><b>The decision history was edited.</b></div>"
    return ("<section><h2>History</h2>" + broken + (f"<h3>Second looks</h3>{_list(loops)}" if loops else "")
            + (f"<div class='scroll'><table><tr><th>Time (UTC)</th><th>Decision</th><th>Name</th><th>Comment</th></tr>{rows}</table></div>" if rows else "<p class='muted'>No decision yet.</p>")
            + "<p class='muted'>Names are recorded as typed. There is no login. Linked hashes show casual edits; they are not tamper-proof.</p>"
            f"<p class='hash'>package {e(package['seal'].get('package_sha256', ''))}<br>bundle {e(package['seal'].get('bundle_sha256', ''))}</p></section>")


def render(package: dict, *, lineage: dict | None = None, seal: dict | None = None, token: str | None = None, message: str = "") -> str:
    """seal comes from seal_status(package, bundle). A token adds the decision form, which only the local server handles."""
    diagnosis = package["diagnosis"]
    parts = [f"<div class='message' role='status'>{e(message)}</div>" if message else "", _top(package, seal, token), _change(package["proposal"]),
             _risk(package), _evidence(package), _checks(package),
             "<section><h2>Dependency view</h2>" + dependency_svg(diagnosis, lineage) + "</section>",
             hypotheses(diagnosis), timeline(diagnosis), severity(diagnosis), _history(package)]
    return ("<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
            f"<title>HOLMES review: incident {e(diagnosis.get('incident_id', ''))}</title><style>{CSS}{EXTRA_CSS}</style></head><body><main>"
            + "".join(parts) + "</main></body></html>")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Render an approval package as a standalone HTML page")
    parser.add_argument("package", type=Path)
    parser.add_argument("-o", "--out", type=Path)
    args = parser.parse_args(argv)
    out = args.out or args.package.with_suffix(".html")
    out.write_text(render(json.loads(args.package.read_text(encoding="utf-8"))), encoding="utf-8")
    print(f"Review page written to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
