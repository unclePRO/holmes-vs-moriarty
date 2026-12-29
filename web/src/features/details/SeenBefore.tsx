import { Link } from "react-router";
import { Panel, Status } from "@shared/ui";
import { titled } from "@shared/words";
import { alike, useMemory, why } from "./studio";

/** The closest earlier incidents. A hint for the person deciding, never a proof. */
export function SeenBefore({ caseId }: { caseId: string }) {
  const { data } = useMemory({ similar_to: caseId });
  if (!data) return null;
  const items = alike(data.items), first = items.slice(0, 3);
  return (
    <Panel title="Similar incidents">
      {!first.length ? <p className="soft">None yet.</p> : <ul className="before plain">{first.map(item => <li key={item.memory_id}><Link to={`/incidents/${item.case_id}`}>{titled(item.title)}</Link>{item.plain_cause && <span>{item.plain_cause}</span>}<span className="soft small">{why(item)}</span>{item.checked === "wrong" && <div><Status label={{ text: "HOLMES was wrong here", tone: "bad" }} /></div>}</li>)}</ul>}
      {items.length > 3 && <div><Link to={`/memory?like=${caseId}`}>See all {items.length}</Link></div>}
      {first.length > 0 && <p className="soft small">Similar does not mean the same cause.</p>}
    </Panel>
  );
}
