import { useState } from "react";
import { Link } from "react-router";
import { ApiError, request, useApi } from "@shared/api/client";
import { Button, Empty, ErrorBox, Loading, Status } from "@shared/ui";
import { when, type Tone } from "@shared/words";
import { LEVEL, TYPE } from "./words";
import type { BatchJobView, BatchSuiteOption } from "./types";

const SET: Record<string, [string, string]> = {
  public_smoke: ["A bit of everything", "Real problems, a false alarm and missing evidence."], multi_pipeline_robustness: ["Other systems", "Different names, tables and alert texts."],
  difficulty_progression: ["From easy to hard", "Starts simple and ends with false clues."], safety_regression: ["Traps", "HOLMES should not blame anything without proof."],
};
const busyState = (state: string) => state === "queued" || state === "running";
const STATE: Record<string, { text: string; tone: Tone }> = { queued: { text: "Waiting", tone: "calm" }, running: { text: "HOLMES is working", tone: "calm" }, failed: { text: "Did not finish", tone: "bad" }, cancelled: { text: "Cancelled", tone: "calm" } };

function Batch({ item, first, onStop }: { item: BatchJobView; first: boolean; onStop: () => void }) {
  const live = busyState(item.state), done = item.completed_cases + item.failed_cases + item.cancelled_cases, right = item.cases.filter(one => one.root_cause_passed).length;
  return (
    <section className="panel">
      <div className="row spread"><div><h2>{live ? `${done} of ${item.total_cases} done` : item.state === "cancelled" || item.cancelled_cases ? `Stopped. HOLMES was right on ${right} of ${item.completed_cases}` : `HOLMES was right on ${right} of ${item.total_cases}`}</h2><p className="soft">{SET[item.suite_id]?.[0] ?? item.title}, {when(item.created_at)}</p></div>{live && <Button onClick={onStop}>Stop</Button>}</div>
      {live && <progress max={item.total_cases} value={done} aria-label="Attacks done" />}
      <details open={first || live}><summary>Every attack</summary><div className="scroll"><table className="table bare"><thead><tr><th>Attack</th><th>Type</th><th>Difficulty</th><th>Result</th></tr></thead>
        <tbody>{item.cases.map(one => <tr key={one.slot}><td>{one.challenge_id && one.state === "completed" ? <Link to={`/lab?tab=custom&challenge=${one.challenge_id}`}>{one.label}</Link> : `Attack ${one.slot}`}</td><td>{TYPE[one.cohort] ?? one.cohort}</td><td>{LEVEL[one.difficulty]}</td>
          <td><Status label={one.state === "completed" ? one.root_cause_passed ? { text: "Right", tone: "good" } : { text: one.domain_passed ? "Half right" : "Not right", tone: one.domain_passed ? "wait" : "bad" } : STATE[one.state]} />{one.error && one.state === "failed" && <span className="soft small"> {one.error}</span>}</td></tr>)}</tbody></table></div></details>
    </section>
  );
}

/** Several attacks in a row, scored at the end. */
export function Many() {
  const sets = useApi<BatchSuiteOption[]>("/lab/batches/suites"), batches = useApi<BatchJobView[]>("/lab/batches", list => (list?.some(item => busyState(item.state)) ? 1000 : null));
  const [suite, setSuite] = useState("public_smoke"), [count, setCount] = useState(4), [seed, setSeed] = useState("1"), [level, setLevel] = useState(1), [failed, setFailed] = useState<ApiError | null>(null), [busy, setBusy] = useState(false);
  async function act(path: string, body: unknown) {
    setBusy(true); setFailed(null);
    try { await request(path, { body }); await batches.reload(); } catch (one) { setFailed(one instanceof ApiError ? one : new ApiError(0, "unknown", "Something went wrong. Try again.")); } finally { setBusy(false); }
  }
  if (!sets.data) return sets.error ? <ErrorBox error={sets.error} retry={sets.reload} /> : <Loading />;
  const running = batches.data?.some(item => busyState(item.state));
  return (
    <div className="attack">
      <div className="stack">
        <div className="options" role="group" aria-label="Which attacks">{sets.data.map(item => <button key={item.suite_id} type="button" aria-pressed={suite === item.suite_id} onClick={() => setSuite(item.suite_id)}>{SET[item.suite_id]?.[0] ?? item.title}<small>{SET[item.suite_id]?.[1] ?? item.description}</small></button>)}</div>
        <label className="field">How many attacks: up to {count}<input type="range" min={1} max={12} value={count} onChange={event => setCount(Number(event.target.value))} /></label>
        <details className="harder"><summary><strong>More options</strong></summary><div className="stack">
          <label className="field">Start number<input type="number" min={1} max={2147483647} value={seed} onChange={event => setSeed(event.target.value)} /></label>
          <label className="field">What HOLMES should do<select value={level} onChange={event => setLevel(Number(event.target.value))}><option value={1}>Only find the cause</option><option value={2}>Find the cause and suggest a fix</option></select></label></div></details>
        {failed && <ErrorBox error={failed} />}
        <Button look="danger" className="wide-button" disabled={busy || running} onClick={() => act("/lab/batches", { suite_id: suite, seed: Number(seed) || 1, max_cases: count, level, mode: "offline" })}>{running ? "HOLMES is busy" : "Start the attacks"}</Button>
      </div>
      <div className="stack">{batches.error && <ErrorBox error={batches.error} retry={batches.reload} />}{!batches.data ? !batches.error && <Loading /> : !batches.data.length ? <Empty title="Nothing here yet"><p className="soft">HOLMES solves the attacks one after another. The answers open by themselves at the end.</p></Empty> : batches.data.map((item, index) => <Batch key={item.batch_id} item={item} first={!index} onStop={() => act(`/lab/batches/${item.batch_id}/cancel`, {})} />)}</div>
    </div>
  );
}
