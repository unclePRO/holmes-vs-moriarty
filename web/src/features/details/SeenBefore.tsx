import { Link } from "react-router";
import { Panel, Status } from "@shared/ui";
import { titled, VERDICT } from "@shared/words";
import { alike, match, useSimilar, why } from "./studio";

/** The closest earlier incidents. A hint for the person deciding, never a proof. */
export function SeenBefore({ caseId }: { caseId: string }) {
  const { data } = useSimilar(caseId);
  if (!data) return null;
  const items = alike(data.items), first = items.slice(0, 3);
  return (
    <Panel title="Similar incidents">
      {!first.length ? <p className="soft">None yet.</p> : <ul className="before plain">{first.map(item => <li key={item.memory_id}><Link to={`/incidents/${item.case_id}`}>{titled(item.title)}</Link>{item.plain_cause && <span>{item.plain_cause}</span>}<span className="soft small">{[match(item), why(item)].filter(Boolean).join(". ")}</span>{item.checked && item.checked !== "right" && <div><Status label={VERDICT[item.checked]} /></div>}</li>)}</ul>}
      {items.length > 3 && <div><Link to={`/incidents?like=${caseId}`}>See all {items.length}</Link></div>}
      {first.length > 0 && <p className="soft small">Similar does not mean the same cause.</p>}
    </Panel>
  );
}
