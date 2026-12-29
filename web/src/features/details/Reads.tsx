import { useEffect, useRef, useState } from "react";
import { Button, Code, Panel, Status } from "@shared/ui";
import { plainName, type Studio } from "./studio";
import { READS, target, type Trace } from "./data";

const KIND: Record<string, string> = { logs: "Logs", code_diff: "Code changes", config: "Settings", schema: "Agreed columns", metrics_runs: "Earlier runs and measurements", data_observations: "Data", lineage: "System map", past_incidents: "Past incidents", alerts: "Alerts", listing: "List of files", other: "Other" };

function Copy({ text }: { text: string }) {
  const [done, setDone] = useState("");
  return <div><Button className="little" onClick={() => navigator.clipboard.writeText(text).then(() => setDone("Copied"), () => setDone("Copying is blocked here"))}>{done || "Copy with its source"}</Button></div>;
}

/** Everything HOLMES read, with search. `part` is the box chosen on the system map, `step` the read that a quote comes from. */
export function Reads({ trace, view, part, onPart, step }: { trace: Trace; view: Studio | null; part: string | null; onPart: (part: string | null) => void; step: { call: number } | null }) {
  const [typed, setTyped] = useState(""), [kind, setKind] = useState(""), list = useRef<HTMLOListElement>(null);
  const due = useRef<number | null>(null);
  useEffect(() => { if (step) { due.current = step.call; setTyped(""); setKind(""); } }, [step]);
  useEffect(() => { // Waits until the filters are gone, so the step is on the page.
    if (due.current === null || typed || kind || part) return;
    const row = list.current?.querySelector<HTMLDetailsElement>(`[data-call="${due.current}"]`);
    due.current = null;
    if (row) { row.open = true; row.scrollIntoView({ block: "center" }); row.querySelector("summary")?.focus({ preventScroll: true }); }
  });
  const calls = trace.tool_calls ?? [], reasons = new Map((trace.investigation?.steps ?? []).map(step => [step.call_id, step.reason])), facts = new Map((view?.evidence ?? []).map(item => [item.call_id, item]));
  if (!calls.length) return null;
  const words = typed.toLowerCase().split(/\s+/).filter(Boolean), count = new Map<string, number>();
  for (const item of view?.evidence ?? []) count.set(item.category, (count.get(item.category) ?? 0) + 1);
  const shown = calls.map((call, index) => ({ call, index })).filter(({ call }) => {
    const fact = facts.get(call.call_id), text = `${READS[call.tool] ?? call.tool} ${target(call.args)} ${String(call.args?.query ?? "")} ${reasons.get(call.call_id) ?? ""} ${call.output ?? ""}`.toLowerCase();
    return words.every(word => text.includes(word)) && (!kind || fact?.category === kind) && (!part || fact?.component_ids.includes(part));
  });
  const narrowed = Boolean(typed || kind || part);
  return (
    <Panel title={`Everything HOLMES read (${calls.length} steps)`}>
      <p className="soft">Open a step to see exactly what HOLMES saw. Passwords and keys are hidden.</p>
      <div className="row">
        <label className="field">Search<input type="search" value={typed} maxLength={100} onChange={event => setTyped(event.target.value)} /></label>
        {count.size > 1 && <label className="field">Kind<select value={kind} onChange={event => setKind(event.target.value)}><option value="">All</option>{[...count].map(([key, number]) => <option key={key} value={key}>{KIND[key] ?? key} ({number})</option>)}</select></label>}
      </div>
      {narrowed && <div className="row"><span role="status">{shown.length} of {calls.length} steps{part && ` that mention ${plainName(part)}`}</span><Button className="little" onClick={() => { setTyped(""); setKind(""); onPart(null); }}>Show all</Button></div>}
      <ol className="reads plain" ref={list}>{shown.map(({ call, index }) => (
        <li key={call.call_id}><details data-call={call.call_id}><summary><span className="number">{index + 1}</span><span><strong>{READS[call.tool] ?? call.tool}</strong> <span className="wrap">{target(call.args)}</span>{reasons.get(call.call_id) && <span className="soft why">{reasons.get(call.call_id)}</span>}</span>
          {!call.ok && <Status label={{ text: "Not available", tone: "wait" }} />}{facts.get(call.call_id)?.truncated && <span className="soft small">Shortened</span>}{call.output?.includes("[QUARANTINED]") && <Status label={{ text: "Trick blocked here", tone: "bad" }} />}</summary>
          {call.tool === "run_sql" && typeof call.args?.query === "string" && <Code label="Query" text={call.args.query} />}<Code label="What HOLMES saw" text={call.output || "Nothing"} />
          <Copy text={`Step ${index + 1}, ${READS[call.tool] ?? call.tool} ${target(call.args)}\n${call.output ?? ""}`} /></details></li>
      ))}</ol>
    </Panel>
  );
}
