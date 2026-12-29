import type { ApprovalState, CaseSummary, DiagnosisStatus, EvidenceState, JobState, RunSummary, Severity, Verdict } from "./api/types";

/** Colours have one meaning everywhere: good = checked and healthy, wait = needs a person or is unsure, bad = broken or blocked, calm = everything else. */
export type Tone = "good" | "wait" | "bad" | "calm";
type Label = { text: string; tone: Tone };

export const JOB: Record<JobState, Label> = {
  queued: { text: "Waiting to start", tone: "calm" }, running: { text: "HOLMES is working", tone: "calm" }, completed: { text: "Finished", tone: "calm" },
  failed: { text: "Run failed", tone: "bad" }, cancelled: { text: "Cancelled", tone: "calm" },
};
export const DIAGNOSIS: Record<DiagnosisStatus, Label> = {
  diagnosed: { text: "Cause found", tone: "bad" }, inconclusive: { text: "Not sure", tone: "wait" }, false_alarm: { text: "False alarm", tone: "good" },
};
// "Approved" is not green on purpose: a person still has to apply the fix.
export const APPROVAL: Record<ApprovalState, Label> = {
  proposed: { text: "Needs your decision", tone: "wait" }, approved: { text: "Approved, not applied", tone: "calm" }, rejected: { text: "Rejected", tone: "calm" },
  needs_investigation: { text: "Sent back", tone: "wait" }, not_applicable: { text: "Nothing to approve", tone: "calm" },
};
export const SEVERITY: Record<Severity, Label> = {
  critical: { text: "Critical", tone: "bad" }, high: { text: "High", tone: "bad" }, medium: { text: "Medium", tone: "wait" }, low: { text: "Low", tone: "calm" }, none: { text: "None", tone: "calm" },
};
export const EVIDENCE: Record<EvidenceState, Label> = {
  present: { text: "Present", tone: "good" }, partial: { text: "Partly", tone: "wait" }, missing: { text: "Missing", tone: "bad" },
};
/** Known only for an attack, after somebody has opened MORIARTY's answer. */
export const VERDICT: Record<Verdict, Label> = { right: { text: "HOLMES was right", tone: "good" }, half: { text: "HOLMES was only half right", tone: "wait" }, wrong: { text: "HOLMES was wrong", tone: "bad" } };
const PROBLEM: Record<string, string> = {
  sql_transform: "Wrong query", app_code: "Broken code", infra_config: "Wrong setting", schema_contract: "Changed columns", data_pipeline: "Files and jobs",
  data_quality: "Bad data", api_dependency: "Outside service", gcp_service: "Google Cloud", auth_connectivity: "Access and connection", none: "Nothing is wrong", other: "Unknown",
};
export const PROBLEMS = Object.keys(PROBLEM).filter(name => name.includes("_"));
export const problem = (name: string | null) => (name && PROBLEM[name]) || "Unknown";
/** sales_summary becomes "sales summary". */
export const component = (name: string | null) => (!name || ["unknown", "none"].includes(name) ? null : name.replaceAll("_", " ").replace(/\b(csv|api|sql|gcp|gcs)\b/g, short => short.toUpperCase()));

/** The one thing worth knowing about a run right now. */
export function runLabel(run: RunSummary | null): Label {
  if (!run) return { text: "Not started", tone: "calm" };
  if (run.state !== "completed") return JOB[run.state];
  return run.diagnosis_status ? DIAGNOSIS[run.diagnosis_status] : JOB.completed;
}
export const ATTACK: Label = { text: "MORIARTY attack", tone: "calm" };
export const nextStep = (run: RunSummary | null): Label | null =>
  run?.diagnosis_status === "diagnosed" && run.approval_state ? APPROVAL[run.approval_state] : null;
export const caseTitle = (item: Pick<CaseSummary, "display_name">) => titled(item.display_name);
/** Alerts are written for machines. This drops run numbers, writes dates the usual way and keeps every other word. */
export const titled = (name: string) => name
  .replace(/\s*\(run-\d+\)|\brun run-\d+\s*/g, "")
  .replace(/\b(\d{4})-(\d\d)-(\d\d)\b/g, (all, year, month, day) => { const date = new Date(+year, +month - 1, +day); return Number.isNaN(date.valueOf()) ? all : date.toLocaleDateString("en-GB", { day: "numeric", month: "short" }); })
  .replace(/\b[a-z]+(?:_[a-z]+)+\b/g, word => word.replaceAll("_", " ")).replace(/^./, first => first.toUpperCase());

export function when(time: string | null): string {
  const date = time ? new Date(time) : null;
  if (!date || Number.isNaN(date.valueOf())) return "Unknown";
  const today = date.toDateString() === new Date().toDateString();
  return new Intl.DateTimeFormat("en-GB", today ? { hour: "2-digit", minute: "2-digit" } : { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }).format(date);
}
export function duration(run: Pick<RunSummary, "started_at" | "finished_at">): string | null {
  if (!run.started_at || !run.finished_at) return null;
  return `${((Date.parse(run.finished_at) - Date.parse(run.started_at)) / 1000).toFixed(1)} seconds`;
}
