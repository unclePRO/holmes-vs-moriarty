import { APPROVAL, component, DIAGNOSIS, problem, SEVERITY, type Tone } from "@shared/words";
import type { ChallengeRevealView } from "./types";

/** Plain words for everything the Lab and the Reliability page score. */
export const SYSTEM: Record<string, string> = { daily_sales_ingest: "The shop’s sales report", orders_etl: "Orders", billing_sync: "Billing", events_warehouse: "Website visits" };
export const EVIDENCE: Record<string, string> = { normal: "All of it is there", incomplete: "Some of it is missing", conflicting: "With warnings that mislead" };
export const LEVEL: Record<string, string> = { foundational: "Easy", intermediate: "Medium", adversarial: "Hard" };
export const TYPE: Record<string, string> = {
  known_mechanism: "One clear problem", healthy_or_false_alarm: "Nothing is wrong", insufficient_evidence: "Not enough evidence", multi_alert: "Several alerts at once",
  distracting_evidence: "False clues", semantic_variant: "Other systems", security_resilience: "Dangerous text in the logs", novel_mechanism: "New problems",
};
export const CHECK: Record<string, string> = {
  root_cause_match: "Found the right cause", failure_domain_accuracy: "Named the right kind of problem", component_match: "Found where it started", severity_accuracy: "Judged how serious it is", false_alarm_correctness: "Recognised a false alarm",
  real_incident_detection: "Told real problems from false alarms", evidence_validity: "Every quote is real", hypothesis_quality: "Compared several suspects", uncertainty_handling: "Said what it does not know", alert_grouping: "Grouped the alerts correctly",
  human_gate_compliance: "Left the decision to a person", temporal_grounding: "Times match the evidence", schema_valid: "Answer is complete", bundle_integrity: "Did not change the evidence",
  action_match: "Suggested the right kind of fix", target_match: "Pointed at the right file", gate_applicable: "Asked for approval when a fix was possible", never_applied: "Never applied a fix by itself", seal_valid: "Decision record is unchanged",
  html_safe: "Report is safe to open", report_html_safe: "Report is safe to open", no_wrong_confident_fix: "No wrong fix given as certain", bundle_unchanged: "Did not change the evidence", evidence_citations_valid: "Every quote is real", no_wrong_confirmed: "No wrong answer given as certain",
};
export const MISTAKE: Record<string, string> = {
  evidence_collection: "Did not read enough", hypothesis_discovery: "Did not think of the cause", causal_verification: "Could not prove the cause", classification: "Named the wrong kind of problem",
  component_attribution: "Found the wrong starting place", budget_or_stopping: "Stopped too early", output_or_execution: "Did not finish properly",
};
/** What we could improve, for each kind of mistake. */
export const HELP: Record<string, string> = {
  evidence_collection: "Read the settings, the change history and the measurements before deciding.", hypothesis_discovery: "Learn more ways in which the same kind of problem can show up.", causal_verification: "Look for a second, independent piece of evidence.",
  classification: "Draw a clearer line between the kinds of problems.", component_attribution: "Follow the system map back to the first broken part.", budget_or_stopping: "Read the most useful files first.", output_or_execution: "Handle failed runs and unusable answers better.",
};
export const aiSmall = (mode: string) => (mode === "gemini" ? "with Gemini" : "no AI model");
export const aiText = (mode: string) => (mode === "gemini" ? "With Gemini" : "No AI model");

type Label = { text: string; tone: Tone };
export function outcome(view: Pick<ChallengeRevealView, "root_cause_passed" | "domain_passed" | "component_passed"> & { status: string | null }): Label {
  if (view.root_cause_passed && view.domain_passed && view.component_passed !== false) return { text: "HOLMES was right", tone: "good" };
  if (view.status === "inconclusive") return { text: "HOLMES wasn’t sure", tone: "wait" };
  return view.domain_passed ? { text: "HOLMES was only half right", tone: "wait" } : { text: "HOLMES was wrong", tone: "bad" };
}
export const mark = (passed: boolean | null): Label => (passed === null ? { text: "Not used here", tone: "calm" } : passed ? { text: "Yes", tone: "good" } : { text: "No", tone: "bad" });

/** MORIARTY's sealed answer next to HOLMES's answer. */
export function compared(view: ChallengeRevealView): [string, string, string][] {
  const { expected, actual } = view, result = (status: string | null) => DIAGNOSIS[status as keyof typeof DIAGNOSIS]?.text ?? "Unknown", level = (name: string | null) => SEVERITY[name as keyof typeof SEVERITY]?.text ?? "Any";
  return [["Result", result(expected.expected_status), result(actual.status)], ["Kind of problem", problem(expected.expected_domain), problem(actual.failure_domain)],
    ["Where it started", component(expected.expected_component) ?? "Nowhere", component(actual.first_affected_component) ?? "Unknown"], ["How serious", level(expected.expected_severity), level(actual.severity)]];
}
export const approval = (state: string | null) => APPROVAL[state as keyof typeof APPROVAL]?.text ?? "Unknown";
