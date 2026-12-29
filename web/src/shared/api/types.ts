// The shared data format. It mirrors platform_api/core/models.py, and a test compares the two.
// Null means unknown. Show it as unknown, never as zero or fine.

export type JobState = "queued" | "running" | "completed" | "failed" | "cancelled";
export type DiagnosisStatus = "diagnosed" | "inconclusive" | "false_alarm";
export type ApprovalState = "proposed" | "approved" | "rejected" | "needs_investigation" | "not_applicable";
export type Severity = "none" | "low" | "medium" | "high" | "critical";
export type SourceKind = "synthetic" | "authorized_local";
export type Mode = "offline" | "gemini";
export type ArtifactKind = "diagnosis" | "trace" | "proposal" | "package" | "report" | "l1_report" | "integrity" | "manifest";
export type EvidenceState = "present" | "partial" | "missing";
export type Verdict = "right" | "half" | "wrong";
export type CaseView = "in_progress" | "high_severity" | "waiting_review" | "diagnosed" | "inconclusive" | "no_action" | "failed" | "not_started" | "attacks";

export interface Alert {
  alert_id: string;
  time: string;
  signal: string;
  source: string | null;
}

export interface BundleSummary {
  bundle_id: string;
  display_name: string;
  source_kind: SourceKind;
  alerts: Alert[];
}

export interface EvidenceCategory {
  id: string;
  label: string;
  state: EvidenceState;
  files: number;
  detail: string;
  required: boolean;
}

export interface Readiness {
  schema_version: string;
  bundle_id: string;
  can_run: boolean;
  note: string;
  categories: EvidenceCategory[];
}

export interface RunError {
  category: "timeout" | "runner_failed" | "invalid_output" | "evidence_changed" | "interrupted";
  message: string;
}

export interface RunManifest {
  schema_version: string;
  run_id: string;
  job_id: string;
  case_id: string;
  level: 1 | 2;
  mode: Mode;
  state: JobState;
  synthetic: boolean;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  code_revision: string | null;
  bundle_digest: string | null;
  exit_code: number | null;
  model_requests: number | null;
  error: RunError | null;
  artifacts: ArtifactKind[];
}

export interface RunSummary extends RunManifest {
  diagnosis_status: DiagnosisStatus | null;
  severity: Severity | null;
  failure_domain: string | null;
  first_affected_component: string | null;
  symptom: string | null;
  root_cause: string | null;
  plain_cause: string | null;
  plain_next: string | null;
  affected_components: string[];
  approval_state: ApprovalState | null;
  revision: number | null;
  decided_at: string | null;
}

export interface CaseSummary {
  schema_version: string;
  case_id: string;
  bundle_id: string;
  display_name: string;
  source_kind: SourceKind;
  created_at: string;
  alerts: Alert[];
  attack: boolean;
  challenge_id: string | null;
  checked: Verdict | null;
  run_count: number;
  active_run_id: string | null;
  latest_run: RunSummary | null;
}

export interface CaseDetail extends CaseSummary {
  runs: RunSummary[];
}

export interface CasePage {
  items: CaseSummary[];
  total: number;
  limit: number;
  offset: number;
}

export interface JobStatus {
  job_id: string;
  case_id: string;
  run_id: string;
  state: JobState;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  error: RunError | null;
}

export interface Activity {
  time: string;
  kind: "case_created" | "run_started" | "run_finished" | "run_failed" | "run_cancelled" | "decision";
  case_id: string;
  case_name: string;
  run_id: string | null;
  text: string;
}

export interface Counts {
  cases: number;
  in_progress: number;
  high_severity: number;
  waiting_review: number;
  inconclusive: number;
  no_action: number;
  attacks: number;
  attacks_right: number;
  attacks_missed: number;
}

export interface Overview {
  schema_version: string;
  counts: Counts;
  attention: CaseSummary[];
  activity: Activity[];
}

export interface AppInfo {
  schema_version: string;
  hosted_model_allowed: boolean;
  code_revision: string | null;
  features: string[];
}

export interface NewCase {
  bundle_id: string;
  display_name?: string | null;
}

export interface NewRun {
  mode?: Mode;
  level?: 1 | 2;
}
