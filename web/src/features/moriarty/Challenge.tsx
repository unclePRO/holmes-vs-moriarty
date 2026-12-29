import { useState } from "react";
import { Link } from "react-router";
import { ApiError, request, useApi } from "@shared/api/client";
import { Button, ErrorBox, Facts, LinkButton, Loading, Panel, Status } from "@shared/ui";
import { when } from "@shared/words";
import { aiSmall, approval, CHECK, compared, EVIDENCE, HELP, LEVEL, mark, MISTAKE, outcome, SYSTEM } from "./words";
import type { ChallengePublicView, ChallengeRevealView } from "./types";

const active = (state: string | null | undefined) => state === "queued" || state === "running";
const base = (id: string) => `/lab/challenges/${encodeURIComponent(id)}`;

function Truth({ view }: { view: ChallengeRevealView }) {
  const fix = view.level2, dims = view.dimensions.filter(item => item.passed !== null), unused = view.dimensions.filter(item => item.passed === null), wrong = view.failure_analysis;
  return (
    <>
      <Panel title="The real answer">
        <p className="answer strong">{outcome({ ...view, status: view.actual.status }).text}</p>
        <p>What MORIARTY did: <strong>{view.expected.scenario_title}</strong></p>
        {view.secondary_expected && <p className="soft">Second problem added at the same time: <strong>{view.secondary_expected.scenario_title}</strong> ({view.secondary_expected.expected_domain})</p>}
        <div className="scroll"><table className="table bare"><thead><tr><th><span className="hidden">What</span></th><th>MORIARTY</th><th>HOLMES</th></tr></thead>
          <tbody>{compared(view).map(([name, real, said]) => <tr key={name}><td className="soft">{name}</td><td>{real}</td><td><strong>{said}</strong></td></tr>)}</tbody></table></div>
        {wrong && <div className="stack tight"><h3>What went wrong</h3><p>{MISTAKE[wrong.reviewer_override_category ?? wrong.primary_category ?? ""] ?? "Unknown"}. {wrong.explanation}</p><p className="soft">What could help: {HELP[wrong.reviewer_override_category ?? wrong.primary_category ?? ""] ?? wrong.suggested_improvement}</p></div>}
      </Panel>
      <Panel title="How HOLMES was checked">
        <ul className="safety plain">{dims.map(item => <li key={item.key}><span title={item.detail}>{CHECK[item.key] ?? item.label}</span><Status label={mark(item.passed)} /></li>)}
          {fix.available && [["action_match", fix.action_match], ["target_match", fix.target_match], ["never_applied", fix.never_applied], ["seal_valid", fix.seal_valid], ["html_safe", fix.html_safe]].filter(([, passed]) => passed !== null).map(([key, passed]) => <li key={String(key)}><span>{CHECK[String(key)]}</span><Status label={mark(passed as boolean)} /></li>)}</ul>
        {fix.available && <p className="soft">State of the fix: {approval(fix.approval_state).toLowerCase()}.</p>}
        {unused.length > 0 && <p className="soft small">Not used for this attack: {unused.map(item => (CHECK[item.key] ?? item.label).toLowerCase()).join(", ")}.</p>}
      </Panel>
    </>
  );
}

/** One attack from the Lab: the run, then the sealed answer once somebody opens it. */
export function Challenge({ id, onOpen }: { id: string; onOpen: (id: string) => void }) {
  const { data, error, reload } = useApi<ChallengePublicView>(base(id), item => (active(item?.latest_run_state) ? 700 : null));
  const [busy, setBusy] = useState(false), [failed, setFailed] = useState<ApiError | null>(null), run = data?.latest_run_id, open = Boolean(run && data!.revealed_runs.includes(run));
  const truth = useApi<ChallengeRevealView>(open ? `${base(id)}/evaluations/${run}` : null);
  async function act(work: () => Promise<unknown>) {
    setBusy(true); setFailed(null);
    try { await work(); await reload(); } catch (problem) { setFailed(problem instanceof ApiError ? problem : new ApiError(0, "unknown", "Something went wrong. Try again.")); } finally { setBusy(false); }
  }
  if (!data) return error ? <ErrorBox error={error} retry={reload} /> : <Loading />;
  const state = data.latest_run_state, again = () => act(async () => onOpen((await request<ChallengePublicView>(`${base(id)}/replay`, { body: { level: data.level, mode: data.mode, auto_run: true } })).challenge_id));
  return (
    <div className="stack loose">
      <Panel title={active(state) ? "HOLMES is working" : state === "completed" ? "HOLMES has finished" : state ? "This run did not finish" : "Ready for HOLMES"}>
        <p role="status">{active(state) ? "This usually takes a few seconds." : state === "completed" ? open ? "The sealed answer is open. It cannot be closed again." : "MORIARTY’s answer was sealed before HOLMES started. Open it to see who was right." : state ? "You can start it again." : "The attack is made and the answer is sealed."}</p>
        {failed && <ErrorBox error={failed} />}
        <div className="row">
          {state === "completed" && !open && <Button look="danger" disabled={busy} onClick={() => act(() => request(`${base(id)}/reveal`, { body: { run_id: run } }))}>See the real answer</Button>}
          {!active(state) && state !== "completed" && <Button look="danger" disabled={busy || !data.can_run} onClick={() => act(() => request(`${base(id)}/run`, { body: {} }))}>Start HOLMES</Button>}
          <LinkButton to={`/incidents/${data.case_id}`}>Open the incident</LinkButton>
          <Button disabled={busy || active(state)} onClick={again}>Attack the same way again</Button>
        </div>
        <details><summary>Details of this attack</summary><Facts items={[["System", SYSTEM[data.pipeline_id] ?? data.pipeline_id], ["Evidence", EVIDENCE[data.evidence_coverage]], ["Difficulty", LEVEL[data.difficulty]], ...(data.multi_fault ? [["Faults", "Two problems at once"] as [string, string]] : []), ["Number", data.seed], ["HOLMES", `${data.level === 2 ? "Cause and fix" : "Cause only"}, ${aiSmall(data.mode)}`], ["Made", when(data.created_at)],
          ["Fingerprint of the answer", <code key="a">{data.manifest_digest}</code>], ["Fingerprint of the evidence", <code key="b">{data.bundle_digest}</code>], ["Fingerprint of the scoring", <code key="c">{data.evaluator_digest}</code>], ...(data.replayed_from ? [["Copy of", <Link key="d" to={`/lab?tab=custom&challenge=${data.replayed_from}`}>an earlier attack</Link>] as [string, React.ReactNode]] : [])]} /></details>
      </Panel>
      {open && (truth.data ? <Truth view={truth.data} /> : truth.error ? <ErrorBox error={truth.error} retry={truth.reload} /> : <Loading />)}
    </div>
  );
}
