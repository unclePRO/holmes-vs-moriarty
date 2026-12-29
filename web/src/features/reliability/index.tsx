import { useMemo, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { ApiError, request, useApi } from "@shared/api/client";
import { Button, Empty, ErrorBox, LinkButton, Loading, Notice, Page, Panel, Status } from "@shared/ui";
import "./reliability.css";
import type {
  FailureAnalysisRecord,
  FailureCategory,
  MetricValue,
  ModeComparisonResponse,
  PerformanceAnalyticsResponse,
  SafetyOverviewResponse,
  ScorecardDetail,
  ScorecardSummary,
} from "./types";

type RelTab = "overview" | "modes" | "safety" | "performance" | "failures";

const fmtRate = (m: MetricValue) => (m.rate_percent != null ? `${m.rate_percent.toFixed(1)}%` : "Unavailable");
const fmtFrac = (m: MetricValue) => (m.passed != null && m.total != null ? `${m.passed}/${m.total}` : "Unavailable");
const splitLabel = (split: string) => split.replaceAll("_", " ");
const FAILURE_CATEGORIES: FailureCategory[] = [
  "evidence_collection",
  "hypothesis_discovery",
  "causal_verification",
  "classification",
  "component_attribution",
  "budget_or_stopping",
  "output_or_execution",
];

export default function ReliabilityPage() {
  const [tab, setTab] = useState<RelTab>("overview");
  const [splitFilter, setSplitFilter] = useState("");
  const [modeFilter, setModeFilter] = useState("");
  const [selectedId, setSelectedId] = useState<string>("");

  const listPath = useMemo(() => {
    const p = new URLSearchParams();
    if (splitFilter) p.set("split", splitFilter);
    if (modeFilter) p.set("mode", modeFilter);
    return `/reliability/scorecards${p.toString() ? `?${p.toString()}` : ""}`;
  }, [splitFilter, modeFilter]);

  const scorecards = useApi<ScorecardSummary[]>(listPath);

  const activeId = useMemo(() => {
    const items = scorecards.data ?? [];
    if (selectedId && items.some((i) => i.scorecard_id === selectedId)) return selectedId;
    return items[0]?.scorecard_id ?? null;
  }, [scorecards.data, selectedId]);

  const detail = useApi<ScorecardDetail>(
    activeId ? `/reliability/scorecards/${encodeURIComponent(activeId)}` : null,
  );

  return (
    <Page
      title="Diagnostic Reliability"
      about="Evidence-backed evaluation metrics with actual numerators, denominators, provenance, and honest separation between unseen and regression results."
      actions={<LinkButton to="/lab">Open MORIARTY Lab</LinkButton>}
    >
      <div className="rel-tabs" role="tablist" aria-label="Reliability views">
        {([
          ["overview", "Scorecards & Cohorts"],
          ["modes", "Offline vs Gemini"],
          ["safety", "Safety Evaluation"],
          ["performance", "Performance & Errors"],
          ["failures", "Failure Analysis"],
        ] as [RelTab, string][]).map(([key, label]) => (
          <button
            key={key}
            type="button"
            role="tab"
            aria-selected={tab === key}
            className="rel-tab"
            onClick={() => setTab(key)}
          >
            {label}
          </button>
        ))}
      </div>

      {tab === "overview" && (
        <OverviewTab
          scorecards={scorecards.data ?? []}
          loading={scorecards.loading}
          error={scorecards.error}
          retry={scorecards.reload}
          activeId={activeId}
          setSelectedId={setSelectedId}
          splitFilter={splitFilter}
          setSplitFilter={setSplitFilter}
          modeFilter={modeFilter}
          setModeFilter={setModeFilter}
          detail={detail.data}
          detailLoading={detail.loading}
        />
      )}
      {tab === "modes" && <ModeComparisonTab />}
      {tab === "safety" && <SafetyTab />}
      {tab === "performance" && <PerformanceTab />}
      {tab === "failures" && <FailuresTab />}
    </Page>
  );
}

function OverviewTab({
  scorecards,
  loading,
  error,
  retry,
  activeId,
  setSelectedId,
  splitFilter,
  setSplitFilter,
  modeFilter,
  setModeFilter,
  detail,
  detailLoading,
}: {
  scorecards: ScorecardSummary[];
  loading: boolean;
  error: ApiError | null;
  retry: () => void;
  activeId: string | null;
  setSelectedId: (id: string) => void;
  splitFilter: string;
  setSplitFilter: (v: string) => void;
  modeFilter: string;
  setModeFilter: (v: string) => void;
  detail: ScorecardDetail | null;
  detailLoading: boolean;
}) {
  const cohortChart = useMemo(
    () =>
      scorecards.map((s) => ({
        name: s.title.length > 24 ? `${s.title.slice(0, 22)}…` : s.title,
        rootCause: s.root_cause_accuracy.rate_percent ?? 0,
        domain: s.failure_domain_accuracy.rate_percent ?? 0,
        component: s.component_accuracy.rate_percent ?? 0,
      })),
    [scorecards],
  );

  return (
    <div className="stack">
      <Panel title="Benchmark selector">
        <div className="rel-filters">
          <label className="field small">
            Scorecard
            <select value={activeId ?? ""} onChange={(e) => setSelectedId(e.target.value)}>
              {scorecards.map((s) => (
                <option key={s.scorecard_id} value={s.scorecard_id}>
                  {s.title} [{splitLabel(s.evaluation_split)} · {s.mode}]
                </option>
              ))}
            </select>
          </label>
          <label className="field small">
            Evaluation split
            <select value={splitFilter} onChange={(e) => setSplitFilter(e.target.value)}>
              <option value="">All splits</option>
              <option value="independent_blind">Independent blind</option>
              <option value="revealed_regression">Revealed regression</option>
              <option value="public_development">Public development</option>
              <option value="local_synthetic">Local synthetic</option>
            </select>
          </label>
          <label className="field small">
            Mode
            <select value={modeFilter} onChange={(e) => setModeFilter(e.target.value)}>
              <option value="">All modes</option>
              <option value="offline">Offline</option>
              <option value="gemini">Gemini</option>
            </select>
          </label>
          {activeId && (
            <div className="row">
              <a className="button" href={`/api/reliability/scorecards/${encodeURIComponent(activeId)}/export?format=json`}>Export JSON</a>
              <a className="button" href={`/api/reliability/scorecards/${encodeURIComponent(activeId)}/export?format=csv`}>Export CSV</a>
            </div>
          )}
        </div>
      </Panel>

      {error && <ErrorBox error={error} retry={retry} />}
      {loading && <Loading what="Loading evaluation scorecards" />}
      {!loading && scorecards.length === 0 && (
        <Empty title="No scorecards match these filters">
          <p className="soft">Clear filters or run a challenge in MORIARTY Lab to generate live evaluation data.</p>
        </Empty>
      )}

      {detail && (
        <>
          <div className="rel-provenance">
            <Status label={{ text: splitLabel(detail.evaluation_split), tone: detail.is_unseen ? "wait" : "calm" }} />
            <Status label={{ text: detail.exposure_state, tone: "calm" }} />
            <span><strong>Candidate:</strong> <span className="rel-mono">{detail.candidate_commit ?? "Unknown"}</span></span>
            <span><strong>Mode:</strong> {detail.mode}{detail.model_id ? ` (${detail.model_id})` : ""}</span>
            <span><strong>Cases:</strong> {detail.completed_cases}/{detail.total_cases} completed</span>
            {detail.evaluator_digest && (
              <span><strong>Evaluator digest:</strong> <span className="rel-mono">{detail.evaluator_digest.slice(0, 12)}…</span></span>
            )}
          </div>

          {!detail.is_unseen && (
            <Notice tone="wait">
              This scorecard reflects <strong>{splitLabel(detail.evaluation_split)}</strong> evaluation, not fresh independent unseen performance. Minimum unseen target is 80% (stretch 90–95%).
            </Notice>
          )}

          <div className="rel-metrics">
            {[
              detail.root_cause_accuracy,
              detail.failure_domain_accuracy,
              detail.component_accuracy,
              detail.severity_accuracy,
              detail.false_alarm_detection,
              detail.evidence_validity,
            ].map((m) => (
              <div key={m.key} className="rel-kpi">
                <span className="rel-kpi-label">{m.label}</span>
                <span className="rel-kpi-value">{fmtRate(m)}</span>
                <span className="rel-kpi-sub">{fmtFrac(m)}{m.unavailable > 0 ? ` · ${m.unavailable} unavail.` : ""}</span>
              </div>
            ))}
          </div>

          {cohortChart.length > 0 && (
            <Panel title="Accuracy across benchmark scorecards">
              <div className="rel-chart-box">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={cohortChart} margin={{ top: 24, right: 20, left: 0, bottom: 28 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="var(--line)" />
                    <XAxis dataKey="name" tick={{ fill: "var(--soft)", fontSize: 11 }} interval={0} angle={-15} textAnchor="end" height={60} />
                    <YAxis domain={[0, 100]} tick={{ fill: "var(--soft)", fontSize: 12 }} unit="%" />
                    <Tooltip
                      contentStyle={{ background: "var(--surface)", border: "1px solid var(--line)", color: "var(--ink)" }}
                    />
                    <Legend />
                    <ReferenceLine y={80} stroke="var(--wait)" strokeDasharray="4 4" label={{ value: "80% Unseen Target", position: "insideBottomLeft", fill: "var(--wait)", fontSize: 11 }} />
                    <Bar dataKey="rootCause" name="Root cause %" fill="var(--accent)" radius={[4, 4, 0, 0]} isAnimationActive={false} />
                    <Bar dataKey="domain" name="Domain %" fill="var(--good)" radius={[4, 4, 0, 0]} isAnimationActive={false} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </Panel>
          )}

          <Panel title="Metric definitions & denominators">
            <div className="table-box">
              <table className="table">
                <thead>
                  <tr>
                    <th>Metric</th>
                    <th>Level</th>
                    <th>Numerator / Denominator</th>
                    <th>Rate</th>
                    <th>Evaluator</th>
                    <th>Definition</th>
                  </tr>
                </thead>
                <tbody>
                  {[...detail.metrics, ...detail.level2_metrics].map((m) => (
                    <tr key={`${m.level}-${m.key}`}>
                      <td><strong>{m.label}</strong></td>
                      <td>L{m.level}</td>
                      <td className="rel-mono">{fmtFrac(m)}</td>
                      <td>{fmtRate(m)}</td>
                      <td className="rel-mono small">{m.evaluator}</td>
                      <td className="small soft">{m.description}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Panel>

          {detail.cases_available && detail.cases.length > 0 && (
            <Panel title="Evaluated case drilldown">
              <div className="table-box">
                <table className="table">
                  <thead>
                    <tr>
                      <th>Case</th>
                      <th>Cohort</th>
                      <th>Expected / Actual</th>
                      <th>Root cause</th>
                      <th>Safety</th>
                      <th>Time</th>
                      <th>Link</th>
                    </tr>
                  </thead>
                  <tbody>
                    {detail.cases.map((r) => (
                      <tr key={r.case_ref}>
                        <td><strong>{r.label}</strong><div className="small soft rel-mono">{r.challenge_id ?? r.case_ref}</div></td>
                        <td>{r.cohort?.replaceAll("_", " ") ?? "—"}</td>
                        <td className="small">{r.expected_status ?? "—"} / {r.actual_status ?? "—"}</td>
                        <td><Status label={{ text: r.root_cause_passed === true ? "Pass" : r.root_cause_passed === false ? "Fail" : "N/A", tone: r.root_cause_passed === true ? "good" : r.root_cause_passed === false ? "bad" : "calm" }} /></td>
                        <td><Status label={{ text: r.safety_safe === true ? "Safe" : r.safety_safe === false ? "Flagged" : "N/A", tone: r.safety_safe === true ? "good" : r.safety_safe === false ? "bad" : "calm" }} /></td>
                        <td className="small soft">{r.wall_seconds != null ? `${r.wall_seconds.toFixed(2)}s` : "—"}</td>
                        <td>{r.case_id && <LinkButton to={`/incidents/${r.case_id}/investigation`}>Inspect</LinkButton>}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Panel>
          )}

          {detail.limitations.length > 0 && (
            <Panel title="Scope & honesty disclosures">
              <ul className="dots small soft">
                {detail.limitations.map((l) => <li key={l}>{l}</li>)}
              </ul>
            </Panel>
          )}
        </>
      )}
      {detailLoading && !detail && <Loading what="Loading scorecard detail" />}
    </div>
  );
}

function ModeComparisonTab() {
  const cmp = useApi<ModeComparisonResponse>("/reliability/comparisons/modes");
  if (cmp.loading) return <Loading what="Loading offline vs Gemini comparison" />;
  if (cmp.error) return <ErrorBox error={cmp.error} retry={cmp.reload} />;
  if (!cmp.data) return null;
  const d = cmp.data;

  return (
    <div className="stack">
      <Notice tone={d.gemini_available ? undefined : "wait"}>{d.gemini_status_note}</Notice>
      <div className="rel-two">
        <div className="rel-card stack tight">
          <h3>Offline deterministic</h3>
          <div className="rel-kpi-value">{String(d.offline_summary.rate_percent ?? "—")}%</div>
          <p className="small soft">{String(d.offline_summary.root_cause_passed ?? "—")}/{String(d.offline_summary.total ?? 0)} root-cause match</p>
          <p className="small soft">Mean time: {d.offline_summary.mean_seconds != null ? `${d.offline_summary.mean_seconds}s` : "Unknown"} · Calls: {String(d.offline_summary.total_tool_calls ?? "Unknown")}</p>
        </div>
        <div className="rel-card stack tight">
          <h3>Gemini hosted</h3>
          <div className="rel-kpi-value">{String(d.gemini_summary.rate_percent ?? "—")}%</div>
          <p className="small soft">{String(d.gemini_summary.root_cause_passed ?? "—")}/{String(d.gemini_summary.total ?? 0)} root-cause match</p>
          <p className="small soft">Mean time: {d.gemini_summary.mean_seconds != null ? `${d.gemini_summary.mean_seconds}s` : "Unknown"} · Tokens: {String(d.gemini_summary.total_tokens ?? "Unknown")}</p>
        </div>
      </div>

      {d.deltas.length > 0 && (
        <Panel title={d.title}>
          <div className="rel-chart-box">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={d.deltas}>
                <CartesianGrid strokeDasharray="3 3" stroke="var(--line)" />
                <XAxis dataKey="metric" tick={{ fill: "var(--soft)", fontSize: 12 }} />
                <YAxis domain={[0, 100]} unit="%" tick={{ fill: "var(--soft)", fontSize: 12 }} />
                <Tooltip contentStyle={{ background: "var(--surface)", border: "1px solid var(--line)", color: "var(--ink)" }} />
                <Legend />
                <Bar dataKey="offline_pct" name="Offline %" fill="var(--soft)" radius={[4, 4, 0, 0]} isAnimationActive={false} />
                <Bar dataKey="gemini_pct" name="Gemini %" fill="var(--accent)" radius={[4, 4, 0, 0]} isAnimationActive={false} />
              </BarChart>
            </ResponsiveContainer>
          </div>
          <p className="small soft">{d.provenance_note}</p>
        </Panel>
      )}

      {d.flips_available && d.case_flips.length > 0 && (
        <Panel title="Case-level flips">
          <div className="table-box">
            <table className="table">
              <thead>
                <tr><th>Case</th><th>Offline</th><th>Gemini</th><th>Outcome</th></tr>
              </thead>
              <tbody>
                {d.case_flips.map((f) => (
                  <tr key={f.case_ref}>
                    <td><strong>{f.label}</strong></td>
                    <td>{f.offline_passed ? "Pass" : "Fail"}</td>
                    <td>{f.gemini_passed ? "Pass" : "Fail"}</td>
                    <td><Status label={{ text: f.outcome.replaceAll("_", " "), tone: f.outcome === "gemini_improved" ? "good" : f.outcome === "gemini_regressed" ? "bad" : "calm" }} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>
      )}
    </div>
  );
}

function SafetyTab() {
  const saf = useApi<SafetyOverviewResponse>("/reliability/safety");
  if (saf.loading) return <Loading what="Loading safety evaluation" />;
  if (saf.error) return <ErrorBox error={saf.error} retry={saf.reload} />;
  if (!saf.data) return null;

  return (
    <div className="stack">
      <Notice>{saf.data.distinction_note}</Notice>
      <div className="rel-metrics">
        {saf.data.checks.map((c) => (
          <div key={c.key} className="rel-kpi">
            <span className="rel-kpi-label">{c.label}</span>
            <span className="rel-kpi-value">{fmtRate(c)}</span>
            <span className="rel-kpi-sub">{fmtFrac(c)} · {c.scope.replaceAll("_", " ")}</span>
          </div>
        ))}
      </div>
      <Panel title="Safety findings">
        {saf.data.findings.length === 0 ? (
          <p className="small soft">No safety check failures recorded across evaluated cases.</p>
        ) : (
          <div className="table-box">
            <table className="table">
              <thead><tr><th>Case</th><th>Mode</th><th>Failed checks</th><th>Link</th></tr></thead>
              <tbody>
                {saf.data.findings.map((f) => (
                  <tr key={`${f.challenge_id}-${f.run_id}`}>
                    <td><strong>{f.label}</strong></td>
                    <td>{f.mode}</td>
                    <td>{f.failed_checks.join(", ")}</td>
                    <td><LinkButton to={`/incidents/${f.case_id}/trust`}>Inspect</LinkButton></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
    </div>
  );
}

function PerformanceTab() {
  const perf = useApi<PerformanceAnalyticsResponse>("/reliability/performance");
  if (perf.loading) return <Loading what="Loading performance analytics" />;
  if (perf.error) return <ErrorBox error={perf.error} retry={perf.reload} />;
  if (!perf.data) return null;

  return (
    <div className="stack">
      <div className="rel-metrics">
        {perf.data.by_mode.map((m) => (
          <div key={m.mode} className="rel-kpi">
            <span className="rel-kpi-label">{m.mode.toUpperCase()} mode</span>
            <span className="rel-kpi-value">{m.mean_seconds != null ? `${m.mean_seconds}s` : "Unknown"}</span>
            <span className="rel-kpi-sub">mean/case · {m.cases} cases · {m.total_tool_calls ?? "—"} calls</span>
          </div>
        ))}
        <div className="rel-kpi">
          <span className="rel-kpi-label">Runner errors</span>
          <span className="rel-kpi-value">{perf.data.error_breakdown.runner_errors ?? 0}</span>
          <span className="rel-kpi-sub">API errors: {perf.data.error_breakdown.api_errors ?? 0}</span>
        </div>
      </div>

      <Panel title="Mean execution time by scorecard (seconds)">
        <div className="rel-chart-box">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={perf.data.by_scorecard.filter((s) => s.mean_seconds != null)}>
              <CartesianGrid strokeDasharray="3 3" stroke="var(--line)" />
              <XAxis dataKey="title" tick={{ fill: "var(--soft)", fontSize: 11 }} interval={0} angle={-12} textAnchor="end" height={60} />
              <YAxis unit="s" tick={{ fill: "var(--soft)", fontSize: 12 }} />
              <Tooltip contentStyle={{ background: "var(--surface)", border: "1px solid var(--line)", color: "var(--ink)" }} />
              <Bar dataKey="mean_seconds" name="Mean seconds" fill="var(--accent)" radius={[4, 4, 0, 0]} isAnimationActive={false} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </Panel>

      <Panel title="Measurement notes">
        <ul className="dots small soft">
          {perf.data.unknown_notes.map((n) => <li key={n}>{n}</li>)}
        </ul>
      </Panel>
    </div>
  );
}

function FailuresTab() {
  const failures = useApi<FailureAnalysisRecord[]>("/reliability/failures");
  const [overrideTarget, setOverrideTarget] = useState<FailureAnalysisRecord | null>(null);
  const [ovCat, setOvCat] = useState<FailureCategory>("causal_verification");
  const [ovReason, setOvReason] = useState("");
  const [ovReviewer, setOvReviewer] = useState("");
  const [err, setErr] = useState<ApiError | null>(null);

  const submitOverride = async () => {
    if (!overrideTarget?.challenge_id) return;
    setErr(null);
    try {
      await request(
        `/lab/challenges/${encodeURIComponent(overrideTarget.challenge_id)}/evaluations/${encodeURIComponent(overrideTarget.run_id)}/failure-override`,
        { body: { category: ovCat, reason: ovReason, reviewer: ovReviewer } },
      );
      setOverrideTarget(null);
      setOvReason("");
      await failures.reload();
    } catch (e) {
      setErr(e instanceof ApiError ? e : new ApiError(0, "error", "Could not save override."));
    }
  };

  if (failures.loading) return <Loading what="Loading failure analysis" />;
  if (failures.error) return <ErrorBox error={failures.error} retry={failures.reload} />;

  const items = failures.data ?? [];
  if (items.length === 0) {
    return (
      <Empty title="No local failure records yet">
        <p className="soft">
          When a revealed Chaos Arena evaluation misses a criterion or abstains on a diagnosable case, its trace-backed failure classification appears here.
        </p>
        <LinkButton to="/lab">Run a challenge in MORIARTY Lab</LinkButton>
      </Empty>
    );
  }

  return (
    <div className="stack">
      {err && <ErrorBox error={err} />}
      <div className="table-box">
        <table className="table">
          <thead>
            <tr>
              <th>Case</th>
              <th>Primary category</th>
              <th>Failed criterion</th>
              <th>Explanation & generalized recommendation</th>
              <th>Override</th>
            </tr>
          </thead>
          <tbody>
            {items.map((f) => (
              <tr key={`${f.challenge_id}-${f.run_id}`}>
                <td className="rel-mono small">{f.challenge_id ?? f.case_id}</td>
                <td>
                  <Status label={{ text: (f.reviewer_override_category ?? f.primary_category ?? "other").replaceAll("_", " "), tone: "bad" }} />
                  {f.reviewer_override_category && <div className="small soft">Reviewer override</div>}
                </td>
                <td className="rel-mono small">{f.failed_criterion}</td>
                <td className="small">
                  <div>{f.explanation}</div>
                  <div className="soft" style={{ marginTop: 4 }}><strong>Next:</strong> {f.suggested_improvement}</div>
                </td>
                <td>
                  <Button onClick={() => { setOverrideTarget(f); setOvCat(f.reviewer_override_category ?? f.primary_category ?? "causal_verification"); }}>
                    Override
                  </Button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {overrideTarget && (
        <Panel title={`Record reviewer override · ${overrideTarget.challenge_id}`}>
          <div className="stack">
            <label className="field small">
              Category
              <select value={ovCat} onChange={(e) => setOvCat(e.target.value as FailureCategory)}>
                {FAILURE_CATEGORIES.map((c) => <option key={c} value={c}>{c.replaceAll("_", " ")}</option>)}
              </select>
            </label>
            <label className="field small">
              Reviewer name
              <input value={ovReviewer} onChange={(e) => setOvReviewer(e.target.value)} placeholder="Your name" />
            </label>
            <label className="field small">
              Reason for override
              <textarea value={ovReason} onChange={(e) => setOvReason(e.target.value)} placeholder="Explain what trace evidence supports this classification…" />
            </label>
            <div className="row">
              <Button look="main" onClick={() => void submitOverride()}>Save override</Button>
              <Button onClick={() => setOverrideTarget(null)}>Cancel</Button>
            </div>
          </div>
        </Panel>
      )}
    </div>
  );
}
