import { useCase } from "@shared/case";
import { Code, Facts, Panel, Status } from "@shared/ui";
import { component, problem, SEVERITY, when, type Tone } from "@shared/words";
import { modeText, READS, target, useDiagnosis, useTrace, words, type Diagnosis } from "./data";
import { Gate, List } from "./Gate";

const RESULT: Record<string, { text: string; tone: Tone }> = { survived: { text: "Yes, this is it", tone: "bad" }, ruled_out: { text: "Ruled out", tone: "good" }, unresolved: { text: "Can’t tell", tone: "wait" } };
const SURE: Record<string, string> = { high: "High. Several pieces of evidence agree.", medium: "Medium. The evidence fits, but some of it is missing.", low: "Low. Treat this as a first guess." };
const order = ["survived", "ruled_out", "unresolved"];

function Suspects({ data }: { data: Diagnosis }) {
  const rows = (data.hypotheses ?? []).filter(item => item.name !== "other").sort((a, b) => order.indexOf(a.status) - order.indexOf(b.status));
  if (!rows.length) return null;
  return (
    <Panel title="What HOLMES suspected">
      <p className="soft">Like a detective, HOLMES starts with several suspects and tries to rule each one out.</p>
      <div className="scroll"><table className="table bare">
        <thead><tr><th>Suspect</th><th>Result</th><th>How it checked</th><th>What it saw</th></tr></thead>
        <tbody>{rows.map(item => <tr key={item.name}><td><strong>{problem(item.name)}</strong></td><td><Status label={RESULT[item.status] ?? { text: item.status, tone: "calm" }} /></td><td>{item.test}</td><td className="wrap">{item.scored_evidence?.map(one => one.observation).filter(Boolean).join(" ") || <span className="soft">Nothing that settles it</span>}</td></tr>)}</tbody>
      </table></div>
    </Panel>
  );
}

export function Evidence() {
  const { run } = useCase(), loaded = useDiagnosis(run), trace = useTrace(run);
  return (
    <Gate run={run} loaded={loaded}>{data => {
      const why = data.severity_justification, unknown = [...(data.missing_evidence ?? []).map(words), ...(why?.unknowns ?? [])].filter(Boolean), level = run!.severity && run!.severity !== "none" ? SEVERITY[run!.severity] : null;
      const reasons = new Map((trace.data?.investigation?.steps ?? []).map(step => [step.call_id, step.reason])), calls = trace.data?.tool_calls ?? [];
      const place = (quote?: string) => loaded.links.find(link => link.quote === quote);
      return (
        <>
          <section className="lead"><p className="answer strong">{run!.plain_cause}</p><p className="soft">This page shows how HOLMES got there, step by step. {modeText(run!.mode)}</p></section>
          <div className="split">
            <div className="stack loose">
              {(data.timeline?.length ?? 0) > 0 && <Panel title="What happened, in order"><ol className="timeline plain">{data.timeline!.map((row, index) => <li key={index}><time>{when(row.time ?? null)}</time><span className="wrap">{row.event}</span></li>)}</ol></Panel>}
              {(data.claims?.length ?? 0) > 0 && (
                <Panel title="The evidence">
                  <p className="soft">Each statement comes with the exact words HOLMES found. The app checks that every quote really exists.</p>
                  {data.claims!.map(claim => (
                    <div key={claim.id} className="claim"><p className="wrap"><strong>{claim.statement}</strong></p>
                      {(claim.evidence ?? []).filter(item => item.quote).map((item, index) => { const link = place(item.quote); return <div key={index}><Code label="Evidence" text={item.quote!} /><p className="soft small">{link?.location ? `From ${link.location}. ` : ""}{link ? link.verified ? "Checked: this quote is real." : "This quote could not be checked." : ""}</p></div>; })}</div>
                  ))}
                </Panel>
              )}
            </div>
            <div className="stack loose">
              <Panel title="In short"><Facts items={[["Kind of problem", problem(run!.failure_domain)], ["It started at", component(run!.first_affected_component)], ["Also affected", run!.affected_components.filter(name => name !== run!.first_affected_component).map(component).join(", ") || "Nothing else"],
                ["How sure", SURE[data.confidence?.level ?? ""] ?? data.confidence?.level]]} /></Panel>
              <Panel title="How serious it is">{level && <div><Status label={level} /></div>}<p>{why?.business_impact ?? "HOLMES did not find any damage."}</p>{why?.sla && <p className="soft">{why.sla}</p>}</Panel>
              {unknown.length > 0 && <Panel title="What HOLMES does not know"><List items={[...new Set(unknown)]} /></Panel>}
            </div>
          </div>
          <Suspects data={data} />
          {calls.length > 0 && (
            <Panel title={`Everything HOLMES read (${calls.length} steps)`}>
              <p className="soft">Open a step to see exactly what HOLMES saw. Passwords and keys are hidden.</p>
              <ol className="reads plain">{calls.map((call, index) => (
                <li key={call.call_id}><details><summary><span className="number">{index + 1}</span><span><strong>{READS[call.tool] ?? call.tool}</strong> <span className="wrap">{target(call.args)}</span>{reasons.get(call.call_id) && <span className="soft why">{reasons.get(call.call_id)}</span>}</span>
                  {!call.ok && <Status label={{ text: "Not available", tone: "wait" }} />}{call.output?.includes("[QUARANTINED]") && <Status label={{ text: "Trick blocked here", tone: "bad" }} />}</summary>
                  {call.tool === "run_sql" && typeof call.args?.query === "string" && <Code label="Query" text={call.args.query} />}<Code label="What HOLMES saw" text={call.output || "Nothing"} /></details></li>
              ))}</ol>
            </Panel>
          )}
        </>
      );
    }}</Gate>
  );
}
