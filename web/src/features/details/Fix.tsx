import { useState } from "react";
import { ApiError, paths, request } from "@shared/api/client";
import type { RunSummary } from "@shared/api/types";
import { useCase } from "@shared/case";
import { Button, Code, ErrorBox, Facts, LinkButton, Panel, Status } from "@shared/ui";
import { APPROVAL, problem, when, type Tone } from "@shared/words";
import { DecisionForm, REVIEWER } from "./DecisionForm";
import { FIXCHECK, option, TEST, WATCH } from "./advice";
import { useFixExtras, usePackage, type FixCheck } from "./data";
import { Gate, List } from "./Gate";

const DECIDED: Record<string, string> = { approve: "Approved", reject: "Rejected", send_back: "Sent back for another look" };
const money = (value?: number | null) => (value === null || value === undefined ? "None" : value.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 }));
const plain = (text: string) => text.replace(" (local_bundle_only)", "").replace("this bundle", "this copy").replace(" (not_provable)", "").replace(/\b[a-z]+_[a-z]+\b/g, name => (problem(name) === "Unknown" ? name : problem(name).toLowerCase()));

const CHECKED: Record<string, { text: string; tone: Tone }> = { pass: { text: "Passed", tone: "good" }, fail: { text: "Failed", tone: "bad" }, unknown: { text: "Cannot be tested here", tone: "calm" }, not_applicable: { text: "Not needed", tone: "calm" } };

/** Checks the fix again on request. It only reads: nothing is run or applied. */
function CheckAgain({ run, proposal, revision }: { run: RunSummary; proposal: string; revision: number }) {
  const [result, setResult] = useState<FixCheck | null>(null), [busy, setBusy] = useState(false), [failed, setFailed] = useState<ApiError | null>(null);
  async function check() {
    setBusy(true); setFailed(null);
    try { setResult(await request<FixCheck>(`${paths.run(run.case_id, run.run_id)}/simulate`, { body: { proposal_id: proposal, revision } })); } catch (error) { setFailed(error instanceof ApiError ? error : new ApiError(0, "unknown", "Something went wrong.")); } finally { setBusy(false); }
  }
  return (
    <>
      {failed && <ErrorBox error={failed} />}
      {result && <><ul className="safety plain" aria-live="polite">{result.checks.filter(row => row.kind !== "synthetic_fixture" || row.status !== "unknown").map(row => <li key={row.kind}><span>{FIXCHECK[row.kind] ?? row.kind}</span><Status label={CHECKED[row.status] ?? { text: row.status, tone: "calm" }} /></li>)}</ul><p className="soft small">Fingerprints checked at {when(result.created_at)}. The other results come from the investigation.</p></>}
      <div><Button className="little" disabled={busy} onClick={check}>{busy ? "Checking…" : result ? "Check once more" : "Check the fix again"}</Button></div>
    </>
  );
}

