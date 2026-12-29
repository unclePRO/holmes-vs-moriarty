import { useState, type ReactNode } from "react";
import { Button, Panel, Status } from "@shared/ui";
import { Flow, type Box, type Line } from "@shared/ui/Flow";
import { component, problem, type Tone } from "@shared/words";
import type { RunSummary } from "@shared/api/types";
import type { Diagnosis } from "./data";
import { plainName, type Studio } from "./studio";

const RESULT: Record<string, { text: string; tone: Tone }> = { survived: { text: "Yes, this is it", tone: "bad" }, ruled_out: { text: "Ruled out", tone: "good" }, unresolved: { text: "Can’t tell", tone: "wait" } };
const order = ["survived", "ruled_out", "unresolved"];
type Row = NonNullable<Diagnosis["hypotheses"]>[number];
const saw = (item: Row) => item.scored_evidence?.map(one => one.observation).filter(Boolean).join(" ") ?? "";

/** From the clue, to the suspect, to the answer, to the damage. Only what HOLMES recorded is connected. */
function Picture({ rows, run, view }: { rows: Row[]; run: RunSummary; view: Studio }) {
  const clues: Box[] = [], suspects: Box[] = [], lines: Line[] = [], found = run.diagnosis_status === "diagnosed", alarm = run.diagnosis_status === "false_alarm";
  rows.forEach((item, index) => {
    const clue = saw(item);
    suspects.push({ id: `s${index}`, title: problem(item.name), note: RESULT[item.status]?.text, tone: item.status === "survived" ? "bad" : item.status === "ruled_out" ? "good" : undefined, dashed: item.status === "unresolved" });
    clues.push({ id: `c${index}`, title: clue || "Nothing that settles it", faded: !clue });
    if (clue) lines.push({ from: `c${index}`, to: `s${index}`, tone: item.status === "survived" ? "bad" : "calm" });
    if (item.status === "survived") lines.push({ from: `s${index}`, to: "answer", tone: "bad" });
  });
  const missing = view.causal_graph.nodes.filter(node => node.kind === "missing_evidence");
  const answer: Box[] = [{ id: "answer", title: run.plain_cause ?? "Unknown", tone: found ? "bad" : alarm ? "good" : "wait" }], damage: Box[] = [];
  if (found && component(run.first_affected_component)) { answer.push({ id: "start", title: plainName(run.first_affected_component!), note: "It started here", tone: "bad" }); lines.push({ from: "answer", to: "start", tone: "bad" }); }
  if (found) for (const name of run.affected_components.filter(one => one !== run.first_affected_component)) { damage.push({ id: name, title: plainName(name), note: "Also affected", tone: "wait" }); lines.push({ from: "start", to: name, tone: "bad" }); }
  if (!found && !alarm) missing.forEach((node, index) => { damage.push({ id: `m${index}`, title: node.detail || node.label, dashed: true }); });
  const last = found ? "What it damaged" : "What is missing", columns = damage.length ? [clues, suspects, answer, damage] : [clues, suspects, answer];
  return <Flow label="From the clues to the answer" columns={columns} heads={["What HOLMES saw", "Suspect", "Answer", ...(damage.length ? [last] : [])]} lines={lines} height={92} wide={columns.length * 250} />;
}

export function Suspects({ data, run, view, open }: { data: Diagnosis; run: RunSummary; view: Studio | null; open: (call: number | undefined) => ReactNode }) {
  const [picture, setPicture] = useState(false);
  const rows = (data.hypotheses ?? []).filter(item => item.name !== "other").sort((a, b) => order.indexOf(a.status) - order.indexOf(b.status));
  if (!rows.length) return null;
  const facts = new Map((view?.hypotheses ?? []).map(item => [item.name, item]));
  return (
    <Panel title="What HOLMES suspected">
      <div className="row spread"><p className="soft">Like a detective, HOLMES starts with several suspects and tries to rule each one out.</p>{view && <Button onClick={() => setPicture(!picture)}>{picture ? "Show as a table" : "Show as a picture"}</Button>}</div>
      {picture && view ? <Picture rows={rows} run={run} view={view} /> : (
        <div className="scroll"><table className="table bare">
          <thead><tr><th>Suspect</th><th>Result</th><th>How it checked</th><th>What it saw</th>{view && <th>Score</th>}</tr></thead>
          <tbody>{rows.map(item => { const fact = facts.get(item.name); return <tr key={item.name}><td><strong>{problem(item.name)}</strong></td><td><Status label={RESULT[item.status] ?? { text: item.status, tone: "calm" }} /></td><td>{item.test}</td><td className="wrap">{saw(item) || <span className="soft">Nothing that settles it</span>}{open(fact?.scored_evidence[0]?.call_ids[0])}</td>{view && <td>{fact?.recorded_score == null ? <span className="soft">Not saved</span> : <><strong>{fact.recorded_score.toFixed(2)}</strong><div className="soft small">{fact.support_weight} for, {fact.contradiction_weight} against</div></>}</td>}</tr>; })}</tbody>
        </table>{view && <p className="soft small">The score ranks the suspects from 0 to 1. It is not a chance in percent.</p>}</div>
      )}
    </Panel>
  );
}
