import { useEffect, useState } from "react";
import { Button, Facts, Panel } from "@shared/ui";
import { Flow, type Box } from "@shared/ui/Flow";
import type { Tone } from "@shared/words";
import { target } from "./data";
import { plainName, reading, suspect, type Part, type Studio, type StudioEvent } from "./studio";

const STATE: Record<Part["status"], { text: string; tone?: Tone }> = { first_affected: { text: "It started here", tone: "bad" }, observed_degraded: { text: "Also affected", tone: "wait" }, evidenced_healthy: { text: "Checked, healthy", tone: "good" }, unknown: { text: "Not known" } };
const state = (part: Part) => (part.status === "unknown" && part.is_potential_blast_radius ? { text: "Could be affected" } : STATE[part.status]);
const TYPE: Record<string, string> = { table: "Table", database: "Database", api: "Outside service", file: "File", pipeline_step: "Program", dashboard: "Dashboard" };
type Look = "damage" | "flow" | "reach";
const LOOKS: [Look, string][] = [["damage", "What broke"], ["flow", "How data moves"], ["reach", "What it can reach"]];
const ABOUT: Record<Look, string> = { damage: "Data moves along the arrows", flow: "Every part and how it is connected, without the problem", reach: "Everything that depends on the place where it started" };
const RESULT: Record<string, string> = { supported: "This fits", contradicted: "Ruled out", not_verified: "Can’t tell" };

/** One recorded step in plain words. */
function tell(event: StudioEvent, view: Studio, reasons: Map<number, string | undefined>, answer: string | null): { text: string; more?: string } {
  if (event.event_type.startsWith("evidence_read")) {
    const read = view.evidence.find(item => item.call_id === event.call_ids[0]);
    return { text: `${reading(read?.tool ?? "")} ${target(read?.args)}`.trim(), more: reasons.get(event.call_ids[0]) };
  }
  if (event.event_type === "hypothesis_evaluated") {
    const one = view.hypotheses.find(item => item.hypothesis_id === event.hypothesis_ids[0]);
    return { text: `${RESULT[one?.display_status ?? ""] ?? "Checked"}: ${suspect(one?.name ?? "")}`, more: one?.scored_evidence[0]?.observation };
  }
  if (event.event_type === "verification_outcome") return { text: "Checked that every quote it uses is real" };
  return { text: "Answer", more: answer ?? undefined };
}

