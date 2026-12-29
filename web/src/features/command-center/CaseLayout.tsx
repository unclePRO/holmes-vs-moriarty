import { useEffect } from "react";
import { NavLink, Outlet, useParams, useSearchParams } from "react-router";
import { paths, useApi } from "@shared/api/client";
import type { CaseDetail } from "@shared/api/types";
import { CaseProvider } from "@shared/case";
import { Empty, ErrorBox, LinkButton, Loading, Status } from "@shared/ui";
import { ATTACK, caseTitle, when } from "@shared/words";
import "./command-center.css";

const TABS = [["", "Summary"], ["investigation", "How HOLMES knows"], ["remediation", "The fix"], ["trust", "Safety checks"]];

export function CaseLayout() {
  const { caseId = "" } = useParams(), [params] = useSearchParams();
  const { data, error, reload } = useApi<CaseDetail>(paths.case(caseId), item => (item?.active_run_id ? 600 : null));
  useEffect(() => { if (data) document.title = `${caseTitle(data)} | HOLMES`; }, [data]);
  if (!data) {
    return <div className="page">{error?.status === 404 ? <Empty title="This incident does not exist" action={<LinkButton to="/incidents">See all incidents</LinkButton>} /> : error ? <ErrorBox error={error} retry={reload} /> : <Loading />}</div>;
  }
  const chosen = params.get("run"), run = data.runs.find(item => item.run_id === chosen) ?? data.latest_run, keep = chosen ? `?run=${chosen}` : "";
  return (
    <CaseProvider value={{ item: data, run, reload }}>
      <header className="case-head"><div className="wide">
        <div className="row"><h1>{caseTitle(data)}</h1>{data.attack && <Status label={ATTACK} />}</div>
        <p className="soft">{data.alerts.length === 1 ? `Alert at ${when(data.alerts[0].time)}` : `${data.alerts.length} alerts`}. {data.source_kind === "synthetic" ? "Made-up practice data." : "Your own data."}
          {chosen && run && run.run_id !== data.latest_run?.run_id && ` You are looking at an older run from ${when(run.created_at)}.`}</p>
        <nav aria-label="This incident"><ul className="tabs plain">{TABS.map(([to, text]) => <li key={to}><NavLink to={`/incidents/${data.case_id}${to && `/${to}`}${keep}`} end>{text}</NavLink></li>)}</ul></nav>
      </div></header>
      {error && <div className="page"><ErrorBox error={error} retry={reload} /></div>}
      <Outlet />
    </CaseProvider>
  );
}
