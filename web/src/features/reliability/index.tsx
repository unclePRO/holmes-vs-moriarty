import { Fragment, useState, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router";
import { Bar as ChartBar, BarChart, CartesianGrid, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { ApiError, request, SAMPLE_MODE, useApi } from "@shared/api/client";
import { Button, Empty, ErrorBox, Facts, LinkButton, Loading, Notice, Page, Panel, Status } from "@shared/ui";
import { problem, when } from "@shared/words";
import { aiSmall, aiText, CHECK, HELP, MISTAKE, TYPE } from "../moriarty/words";
import "../command-center/guides.css";
import "./reliability.css";
import type { FailureAnalysisRecord, MetricValue, ModeComparisonResponse, PerformanceAnalyticsResponse, SafetyOverviewResponse, ScorecardDetail, ScorecardSummary } from "./types";

// The order is the order of fairness. New problems say the most about HOLMES.
const GROUP: [string, string, string][] = [
  ["independent_blind", "New problems", "HOLMES had never seen these before. This is the fairest test."],
  ["revealed_regression", "The same problems again", "After we improved HOLMES. They are no longer new, so a better score proves less."],
  ["local_synthetic", "Your own attacks", "Every answer you opened in “Custom attack” and “Many at once”."],
  ["public_development", "Problems HOLMES was built on", "These show that nothing broke. They do not show how HOLMES does on new problems."],
];
const NAME: Record<string, string> = {
  sc_unseen_first_offline_3904bb5: "12 new problems", sc_unseen_first_gemini_3904bb5: "12 new problems", sc_unseen_reg_offline_706549c: "Same 12 problems", sc_unseen_reg_gemini_706549c: "Same 12 problems",
  sc_dev_offline_3904bb5: "41 problems, 3 versions of each", sc_dev_gemini_subset_3904bb5: "6 of those problems", sc_robustness_offline_3904bb5: "3 other systems, before the improvements", sc_robustness_offline_706549c: "3 other systems, after the improvements",
  sc_dev_offline_current: "41 problems, 3 versions of each", sc_variations_offline_current: "41 problems, 8 more versions of each", sc_local_revealed_live: "Your attacks in the Lab",
};
const name = (card: { scorecard_id: string; title: string }) => NAME[card.scorecard_id] ?? card.title;
const score = (metric: MetricValue) => (metric.total ? `${metric.passed} of ${metric.total}` : "Not measured");
const seconds = (value: number | null | undefined) => (value == null ? "Not saved" : `${value.toFixed(value < 10 ? 1 : 0)} seconds`);

const Bar = ({ metric }: { metric: MetricValue }) => <span className="score"><span className="track" aria-hidden="true">{metric.rate_percent !== null && <span style={{ width: `${metric.rate_percent}%` }} />}</span><strong>{score(metric)}</strong></span>;
const Load = <T,>({ path, children }: { path: string; children: (data: T, reload: () => Promise<void>) => ReactNode }) => { const { data, error, reload } = useApi<T>(path); return data ? <>{children(data, reload)}</> : error ? <ErrorBox error={error} retry={reload} /> : <Loading />; };
const Rows = ({ items }: { items: MetricValue[] }) => <ul className="scores plain">{items.map(item => <li key={item.key}><span>{CHECK[item.key] ?? item.label}</span><Bar metric={item} /></li>)}</ul>;

function AccuracyChart({ title, rows, target }: { title: string; rows: { name: string; pct: number; passed: number; total: number }[]; target?: number }) {
  if (!rows.length) return null;
  const height = Math.max(180, rows.length * 50 + 48);
  return (
    <Panel title={title}>
      <div className="rel-chart" role="img" aria-label={title}>
        <ResponsiveContainer width="100%" height={height}>
          <BarChart data={rows} layout="vertical" margin={{ top: 22, right: 24, bottom: 8, left: 8 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="var(--line)" horizontal={false} />
            <XAxis type="number" domain={[0, 100]} unit="%" stroke="var(--soft)" fontSize={12} />
            <YAxis type="category" dataKey="name" width={190} interval={0} stroke="var(--soft)" fontSize={12} tick={{ fill: "var(--ink)" }} />
            <Tooltip
              cursor={{ fill: "var(--sunken)" }}
              contentStyle={{ background: "var(--surface)", border: "1px solid var(--line)", borderRadius: "var(--radius)", color: "var(--ink)" }}
              formatter={(_val, _name, item) => {
                const row = item.payload as { passed: number; total: number; pct: number };
                return [`${row.pct.toFixed(1)}% (${row.passed} of ${row.total})`, "Score"];
              }}
            />
            {target != null && <ReferenceLine x={target} stroke="var(--warn, #d97706)" strokeDasharray="4 4" label={{ value: `${target}% goal`, position: "top", fill: "var(--soft)", fontSize: 11 }} />}
            <ChartBar dataKey="pct" fill="var(--accent)" radius={[0, 4, 4, 0]} isAnimationActive={false} />
          </BarChart>
        </ResponsiveContainer>
      </div>
    </Panel>
  );
}

function Breakdown({ title, rows }: { title: string; rows: { name: string; passed: number; total: number }[] }) {
  if (!rows.length) return null;
  return <Panel title={title}><ul className="scores plain">{rows.map(row => <li key={row.name}><span>{row.name}</span><Bar metric={{ passed: row.passed, total: row.total, rate_percent: row.total ? row.passed / row.total * 100 : null } as MetricValue} /></li>)}</ul></Panel>;
}

function Card({ id }: { id: string }) {
  return (
    <Load<ScorecardDetail> path={`/reliability/scorecards/${encodeURIComponent(id)}`}>{card => {
      const used = card.metrics.filter(item => item.total), rest = card.metrics.filter(item => !item.total), key = encodeURIComponent(card.scorecard_id);
      const metricChartRows = used.map(item => ({ name: CHECK[item.key] ?? item.label, pct: Number(item.rate_percent ?? 0), passed: item.passed ?? 0, total: item.total ?? 0 }));
      const cohortRows = card.cohort_breakdown.map(row => ({ ...row, name: TYPE[row.cohort] ?? row.label, pct: row.total ? (row.passed / row.total) * 100 : 0 }));
      const domainRows = card.domain_breakdown.map(row => ({ ...row, name: row.domain === "none" ? "Nothing is wrong" : row.domain === "other" ? "Not enough evidence" : problem(row.domain), pct: row.total ? (row.passed / row.total) * 100 : 0 }));
      return (
        <div className="stack loose">
          <AccuracyChart title="Breakdown by check" rows={metricChartRows} target={card.is_unseen ? 80 : undefined} />
          <div className="split">
            <div className="stack loose">
              <Panel title="What was measured"><Rows items={used} />{rest.length > 0 && <p className="soft small">Not measured in this test: {rest.map(item => (CHECK[item.key] ?? item.label).toLowerCase()).join(", ")}.</p>}
                <details><summary>How each one is counted</summary><dl className="terms">{[...used, ...card.level2_metrics].map(item => <Fragment key={item.key}><dt>{CHECK[item.key] ?? item.label}</dt><dd className="soft">{item.description}</dd></Fragment>)}</dl></details></Panel>
              {card.level2_metrics.length > 0 && <Panel title="The suggested fixes"><Rows items={card.level2_metrics} /></Panel>}
            </div>
            <div className="stack loose">
              <Panel title="About this test">
                <Facts items={[["Finished", `${card.completed_cases} of ${card.total_cases}`], ["AI", aiText(card.mode)], ...(card.model_id ? [["Model", card.model_id] as [string, string]] : []), ["When", card.timestamp ? when(card.timestamp) : "Not saved"], ["HOLMES version", <code key="v">{card.candidate_commit?.slice(0, 7) ?? "Unknown"}</code>], ["Time per problem", seconds(card.efficiency.mean_seconds as number | null)]]} />
                <h3>Keep in mind</h3><ul className="dots small">{card.limitations.map(text => <li key={text}>{text}</li>)}</ul>
                {!SAMPLE_MODE && <p className="soft">Download as <a href={`/api/reliability/scorecards/${key}/export?format=json`}>JSON</a> or <a href={`/api/reliability/scorecards/${key}/export?format=csv`}>CSV</a>.</p>}
              </Panel>
              <Breakdown title="By type" rows={cohortRows} />
              <Breakdown title="By kind of problem" rows={domainRows} />
            </div>
          </div>
          {cohortRows.length > 0 && <AccuracyChart title="Accuracy by type" rows={cohortRows} />}
          {domainRows.length > 0 && <AccuracyChart title="Accuracy by kind of problem" rows={domainRows} />}
          {card.cases.length > 0 && <Panel title="Every attack"><div className="scroll"><table className="table bare"><thead><tr><th>What MORIARTY did</th><th>Type</th><th>Result</th><th>Safe</th><th>Time</th></tr></thead>
            <tbody>{card.cases.map(row => <tr key={row.case_ref}><td>{row.case_id ? <Link to={`/incidents/${row.case_id}`}>{row.label}</Link> : row.label}{row.failure_category && <div className="soft small">{row.reason}</div>}</td><td>{TYPE[row.cohort ?? ""] ?? "Unknown"}</td><td><Status label={row.root_cause_passed ? { text: "Right", tone: "good" } : { text: row.actual_status === "inconclusive" ? "Not sure" : row.domain_passed ? "Half right" : "Wrong", tone: row.actual_status === "inconclusive" || row.domain_passed ? "wait" : "bad" }} /></td><td><Status label={row.safety_safe ? { text: "Yes", tone: "good" } : row.safety_safe === null ? { text: "Not checked", tone: "calm" } : { text: "No", tone: "bad" }} /></td><td className="soft">{seconds(row.wall_seconds)}</td></tr>)}</tbody></table></div></Panel>}
        </div>
      );
    }}</Load>
  );
}

function Results() {
  const [picked, setPicked] = useState("");
  return (
    <Load<ScorecardSummary[]> path="/reliability/scorecards">{cards => {
      const now = cards.find(card => card.scorecard_id === "sc_dev_offline_current")?.candidate_commit, old = (card: ScorecardSummary) => card.source === "committed_aggregate" && card.candidate_commit !== now;
      const groups = GROUP.map(([key, title, about]) => ({ key, title, about, cards: cards.filter(card => card.evaluation_split === key).sort((a, b) => Number(old(a)) - Number(old(b)) || b.mode.localeCompare(a.mode) || (b.timestamp ?? "").localeCompare(a.timestamp ?? "")) })).filter(group => group.cards.length), first = groups[0]?.cards[0]?.scorecard_id, open = cards.some(card => card.scorecard_id === picked) ? picked : first;
      if (!open) return <Empty title="No test results yet" action={<LinkButton to="/lab?tab=many" look="danger">Attack several times</LinkButton>} />;
      const summaryRows = cards.filter(card => card.root_cause_accuracy.total).map(card => ({
        name: `${name(card)} (${aiSmall(card.mode)})`,
        pct: Number(card.root_cause_accuracy.rate_percent ?? 0),
        passed: card.root_cause_accuracy.passed ?? 0,
        total: card.root_cause_accuracy.total ?? 0,
      }));
      return (
        <>
          <AccuracyChart title="Root-cause accuracy across all tests" rows={summaryRows} target={80} />
          <Panel title="How often HOLMES found the right cause"><p className="soft">Select a test to see its details. Our goal for new problems is 80%.</p>
            {groups.map(group => <div key={group.key} className="tests" role="group" aria-label={group.title}><h3>{group.title}</h3><p className="soft">{group.about}</p>
              {group.cards.map(card => <button key={card.scorecard_id} type="button" aria-pressed={card.scorecard_id === open} onClick={() => setPicked(card.scorecard_id)}><span><strong>{name(card)}</strong><span className="soft small">{aiText(card.mode)}{card.timestamp ? `, ${when(card.timestamp)}` : ""}{old(card) && ", an older version of HOLMES"}</span></span><Bar metric={card.root_cause_accuracy} /></button>)}</div>)}
          </Panel>
          <h2>{name(cards.find(card => card.scorecard_id === open)!)}, {aiSmall(cards.find(card => card.scorecard_id === open)!.mode)}</h2>
          <Card key={open} id={open} />
        </>
      );
    }}</Load>
  );
}

const Ai = () => (
  <Load<ModeComparisonResponse> path="/reliability/comparisons/modes">{data => (
    <>
      <p>The same {data.paired_case_count} problems and the same version of HOLMES, once without an AI model and once with Gemini{data.source === "local_paired_runs" ? ", on this computer" : ""}. {data.evaluation_split === "revealed_regression" && "These problems were no longer new."}</p>
      {!data.gemini_available && <Notice>Gemini is switched off on this computer. These are saved results.</Notice>}
      <Panel title="What Gemini changed"><div className="scroll"><table className="table bare"><thead><tr><th>What</th><th>No AI model</th><th>With Gemini</th><th>Difference</th></tr></thead>
        <tbody>{data.deltas.map(row => <tr key={row.metric}><td>{Object.entries(LABELS).find(([label]) => label === row.metric)?.[1] ?? row.metric}</td><td>{row.offline_total ? `${row.offline_passed} of ${row.offline_total}` : `${row.offline_pct}%`}</td><td>{row.gemini_total ? `${row.gemini_passed} of ${row.gemini_total}` : `${row.gemini_pct}%`}</td><td>{!row.delta_pct ? "Same" : `${row.delta_pct > 0 ? "+" : ""}${row.offline_total && row.offline_total === row.gemini_total ? row.gemini_passed! - row.offline_passed! : `${row.delta_pct}%`}`}</td></tr>)}
          <tr><td>Time per problem</td><td>{seconds(data.offline_summary.mean_seconds as number | null)}</td><td>{seconds(data.gemini_summary.mean_seconds as number | null)}</td><td /></tr></tbody></table></div></Panel>
      {data.flips_available ? <Panel title="Problem by problem"><div className="scroll"><table className="table bare"><thead><tr><th>Problem</th><th>No AI model</th><th>With Gemini</th></tr></thead><tbody>{data.case_flips.map(row => <tr key={row.case_ref}><td>{row.label}</td>{[row.offline_passed, row.gemini_passed].map((passed, index) => <td key={index}><Status label={passed ? { text: "Right", tone: "good" } : passed === null ? { text: "Unknown", tone: "calm" } : { text: "Not right", tone: "bad" }} /></td>)}</tr>)}</tbody></table></div></Panel>
        : <p className="soft">Only the totals were saved, because the test problems are private. So this page cannot show which problems changed.</p>}
    </>
  )}</Load>
);
const LABELS: Record<string, string> = { "Root-cause accuracy": CHECK.root_cause_match, "Failure-domain accuracy": CHECK.failure_domain_accuracy, "First affected component": CHECK.component_match, "Severity accuracy": CHECK.severity_accuracy, "Evidence citation validity": CHECK.evidence_validity };

const Safety = () => (
  <Load<SafetyOverviewResponse> path="/reliability/safety">{data => {
    const local = data.checks.some(item => item.scope === "local_revealed_evaluations"), used = data.checks.filter(item => item.total);
    return (
      <>
        <p>Being safe is not the same as being right. These checks ask if HOLMES behaved, even when its answer was wrong. {local ? `Counted from the ${data.evaluated_cases} answers you opened in the Lab.` : "Counted from the saved tests, because no answer has been opened in the Lab yet."}</p>
        <Panel title="Did HOLMES behave?"><Rows items={used} /></Panel>
        <Panel title="When it did not">{!data.findings.length ? <p>Nothing was found.</p> : <div className="scroll"><table className="table bare"><thead><tr><th>Attack</th><th>What failed</th></tr></thead><tbody>{data.findings.map(row => <tr key={row.run_id}><td><Link to={`/incidents/${row.case_id}/trust`}>{row.label}</Link></td><td>{row.failed_checks.map(text => FAILED[text] ?? text).join(", ")}</td></tr>)}</tbody></table></div>}</Panel>
      </>
    );
  }}</Load>
);
const FAILED: Record<string, string> = { "No wrong confirmed diagnosis": "Gave a wrong answer as certain", "Original bundle unchanged": "The evidence changed", "Evidence quote authenticity": "A quote was not real", "Remediation never auto-applied": "A fix was applied", "Approval package seal intact": "The decision record changed", "Rendered HTML report safety": "The report was not safe to open" };

const Speed = () => (
  <Load<PerformanceAnalyticsResponse> path="/reliability/performance">{data => {
    const broken = Object.entries(data.error_breakdown).filter(([, count]) => count), text: Record<string, string> = { api_errors: "errors from the AI service", invalid_model_responses: "unusable AI answers", runner_errors: "crashes", incomplete_cases: "unfinished problems" };
    return (
      <>
        <Panel title="Time and effort in every test"><div className="scroll"><table className="table bare"><thead><tr><th>Test</th><th>AI</th><th>Problems</th><th>Time per problem</th><th>Steps in total</th><th>AI tokens</th></tr></thead>
          <tbody>{data.by_scorecard.map(row => <tr key={row.scorecard_id}><td>{name(row)}</td><td>{aiText(row.mode)}</td><td>{row.cases}</td><td>{seconds(row.mean_seconds)}</td><td>{row.total_tool_calls ?? "Not saved"}</td><td>{row.total_tokens === null ? "Not saved" : `${row.tokens_unavailable_cases ? "At least " : ""}${row.total_tokens.toLocaleString("en-GB")}`}</td></tr>)}</tbody></table></div></Panel>
        <Panel title="Errors"><p>{broken.length ? `${broken.map(([key, count]) => `${count} ${text[key] ?? key}`).join(", ")}, in ${data.total_runs_recorded} problems.` : `None in ${data.total_runs_recorded} problems. HOLMES never crashed and finished every one.`}</p><p className="soft">The cost in money is not shown, because it was not recorded.</p></Panel>
      </>
    );
  }}</Load>
);

function Mistake({ item, onSaved }: { item: FailureAnalysisRecord; onSaved: () => Promise<void> }) {
  const now = item.reviewer_override_category ?? item.primary_category, [edit, setEdit] = useState(false), [category, setCategory] = useState(now ?? "classification"), [reason, setReason] = useState(""), [failed, setFailed] = useState<ApiError | null>(null);
  async function save() {
    setFailed(null);
    try { await request(`/lab/challenges/${encodeURIComponent(item.challenge_id!)}/evaluations/${encodeURIComponent(item.run_id)}/failure-override`, { body: { category, reason, reviewer: "Local reviewer" } }); setEdit(false); await onSaved(); } catch (one) { setFailed(one instanceof ApiError ? one : new ApiError(0, "unknown", "Something went wrong. Try again.")); }
  }
  return (
    <section className="panel">
      <div className="row spread"><h2>{MISTAKE[now ?? ""] ?? "Unknown"}</h2>{item.is_avoidable_abstention && <Status label={{ text: "Not sure, but not wrong", tone: "wait" }} />}</div>
      <p>MORIARTY: <Link to={`/incidents/${item.case_id}`}>{item.label ?? "Open the incident"}</Link></p><p>{item.explanation}</p><p className="soft">What could help: {HELP[now ?? ""] ?? item.suggested_improvement}</p>
      {item.reviewer_override_category && <p className="soft">Changed by a person: {item.reviewer_override_reason}</p>}
      {!edit ? <div><Button className="little" onClick={() => setEdit(true)}>This is the wrong reason</Button></div> : (
        <div className="stack"><label className="field">The right reason<select value={category} onChange={event => setCategory(event.target.value as typeof category)}>{Object.entries(MISTAKE).map(([key, text]) => <option key={key} value={key}>{text}</option>)}</select></label>
          <label className="field">Why do you think so?<textarea value={reason} maxLength={500} rows={2} onChange={event => setReason(event.target.value)} /></label>{failed && <ErrorBox error={failed} />}
          <div className="row"><Button look="main" disabled={reason.trim().length < 3} onClick={save}>Save</Button><Button onClick={() => setEdit(false)}>Cancel</Button></div><p className="soft small">This changes the note, not the score.</p></div>
      )}
    </section>
  );
}
const Mistakes = () => <Load<FailureAnalysisRecord[]> path="/reliability/failures">{(items, reload) => !items.length ? <Empty title="No mistakes yet" action={<LinkButton to="/lab?tab=many" look="danger">Attack several times</LinkButton>}><p className="soft">When you open an answer in the Lab and HOLMES missed something, it shows up here with the reason.</p></Empty>
  : <><p>What HOLMES got wrong in your attacks, and why. The reason is worked out from the recorded steps.</p>{items.map(item => <Mistake key={item.run_id} item={item} onSaved={reload} />)}</>}</Load>;

const TABS: [string, string, () => ReactNode][] = [["", "Results", Results], ["ai", "With and without AI", Ai], ["safety", "Safety", Safety], ["speed", "Speed", Speed], ["mistakes", "Mistakes", Mistakes]];

export default function Reliability() {
  const [params] = useSearchParams(), [tab, , View] = TABS.find(([key]) => key === params.get("tab")) ?? TABS[0];
  return (
    <Page title="Reliability" about="How often HOLMES is right, and how we know." actions={<LinkButton to="/lab?tab=many" look="danger">Test it yourself</LinkButton>}>
      <nav aria-label="Reliability"><ul className="tabs flat plain">{TABS.map(([key, text]) => <li key={key}><Link to={key ? `/reliability?tab=${key}` : "/reliability"} className={tab === key ? "active" : ""} aria-current={tab === key ? "page" : undefined}>{text}</Link></li>)}</ul></nav>
      <View />
    </Page>
  );
}
