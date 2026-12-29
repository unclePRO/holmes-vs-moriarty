import { useState } from "react";
import { ApiError, request, useApi } from "@shared/api/client";
import { Button, ErrorBox, Loading, Panel } from "@shared/ui";
import { Challenge } from "./Challenge";
import { EVIDENCE, LEVEL, SYSTEM, TYPE } from "./words";
import type { ChallengePublicView, LabCapabilities } from "./types";

const number = () => Math.floor(Math.random() * 900000) + 1000;

/** Choose everything about an attack: the problem, the system, the evidence and the number that makes it repeatable. */
export function Custom({ id, onOpen }: { id: string | null; onOpen: (id: string | null) => void }) {
  const { data, error, reload } = useApi<LabCapabilities>("/lab/capabilities");
  const [problem, setProblem] = useState(""), [secondProblem, setSecondProblem] = useState(""), [system, setSystem] = useState("daily_sales_ingest"), [evidence, setEvidence] = useState("normal"), [type, setType] = useState(""), [hard, setHard] = useState("");
  const [seed, setSeed] = useState(() => String(number())), [level, setLevel] = useState(2), [mode, setMode] = useState("offline"), [start, setStart] = useState(true), [busy, setBusy] = useState(false), [failed, setFailed] = useState<ApiError | null>(null);
  if (!data) return error ? <ErrorBox error={error} retry={reload} /> : <Loading />;
  const chosen = data.scenarios.find(item => item.scenario_key === problem), groups = new Map<string, typeof data.scenarios>();
  for (const item of data.scenarios) groups.set(item.domain_group, [...(groups.get(item.domain_group) ?? []), item]);
  const systems = data.pipelines.map(item => item.pipeline_id).filter(key => !chosen || chosen.supported_pipelines.includes(key)), kinds = data.evidence_coverage_options.map(item => item.id).filter(key => !chosen || (chosen.supported_coverage as string[]).includes(key));
  const where = systems.includes(system) ? system : systems[0], what = kinds.includes(evidence) ? evidence : kinds[0];
  const canPair = Boolean(chosen && !chosen.is_healthy && chosen.supported_pipelines.includes("daily_sales_ingest") && where === "daily_sales_ingest");
  const secondaryOptions = canPair ? data.scenarios.filter(item => item.scenario_key !== problem && !item.is_healthy && item.supported_pipelines.includes("daily_sales_ingest")) : [];
  const second = canPair && secondaryOptions.some(item => item.scenario_key === secondProblem) ? secondProblem : "";
  async function attack() {
    setBusy(true); setFailed(null);
    try {
      const made = await request<ChallengePublicView>("/lab/challenges", { body: { scenario_key: problem || null, secondary_scenario_key: second || null, random_challenge: !problem, seed: Number(seed) || null, pipeline_id: where, cohort: problem ? null : type || null, difficulty: problem ? null : hard || null, evidence_coverage: what, level, mode, auto_run: start, evaluation_split: "local_synthetic" } });
      onOpen(made.challenge_id);
      setSeed(String(number()));
    } catch (one) { setFailed(one instanceof ApiError ? one : new ApiError(0, "unknown", "Something went wrong. Try again.")); } finally { setBusy(false); }
  }
  return (
    <div className="attack">
      <div className="stack">
        <label className="field">What should break?<select value={problem} onChange={event => setProblem(event.target.value)}><option value="">Surprise me</option>
          {[...groups].sort(([a], [b]) => a.localeCompare(b)).map(([name, items]) => <optgroup key={name} label={name}>{items.map(item => <option key={item.scenario_key} value={item.scenario_key}>{item.title}{item.supported_pipelines.length > 1 || !item.supported_pipelines.includes("daily_sales_ingest") ? " (other systems)" : ""}</option>)}</optgroup>)}</select></label>
        {!problem && <div className="row fill"><label className="field">Type<select value={type} onChange={event => setType(event.target.value)}><option value="">Any</option>{data.cohorts.map(item => <option key={item.id} value={item.id}>{TYPE[item.id] ?? item.label}</option>)}</select></label>
          <label className="field">Difficulty<select value={hard} onChange={event => setHard(event.target.value)}><option value="">Any</option>{data.difficulty_levels.map(item => <option key={item.id} value={item.id}>{LEVEL[item.id] ?? item.label}</option>)}</select></label></div>}
        {canPair && <label className="field">Add a second problem (optional)<select value={second} onChange={event => setSecondProblem(event.target.value)}><option value="">Just one problem</option>{secondaryOptions.map(item => <option key={item.scenario_key} value={item.scenario_key}>{item.title}</option>)}</select></label>}
        <label className="field">Which system?<select value={where} disabled={systems.length < 2} onChange={event => setSystem(event.target.value)}>{systems.map(key => <option key={key} value={key}>{SYSTEM[key] ?? key}</option>)}</select></label>
        <label className="field">The evidence<select value={what} disabled={kinds.length < 2} onChange={event => setEvidence(event.target.value)}>{kinds.map(key => <option key={key} value={key}>{EVIDENCE[key] ?? key}</option>)}</select></label>
        <details className="harder"><summary><strong>More options</strong></summary><div className="stack">
          <label className="field">Attack number<input type="number" min={1} max={2147483647} value={seed} onChange={event => setSeed(event.target.value)} /></label><p className="soft small">The same number and the same choices always make the same attack.</p>
          <label className="field">What HOLMES should do<select value={level} onChange={event => setLevel(Number(event.target.value))}><option value={2}>Find the cause and suggest a fix</option><option value={1}>Only find the cause</option></select></label>
          <label className="field">AI model<select value={mode} onChange={event => setMode(event.target.value)}><option value="offline">None, only fixed rules</option><option value="gemini" disabled={!data.hosted_model_allowed}>Gemini{data.hosted_model_allowed ? "" : " (switched off on this computer)"}</option></select></label>
          <label className="tick"><input type="checkbox" checked={start} onChange={event => setStart(event.target.checked)} /><span>Start HOLMES right away</span></label>
        </div></details>
        {failed && <ErrorBox error={failed} />}
        <Button look={id ? "" : "danger"} className="wide-button" disabled={busy} onClick={attack}>{busy ? "Breaking it…" : "Break it"}</Button>
      </div>
      {id ? <Challenge key={id} id={id} onOpen={onOpen} /> : <Panel title="How this works"><ol className="dots"><li>MORIARTY breaks a fresh copy of a made-up system.</li><li>The real answer is sealed. HOLMES never sees it.</li><li>HOLMES looks for the cause.</li><li>You open the answer and see who was right.</li></ol><p className="soft">Every opened attack counts on the Reliability page.</p></Panel>}
    </div>
  );
}
