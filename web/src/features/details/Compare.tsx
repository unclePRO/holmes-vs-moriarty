import { useState } from "react";
import { ErrorBox, Loading, Panel } from "@shared/ui";
import type { RunSummary } from "@shared/api/types";
import { component, DIAGNOSIS, problem, SEVERITY } from "@shared/words";
import { QUESTIONS } from "./DecisionForm";
import { useFixChanges } from "./data";
import { plainName, reading, useComparison } from "./studio";

const FIELD: Record<string, string> = { status: "Result", failure_domain: "Kind of problem", severity: "How serious", first_affected_component: "It started at", root_cause: "Cause", symptom: "What was reported", is_real_incident: "A real problem",
  "confidence.level": "How sure", "confidence.score": "Strength of the evidence, from 0 to 1", "verifier.claims_checked": "Statements checked", "verifier.dropped": "Statements removed" };
function show(field: string, value: unknown): string {
  if (value === null || value === undefined || value === "") return "Nothing";
  if (typeof value === "boolean") return value ? "Yes" : "No";
  const text = String(value), known: Record<string, { text: string } | undefined> = field === "status" ? DIAGNOSIS : field === "severity" ? SEVERITY : {};
  return known[text]?.text ?? (field === "failure_domain" ? problem(text) : field === "first_affected_component" ? component(text) ?? "Unknown" : field === "confidence.level" ? plainName(text) : text);
}

const PART: Record<string, string> = { action_type: "kind of fix", summary: "description", target: "file to change", patch: "exact change", patch_applies: "check that it fits", prerequisites: "things to do first", fix_proof: "test of the fix", gate: "reasons not to approve", alternatives: "other options", rollback: "way to undo it" };
/** Every version is kept. This shows what another look changed. */
export function Compare({ run, versions }: { run: RunSummary; versions: number[] }) {
  const [from, setFrom] = useState(versions[0]), [to, setTo] = useState(versions.at(-1)!), { data, error, reload } = useComparison(run, from, to), fix = useFixChanges(run, from, to).data;
  const pick = (label: string, value: number, change: (next: number) => void, allowed: number[]) => <label className="field">{label}<select value={value} onChange={event => change(Number(event.target.value))}>{allowed.map(one => <option key={one} value={one}>Version {one}</option>)}</select></label>;
  const asked = [...new Set(data?.review_questions.map(one => QUESTIONS[one.question_type ?? ""]).filter(Boolean))], added = data?.evidence_added ?? [], removed = data?.evidence_removed ?? [];
  return (
    <Panel title="What changed after you asked again">
      {versions.length > 2 && <div className="row">{pick("From", from, setFrom, versions.filter(one => one < to))}{pick("To", to, setTo, versions.filter(one => one > from))}</div>}
      {!data ? error ? <ErrorBox error={error} retry={reload} /> : <Loading /> : (
        <>
          <p>{asked.length > 0 && `You asked HOLMES to check: ${asked.join(", ").toLowerCase()}. `}<strong>{data.diagnosis_changes.length ? "This changed:" : "HOLMES looked again and its answer stayed the same."}</strong></p>
          {data.diagnosis_changes.length > 0 && <div className="scroll"><table className="table bare"><thead><tr><th>What</th><th>Before</th><th>After</th></tr></thead>
            <tbody>{data.diagnosis_changes.map(row => <tr key={row.field}><td><strong>{FIELD[row.field] ?? row.field}</strong></td><td className="wrap">{show(row.field, row.before)}</td><td className="wrap">{show(row.field, row.after)}</td></tr>)}</tbody></table></div>}
          {added.length > 0 && <div><p>It also read {added.length === 1 ? "one new thing" : `${added.length} new things`}:</p><ul className="dots">{added.map(one => <li key={one.call_id} className="wrap">{reading(one.tool)}{one.locator !== one.tool && `: ${one.locator}`}</li>)}</ul></div>}
          {removed.length > 0 && <div><p>It no longer uses:</p><ul className="dots">{removed.map(one => <li key={one.call_id} className="wrap">{reading(one.tool)}{one.locator !== one.tool && `: ${one.locator}`}</li>)}</ul></div>}
          {fix && <p>{Object.keys(fix.proposal_changes).length ? `The suggested fix changed too: ${Object.keys(fix.proposal_changes).map(name => PART[name] ?? name).join(", ")}.` : "The suggested fix stayed the same."}</p>}
          {data.unchanged_findings.length > 0 && data.diagnosis_changes.length > 0 && <p className="soft">Not changed: {data.unchanged_findings.map(row => (FIELD[row.field] ?? row.field).toLowerCase()).join(", ")}.</p>}
        </>
      )}
    </Panel>
  );
}
