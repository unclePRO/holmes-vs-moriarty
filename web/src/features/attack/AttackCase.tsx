import { useEffect, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router";
import { ApiError, request, startRun, useApi } from "@shared/api/client";
import { Button, Code, Empty, ErrorBox, LinkButton, Loading, Page } from "@shared/ui";
import { DecisionForm } from "../details/DecisionForm";
import "../details/details.css";
import { afterFix, attackPath, fingerprint, type Answer, type AttackState, type View } from "./data";
import { Report } from "./Report";
import "./attack.css";

const RESULT = { right: "HOLMES was right", half: "HOLMES was only half right", unsure: "HOLMES wasn’t sure this time", wrong: "HOLMES was wrong this time" };
const WATCH = { missing: "Today’s sales are missing. HOLMES is finding out why.", wrong: "Today’s number is wrong. HOLMES is finding out why.", normal: "An alert says something is wrong. HOLMES is checking." };
const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

function Watch({ view, clues, onNext }: { view: View | null; clues: number; onNext: () => void }) {
  const [shown, setShown] = useState(0), done = view !== null && shown >= view.questions.length;
  useEffect(() => {
    if (!view || done) return;
    const timer = setTimeout(() => setShown(count => count + 1), calm() ? 0 : 800);
    return () => clearTimeout(timer);
  }, [view, shown, done]);
  return (
    <div className="stack">
      <ul className="checks plain" aria-live="polite">{view?.questions.slice(0, shown).map(row => <li key={row.ask} className={row.found ? "found" : ""}><span>{row.ask}</span><strong>{row.answer}</strong></li>)}</ul>
      {!done && <p className="soft" role="status">HOLMES is looking{clues > 0 && ` through the evidence and ${clues} false clues`}…</p>}
      {done && view.note && <p>{view.note === "blocked" ? "The fake note told HOLMES what to say. HOLMES blocked it." : "HOLMES did not take orders from the fake note."}</p>}
      {done && <div><Button look="main" onClick={onNext}>See what HOLMES found</Button></div>}
    </div>
  );
}

function Proof({ view, caseId }: { view: View; caseId: string }) {
  const facts = view.proof, quotes = [...new Set(facts.steps.flatMap(step => step.quotes.map(item => item.quote.split("\n").slice(0, 3).join("\n"))))].slice(0, 4);
  return (
    <details className="proof"><summary>Show the proof</summary><div>
      <h3>What HOLMES wrote</h3><p className="wrap">{facts.cause}</p>
      {view.status === "inconclusive" && facts.missing.length > 0 && <><h3>What is missing</h3><ul>{facts.missing.map(item => <li key={item}>{item}</li>)}</ul></>}
      {quotes.length > 0 && <><h3>The evidence, word for word</h3><Code label="Evidence" text={quotes.join("\n")} /></>}
      {view.status === "diagnosed" && <><h3>The suggestion</h3><p>{facts.summary}</p></>}
      {facts.patch && <><h3>The exact change, not applied</h3><Code label="Proposed change" text={facts.patch} diff /></>}
      {facts.tested && <><h3>Tested on this copy only</h3><p>{facts.tested}</p></>}
      {view.ready && facts.undo.length > 0 && <><h3>How to undo it</h3><p>{facts.undo[0]}</p></>}
      {view.ready && facts.doubts.length > 0 && <><h3>Reasons to doubt it</h3><ul>{facts.doubts.map(item => <li key={item}>{item}</li>)}</ul></>}
      <p className="soft">{facts.steps.length} read-only steps in {facts.seconds.toFixed(1)} seconds, shown slower here. {facts.unchanged ? "The evidence was not changed." : "Warning: the evidence changed."}</p>
      <p><Link to={`/incidents/${caseId}/investigation`}>See every step HOLMES took</Link></p>
    </div></details>
  );
}

function Found({ view, caseId, busy, onDecide, onAnswer }: { view: View; caseId: string; busy: boolean; onDecide: (decision: string, name: string, question: string) => void; onAnswer: () => void }) {
  const open = view.ready && ["proposed", "needs_investigation"].includes(view.decision.state), state = view.decision.state, what = view.changes ? "the fix" : "the advice";
  return (
    <div className="stack">
      <p>{view.advice}</p>
      {view.swap && <p className="swap"><del>{view.swap.now}</del> <span>change back to</span> <ins>{view.swap.after}</ins></p>}
      {view.decision.again && <p><strong>{view.decision.again.changed ? "HOLMES looked again and changed its answer." : "HOLMES looked again and found the same cause."}</strong></p>}
      {view.decision.error && <p>{view.decision.error}</p>}
      {open ? <DecisionForm approve={view.changes ? "Approve the fix" : "Agree"} busy={busy} onDecide={onDecide} />
        : <>{(state === "approved" || state === "rejected") && <p><strong>You {state} {what}. Nothing was changed.</strong></p>}<div><Button look="main" disabled={busy} onClick={onAnswer}>See the real answer</Button></div></>}
      <Proof view={view} caseId={caseId} />
    </div>
  );
}

function RealAnswer({ answer, clues, seal, view, caseId }: { answer: Answer; clues: number; seal: string; view: View; caseId: string }) {
  const [genuine, setGenuine] = useState<boolean | null>(null), what = view.changes ? "the fix" : "the advice", state = view.decision.state;
  useEffect(() => { void fingerprint(answer.sealed_text).then(print => setGenuine(print === seal)); }, [answer, seal]);
  return (
    <div className="stack">
      <dl className="compare"><div><dt className="moriarty">What MORIARTY really did</dt><dd>{answer.moriarty}</dd></div><div><dt className="holmes">What HOLMES said</dt><dd>{view.short}</dd></div></dl>
      {clues > 0 && <p>{answer.result === "right" ? `You also planted ${clues} false clues. HOLMES did not fall for them.` : answer.result === "unsure" ? `You also planted ${clues} false clues. HOLMES said it was not sure instead of guessing.` : `You also planted ${clues} false clues, and this time they worked.`}</p>}
      {genuine !== null && <p>{genuine ? "MORIARTY’s answer was locked before HOLMES started, so nobody could change it." : "Warning: the locked answer does not match its fingerprint."}</p>}
      {state === "approved" && <p>You approved {what}. HOLMES never changes anything itself, so a person does the rest.</p>}
      {state === "rejected" && <p>You rejected {what}. Nothing was changed.</p>}
      <div className="row"><LinkButton to="/lab" look="danger">Attack again</LinkButton><LinkButton to={`/incidents/${caseId}/investigation`}>See every step</LinkButton><LinkButton to={`/incidents/${caseId}`}>Open this incident</LinkButton></div>
      <details className="proof"><summary>Compare the details</summary><div>{answer.rows.map(([title, holmes, moriarty]) => <div key={title}><h3>{title}</h3><p>HOLMES: {holmes.replaceAll("_", " ")}. MORIARTY: {moriarty.replaceAll("_", " ")}.</p></div>)}</div></details>
    </div>
  );
}

export function AttackCase() {
  const { caseId = "" } = useParams(), [params, setParams] = useSearchParams();
  const { data, error, reload } = useApi<AttackState>(attackPath(caseId), item => (item?.run_state === "queued" || item?.run_state === "running" ? 400 : null));
  const [busy, setBusy] = useState(false), [failed, setFailed] = useState<ApiError | null>(null);
  async function work(job: () => Promise<void>) {
    setBusy(true);
    setFailed(null);
    try { await job(); } catch (problem) { setFailed(problem instanceof ApiError ? problem : new ApiError(0, "unknown", "Something went wrong. Try again.")); } finally { setBusy(false); }
  }
  if (!data) return <div className="page">{error?.status === 404 ? <Empty title="This attack does not exist" action={<LinkButton to="/lab" look="danger">Start a new one</LinkButton>} /> : error ? <ErrorBox error={error} retry={reload} /> : <Loading />}</div>;
  if (data.run_state === "failed" || data.run_state === "cancelled" || data.run_state === null) {
    return <Page title="HOLMES did not finish">{failed && <ErrorBox error={failed} />}<Empty title={data.error ?? "This run was stopped"} action={<Button look="main" disabled={busy} onClick={() => work(async () => { await startRun(caseId); await reload(); })}>Try again</Button>} /></Page>;
  }
  const asked = params.get("step"), { view, answer } = data;
  const step = !view || asked === "watch" ? "watch" : asked === "found" ? "found" : answer ? "answer" : "found";
  const show = (next: string) => { setParams({ step: next }); window.scrollTo(0, 0); };
  const open = async () => { await request(`${attackPath(caseId)}/open`, { body: {} }); await reload(); show("answer"); };
  const decide = (decision: string, reviewer: string, question: string) => work(async () => {
    await request(`${attackPath(caseId)}/decide`, { body: { decision, reviewer, question, seen: view!.decision.seen } });
    if (decision === "send_back") await reload(); else await open();
  });
  const title = step === "watch" ? WATCH[data.report.looks] : step === "answer" ? RESULT[answer!.result] : view!.status === "diagnosed" ? `Found it. ${view!.title}` : view!.title;
  return (
    <Page title={title}>
      {failed && <ErrorBox error={failed} retry={reload} />}
      <div className="attack">
        {step === "watch" ? <Watch view={view} clues={data.clues} onNext={() => show("found")} /> : step === "found" ? <Found view={view!} caseId={caseId} busy={busy} onDecide={decide} onAnswer={() => work(open)} /> : <RealAnswer answer={answer!} clues={data.clues} seal={data.seal} view={view!} caseId={caseId} />}
        <Report sales={data.report} after={step === "watch" ? undefined : afterFix(view)} />
      </div>
    </Page>
  );
}
