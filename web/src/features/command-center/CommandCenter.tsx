import type { ReactNode } from "react";
import { Link } from "react-router";
import { useOverview } from "@shared/api/client";
import type { CaseView, Counts } from "@shared/api/types";
import { ErrorBox, Loading, Page, Status } from "@shared/ui";
import { caseTitle, component, nextStep, problem, runLabel, SEVERITY } from "@shared/words";
import { Logo } from "../../app/Logo";
import type { Mode } from "../../app/mode";
import "./command-center.css";

const NUMBERS: [keyof Counts, string, CaseView | ""][] = [
  ["cases", "All incidents", ""], ["waiting_review", "Need your decision", "waiting_review"], ["high_severity", "Very serious", "high_severity"],
  ["inconclusive", "HOLMES was not sure", "inconclusive"], ["no_action", "False alarms", "no_action"], ["in_progress", "Being investigated", "in_progress"],
];
/** One of the two rivals, in its own colour. */
const Side = ({ mode, title, children, to, button }: { mode: Mode; title: string; children: ReactNode; to: string; button: string }) =>
  <li className={`side ${mode}`}><Logo mode={mode} size={44} /><div><h2>{title}</h2><p>{children}</p></div><Link className="button" to={to}>{button}</Link></li>;
const times = (count: number) => (count === 1 ? "once" : count === 2 ? "twice" : `${count} times`);

/** The score so far. Only answers that somebody has opened count. */
function Score({ counts }: { counts: Counts }) {
  const { attacks, attacks_right: right, attacks_missed: missed } = counts;
  return (
    <ul className="rivals slim plain">
      <Side mode="moriarty" title="MORIARTY" to="/lab" button="Attack">{attacks ? `Attacked ${times(attacks)}. What will it break next?` : "Has not attacked yet. It breaks a made-up shop on purpose, to test HOLMES."}</Side>
      <Side mode="holmes" title="HOLMES" to="/incidents/new" button="Pick an incident">{right || missed ? `Was right ${times(right)}${missed ? ` and missed something ${times(missed)}` : ""}, counting the answers you opened.` : attacks ? "Open MORIARTY’s sealed answer after an attack to see if HOLMES was right." : "Waits for something to investigate. You can also give it a practice incident."}</Side>
    </ul>
  );
}

export function CommandCenter() {
  const { data, error, reload } = useOverview();
  if (!data) return <Page title="Dashboard">{error ? <ErrorBox error={error} retry={reload} /> : <Loading />}</Page>;
  if (!data.counts.cases) {
    return (
      <Page title="MORIARTY breaks it. HOLMES finds out why." about="Two rivals and one made-up data system. MORIARTY breaks it on purpose, and HOLMES is the detective who looks for the cause.">
        <ol className="rivals plain">
          <Side mode="moriarty" title="1. MORIARTY breaks something" to="/lab" button="Attack">Choose what goes wrong in the shop. MORIARTY seals the real answer, so HOLMES cannot see it.</Side>
          <Side mode="holmes" title="2. HOLMES finds out why" to="/incidents/new" button="Pick an incident">It reads the logs, tables, settings and code. It only reads, so it cannot break anything.</Side>
          <li className="side you"><h2>3. You decide</h2><p>HOLMES suggests a fix and shows its proof. You approve it, reject it or send it back. Then open MORIARTY’s answer and see who was right.</p></li>
        </ol>
      </Page>
    );
  }
  const waiting = data.attention.length;
  return (
    <Page title={waiting ? `${waiting === 8 ? "8 or more" : waiting} ${waiting === 1 ? "incident needs" : "incidents need"} you` : "Nothing needs you right now"}
      about={waiting ? "HOLMES has finished its part. Open one to see what broke and what to do." : "New results show up here when they need a person."}>
      {error && <ErrorBox error={error} retry={reload} />}
      <Score counts={data.counts} />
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
    </Page>
  );
}
