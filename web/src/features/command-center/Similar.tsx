import { Link } from "react-router";
import { paths, useApi } from "@shared/api/client";
import type { CaseDetail } from "@shared/api/types";
import { Empty, ErrorBox, LinkButton, Loading, Status } from "@shared/ui";
import { APPROVAL, ATTACK, caseTitle, component, DIAGNOSIS, problem, titled, VERDICT } from "@shared/words";
import { alike, match, useSimilar, why } from "../details/studio";

/** The incidents most like one other incident, with the reason for each. */
export function Similar({ to }: { to: string }) {
  const origin = useApi<CaseDetail>(paths.case(to)), { data, error, reload } = useSimilar(to), items = data && alike(data.items);
  return (
    <>
      <div className="row spread"><p>Incidents like <strong>{origin.data ? caseTitle(origin.data) : "this one"}</strong>. This is a hint, not a proof of the same cause.</p><LinkButton to="/incidents">Show all incidents</LinkButton></div>
      {!items ? error ? <ErrorBox error={error} retry={reload} /> : <Loading /> : !items.length ? <Empty title="Nothing similar yet"><p className="soft">HOLMES compares the kind of problem and the place where it started.</p></Empty> : (
        <div className="table-box"><table className="table">
          <thead><tr><th>Incident</th><th>Why it is similar</th><th>Kind of problem</th><th>Result</th><th>Decision</th><th>Where it started</th></tr></thead>
          <tbody>{items.map(item => (
            <tr key={item.memory_id}>
              <td><Link to={`/incidents/${item.case_id}`}>{titled(item.title)}</Link>{item.attack && <> <Status label={ATTACK} /></>}{item.plain_cause && <div className="soft small">{item.plain_cause}</div>}</td>
              <td>{why(item)}<div className="soft small">{match(item)}</div></td><td>{problem(item.failure_domain)}</td>
              <td><div className="marks"><Status label={DIAGNOSIS[item.status]} />{item.checked && <Status label={VERDICT[item.checked]} />}</div></td>
              <td>{item.approval_state && item.approval_state !== "not_applicable" ? <Status label={APPROVAL[item.approval_state]} /> : <span className="soft">None</span>}</td><td>{component(item.first_affected_component) ?? <span className="soft">Unknown</span>}</td>
            </tr>
          ))}</tbody>
        </table></div>
      )}
    </>
  );
}
