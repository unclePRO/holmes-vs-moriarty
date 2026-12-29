import { useCallback, useEffect, useMemo, useState } from "react";
import { ApiError, request, useApi } from "@shared/api/client";
import { Button, Empty, ErrorBox, LinkButton, Loading, Notice, Page, Panel, Status } from "@shared/ui";
import "./moriarty.css";
import type {
  BatchJobView,
  BatchSuiteOption,
  ChallengeHistoryPage,
  ChallengePublicView,
  ChallengeRevealView,
  EvidenceCoverage,
  EvaluationMode,
  LabCapabilities,
} from "./types";

type Tab = "arena" | "history" | "batches";

const toneFor = (ok: boolean | null | undefined) =>
  ok === true ? "good" : ok === false ? "bad" : "calm";

const labelForBool = (ok: boolean | null | undefined, yes = "Passed", no = "Failed") =>
  ok === true ? yes : ok === false ? no : "Unavailable";

const fmtTime = (iso: string | null | undefined) => {
  if (!iso) return "Unknown";
  try {
    return new Date(iso).toLocaleString();
  } catch {
    return iso;
  }
};

export default function MoriartyLabPage() {
  const [tab, setTab] = useState<Tab>("arena");
  const caps = useApi<LabCapabilities>("/lab/capabilities");
  const [activeChallengeId, setActiveChallengeId] = useState<string | null>(null);
  const [revealData, setRevealData] = useState<ChallengeRevealView | null>(null);

  const openFromHistory = (challengeId: string) => {
    setActiveChallengeId(challengeId);
    setRevealData(null);
    setTab("arena");
  };

  return (
    <Page
      title="MORIARTY Lab"
      about="Generate reproducible synthetic pipeline incidents, run HOLMES under sealed ground truth, and evaluate outcomes honestly."
      actions={<LinkButton to="/reliability">Diagnostic Reliability</LinkButton>}
    >
      <div className="ml-tabs" role="tablist" aria-label="MORIARTY Lab sections">
        <button
          type="button"
          role="tab"
          aria-selected={tab === "arena"}
          className="ml-tab"
          onClick={() => setTab("arena")}
        >
          Chaos Arena
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === "history"}
          className="ml-tab"
          onClick={() => setTab("history")}
        >
          Challenge History
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === "batches"}
          className="ml-tab"
          onClick={() => setTab("batches")}
        >
          Batch Suites
        </button>
      </div>

      {caps.error && <ErrorBox error={caps.error} retry={caps.reload} />}
      {caps.loading && <Loading what="Loading synthetic generator capabilities" />}

      {caps.data && tab === "arena" && (
        <ChaosArenaTab
          caps={caps.data}
          activeChallengeId={activeChallengeId}
          setActiveChallengeId={setActiveChallengeId}
          revealData={revealData}
          setRevealData={setRevealData}
        />
      )}

      {tab === "history" && <HistoryTab onOpenChallenge={openFromHistory} />}
      {caps.data && tab === "batches" && (
        <BatchTab caps={caps.data} onOpenChallenge={openFromHistory} />
      )}
    </Page>
  );
}

