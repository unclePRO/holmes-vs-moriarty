import { Link } from "react-router";
import { useOverview } from "@shared/api/client";
import type { CaseView, Counts } from "@shared/api/types";
import { ErrorBox, LinkButton, Loading, Page, Status } from "@shared/ui";
import { caseTitle, component, nextStep, problem, runLabel, SEVERITY, titled, when } from "@shared/words";
import "./command-center.css";

const NUMBERS: [keyof Counts, string, CaseView | ""][] = [
  ["cases", "All incidents", ""], ["waiting_review", "Need your decision", "waiting_review"], ["high_severity", "Very serious", "high_severity"],
  ["inconclusive", "HOLMES was not sure", "inconclusive"], ["no_action", "False alarms", "no_action"], ["in_progress", "Being investigated", "in_progress"],
];
const STEPS = [
  ["Something breaks", "Attack the made-up shop yourself, or pick a practice incident."],
  ["HOLMES finds out why", "It reads the logs, tables, settings and code. It only reads, so it cannot break anything."],
  ["You decide", "HOLMES suggests a fix and shows its proof. You approve it, reject it or send it back."],
];
const start = <><LinkButton to="/attack" look="danger">Attack</LinkButton><LinkButton to="/incidents/new">Pick an incident</LinkButton></>;

export function CommandCenter() {
  const { data, error, reload } = useOverview();
  if (!data) return <Page title="Dashboard">{error ? <ErrorBox error={error} retry={reload} /> : <Loading />}</Page>;
  if (!data.counts.cases) {
    return (
      <Page title="When a data system breaks, HOLMES finds out why" about="HOLMES is a detective for broken data. It searches the evidence, so you do not have to.">
        <ol className="how plain">{STEPS.map(([title, text]) => <li key={title}><h2>{title}</h2><p className="soft">{text}</p></li>)}</ol>
        <div className="row">{start}</div>
      </Page>
    );
  }
  const waiting = data.attention.length, recent = data.activity.filter(row => row.kind !== "run_started" && row.kind !== "case_created").slice(0, 6);
  return (
    <Page title={waiting ? `${waiting === 8 ? "8 or more" : waiting} ${waiting === 1 ? "incident needs" : "incidents need"} you` : "Nothing needs you right now"}
      about={waiting ? "HOLMES has finished its part. Open one to see what broke and what to do." : "New results show up here when they need a person."} actions={start}>
      {error && <ErrorBox error={error} retry={reload} />}
      <ul className="numbers plain">
        {NUMBERS.map(([key, text, view]) => <li key={key}><Link to={`/incidents${view && `?view=${view}`}`}><strong>{data.counts[key]}</strong> <span>{text}</span></Link></li>)}
      </ul>
      {waiting > 0 && <h2>Look at these first</h2>}
      {waiting > 0 && (
        <ul className="attention plain">
          {data.attention.map(item => {
            const run = item.latest_run;
            return (
              <li key={item.case_id}>
                <Link to={`/incidents/${item.case_id}`}>{run?.diagnosis_status === "diagnosed" && run.plain_cause ? run.plain_cause : run?.state === "failed" ? "HOLMES could not finish" : "HOLMES could not find a clear cause"}</Link>
                <div className="row"><Status label={nextStep(run) ?? runLabel(run)} />{run?.severity && run.severity !== "none" && <Status label={{ ...SEVERITY[run.severity], text: `${SEVERITY[run.severity].text} severity` }} />}</div><p className="soft">{item.attack && "Your attack. "}The alert said: {caseTitle(item)}{run?.diagnosis_status === "diagnosed" && <><br />{problem(run.failure_domain)}{component(run.first_affected_component) && `, starting at ${component(run.first_affected_component)}`}</>}</p>
              </li>
            );
          })}
        </ul>
      )}
      {recent.length > 0 && (
        <section className="stack tight">
          <h2>What happened lately</h2>
          <ol className="activity plain">
            {recent.map((row, index) => <li key={index}><time className="soft" dateTime={row.time}>{when(row.time)}</time><span>{row.text}</span><Link to={`/incidents/${row.case_id}`}>{titled(row.case_name)}</Link></li>)}
          </ol>
        </section>
      )}
    </Page>
  );
}
