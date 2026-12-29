import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { useCases } from "@shared/api/client";
import type { CaseView } from "@shared/api/types";
import { Button, Empty, ErrorBox, LinkButton, Loading, Page, Status } from "@shared/ui";
import { ATTACK, caseTitle, component, nextStep, runLabel, SEVERITY, when } from "@shared/words";

const VIEWS: [CaseView | "", string][] = [["", "All"], ["attacks", "Attacks"], ["waiting_review", "Needs your decision"], ["high_severity", "High severity"], ["inconclusive", "Not sure"], ["no_action", "False alarms"],
  ["in_progress", "Being investigated"], ["failed", "Run failed"], ["not_started", "Not started"]];
const SIZE = 25;

export function Inbox() {
  const [params, setParams] = useSearchParams();
  const view = VIEWS.find(([key]) => key === params.get("view"))?.[0] ?? "", search = params.get("search") ?? "", offset = Math.max(0, Number(params.get("from")) || 0);
  const [typed, setTyped] = useState(search);
  const set = (next: Record<string, string>) => setParams(Object.fromEntries(Object.entries({ view, search, ...next }).filter(([, value]) => value)), { replace: true });
  useEffect(() => {
    if (typed === search) return;
    const timer = setTimeout(() => set({ search: typed }), 250);
    return () => clearTimeout(timer);
  });
  const { data, error, reload } = useCases({ view, search, limit: SIZE, offset });
  const narrowed = Boolean(view || search);
  return (
    <Page title="Incidents" about="Everything HOLMES has been asked to look at." actions={<><LinkButton to="/attack" look="danger">Attack</LinkButton><LinkButton to="/incidents/new">Pick an incident</LinkButton></>}>
      <div className="row">
        <label className="field">Search<input type="search" value={typed} maxLength={100} onChange={event => setTyped(event.target.value)} /></label>
        <label className="field">Show<select value={view} onChange={event => set({ view: event.target.value })}>{VIEWS.map(([key, text]) => <option key={key} value={key}>{text}</option>)}</select></label>
      </div>
      {error && <ErrorBox error={error} retry={reload} />}
      {!data ? !error && <Loading /> : !data.items.length ? (
        <Empty title={narrowed ? "No incident matches" : "No incidents yet"} action={narrowed ? <Button onClick={() => { setTyped(""); setParams({}); }}>Show all</Button> : <LinkButton to="/incidents/new" look="main">Investigate an incident</LinkButton>} />
      ) : (
        <>
          <div className="table-box">
            <table className="table">
              <thead><tr><th>Incident</th><th>Result</th><th>Decision</th><th>How serious</th><th>Where it started</th><th>Last run</th></tr></thead>
              <tbody>
                {data.items.map(item => {
                  const run = item.latest_run, next = nextStep(run), level = run?.severity && run.severity !== "none" ? SEVERITY[run.severity] : null;
                  return (
                    <tr key={item.case_id}>
                      <td><Link to={`/incidents/${item.case_id}`}>{caseTitle(item)}</Link>{item.attack && <> <Status label={ATTACK} /></>}{run?.plain_cause && <div className="soft small">{run.plain_cause}</div>}</td>
                      <td><Status label={runLabel(run)} /></td><td>{next ? <Status label={next} /> : <span className="soft">None</span>}</td>
                      <td>{level ? <Status label={level} /> : <span className="soft">{run?.severity === "none" ? "None" : "Unknown"}</span>}</td>
                      <td>{component(run?.first_affected_component ?? null) ?? <span className="soft">Unknown</span>}</td><td className="soft">{when(run?.created_at ?? item.created_at)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          {data.total > SIZE && <div className="row"><Button disabled={!offset} onClick={() => set({ from: String(offset - SIZE) })}>Newer</Button>
            <span className="soft">{offset + 1} to {offset + data.items.length} of {data.total}</span><Button disabled={offset + SIZE >= data.total} onClick={() => set({ from: String(offset + SIZE) })}>Older</Button></div>}
        </>
      )}
    </Page>
  );
}
