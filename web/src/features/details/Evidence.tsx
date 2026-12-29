import { useRef, useState } from "react";
import { useCase } from "@shared/case";
import { Button, Code, Facts, Notice, Panel, Status } from "@shared/ui";
import { component, problem, SEVERITY } from "@shared/words";
import { Compare } from "./Compare";
import { modeText, useDiagnosis, useTrace, words } from "./data";
import { Gate, List } from "./Gate";
import { Reads } from "./Reads";
import { SeenBefore } from "./SeenBefore";
import { Story } from "./Story";
import { plainName, useStudio } from "./studio";
import { Suspects } from "./Suspects";
import { WhereItBroke } from "./WhereItBroke";

const SURE: Record<string, string> = { high: "High. Several pieces of evidence agree.", medium: "Medium. The evidence fits, but some of it is missing.", low: "Low. Treat this as a first guess." };

export function Evidence() {
  const { run } = useCase(), loaded = useDiagnosis(run), trace = useTrace(run), studio = useStudio(run), view = studio.data;
  const [part, setPart] = useState<string | null>(null), [step, setStep] = useState<{ call: number } | null>(null), reads = useRef<HTMLDivElement>(null);
  return (
    <Gate run={run} loaded={loaded}>{data => {
      const why = data.severity_justification, unknown = [...(data.missing_evidence ?? []).map(words), ...(why?.unknowns ?? [])].filter(Boolean), level = run!.severity && run!.severity !== "none" ? SEVERITY[run!.severity] : null;
      const place = (quote?: string) => loaded.links.find(link => link.quote === quote), versions = view?.review.available_revisions ?? [];
      const reasons = new Map((trace.data?.investigation?.steps ?? []).map(step => [step.call_id, step.reason]));
      const numbers = new Map((trace.data?.tool_calls ?? []).map((call, index) => [call.call_id, index + 1])), names = (list?: string[]) => list?.map(plainName).join(", ");
      const open = (call: number | undefined) => { const number = numbers.get(call ?? -1); return number ? <Button className="little" onClick={() => { setPart(null); setStep({ call: call! }); }}>See step {number}</Button> : null; };
      return (
        <>
          <section className="lead"><p className="answer strong">{run!.plain_cause}</p><p className="soft">This page shows how HOLMES got there, step by step. {modeText(run!.mode)}</p></section>
          {studio.error && !view && <Notice tone="wait"><div className="row spread"><span>{studio.error.code === "not_found" ? "The map is missing because an older version of the app is still running. Close every terminal that runs it with Ctrl+C, then start it again with python scripts/app.py." : `The map could not be loaded. ${studio.error.message}`}</span><Button onClick={studio.reload}>Try again</Button></div></Notice>}
          {view && <WhereItBroke key={run!.run_id} view={view} reasons={reasons} answer={run!.plain_cause} onRead={name => { setPart(name); reads.current?.scrollIntoView({ block: "start" }); }} />}
          {versions.length > 1 && <Compare key={`${run!.run_id} ${versions.length}`} run={run!} versions={versions} />}
          <div className="split">
            <div className="stack loose">
              <Story data={data} view={view} />
              {(data.claims?.length ?? 0) > 0 && (
                <Panel title="The evidence">
                  <p className="soft">Each statement comes with the exact words HOLMES found. The app checks that every quote really exists.</p>
                  {data.claims!.map(claim => (
                    <div key={claim.id} className="claim"><p className="wrap"><strong>{claim.statement}</strong></p>
                      {(claim.evidence ?? []).filter(item => item.quote).map((item, index) => { const link = place(item.quote); return <div key={index}><Code label="Evidence" text={item.quote!} /><p className="soft small">{link?.location ? `From ${link.location}. ` : ""}{link ? link.verified ? "Checked: this quote is real." : "This quote could not be checked." : ""}</p>{open(item.call_id)}</div>; })}</div>
                  ))}
                </Panel>
              )}
            </div>
            <div className="stack loose">
              <Panel title="In short"><Facts items={[["Kind of problem", problem(run!.failure_domain)], ["It started at", component(run!.first_affected_component)], ["Also affected", run!.affected_components.filter(name => name !== run!.first_affected_component).map(component).join(", ") || "Nothing else"],
                ["How sure", SURE[data.confidence?.level ?? ""] ?? data.confidence?.level]]} /></Panel>
              <Panel title="How serious it is">{level && <div><Status label={level} /></div>}<p>{why?.business_impact ?? "HOLMES did not find any damage."}</p>{why?.sla && <p className="soft">{why.sla}</p>}
                {view && (view.impact.potential_downstream.length > 0 || view.impact.unaffected_verified.length > 0) && <Facts items={[["Could also break", names(view.impact.potential_downstream)], ["Checked, healthy", names(view.impact.unaffected_verified)]].filter(([, value]) => value) as [string, string][]} />}</Panel>
              {unknown.length > 0 && <Panel title="What HOLMES does not know"><List items={[...new Set(unknown)]} /></Panel>}
              <SeenBefore caseId={run!.case_id} />
            </div>
          </div>
          <Suspects data={data} run={run!} view={view} open={open} />
          <div ref={reads} className="anchor">{trace.data && <Reads trace={trace.data} view={view} part={part} onPart={setPart} step={step} />}</div>
        </>
      );
    }}</Gate>
  );
}