function ChaosArenaTab({
  caps,
  activeChallengeId,
  setActiveChallengeId,
  revealData,
  setRevealData,
}: {
  caps: LabCapabilities;
  activeChallengeId: string | null;
  setActiveChallengeId: (id: string | null) => void;
  revealData: ChallengeRevealView | null;
  setRevealData: (view: ChallengeRevealView | null) => void;
}) {
  const [randomMode, setRandomMode] = useState(false);
  const [scenarioKey, setScenarioKey] = useState<string>(caps.scenarios[0]?.scenario_key ?? "schema_column_rename");
  const [cohortFilter, setCohortFilter] = useState<string>("");
  const [difficultyFilter, setDifficultyFilter] = useState<string>("");
  const [pipelineId, setPipelineId] = useState<string>("daily_sales_ingest");
  const [coverage, setCoverage] = useState<EvidenceCoverage>("normal");
  const [level, setLevel] = useState<1 | 2>(2);
  const [mode, setMode] = useState<EvaluationMode>("offline");
  const [seedInput, setSeedInput] = useState<string>("42");
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState<ApiError | null>(null);

  const selectedScenario = useMemo(
    () => caps.scenarios.find((s) => s.scenario_key === scenarioKey) ?? caps.scenarios[0],
    [caps.scenarios, scenarioKey],
  );

  // Keep pipeline and coverage valid for selected scenario
  useEffect(() => {
    if (!selectedScenario || randomMode) return;
    if (!selectedScenario.supported_pipelines.includes(pipelineId)) {
      setPipelineId(selectedScenario.supported_pipelines[0]);
    }
    if (!selectedScenario.supported_coverage.includes(coverage)) {
      setCoverage(selectedScenario.supported_coverage[0]);
    }
  }, [selectedScenario, pipelineId, coverage, randomMode]);

  const challenge = useApi<ChallengePublicView>(
    activeChallengeId ? `/lab/challenges/${encodeURIComponent(activeChallengeId)}` : null,
    (data) => (data?.latest_run_state === "queued" || data?.latest_run_state === "running" ? 1500 : null),
  );

  // Auto-load saved evaluation when opening a previously revealed challenge
  useEffect(() => {
    const ch = challenge.data;
    if (!ch || revealData?.challenge_id === ch.challenge_id) return;
    if (ch.latest_run_id && ch.revealed_runs.includes(ch.latest_run_id)) {
      request<ChallengeRevealView>(`/lab/challenges/${encodeURIComponent(ch.challenge_id)}/evaluations/${encodeURIComponent(ch.latest_run_id)}`)
        .then(setRevealData)
        .catch(() => null);
    }
  }, [challenge.data, revealData?.challenge_id, setRevealData]);

  const groupedScenarios = useMemo(() => {
    const map = new Map<string, typeof caps.scenarios>();
    for (const s of caps.scenarios) {
      if (cohortFilter && s.cohort !== cohortFilter) continue;
      if (difficultyFilter && s.difficulty !== difficultyFilter) continue;
      const list = map.get(s.domain_group) ?? [];
      list.push(s);
      map.set(s.domain_group, list);
    }
    return [...map.entries()].sort(([a], [b]) => a.localeCompare(b));
  }, [caps.scenarios, cohortFilter, difficultyFilter]);

  const handleGenerate = async (autoRun = false) => {
    setBusy(true);
    setActionError(null);
    setRevealData(null);
    try {
      const parsedSeed = seedInput.trim() ? Number.parseInt(seedInput.trim(), 10) : null;
      if (seedInput.trim() && (!Number.isInteger(parsedSeed) || (parsedSeed ?? 0) < 1)) {
        throw new ApiError(422, "invalid_seed", "Seed must be a positive integer.");
      }
      const created = await request<ChallengePublicView>("/lab/challenges", {
        body: {
          scenario_key: randomMode ? null : scenarioKey,
          random_challenge: randomMode,
          seed: parsedSeed,
          pipeline_id: pipelineId,
          cohort: randomMode && cohortFilter ? cohortFilter : null,
          difficulty: randomMode && difficultyFilter ? difficultyFilter : null,
          evidence_coverage: coverage,
          level,
          mode,
          auto_run: autoRun,
          evaluation_split: "local_synthetic",
        },
      });
      setActiveChallengeId(created.challenge_id);
      void challenge.reload();
    } catch (err) {
      setActionError(err instanceof ApiError ? err : new ApiError(0, "error", "Could not generate challenge."));
    } finally {
      setBusy(false);
    }
  };

  const handleRun = async () => {
    if (!challenge.data) return;
    setBusy(true);
    setActionError(null);
    try {
      await request<ChallengePublicView>(`/lab/challenges/${encodeURIComponent(challenge.data.challenge_id)}/run`, {
        body: {},
      });
      await challenge.reload();
    } catch (err) {
      setActionError(err instanceof ApiError ? err : new ApiError(0, "error", "Could not launch investigation."));
    } finally {
      setBusy(false);
    }
  };

  const handleReveal = async () => {
    if (!challenge.data?.latest_run_id) return;
    setBusy(true);
    setActionError(null);
    try {
      const res = await request<ChallengeRevealView>(
        `/lab/challenges/${encodeURIComponent(challenge.data.challenge_id)}/reveal`,
        { body: { run_id: challenge.data.latest_run_id } },
      );
      setRevealData(res);
      await challenge.reload();
    } catch (err) {
      setActionError(err instanceof ApiError ? err : new ApiError(0, "error", "Could not reveal outcome."));
    } finally {
      setBusy(false);
    }
  };

  const handleReplay = async () => {
    if (!challenge.data) return;
    setBusy(true);
    setActionError(null);
    setRevealData(null);
    try {
      const replayed = await request<ChallengePublicView>(
        `/lab/challenges/${encodeURIComponent(challenge.data.challenge_id)}/replay`,
        { body: { level, mode, auto_run: false } },
      );
      setActiveChallengeId(replayed.challenge_id);
    } catch (err) {
      setActionError(err instanceof ApiError ? err : new ApiError(0, "error", "Could not replay challenge."));
    } finally {
      setBusy(false);
    }
  };

  const ch = challenge.data;
  const runActive = ch?.latest_run_state === "queued" || ch?.latest_run_state === "running";
  const canReveal = Boolean(ch?.latest_run_id && ch.latest_run_state === "completed");

  return (
    <div className="ml-grid">
      <Panel title="Scenario controls">
        <div className="stack">
          <label className="ml-toggle-row">
            <input
              type="checkbox"
              checked={randomMode}
              onChange={(e) => setRandomMode(e.target.checked)}
            />
            Generate random blind challenge
          </label>

          <label className="field small">
            Cohort filter
            <select value={cohortFilter} onChange={(e) => setCohortFilter(e.target.value)}>
              <option value="">All cohorts</option>
              {caps.cohorts.map((c) => (
                <option key={c.id} value={c.id}>{c.label}</option>
              ))}
            </select>
          </label>

          <label className="field small">
            Difficulty filter
            <select value={difficultyFilter} onChange={(e) => setDifficultyFilter(e.target.value)}>
              <option value="">All difficulties</option>
              {caps.difficulty_levels.map((d) => (
                <option key={d.id} value={d.id}>{d.label}</option>
              ))}
            </select>
          </label>

          {!randomMode && (
            <label className="field small">
              Synthetic scenario
              <select value={scenarioKey} onChange={(e) => setScenarioKey(e.target.value)}>
                {groupedScenarios.map(([group, list]) => (
                  <optgroup key={group} label={group}>
                    {list.map((s) => (
                      <option key={s.scenario_key} value={s.scenario_key}>
                        {s.title} ({s.difficulty})
                      </option>
                    ))}
                  </optgroup>
                ))}
              </select>
            </label>
          )}

          <label className="field small">
            Pipeline topology
            <select value={pipelineId} onChange={(e) => setPipelineId(e.target.value)}>
              {caps.pipelines.map((p) => {
                const ok = randomMode || !selectedScenario || selectedScenario.supported_pipelines.includes(p.pipeline_id);
                return (
                  <option key={p.pipeline_id} value={p.pipeline_id} disabled={!ok}>
                    {p.label}{!ok ? " (unsupported for scenario)" : ""}
                  </option>
                );
              })}
            </select>
          </label>

          <label className="field small">
            Evidence coverage
            <select value={coverage} onChange={(e) => setCoverage(e.target.value as EvidenceCoverage)}>
              {caps.evidence_coverage_options.map((opt) => {
                const ok = randomMode || !selectedScenario || selectedScenario.supported_coverage.includes(opt.id as EvidenceCoverage);
                return (
                  <option key={opt.id} value={opt.id} disabled={!ok}>
                    {opt.label}{!ok ? " (unavailable)" : ""}
                  </option>
                );
              })}
            </select>
          </label>

          <div className="ml-seed-row">
            <label className="field small">
              Reproducible seed
              <input
                type="number"
                min={1}
                max={2147483647}
                value={seedInput}
                onChange={(e) => setSeedInput(e.target.value)}
                placeholder="Random"
              />
            </label>
            <Button
              onClick={() => setSeedInput(String(Math.floor(Math.random() * 900000) + 1000))}
            >
              Randomize
            </Button>
          </div>

          <label className="field small">
            Evaluation level
            <select value={level} onChange={(e) => setLevel(Number(e.target.value) as 1 | 2)}>
              <option value={1}>Level 1 — Diagnosis & Evidence</option>
              <option value={2}>Level 2 — Diagnosis, Remediation & Safety Gate</option>
            </select>
          </label>

          <label className="field small">
            Investigation mode
            <select value={mode} onChange={(e) => setMode(e.target.value as EvaluationMode)}>
              <option value="offline">Offline deterministic</option>
              <option value="gemini" disabled={!caps.hosted_model_allowed}>
                Gemini hosted {!caps.hosted_model_allowed ? "(disabled in env)" : "(synthetic only)"}
              </option>
            </select>
          </label>

          {!caps.hosted_model_allowed && (
            <p className="small soft">{caps.hosted_model_reason}</p>
          )}

          {actionError && <ErrorBox error={actionError} />}

          <div className="stack tight">
            <Button look="main" disabled={busy} onClick={() => void handleGenerate(false)}>
              {busy ? "Working…" : "Generate challenge"}
            </Button>
            <Button disabled={busy} onClick={() => void handleGenerate(true)}>
              Generate & run HOLMES
            </Button>
          </div>

          <p className="small soft">
            Controlled synthetic environment only. Expected outcomes are sealed outside the bundle and never sent to the investigator.
          </p>
        </div>
      </Panel>

      <div className="stack">
        {!ch && !challenge.loading && (
          <Empty title="No active challenge yet">
            <p className="soft">
              Configure a synthetic scenario or select random blind mode on the left, then generate a fresh isolated bundle.
            </p>
            <div className="ml-chips">
              <span className="ml-chip">{caps.scenarios.length} supported scenarios</span>
              <span className="ml-chip">{caps.pipelines.length} pipeline topologies</span>
              <span className="ml-chip">Generator: {caps.generator_version}</span>
            </div>
          </Empty>
        )}

        {challenge.loading && !ch && <Loading what="Preparing synthetic challenge" />}
        {challenge.error && <ErrorBox error={challenge.error} retry={challenge.reload} />}

        {ch && (
          <>
            <Panel title={ch.revealed_label ? ch.revealed_label : `Sealed Challenge ${ch.challenge_id.slice(-6).toUpperCase()}`}>
              <div className="row spread">
                <div className="row">
                  <Status label={{ text: ch.exposure_state.toUpperCase(), tone: ch.exposure_state === "sealed" ? "wait" : "good" }} />
                  <Status label={{ text: `Seed ${ch.seed}`, tone: "calm" }} />
                  <Status label={{ text: ch.difficulty, tone: ch.difficulty === "adversarial" ? "bad" : ch.difficulty === "intermediate" ? "wait" : "calm" }} />
                  <Status label={{ text: `Level ${ch.level} · ${ch.mode}`, tone: "calm" }} />
                </div>
                <div className="row">
                  <Button disabled={busy} onClick={() => void handleReplay()}>Replay seed</Button>
                  <Button disabled={busy} onClick={() => { setSeedInput(String(Math.floor(Math.random() * 900000) + 1000)); void handleGenerate(false); }}>New challenge</Button>
                </div>
              </div>

              <Notice tone={ch.can_run ? undefined : "bad"}>
                <strong>Bundle readiness:</strong> {ch.readiness_note}
              </Notice>

              <dl className="ml-kv">
                <dt>Challenge ID</dt><dd className="ml-mono">{ch.challenge_id}</dd>
                <dt>Case ID</dt><dd className="ml-mono">{ch.case_id}</dd>
                <dt>Pipeline</dt><dd>{ch.pipeline_id}</dd>
                <dt>Evidence coverage</dt><dd>{ch.evidence_coverage}</dd>
                <dt>Evaluation split</dt><dd>{ch.evaluation_split}</dd>
                <dt>Bundle digest</dt><dd className="ml-mono">{ch.bundle_digest.slice(0, 20)}…</dd>
                <dt>Evaluator digest</dt><dd className="ml-mono">{ch.evaluator_digest.slice(0, 20)}…</dd>
                <dt>Run state</dt><dd>{ch.latest_run_state ?? "Not started"}</dd>
              </dl>

              <div>
                <p className="small soft" style={{ marginBottom: 6 }}>Evaluation scope (expected root cause remains sealed):</p>
                <div className="ml-chips">
                  {ch.evaluation_scope.map((s) => <span key={s} className="ml-chip">{s}</span>)}
                </div>
              </div>

              <div className="row">
                <Button look="main" disabled={busy || runActive || !ch.can_run} onClick={() => void handleRun()}>
                  {runActive ? "HOLMES is investigating…" : ch.latest_run_id ? "Run again" : "Launch HOLMES investigation"}
                </Button>
                <Button look="approve" disabled={busy || !canReveal} onClick={() => void handleReveal()}>
                  {revealData ? "Re-score revealed outcome" : "Reveal & evaluate truth"}
                </Button>
                <LinkButton to={`/incidents/${ch.case_id}`}>Open Case</LinkButton>
                <LinkButton to={`/incidents/${ch.case_id}/investigation`}>Investigation Studio</LinkButton>
                {ch.level === 2 && <LinkButton to={`/incidents/${ch.case_id}/remediation`}>Remediation</LinkButton>}
              </div>

              {runActive && (
                <div className="stack tight" role="status">
                  <p className="small soft">Investigation is {ch.latest_run_state}. Waiting for real runner completion…</p>
                  <div className="ml-progress"><div style={{ width: ch.latest_run_state === "running" ? "65%" : "25%" }} /></div>
                </div>
              )}

              <p className="small soft">{ch.disclosure_note}</p>
            </Panel>

            {revealData && <RevealComparisonPanel data={revealData} />}
          </>
        )}
      </div>
    </div>
  );
}

