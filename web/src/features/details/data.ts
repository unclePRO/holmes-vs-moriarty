import { useApi, paths } from "@shared/api/client";
import type { Mode, RunSummary, Severity } from "@shared/api/types";

/** The parts of HOLMES's own results that these pages show. Anything can be missing, so every field is optional. */
export interface Diagnosis {
  root_cause?: string; symptom?: string; severity?: Severity;
  severity_justification?: { business_impact?: string; sla?: string; unknowns?: string[] } | null;
  timeline?: { time?: string; event?: string }[];
  hypotheses?: { name: string; status: string; test?: string; scored_evidence?: { observation?: string }[] }[];
  claims?: { id: string; type?: string; statement: string; evidence?: { call_id?: number; quote?: string }[] }[];
  missing_evidence?: unknown[];
  confidence?: { level?: string; score?: number };
  verifier?: { claims_checked?: number; dropped?: number };
}
export interface Proposal {
  actionable?: boolean; action_type?: string; summary?: string; rationale?: string; target?: { file?: string | null; setting?: string | null } | null; patch?: string | null; patch_applies?: string;
  prerequisites?: string[]; risks?: { risk?: string; level?: string; mitigation?: string }[]; validation?: { check?: string; expected?: string }[]; rollback?: string[];
  ladder?: { contain?: string; correct?: string; prevent?: string }; remediation_confidence?: { level?: string };
  fix_proof?: { result?: string; detail?: string; comparison?: { label?: string; now?: number | null; after?: number | null } }; gate?: { reasons?: string[] };
}
export interface Package {
  revision: number; diagnosis: Diagnosis; proposal: Proposal; objections?: string[];
  verification?: { evidence_ok?: boolean; safety_ok?: boolean; target_exists?: boolean; gate_rechecked?: boolean; evidence_links?: { quote?: string; location?: string; verified?: boolean }[]; issues?: string[] };
  approval: { state: string; error?: string; decisions: { decision: string; reviewer: string; comment: string; time: string }[] };
  loops?: { outcome?: string }[]; seal: { package_sha256: string; bundle_sha256: string };
}
export interface Trace {
  tool_calls?: { call_id: number; tool: string; args?: Record<string, unknown>; ok?: boolean; output?: string }[];
  investigation?: { steps?: { call_id: number; reason?: string }[] }; budget?: { seconds?: number; tokens?: number; tool_calls?: number }; limits?: { tool_calls?: number }; hosted_requests?: number; security_flags?: unknown[];
}
export interface Integrity { before: string; after: string; unchanged: boolean }

/** The version changes when somebody decides, so the address changes too and the page loads again. */
const artifact = (run: RunSummary | null, kind: "package" | "diagnosis" | "trace" | "integrity") =>
  run?.state === "completed" && run.artifacts.includes(kind) ? `${paths.artifact(run.case_id, run.run_id, kind)}?version=${run.revision}-${run.approval_state}` : null;
export const usePackage = (run: RunSummary | null) => useApi<Package>(artifact(run, "package"));
export const useTrace = (run: RunSummary | null) => useApi<Trace>(artifact(run, "trace"));
export const useIntegrity = (run: RunSummary | null) => useApi<Integrity>(artifact(run, "integrity"));
/** A run that looked only for the cause has no package, but it still has a diagnosis. */
export function useDiagnosis(run: RunSummary | null) {
  const whole = usePackage(run), alone = useApi<Diagnosis>(run?.artifacts.includes("package") ? null : artifact(run, "diagnosis"));
  return run?.artifacts.includes("package") ? { ...whole, data: whole.data?.diagnosis ?? null, links: whole.data?.verification?.evidence_links ?? [] } : { ...alone, links: [] };
}

/** Role D's extra view of the fix and of what HOLMES was allowed to do. */
export interface FixExtras { proposal_id: string; revision: number; alternatives: { action_category?: string; rationale?: string }[]; prevention: unknown[]; regression_tests: unknown[] }
export interface Allowed { execution_policy: { permitted: string[]; denied_or_unavailable: string[] }; provider: { hosted_requests: number; fallback: boolean; fallback_reason: string | null } }
export interface FixCheck { created_at: string; checks: { kind: string; status: string }[] }
export interface FixChanges { proposal_changes: Record<string, { before: unknown; after: unknown }> }
const extra = (run: RunSummary | null, name: string) => (run?.state === "completed" && run.artifacts.includes("package") ? `${paths.run(run.case_id, run.run_id)}/${name}?version=${run.revision}-${run.approval_state}` : null);
export const useFixExtras = (run: RunSummary | null) => useApi<FixExtras>(extra(run, "remediation"));
export const useAllowed = (run: RunSummary | null) => useApi<Allowed>(extra(run, "trust"));
export const useFixChanges = (run: RunSummary, from: number, to: number) => useApi<FixChanges>(from < to ? `${paths.run(run.case_id, run.run_id)}/revisions/compare-fix?base=${from}&target=${to}` : null);

export const READS: Record<string, string> = {
  read_logs: "Read the log", read_file_head: "Looked at a file", list_files: "Listed the files", read_config: "Read the settings", read_metrics: "Read the measurements", read_runs: "Compared earlier runs",
  run_sql: "Added up the tables", check_schema: "Checked the agreed columns", git_log: "Listed recent code changes", git_show: "Opened a code change", lineage: "Read the system map", search_past_incidents: "Searched past incidents",
};
export const target = (args: Record<string, unknown> = {}) => String(args.file ?? args.path ?? (args.commit ? String(args.commit).slice(0, 7) : args.table ?? args.name ?? ""));
export const modeText = (mode: Mode) => (mode === "offline" ? "No AI model was used. Every step follows fixed rules." : "Gemini helped to review the evidence.");
export const words = (value: unknown): string => (typeof value === "string" ? value : value && typeof value === "object" ? Object.values(value).filter(item => typeof item === "string").join(": ") : String(value ?? ""));
