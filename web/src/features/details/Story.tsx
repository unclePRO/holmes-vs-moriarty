import { Panel, Status } from "@shared/ui";
import { titled, when } from "@shared/words";
import type { Diagnosis } from "./data";
import type { Studio } from "./studio";

const DECIDED: [RegExp, string][] = [[/send_back/, "You asked HOLMES to look again"], [/approve/, "You approved the fix. Nothing was changed yet"], [/reject/, "You rejected the fix"]];
const time = (text: string | null | undefined) => { const found = text ? Date.parse(text) : NaN; return Number.isNaN(found) ? Infinity : found; };

/** Alerts, events and decisions in one list. Events without a time come last, because nothing says when they happened. */
export function Story({ data, view }: { data: Diagnosis; view: Studio | null }) {
  const alerts = (view?.alerts ?? []).map(alert => ({ time: alert.time, text: titled(alert.signal), mark: "Alert", more: alert.role === "grouped_secondary" ? "HOLMES says this has the same cause as the first alert." : alert.role === "ungrouped" ? "HOLMES could not connect this to the first alert." : "" }));
  const seen = (data.timeline ?? []).map(row => ({ time: row.time ?? null, text: row.event ?? "", mark: "", more: "" }));
  const rows = [...alerts, ...seen].sort((a, b) => time(a.time) - time(b.time) || 0);
  const decisions = (view?.events ?? []).filter(event => event.event_type === "review_decision").map(event => ({ time: event.observed_at, text: DECIDED.find(([match]) => match.test(event.summary))?.[1] ?? "A decision was saved" }));
  if (!rows.length && !decisions.length) return null;
  return (
    <Panel title="What happened, in order">
      <ol className="timeline plain">{rows.map((row, index) => <li key={index}><time>{row.time ? when(row.time) : "No time given"}</time><div className="wrap">{row.mark && <><Status label={{ text: row.mark, tone: "wait" }} /> </>}{row.text}{row.more && <p className="soft small">{row.more}</p>}</div></li>)}</ol>
      {decisions.length > 0 && <><h3>Your decisions</h3><ol className="timeline plain">{decisions.map((row, index) => <li key={index}><time>{when(row.time)}</time><span>{row.text}</span></li>)}</ol></>}
    </Panel>
  );
}