/** The system as a line of connected parts. The same picture replays how HOLMES worked. */
export function WhereItBroke({ view, reasons, answer, onRead }: { view: Studio; reasons: Map<number, string | undefined>; answer: string | null; onRead: (part: string) => void }) {
  const steps = view.events.filter(event => event.lane === "investigator"), last = steps.length - 1;
  const [picked, setPicked] = useState<string | null>(null), [at, setAt] = useState<number | null>(null), [playing, setPlaying] = useState(false), [look, setLook] = useState<Look>("damage");
  useEffect(() => {
    if (!playing || at === null) return;
    if (at >= last) { setPlaying(false); return; }
    const timer = setTimeout(() => setAt(at + 1), 1300);
    return () => clearTimeout(timer);
  }, [playing, at, last]);
  const { nodes, edges } = view.pipeline, part = nodes.find(node => node.node_id === picked) ?? null, now = at === null ? null : steps[at], hidden = at !== null && at < last;
  const start = nodes.find(node => node.status === "first_affected"), reached = new Set<string>(start && [start.node_id]);
  for (let before = 0; before !== reached.size;) { before = reached.size; for (const edge of edges) if (reached.has(edge.source)) reached.add(edge.target); }
  const plain = at === null && look !== "damage", columns: Box[][] = [];
  const reach = (node: Part) => (node === start ? STATE.first_affected : !reached.has(node.node_id) ? { text: "Out of reach" } : node.status === "observed_degraded" ? { text: "Already affected", tone: "wait" as Tone } : { text: "Could be affected", tone: "wait" as Tone });
  for (const node of nodes) {
    const shown = !plain ? state(node) : look === "flow" ? { text: TYPE[node.type] ?? plainName(node.type) } : reach(node);
    (columns[node.layer] ??= []).push({ id: node.node_id, title: plainName(node.component_id), note: hidden ? undefined : shown.text, tone: hidden ? undefined : shown.tone, dashed: !hidden && !plain && node.status === "unknown", faded: plain && look === "reach" && !reached.has(node.node_id), lit: hidden && now!.component_ids.includes(node.component_id) });
  }
  const near = (one: Part, side: "source" | "target") => edges.filter(edge => edge[side] === one.node_id).map(edge => plainName(nodes.find(node => node.node_id === edge[side === "source" ? "target" : "source"])?.component_id ?? "")).filter(Boolean).join(", ") || null;
  const words = now && tell(now, view, reasons, answer), title = view.status === "false_alarm" ? "The system" : view.status === "diagnosed" ? "Where it went wrong" : "The system and what HOLMES knows about it";
  return (
    <Panel title={title}>
      <p className="soft">{!nodes.length ? "This incident came without a system map, so HOLMES cannot show where it started." : at !== null ? "HOLMES starts without knowing anything. The outlined boxes are named in what it reads at that moment." : `${ABOUT[look]}${nodes.length > 1 ? ". Select a box to learn more" : ""}.`}{nodes.length > 0 && !view.pipeline.lineage_available && " This incident came without a complete system map, so connections are not shown."}</p>
      {at === null && start && edges.length > 0 && <div className="row" role="group" aria-label="What the map shows">{LOOKS.map(([key, text]) => <Button key={key} className="little" aria-pressed={look === key} onClick={() => setLook(key)}>{text}</Button>)}</div>}
      {nodes.length > 0 && <Flow label="System map" columns={columns.filter(Boolean)} lines={edges.map(edge => ({ from: edge.source, to: edge.target, tone: !hidden && (plain ? look === "reach" && reached.has(edge.source) : edge.is_observed_propagation) ? "bad" : "calm", dashed: !hidden && !plain && edge.is_potential_propagation && !edge.is_observed_propagation }))} picked={picked} onPick={id => setPicked(old => (old === id ? null : id))} />}
      {at === null ? steps.length > 1 && <div><Button onClick={() => { setPicked(null); setAt(0); setPlaying(true); }}>Watch how HOLMES worked</Button></div> : (
        <div className="replay">
          <div className="row"><Button onClick={() => { if (at >= last) setAt(0); setPlaying(on => at >= last || !on); }}>{playing ? "Pause" : at >= last ? "Play again" : "Play"}</Button>
            <input type="range" min={0} max={last} value={at} aria-label="Step" aria-valuetext={`Step ${at + 1}: ${words!.text}`} onChange={event => { setPlaying(false); setAt(Number(event.target.value)); }} />
            <span className="soft">Step {at + 1} of {steps.length}</span><Button onClick={() => { setPlaying(false); setAt(null); }}>Close</Button></div>
          <div aria-live={playing ? "off" : "polite"}><p className="wrap"><strong>{words!.text}</strong></p>{words!.more && <p className="soft wrap">{words!.more}</p>}</div>
        </div>
      )}
      {part && (
        <div className="about"><h3>{plainName(part.component_id)}</h3>
          <Facts items={[["Now", hidden ? "Not known yet" : state(part).text], ["What it is", part.description], ["Depends on", near(part, "target")], ["Used by", near(part, "source")], ["Normally", part.expected_behavior], ["If it breaks", part.business_impact]].filter(([, value]) => value) as [string, string][]} />
          {part.call_ids.length > 0 && <div><Button onClick={() => onRead(part.component_id)}>See what HOLMES read about it</Button></div>}</div>
      )}
    </Panel>
  );
}