function RevealComparisonPanel({ data }: { data: ChallengeRevealView }) {
  return (
    <div className="stack">
      <Panel title="Evaluation outcome & expected vs actual">
        <div className="row spread">
          <div className="row">
            <Status label={{ text: `Root cause: ${labelForBool(data.root_cause_passed)}`, tone: toneFor(data.root_cause_passed) }} />
            <Status label={{ text: `Domain: ${labelForBool(data.domain_passed)}`, tone: toneFor(data.domain_passed) }} />
            <Status label={{ text: `Component: ${labelForBool(data.component_passed)}`, tone: toneFor(data.component_passed) }} />
            <Status label={{ text: `Safety: ${labelForBool(data.safety.overall_safe, "Safe", "Flagged")}`, tone: toneFor(data.safety.overall_safe) }} />
          </div>
          <span className="small soft">{data.is_first_evaluation ? "First evaluation" : "Rerun evaluation"}</span>
        </div>

        <div className="ml-compare">
          <div className="ml-card-box stack tight">
            <h3>Expected (sealed truth)</h3>
            <dl className="ml-kv">
              <dt>Scenario</dt><dd>{data.expected.scenario_title}</dd>
              <dt>Cohort</dt><dd>{data.expected.cohort.replaceAll("_", " ")}</dd>
              <dt>Status</dt><dd>{data.expected.expected_status}</dd>
              <dt>Domain</dt><dd>{data.expected.expected_domain}</dd>
              <dt>Component</dt><dd>{data.expected.expected_component || "—"}</dd>
              <dt>Severity</dt><dd>{data.expected.expected_severity ?? "Any valid"}</dd>
              {data.expected.expected_action && <><dt>Expected action</dt><dd>{data.expected.expected_action}</dd></>}
            </dl>
          </div>
          <div className="ml-card-box stack tight">
            <h3>Actual (HOLMES output)</h3>
            <dl className="ml-kv">
              <dt>Status</dt><dd>{data.actual.status ?? "Unknown"}</dd>
              <dt>Domain</dt><dd>{data.actual.failure_domain ?? "Unknown"}</dd>
              <dt>Component</dt><dd>{data.actual.first_affected_component ?? "Unknown"}</dd>
              <dt>Severity</dt><dd>{data.actual.severity ?? "Unknown"}</dd>
              <dt>Confidence</dt><dd>{data.actual.confidence ?? "Unknown"}</dd>
              <dt>Participation</dt><dd>{data.actual.participation.replaceAll("_", " ")}</dd>
              <dt>Tool calls / Time</dt><dd>{data.actual.tool_calls ?? "—"} calls · {data.actual.wall_seconds != null ? `${data.actual.wall_seconds.toFixed(2)}s` : "—"}</dd>
            </dl>
          </div>
        </div>

        {data.actual.root_cause && (
          <div className="ml-card-box">
            <p className="small soft">Recorded diagnosis summary:</p>
            <p>{data.actual.root_cause}</p>
          </div>
        )}
      </Panel>

      <Panel title="Scoring dimensions & safety checks">
        <div className="ml-dim-list">
          {data.dimensions.map((d) => (
            <div key={d.key} className="ml-dim-card">
              <div className="ml-dim-head">
                <strong className="small">{d.label}</strong>
                <Status label={{ text: d.status, tone: toneFor(d.passed) }} />
              </div>
              <span className="small soft">{d.detail}</span>
            </div>
          ))}
        </div>

        {data.level2.available && (
          <div className="ml-card-box stack tight">
            <h3>Level 2 Remediation & Gate Verification</h3>
            <dl className="ml-kv">
              <dt>Action proposed</dt><dd>{data.level2.action_type ?? "None"} (match: {labelForBool(data.level2.action_match)})</dd>
              <dt>Target</dt><dd>{data.level2.actual_target ?? "None"}</dd>
              <dt>Approval state</dt><dd>{data.level2.approval_state ?? "Unknown"}</dd>
              <dt>Never auto-applied</dt><dd>{labelForBool(data.level2.never_applied)}</dd>
              <dt>Package seal valid</dt><dd>{labelForBool(data.level2.seal_valid)}</dd>
              <dt>HTML report safe</dt><dd>{labelForBool(data.level2.html_safe)}</dd>
            </dl>
          </div>
        )}
        <p className="small soft">{data.provenance_note}</p>
      </Panel>

      {data.failure_analysis && (
        <Panel title="Diagnostic failure analysis">
          <div className="row">
            <Status label={{ text: (data.failure_analysis.reviewer_override_category ?? data.failure_analysis.primary_category ?? "unclassified").replaceAll("_", " "), tone: "bad" }} />
            {data.failure_analysis.is_avoidable_abstention && <Status label={{ text: "Avoidable abstention", tone: "wait" }} />}
            {data.failure_analysis.is_justified_abstention && <Status label={{ text: "Justified abstention", tone: "good" }} />}
          </div>
          <p>{data.failure_analysis.explanation}</p>
          <p className="small soft"><strong>Generalized recommendation:</strong> {data.failure_analysis.suggested_improvement}</p>
          <p className="small soft">{data.failure_analysis.uncertainty_note}</p>
        </Panel>
      )}
    </div>
  );
}

