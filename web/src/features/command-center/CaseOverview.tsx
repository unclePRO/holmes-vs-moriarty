import { useState } from "react";
import { Link } from "react-router";
import { ApiError, cancelJob, dossierUrl, downloadUrl, SAMPLE_MODE, startRun } from "@shared/api/client";
import type { Alert, RunSummary } from "@shared/api/types";
import { useCase } from "@shared/case";
import { AttackPanel } from "../attack/AttackPanel";
import { Button, Empty, ErrorBox, Facts, LinkButton, Notice, Panel, Status } from "@shared/ui";
import { component, duration, nextStep, problem, runLabel, SEVERITY, titled, VERDICT, when } from "@shared/words";

/** The whole case as three short answers. The exact wording is one click away. */
function Result({ run, alerts, to }: { run: RunSummary; alerts: Alert[]; to: (tab: string) => string }) {
  const next = nextStep(run), decide = run.approval_state === "proposed" || run.approval_state === "needs_investigation", found = run.diagnosis_status === "diagnosed";
  if (!run.diagnosis_status) return <Notice tone="wait">This run finished, but its result could not be read.</Notice>;
  const severity = run.severity && run.severity !== "none" ? SEVERITY[run.severity] : null, start = component(run.first_affected_component);
  const others = run.affected_components.filter(name => name !== run.first_affected_component).map(component).join(", ");
  return (
    <section className="story">
      <div><h2>What was reported</h2>{alerts.map(alert => <div key={alert.alert_id}><p className="answer">{titled(alert.signal)}</p><p className="soft">{alert.source ? `From the ${component(alert.source)}, ` : ""}{when(alert.time)}</p></div>)}</div>
      <div>
        <h2>{found ? "What went wrong" : "What HOLMES found"}</h2>
        <p className="answer strong">{run.plain_cause}</p>
        {found && <Facts items={[["Kind of problem", problem(run.failure_domain)], ["It started at", start], ["Also affected", others || "Nothing else"], ["How serious", severity ? <Status label={severity} /> : null]]} />}
        <div className="row"><LinkButton to={to("investigation")}>{found ? "See how HOLMES knows" : run.diagnosis_status === "false_alarm" ? "See what it checked" : "See what is missing"}</LinkButton></div>
        {run.root_cause && run.root_cause !== "Undetermined" && <details><summary>Exact wording</summary><p className="wrap">{run.root_cause}</p></details>}
      </div>
      <div>
        <h2>{run.approval_state === "approved" ? "What you approved" : "What to do now"}</h2>
        <p className="answer">{run.plain_next ?? "This run looked only for the cause. Run it again to get a suggested fix."}</p>
        {run.approval_state === "approved" && <p className="soft">HOLMES has not changed anything. A person has to do this.</p>}
        {next && <div className="row"><Status label={next} /><LinkButton to={to("remediation")} look={decide ? "main" : ""}>{decide ? "Look at the fix and decide" : "See the fix"}</LinkButton></div>}
      </div>
    </section>
  );
}

export function CaseOverview() {
  const { item, run, reload } = useCase();
  const [failed, setFailed] = useState<ApiError | null>(null), [busy, setBusy] = useState(false);
  const old = run && run.run_id !== item.latest_run?.run_id ? `?run=${run.run_id}` : "", to = (tab: string) => `/incidents/${item.case_id}/${tab}${old}`;
  async function act(work: () => Promise<unknown>) {
    setBusy(true);
    setFailed(null);
    try { await work(); await reload(); } catch (error) { setFailed(error instanceof ApiError ? error : new ApiError(0, "unknown", "Something went wrong.")); } finally { setBusy(false); }
  }
  const again = (text: string) => <Button look={text === "Run again" ? "" : "main"} disabled={busy || item.active_run_id !== null} onClick={() => act(() => startRun(item.case_id))}>{text}</Button>;
  return (
    <div className="page">
      {failed && <ErrorBox error={failed} />}
      <div className="split">
        <div className="stack loose">
          {!run ? <Empty title="HOLMES has not looked at this yet" action={again("Start the investigation")} />
            : run.state === "queued" || run.state === "running" ? (
              <section className="panel working" role="status"><h2>{run.state === "queued" ? "Waiting for another run to finish" : "HOLMES is reading the evidence"}</h2>
                <p className="soft">This usually takes a few seconds. You can leave this page.</p><div><Button disabled={busy} onClick={() => act(() => cancelJob(run.job_id))}>Cancel</Button></div></section>
            ) : run.state === "completed" ? <Result run={run} alerts={item.alerts} to={to} />
            : <Empty title={run.state === "cancelled" ? "This run was cancelled" : "This run did not finish"} action={again("Try again")}><p className="soft">{run.error?.message ?? "There is no result to show."}</p></Empty>}
          {run?.state !== "completed" && <Panel title="What was reported"><ul className="plain stack tight">{item.alerts.map(alert => <li key={alert.alert_id}>{titled(alert.signal)}</li>)}</ul></Panel>}
        </div>
        <div className="stack loose">
          {item.challenge_id && <Panel title="MORIARTY did this"><p>{item.checked ? `${VERDICT[item.checked].text}.` : "The attack and its real answer are in the Lab."}</p><div><LinkButton to={`/lab?tab=custom&challenge=${item.challenge_id}`}>Open it in the Lab</LinkButton></div></Panel>}
          {item.attack && !item.challenge_id && <AttackPanel caseId={item.case_id} state={item.latest_run?.state ?? null} />}
          <Panel title="Runs">
            {!item.runs.length && <p className="soft">None yet.</p>}
            <ol className="runs plain">{item.runs.map((one, index) => (
              <li key={one.run_id} aria-current={one.run_id === run?.run_id || undefined}><Link to={index ? `?run=${one.run_id}` : "?"}>{when(one.created_at)}</Link><Status label={runLabel(one)} />
                <span className="soft small">{[one.level === 1 ? "Cause only" : "Cause and fix", one.mode === "offline" ? "no AI model used" : "with Gemini", duration(one)].filter(Boolean).join(", ")}</span></li>
            ))}</ol>
            {item.runs.length > 0 && <div>{again("Run again")}</div>}
          </Panel>
          {run?.state === "completed" && !SAMPLE_MODE && (
            <Panel title="Download">
              <ul className="plain stack tight">
                {run.artifacts.includes("report") && <li><a href={downloadUrl(run.case_id, run.run_id, "report")}>Decision report</a></li>}
                {run.artifacts.includes("l1_report") && <li><a href={downloadUrl(run.case_id, run.run_id, "l1_report")}>Investigation report</a></li>}
                <li><a href={downloadUrl(run.case_id, run.run_id, "manifest")}>Run record</a></li>
                <li><a href={dossierUrl(run.case_id, run.run_id)}>Everything, as a ZIP</a></li>
              </ul>
            </Panel>
          )}
        </div>
      </div>
    </div>
  );
}
