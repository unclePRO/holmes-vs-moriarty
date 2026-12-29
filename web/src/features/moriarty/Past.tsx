import { useState } from "react";
import { Link } from "react-router";
import { SAMPLE_MODE, useApi } from "@shared/api/client";
import { Empty, ErrorBox, Loading, Status } from "@shared/ui";
import { when } from "@shared/words";
import { aiSmall, EVIDENCE, LEVEL, SYSTEM } from "./words";
import type { ChallengeHistoryItem, ChallengeHistoryPage } from "./types";

const result = (item: ChallengeHistoryItem) => (!item.revealed ? { text: "Answer still sealed", tone: "wait" as const } : item.root_cause_passed ? { text: "HOLMES was right", tone: "good" as const } : item.domain_passed ? { text: "HOLMES was only half right", tone: "wait" as const } : { text: "HOLMES did not find it", tone: "bad" as const });

/** Every attack from "Custom attack" and "Many at once". */
export function Past() {
  const [search, setSearch] = useState(""), [status, setStatus] = useState(""), [hard, setHard] = useState(""), [seed, setSeed] = useState("");
  const params = new URLSearchParams(Object.entries({ search, status, difficulty: hard, seed: Number(seed) > 0 ? seed : "", limit: "200" }).filter(([, value]) => value)), { data, error, reload } = useApi<ChallengeHistoryPage>(`/lab/challenges?${params}`);
  return (
    <div className="stack">
      <div className="row">
        <label className="field">Search<input type="search" value={search} maxLength={100} onChange={event => setSearch(event.target.value)} /></label>
        <label className="field">Show<select value={status} onChange={event => setStatus(event.target.value)}><option value="">All</option><option value="sealed">Answer sealed</option><option value="revealed">Answer open</option><option value="replayed">Repeated attacks</option></select></label>
        <label className="field">Difficulty<select value={hard} onChange={event => setHard(event.target.value)}><option value="">Any</option>{Object.entries(LEVEL).map(([key, text]) => <option key={key} value={key}>{text}</option>)}</select></label>
        <label className="field">Attack number<input type="number" min={1} value={seed} onChange={event => setSeed(event.target.value)} /></label>
      </div>
      {error && <ErrorBox error={error} retry={reload} />}
      {!data ? !error && <Loading /> : !data.items.length ? <Empty title="No attacks here"><p className="soft">Attacks from the first tab are in <Link to="/incidents?view=attacks">Incidents</Link>.</p></Empty> : (
        <><div className="table-box"><table className="table"><thead><tr><th>Attack</th><th>Result</th><th>System</th><th>Evidence</th><th>Difficulty</th><th>Number</th><th>Made</th></tr></thead>
          <tbody>{data.items.map(item => <tr key={item.challenge_id}><td><Link to={`/lab?tab=custom&challenge=${item.challenge_id}`}>{item.revealed ? item.label : `Sealed attack ${item.challenge_id.slice(-4).toUpperCase()}`}</Link><div className="soft small">{item.level === 2 ? "Cause and fix" : "Cause only"}, {aiSmall(item.mode)}</div></td><td><Status label={result(item)} /></td><td>{SYSTEM[item.pipeline_id] ?? item.pipeline_id}</td><td>{EVIDENCE[item.evidence_coverage]}</td><td>{LEVEL[item.difficulty]}</td><td>{item.seed}</td><td className="soft">{when(item.created_at)}</td></tr>)}</tbody></table></div>
        <p className="soft">Attacks from the first tab are in <Link to="/incidents?view=attacks">Incidents</Link>.{!SAMPLE_MODE && <> Download this list as <a href="/api/lab/challenges/export?format=json">JSON</a> or <a href="/api/lab/challenges/export?format=csv">CSV</a>. Sealed answers are not in it.</>}</p></>
      )}
    </div>
  );
}
