import { paths, useApi } from "@shared/api/client";
import type { ApprovalState, DiagnosisStatus, RunSummary } from "@shared/api/types";
import { component, problem } from "@shared/words";
import { READS } from "./data";

/** What the investigation engine says about a run. Only the parts these pages show. */
export interface Part {
  node_id: string; component_id: string; status: "first_affected" | "observed_degraded" | "evidenced_healthy" | "unknown"; layer: number;
  is_potential_blast_radius: boolean; description: string | null; expected_behavior: string | null; business_impact: string | null; call_ids: number[];
}
export interface StudioEvent {
  event_id: string; lane: "incident" | "investigator" | "review"; event_type: string; summary: string; detail: string; observed_at: string | null;
  component_ids: string[]; call_ids: number[]; hypothesis_ids: string[];
}
export interface Hypothesis { hypothesis_id: string; name: string; display_status: string; scored_evidence: { observation: string; classification: string }[] }
export interface Studio {
  status: DiagnosisStatus; diagnosis: { failure_domain: string; first_affected_component: string };
  alerts: { alert_id: string; signal: string; time: string | null; role: string; justification_call_ids: number[] }[];
  pipeline: { lineage_available: boolean; nodes: Part[]; edges: { edge_id: string; source: string; target: string; is_observed_propagation: boolean; is_potential_propagation: boolean }[] };
  events: StudioEvent[]; hypotheses: Hypothesis[];
  evidence: { call_id: number | null; tool: string; category: string; args: Record<string, unknown>; component_ids: string[] }[];
  causal_graph: { nodes: { kind: string; label: string; detail: string }[] };
  review: { available_revisions: number[] };
}
interface Change { field: string; before: unknown; after: unknown }
export interface Comparison {
  base_revision: number; target_revision: number; diagnosis_changes: Change[]; unchanged_findings: Change[];
  evidence_added: { call_id: number; tool: string; locator: string }[]; evidence_removed: { call_id: number; tool: string; locator: string }[]; review_questions: { question_type?: string; revision?: number }[];
}
export interface Remembered {
  memory_id: string; case_id: string; run_id: string; title: string; plain_cause: string | null; looked_at: string | null; status: DiagnosisStatus; failure_domain: string; first_affected_component: string;
  approval_state: ApprovalState | null; attack: boolean; checked: "right" | "wrong" | null; match_explanations: { feature: string }[];
}
export interface Guide {
  playbook_id: string; name: string; kind: "diagnostic" | "remediation"; description: string; first_evidence_to_gather: string[];
  typical_hypotheses: { name: string; checks?: string[]; rules_out_if?: string }[]; raw_fields: { ladder?: { contain?: string; correct?: string; prevent?: string } };
}

const base = (run: RunSummary) => paths.run(run.case_id, run.run_id);
/** The version changes after a decision, so the address changes too and the view loads again. */
export const useStudio = (run: RunSummary | null) => useApi<Studio>(run?.state === "completed" ? `${base(run)}/investigation?version=${run.revision}-${run.approval_state}` : null);
export const useComparison = (run: RunSummary, from: number, to: number) => useApi<Comparison>(from < to ? `${base(run)}/revisions/compare?base=${from}&target=${to}` : null);
export const useMemory = (query: { q?: string; domain?: string; status?: string; similar_to?: string }) => {
  const params = new URLSearchParams(Object.entries(query).filter(([, value]) => value) as [string, string][]);
  return useApi<{ items: Remembered[] }>(`/memory/incidents${params.size ? `?${params}` : ""}`);
};
export const useGuides = () => useApi<{ items: Guide[] }>("/memory/playbooks");

const REASON: Record<string, string> = { failure_domain: "same kind of problem", first_affected_component: "started in the same place", component_role: "started in the same type of part", mechanism_markers: "similar signs in the evidence" };
/** Two incidents that only share a result or the files HOLMES read are not alike, so those do not count on their own. */
export const alike = (items: Remembered[]) => items.filter(item => item.match_explanations.some(reason => reason.feature === "failure_domain" || reason.feature === "first_affected_component"));
export function why(item: Remembered): string {
  const has = new Set(item.match_explanations.map(reason => reason.feature));
  if (has.has("first_affected_component")) has.delete("component_role");
  const text = Object.keys(REASON).filter(key => has.has(key)).map(key => REASON[key]).join(", ");
  return text.replace(/^./, first => first.toUpperCase());
}
/** read_logs becomes "Read the log". A name without its own words loses the underscores. */
export const reading = (tool: string) => READS[tool] ?? plainName(tool);
export const plainName = (name: string) => (component(name) ?? name).replace(/^./, first => first.toUpperCase());
export const suspect = (name: string) => (name === "other" ? "Something else" : problem(name));
/** What a guide tells HOLMES to look at, as things. */
const SOURCE: Record<string, string> = { read_logs: "Logs", read_file_head: "The files themselves", list_files: "The list of files", read_config: "Settings", read_metrics: "Measurements", read_runs: "Earlier runs", run_sql: "Totals in the tables", check_schema: "The agreed columns", git_log: "Recent code changes", git_show: "What a code change did", lineage: "The system map", search_past_incidents: "Past incidents" };
export const source = (tool: string) => SOURCE[tool] ?? plainName(tool);
