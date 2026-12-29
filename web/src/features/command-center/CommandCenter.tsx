import { Link } from "react-router";
import { useOverview } from "@shared/api/client";
import type { CaseView, Counts } from "@shared/api/types";
import { Empty, ErrorBox, LinkButton, Loading, Page, Status } from "@shared/ui";
import { caseTitle, nextStep, problem, runLabel, titled, when } from "@shared/words";
import "./command-center.css";

const NUMBERS: [keyof Counts, string, CaseView | ""][] = [
  ["cases", "All incidents", ""], ["waiting_review", "Waiting for a decision", "waiting_review"], ["high_severity", "High severity", "high_severity"],
  ["inconclusive", "Not sure", "inconclusive"], ["no_action", "False alarms", "no_action"], ["in_progress", "Being investigated", "in_progress"],
];
const start = <LinkButton to="/incidents/new" look="main">Investigate an incident</LinkButton>;

export function CommandCenter() {
  const { data, error, reload } = useOverview();
  if (!data) return <Page title="Command Center">{error ? <ErrorBox error={error} retry={reload} /> : <Loading />}</Page>;
  if (!data.counts.cases) {
    return (
      <Page title="Command Center">
        <Empty title="Something broke in a data pipeline. Why?" action={start}>
          <p>HOLMES reads the logs, tables, settings and code, finds the cause, and suggests a fix with proof. A person decides what happens next.</p>
          <p className="soft">Pick an incident to see it work. It takes a few seconds.</p>
        </Empty>
      </Page>
    );
  }
  const waiting = data.attention.length;
  return (
    <Page title={waiting ? `${waiting === 8 ? "8 or more" : waiting} ${waiting === 1 ? "incident needs" : "incidents need"} a person` : "Nothing needs a person right now"} actions={start}>
      {error && <ErrorBox error={error} retry={reload} />}
      <ul className="numbers plain">
        {NUMBERS.map(([key, text, view]) => <li key={key}><Link to={`/incidents${view && `?view=${view}`}`}><strong>{data.counts[key]}</strong> <span>{text}</span></Link></li>)}
      </ul>
      <div className="split">
        <section className="stack">
          <h2>Look at these first</h2>
          {waiting ? (
            <ul className="attention plain">
              {data.attention.map(item => (
                <li key={item.case_id}>
                  <Link to={`/incidents/${item.case_id}`}>{caseTitle(item)}</Link>
                  <div className="row"><Status label={nextStep(item.latest_run) ?? runLabel(item.latest_run)} /><span className="soft small">
                    {item.latest_run?.diagnosis_status === "diagnosed" ? problem(item.latest_run.failure_domain) : item.latest_run?.error?.message ?? "HOLMES needs more evidence"}</span></div>
                </li>
              ))}
            </ul>
          ) : <p className="soft">New results that need a decision will show up here.</p>}
        </section>
        <section className="stack">
          <h2>What happened lately</h2>
          <ol className="activity plain">
            {data.activity.filter(row => row.kind !== "run_started" && row.kind !== "case_created").slice(0, 8).map((row, index) => (
              <li key={index}><time className="soft small" dateTime={row.time}>{when(row.time)}</time><div>{row.text}<Link className="small" to={`/incidents/${row.case_id}`}>{titled(row.case_name)}</Link></div></li>
            ))}
          </ol>
        </section>
      </div>
    </Page>
  );
}
