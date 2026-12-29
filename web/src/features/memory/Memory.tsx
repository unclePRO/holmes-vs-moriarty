import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { Button, Empty, ErrorBox, LinkButton, Loading, Page, Status } from "@shared/ui";
import { APPROVAL, ATTACK, DIAGNOSIS, problem, titled, when } from "@shared/words";
import { alike, plainName, source, useGuides, useMemory, why, type Guide, type Remembered } from "../details/studio";
import "./memory.css";

const KINDS = ["sql_transform", "app_code", "infra_config", "schema_contract", "data_pipeline", "data_quality", "api_dependency", "gcp_service", "auth_connectivity"];

function Decision({ item }: { item: Remembered }) {
  const label = item.status === "diagnosed" && item.approval_state ? APPROVAL[item.approval_state] : null;
  return <>{label ? <Status label={label} /> : <span className="soft">None</span>}{item.checked && <> <Status label={item.checked === "right" ? { text: "HOLMES was right", tone: "good" } : { text: "HOLMES was wrong", tone: "bad" }} /></>}</>;
}

function Past() {
  const [params, setParams] = useSearchParams(), q = params.get("search") ?? "", domain = params.get("kind") ?? "", status = params.get("result") ?? "", like = params.get("like") ?? "";
  const [typed, setTyped] = useState(q), narrowed = Boolean(q || domain || status);
  const set = (next: Record<string, string>) => setParams(Object.fromEntries(Object.entries({ search: q, kind: domain, result: status, ...next }).filter(([, value]) => value)), { replace: true });
  useEffect(() => {
    if (typed === q || like) return;
    const timer = setTimeout(() => set({ search: typed }), 250);
    return () => clearTimeout(timer);
  });
  const { data, error, reload } = useMemory(like ? { similar_to: like } : { q, domain, status }), all = useMemory({}), origin = all.data?.items.find(item => item.case_id === like);
  const items = data && (like ? alike(data.items) : data.items);
  return (
    <>
      {like ? <div className="row spread"><p>Incidents like <strong>{origin ? titled(origin.title) : "this one"}</strong>. This is a hint, not a proof of the same cause.</p><Button onClick={() => setParams({})}>Show all incidents</Button></div> : (
        <div className="row">
          <label className="field">Search<input type="search" value={typed} maxLength={100} onChange={event => setTyped(event.target.value)} /></label>
          <label className="field">Kind of problem<select value={domain} onChange={event => set({ kind: event.target.value })}><option value="">All</option>{KINDS.map(key => <option key={key} value={key}>{problem(key)}</option>)}</select></label>
          <label className="field">Result<select value={status} onChange={event => set({ result: event.target.value })}><option value="">All</option>{Object.entries(DIAGNOSIS).map(([key, label]) => <option key={key} value={key}>{label.text}</option>)}</select></label>
        </div>
      )}
      {error && <ErrorBox error={error} retry={reload} />}
      {!items ? !error && <Loading /> : !items.length ? (
        like ? <Empty title="Nothing similar yet"><p className="soft">HOLMES compares the kind of problem and the place where it started.</p></Empty>
          : narrowed ? <Empty title="No incident matches" action={<Button onClick={() => { setTyped(""); setParams({}); }}>Show all</Button>} />
          : <Empty title="Nothing to remember yet" action={<LinkButton to="/incidents/new" look="main">Investigate an incident</LinkButton>}><p className="soft">Every incident HOLMES finishes is saved here.</p></Empty>
      ) : (
        <div className="table-box"><table className="table">
          <thead><tr><th>Incident</th><th>Kind of problem</th><th>Result</th><th>Decision</th><th>{like ? "Why it is similar" : "Looked at"}</th>{!like && <th><span className="hidden">Similar incidents</span></th>}</tr></thead>
          <tbody>{items.map(item => (
            <tr key={item.memory_id}>
              <td><Link to={`/incidents/${item.case_id}`}>{titled(item.title)}</Link>{item.attack && <> <Status label={ATTACK} /></>}{item.plain_cause && <div className="soft small">{item.plain_cause}</div>}</td>
              <td>{item.status === "diagnosed" ? problem(item.failure_domain) : <span className="soft">{item.status === "false_alarm" ? "None" : "Unknown"}</span>}</td><td><Status label={DIAGNOSIS[item.status]} /></td><td><Decision item={item} /></td>
              <td className={like ? "" : "soft"}>{like ? why(item) : when(item.looked_at)}</td>
              {!like && <td>{item.status === "diagnosed" && <Link to={`/memory?like=${item.case_id}`} className="keep" aria-label={`Find incidents like ${titled(item.title)}`}>Find similar</Link>}</td>}
            </tr>
          ))}</tbody>
        </table></div>
      )}
    </>
  );
}

function OneGuide({ guide, fix }: { guide: Guide; fix?: Guide }) {
  const steps = fix?.raw_fields.ladder;
  return (
    <li className="panel"><details><summary><span><strong>{guide.name === "generic" ? "When nothing else fits" : problem(guide.name)}</strong><span className="soft">{guide.description}</span></span></summary>
      <div className="guide">
        {guide.first_evidence_to_gather.length > 0 && <div><h3>What HOLMES reads first</h3><ol className="dots">{guide.first_evidence_to_gather.map(name => <li key={name}>{source(name)}</li>)}</ol></div>}
        {guide.typical_hypotheses.length > 0 && <div><h3>What it suspects</h3><ul className="dots">{guide.typical_hypotheses.map(one => <li key={one.name}><strong>{plainName(one.name)}</strong>{one.rules_out_if && <span className="soft"> Ruled out if {one.rules_out_if}.</span>}</li>)}</ul></div>}
        {fix && <div><h3>What it may suggest</h3><p>{fix.description}</p>{steps && <ul className="dots">{steps.contain && <li>First: {steps.contain}</li>}{steps.correct && <li>Then: {steps.correct}</li>}{steps.prevent && <li>So it does not come back: {steps.prevent}</li>}</ul>}</div>}
      </div></details></li>
  );
}

function Guides() {
  const { data, error, reload } = useGuides();
  if (!data) return error ? <ErrorBox error={error} retry={reload} /> : <Loading />;
  const fixes = new Map(data.items.filter(item => item.kind === "remediation").map(item => [item.name, item]));
  return <><p className="soft">HOLMES has one guide for every kind of problem. The guides say what to check and what a safe fix looks like. A person still decides.</p>
    <ul className="guides plain">{data.items.filter(item => item.kind === "diagnostic").sort((a, b) => Number(a.name === "generic") - Number(b.name === "generic")).map(item => <OneGuide key={item.playbook_id} guide={item} fix={fixes.get(item.name)} />)}</ul></>;
}

export function Memory() {
  const [params] = useSearchParams(), guides = params.get("show") === "guides";
  return (
    <Page title="Memory" about="What HOLMES has seen before, and the guides it follows.">
      <nav aria-label="Memory"><ul className="tabs plain"><li><Link to="/memory" className={guides ? "" : "active"} aria-current={guides ? undefined : "page"}>Past incidents</Link></li><li><Link to="/memory?show=guides" className={guides ? "active" : ""} aria-current={guides ? "page" : undefined}>Guides</Link></li></ul></nav>
      {guides ? <Guides /> : <Past key={params.get("like") ?? ""} />}
    </Page>
  );
}