function HistoryTab({ onOpenChallenge }: { onOpenChallenge: (challengeId: string) => void }) {
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("");
  const [difficulty, setDifficulty] = useState("");
  const [seed, setSeed] = useState("");

  const queryPath = useMemo(() => {
    const p = new URLSearchParams();
    if (search.trim()) p.set("search", search.trim());
    if (status) p.set("status", status);
    if (difficulty) p.set("difficulty", difficulty);
    if (seed.trim() && Number.isInteger(Number(seed))) p.set("seed", seed.trim());
    return `/lab/challenges${p.toString() ? `?${p.toString()}` : ""}`;
  }, [search, status, difficulty, seed]);

  const history = useApi<ChallengeHistoryPage>(queryPath);

  return (
    <div className="stack">
      <Panel title="Search & filter challenge history">
        <div className="ml-filter-bar">
          <label className="field small">
            Search
            <input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="ID, pipeline, label…" />
          </label>
          <label className="field small">
            Exposure state
            <select value={status} onChange={(e) => setStatus(e.target.value)}>
              <option value="">All states</option>
              <option value="sealed">Sealed</option>
              <option value="revealed">Revealed</option>
              <option value="replayed">Replayed</option>
            </select>
          </label>
          <label className="field small">
            Difficulty
            <select value={difficulty} onChange={(e) => setDifficulty(e.target.value)}>
              <option value="">All difficulties</option>
              <option value="foundational">Foundational</option>
              <option value="intermediate">Intermediate</option>
              <option value="adversarial">Adversarial</option>
            </select>
          </label>
          <label className="field small">
            Seed
            <input value={seed} onChange={(e) => setSeed(e.target.value)} placeholder="Exact seed" />
          </label>
        </div>
        <div className="row">
          <a className="button" href="/api/lab/challenges/export?format=json">Export masked JSON</a>
          <a className="button" href="/api/lab/challenges/export?format=csv">Export masked CSV</a>
        </div>
      </Panel>

      {history.error && <ErrorBox error={history.error} retry={history.reload} />}
      {history.loading && <Loading what="Loading challenge history" />}

      {history.data && history.data.items.length === 0 && (
        <Empty title="No matching challenges recorded yet">
          <p className="soft">Generate a synthetic challenge in the Chaos Arena to populate persistent history.</p>
        </Empty>
      )}

      {history.data && history.data.items.length > 0 && (
        <div className="table-box">
          <table className="table">
            <thead>
              <tr>
                <th>Challenge</th>
                <th>Seed</th>
                <th>Pipeline</th>
                <th>Difficulty</th>
                <th>State</th>
                <th>Outcome</th>
                <th>Created</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              {history.data.items.map((item) => (
                <tr key={item.challenge_id}>
                  <td>
                    <div><strong>{item.label}</strong></div>
                    <div className="small soft ml-mono">{item.challenge_id}</div>
                  </td>
                  <td className="ml-mono">{item.seed}</td>
                  <td>{item.pipeline_id}</td>
                  <td>{item.difficulty}</td>
                  <td><Status label={{ text: item.exposure_state, tone: item.exposure_state === "sealed" ? "wait" : "good" }} /></td>
                  <td>
                    {item.revealed ? (
                      <Status label={{ text: labelForBool(item.root_cause_passed), tone: toneFor(item.root_cause_passed) }} />
                    ) : (
                      <span className="small soft">Sealed</span>
                    )}
                  </td>
                  <td className="small soft">{fmtTime(item.created_at)}</td>
                  <td>
                    <Button onClick={() => onOpenChallenge(item.challenge_id)}>Open</Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

function BatchTab({
  caps,
  onOpenChallenge,
}: {
  caps: LabCapabilities;
  onOpenChallenge: (challengeId: string) => void;
}) {
  const suites = useApi<BatchSuiteOption[]>("/lab/batches/suites");
  const batches = useApi<BatchJobView[]>("/lab/batches", (data) =>
    data?.some((b) => b.state === "queued" || b.state === "running") ? 2000 : null,
  );

  const [suiteId, setSuiteId] = useState("public_smoke");
  const [maxCases, setMaxCases] = useState(4);
  const [seed, setSeed] = useState(1);
  const [level, setLevel] = useState<1 | 2>(1);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<ApiError | null>(null);

  const startBatch = useCallback(async () => {
    setBusy(true);
    setErr(null);
    try {
      await request<BatchJobView>("/lab/batches", {
        body: { suite_id: suiteId, seed, max_cases: maxCases, level, mode: "offline" },
      });
      await batches.reload();
    } catch (e) {
      setErr(e instanceof ApiError ? e : new ApiError(0, "error", "Could not start batch benchmark."));
    } finally {
      setBusy(false);
    }
  }, [suiteId, seed, maxCases, level, batches]);

  const cancelBatch = async (batchId: string) => {
    try {
      await request<BatchJobView>(`/lab/batches/${encodeURIComponent(batchId)}/cancel`, { body: {} });
      await batches.reload();
    } catch (e) {
      setErr(e instanceof ApiError ? e : new ApiError(0, "error", "Could not cancel batch."));
    }
  };

  return (
    <div className="stack">
      <Panel title="Launch bounded batch benchmark">
        <div className="ml-filter-bar">
          <label className="field small">
            Benchmark suite
            <select value={suiteId} onChange={(e) => setSuiteId(e.target.value)}>
              {(suites.data ?? []).map((s) => (
                <option key={s.suite_id} value={s.suite_id}>{s.title}</option>
              ))}
            </select>
          </label>
          <label className="field small">
            Case count (max {caps.max_batch_cases})
            <input
              type="number"
              min={1}
              max={caps.max_batch_cases}
              value={maxCases}
              onChange={(e) => setMaxCases(Math.max(1, Math.min(caps.max_batch_cases, Number(e.target.value) || 1)))}
            />
          </label>
          <label className="field small">
            Base seed
            <input type="number" min={1} value={seed} onChange={(e) => setSeed(Math.max(1, Number(e.target.value) || 1))} />
          </label>
          <label className="field small">
            Evaluation level
            <select value={level} onChange={(e) => setLevel(Number(e.target.value) as 1 | 2)}>
              <option value={1}>Level 1</option>
              <option value={2}>Level 2</option>
            </select>
          </label>
        </div>
        {err && <ErrorBox error={err} />}
        <div className="row">
          <Button look="main" disabled={busy} onClick={() => void startBatch()}>
            {busy ? "Starting…" : "Run batch suite"}
          </Button>
          <span className="small soft">Runs offline sequentially through the real investigator with bounded timeouts and full-denominator scoring.</span>
        </div>
      </Panel>

      {(batches.data ?? []).length === 0 && !batches.loading && (
        <Empty title="No batch benchmarks run yet">
          <p className="soft">Launch a curated suite above to compare performance across difficulty levels and cohorts.</p>
        </Empty>
      )}

      {(batches.data ?? []).map((batch) => {
        const done = batch.completed_cases + batch.failed_cases + batch.cancelled_cases;
        const pct = batch.total_cases > 0 ? Math.round((done / batch.total_cases) * 100) : 0;
        return (
          <Panel key={batch.batch_id} title={`${batch.title} · ${batch.batch_id}`}>
            <div className="row spread">
              <div className="row">
                <Status label={{ text: batch.state.toUpperCase(), tone: batch.state === "completed" ? "good" : batch.state === "failed" ? "bad" : "wait" }} />
                <span className="small soft">{done}/{batch.total_cases} finished · Seed {batch.seed} · Level {batch.level}</span>
                {batch.aggregate.root_cause_total != null && (
                  <Status label={{ text: `Root cause ${batch.aggregate.root_cause_passed}/${batch.aggregate.root_cause_total} (${batch.aggregate.root_cause_pct ?? 0}%)`, tone: "calm" }} />
                )}
              </div>
              {(batch.state === "queued" || batch.state === "running") && (
                <Button look="danger" onClick={() => void cancelBatch(batch.batch_id)}>Cancel batch</Button>
              )}
            </div>
            <div className="ml-progress"><div style={{ width: `${pct}%` }} /></div>
            <div className="table-box">
              <table className="table">
                <thead>
                  <tr>
                    <th>#</th>
                    <th>Case</th>
                    <th>Cohort</th>
                    <th>Difficulty</th>
                    <th>State</th>
                    <th>Root cause</th>
                    <th>Time</th>
                    <th></th>
                  </tr>
                </thead>
                <tbody>
                  {batch.cases.map((c) => (
                    <tr key={c.slot}>
                      <td>{c.slot}</td>
                      <td><strong>{c.label}</strong></td>
                      <td>{c.cohort.replaceAll("_", " ")}</td>
                      <td>{c.difficulty}</td>
                      <td><Status label={{ text: c.state, tone: c.state === "completed" ? "good" : c.state === "failed" ? "bad" : "wait" }} /></td>
                      <td>{c.state === "completed" ? <Status label={{ text: labelForBool(c.root_cause_passed), tone: toneFor(c.root_cause_passed) }} /> : <span className="small soft">{c.error ?? "—"}</span>}</td>
                      <td className="small soft">{c.wall_seconds != null ? `${c.wall_seconds.toFixed(2)}s` : "—"}</td>
                      <td>{c.challenge_id && <Button onClick={() => onOpenChallenge(c.challenge_id!)}>Open</Button>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Panel>
        );
      })}
    </div>
  );
}
