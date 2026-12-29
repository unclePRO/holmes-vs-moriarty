import { useState } from "react";
import { ApiError, paths, request } from "@shared/api/client";
import type { RunSummary } from "@shared/api/types";
import { useCase } from "@shared/case";
import { Code, ErrorBox, Facts, LinkButton, Panel, Status } from "@shared/ui";
import { APPROVAL, problem, when } from "@shared/words";
import { DecisionForm } from "./DecisionForm";
import { usePackage } from "./data";
import { Gate, List } from "./Gate";

const DECIDED: Record<string, string> = { approve: "approved this", reject: "rejected this", send_back: "asked HOLMES to look again" };
const money = (value?: number | null) => (value === null || value === undefined ? "None" : value.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 }));
const plain = (text: string) => text.replace(" (local_bundle_only)", "").replace("this bundle", "this copy").replace(" (not_provable)", "").replace(/\b[a-z]+_[a-z]+\b/g, name => (problem(name) === "Unknown" ? name : problem(name).toLowerCase()));

export function Fix() {
  const { item, run, reload } = useCase(), loaded = usePackage(run);
  const [busy, setBusy] = useState(false), [failed, setFailed] = useState<ApiError | null>(null);
  if (run?.state === "completed" && !run.artifacts.includes("package")) return <div className="page"><Panel title="This run looked only for the cause"><p>Run it again from the Summary to get a suggested fix.</p></Panel></div>;
  return (
    <Gate run={run} loaded={loaded}>{data => {
      const fix = data.proposal, state = data.approval.state, proof = fix.fix_proof, open = (state === "proposed" && run!.diagnosis_status === "diagnosed") || (state === "needs_investigation" && Boolean(data.approval.error)), latest = run!.run_id === item.latest_run?.run_id;
      async function decide(decision: string, reviewer: string, question: string) {
        setBusy(true);
        setFailed(null);
        try { await request<RunSummary>(`${paths.run(run!.case_id, run!.run_id)}/decision`, { body: { decision, reviewer, question, seen: data.seal.package_sha256 } }); await reload(); }
        catch (error) { setFailed(error instanceof ApiError ? error : new ApiError(0, "unknown", "Something went wrong.")); await loaded.reload(); } finally { setBusy(false); }
      }
      const total = proof?.comparison, works = proof?.result === "passed", ladder = fix.ladder, label = APPROVAL[state as keyof typeof APPROVAL];
      return (
        <>
          <section className="lead"><p className="answer strong">{run!.plain_next}</p><div className="row">{label && <Status label={label} />}<span className="soft">HOLMES never changes anything itself. A person has to make the change.</span></div></section>
          <div className="split">
            <div className="stack loose">
              <Panel title="What HOLMES suggests"><p>{fix.summary}</p>{fix.target?.file && <Facts items={[["File to change", fix.target.file], ...(fix.target.setting ? [["Setting", fix.target.setting] as [string, string]] : [])]} />}
                {fix.patch && <><h3>The exact change</h3><p className="soft small">Red lines go out. Green lines come in.</p><Code label="Proposed change" text={fix.patch} diff /></>}</Panel>
              <Panel title={works ? "Does the fix work?" : "Can the fix be tested here?"}>
                {total && <div className="totals"><div><span className="soft">Now</span><strong className="was">{money(total.now)}</strong></div><div><span className="soft">With the fix</span><strong className="will">{money(total.after)}</strong></div></div>}
                <p>{works ? proof?.detail : "No. It depends on something outside this copy, so a person has to confirm it."}</p>{works && <p className="soft">Tested only on this copy, not on a real system.</p>}</Panel>
              {(fix.validation?.length ?? 0) > 0 && <Panel title="How to check that it worked"><ol className="dots">{fix.validation!.map(row => <li key={row.check}>{row.check}<div className="soft">You should see: {row.expected}</div></li>)}</ol></Panel>}
              {(fix.rollback?.length ?? 0) > 0 && <Panel title="How to undo it"><List items={fix.rollback!} /></Panel>}
            </div>
            <div className="stack loose">
              <Panel title="Your decision">
                {failed && <ErrorBox error={failed} />}{data.approval.error && <p>{data.approval.error}</p>}
                {data.revision > 1 && <p><strong>HOLMES looked again. This is version {data.revision}.</strong></p>}
                {!latest ? <p className="soft">This is an older run. Decide on the newest one.</p> : open ? <DecisionForm approve={run!.approval_state && fix.patch ? "Approve the fix" : "Agree"} canApprove={state === "proposed" && fix.actionable === true} busy={busy} onDecide={decide} />
                  : <p>{state === "approved" ? "You approved this. Nothing was changed yet." : state === "rejected" ? "This was rejected. Nothing was changed." : "There is nothing to decide here."}</p>}
                {data.approval.decisions.length > 0 && <ul className="plain stack tight">{data.approval.decisions.map((row, index) => <li key={index}>{row.reviewer} {DECIDED[row.decision] ?? row.decision}, <span className="soft">{when(row.time)}</span></li>)}</ul>}
                {item.attack && <div><LinkButton to={`/attack/${item.case_id}`}>Back to the attack</LinkButton></div>}
              </Panel>
              {(fix.risks?.length ?? 0) > 0 && <Panel title="What could go wrong"><ul className="dots">{fix.risks!.map(row => <li key={row.risk}>{row.risk}<div className="soft">{row.mitigation}</div></li>)}</ul></Panel>}
              {(data.objections?.length ?? 0) > 0 && <Panel title="Reasons to doubt it"><List items={data.objections!.map(plain)} /></Panel>}
              {ladder && (ladder.contain || ladder.correct || ladder.prevent) && <Panel title="Now, next and later">{[["Right now", ladder.contain], ["Then fix it", ladder.correct], ["So it never comes back", ladder.prevent]].filter(([, text]) => text).map(([title, text]) => <div key={title}><h3>{title}</h3><p className="wrap">{text}</p></div>)}</Panel>}
            </div>
          </div>
        </>
      );
    }}</Gate>
  );
}