export function Fix() {
  const { item, run, reload } = useCase(), loaded = usePackage(run), more = useFixExtras(run).data;
  const [busy, setBusy] = useState(false), [failed, setFailed] = useState<ApiError | null>(null);
  if (run?.state === "completed" && !run.artifacts.includes("package")) return <div className="page"><Panel title="This run looked only for the cause"><p>Run it again from the Summary to get a suggested fix.</p></Panel></div>;
  return (
    <Gate run={run} loaded={loaded}>{data => {
      const fix = data.proposal, state = data.approval.state, proof = fix.fix_proof, open = (state === "proposed" && run!.diagnosis_status === "diagnosed") || (state === "needs_investigation" && Boolean(data.approval.error)), latest = run!.run_id === item.latest_run?.run_id;
      async function decide(decision: string, question: string, comment = "") {
        setBusy(true);
        setFailed(null);
        try { await request<RunSummary>(`${paths.run(run!.case_id, run!.run_id)}/decision`, { body: { decision, reviewer: REVIEWER, comment, question, seen: data.seal.package_sha256 } }); await reload(); }
        catch (error) { setFailed(error instanceof ApiError ? error : new ApiError(0, "unknown", "Something went wrong.")); await loaded.reload(); } finally { setBusy(false); }
      }
      const total = proof?.comparison, works = proof?.result === "passed", ladder = fix.ladder, kind = run!.failure_domain ?? "", options = run!.diagnosis_status === "diagnosed" ? (more?.alternatives ?? []).map(row => option(row.action_category, kind)).filter(row => row !== undefined) : [], label = APPROVAL[state as keyof typeof APPROVAL];
      return (
        <>
          <section className="lead"><p className="answer strong">{run!.plain_next}</p><div className="row">{label && <Status label={label} />}<span className="soft">HOLMES never changes anything itself. A person has to make the change.</span></div></section>
          <div className="split">
            <div className="stack loose">
              <Panel title="What HOLMES suggests"><p>{fix.summary}</p>{fix.target?.file && <Facts items={[["File to change", fix.target.file], ...(fix.target.setting ? [["Setting", fix.target.setting] as [string, string]] : [])]} />}
                {fix.patch && <><h3>The exact change</h3><p className="soft small">Red lines go out. Green lines come in.</p><Code label="Proposed change" text={fix.patch} diff /></>}</Panel>
              <Panel title={works ? "Does the fix work?" : "Can the fix be tested here?"}>
                {total && <div className="totals"><div><span className="soft">Now</span><strong className="was">{money(total.now)}</strong></div><div><span className="soft">With the fix</span><strong className="will">{money(total.after)}</strong></div></div>}
                <p>{works ? proof?.detail : "No. It depends on something outside this copy, so a person has to confirm it."}</p>{works && <p className="soft">Tested only on this copy, not on a real system.</p>}{more && run!.diagnosis_status === "diagnosed" && <CheckAgain key={data.seal.package_sha256} run={run!} proposal={more.proposal_id} revision={more.revision} />}</Panel>
              {(fix.validation?.length ?? 0) > 0 && <Panel title="How to check that it worked"><ol className="dots">{fix.validation!.map(row => <li key={row.check}>{row.check}<div className="soft">You should see: {row.expected}</div></li>)}</ol></Panel>}
              {(fix.rollback?.length ?? 0) > 0 && <Panel title="How to undo it"><List items={fix.rollback!} /></Panel>}
            </div>
            <div className="stack loose">
              <Panel title="Your decision">
                {failed && <ErrorBox error={failed} />}{data.approval.error && <p>{data.approval.error}</p>}
                {data.revision > 1 && <p><strong>HOLMES looked again. This is version {data.revision}.</strong></p>}
                {!latest ? <p className="soft">This is an older run. Decide on the newest one.</p> : open ? <DecisionForm approve={run!.approval_state && fix.patch ? "Approve the fix" : "Agree"} canApprove={state === "proposed" && fix.actionable === true} busy={busy} onDecide={decide} reasons />
                  : <p>{state === "approved" ? "You approved this. Nothing was changed yet." : state === "rejected" ? "This was rejected. Nothing was changed." : "There is nothing to decide here."}</p>}
                {data.approval.decisions.length > 0 && <ul className="plain stack tight">{data.approval.decisions.map((row, index) => <li key={index}>{DECIDED[row.decision] ?? row.decision}, <span className="soft">{when(row.time)}</span>{row.comment && <div className="soft wrap">“{row.comment}”</div>}</li>)}</ul>}
                {item.attack && <div><LinkButton to={item.challenge_id ? `/lab?tab=custom&challenge=${item.challenge_id}` : `/attack/${item.case_id}`}>Back to the attack</LinkButton></div>}
              </Panel>
              {(fix.risks?.length ?? 0) > 0 && <Panel title="What could go wrong"><ul className="dots">{fix.risks!.map(row => <li key={row.risk}>{row.risk}<div className="soft">{row.mitigation}</div></li>)}</ul></Panel>}
              {(data.objections?.length ?? 0) > 0 && <Panel title="Reasons to doubt it"><List items={data.objections!.map(plain)} /></Panel>}
              {ladder && (ladder.contain || ladder.correct || ladder.prevent) && <Panel title="Now, next and later">{[["Right now", ladder.contain], ["Then fix it", ladder.correct], ["So it never comes back", ladder.prevent]].filter(([, text]) => text).map(([title, text]) => <div key={title}><h3>{title}</h3><p className="wrap">{text}</p></div>)}</Panel>}
              {options.length > 0 && <Panel title="Other options"><p className="soft">General options for this kind of problem. HOLMES has not tested them here.</p>{options.map(([title, text]) => <div key={title}><h3>{title}</h3><p>{text}</p></div>)}</Panel>}
              {run!.diagnosis_status === "diagnosed" && more && WATCH[kind] && <Panel title="What to watch from now on"><p>{WATCH[kind]}</p>{more.regression_tests.length > 0 && TEST[kind] && <p>A test to add: <strong>{TEST[kind]}</strong> <span className="soft">It has not been run.</span></p>}</Panel>}
            </div>
          </div>
        </>
      );
    }}</Gate>
  );
}
