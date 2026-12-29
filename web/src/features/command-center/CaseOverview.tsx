import { useState } from "react";
import { Link } from "react-router";
import { ApiError, cancelJob, downloadUrl, SAMPLE_MODE, startRun } from "@shared/api/client";
import type { RunSummary } from "@shared/api/types";
import { useCase } from "@shared/case";
import { Button, Empty, ErrorBox, Facts, LinkButton, Notice, Panel, Status } from "@shared/ui";
import { component, duration, nextStep, problem, runLabel, SEVERITY, when } from "@shared/words";

function Result({ run, to }: { run: RunSummary; to: (tab: string) => string }) {
  const next = nextStep(run), decide = run.approval_state === "proposed" || run.approval_state === "needs_investigation";
  if (run.diagnosis_status === "false_alarm") return <Panel title="It is a false alarm"><p>HOLMES checked the evidence and found nothing broken. {run.root_cause}</p><div className="row"><LinkButton to={to("investigation")}>See what it checked</LinkButton></div></Panel>;
  if (run.diagnosis_status === "inconclusive") return <Panel title="HOLMES is not sure"><p>The evidence does not point to one cause, so HOLMES does not guess.</p><div className="row"><LinkButton to={to("investigation")}>See what is missing</LinkButton></div></Panel>;
  if (run.diagnosis_status !== "diagnosed") return <Notice tone="wait">This run finished, but its result could not be read.</Notice>;
  const severity = run.severity && SEVERITY[run.severity];
  return (
    <Panel title={`Cause found: ${problem(run.failure_domain).toLowerCase()}`}>
      <p className="wrap">{run.root_cause}</p>
      <Facts items={[["It started at", component(run.first_affected_component)], ["Also affected", run.affected_components.filter(name => name !== run.first_affected_component).map(component).join(", ") || "Nothing else"],
        ["Severity", severity ? <Status label={severity} /> : null], ["Decision", next ? <Status label={next} /> : "This run stops at the cause"]]} />
      <div className="row"><LinkButton to={to("investigation")} look={next && decide ? "" : "main"}>See how HOLMES knows</LinkButton>{next && <LinkButton to={to("remediation")} look={decide ? "main" : ""}>{decide ? "Look at the fix and decide" : "See the fix"}</LinkButton>}</div>
    </Panel>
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
            ) : run.state === "completed" ? <Result run={run} to={to} />
            : <Empty title={run.state === "cancelled" ? "This run was cancelled" : "This run did not finish"} action={again("Try again")}><p className="soft">{run.error?.message ?? "There is no result to show."}</p></Empty>}
          <Panel title={item.alerts.length === 1 ? "The alert" : "The alerts"}>
            <ul className="plain stack tight">{item.alerts.map(alert => <li key={alert.alert_id} className="wrap">{alert.signal} <span className="soft small">{alert.source && `From ${component(alert.source)}, `}{when(alert.time)}</span></li>)}</ul>
          </Panel>
        </div>
        <div className="stack loose">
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
              </ul>
            </Panel>
          )}
        </div>
      </div>
    </div>
  );
}
