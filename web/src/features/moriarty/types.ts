export type Difficulty = "foundational" | "intermediate" | "adversarial";
export type EvidenceCoverage = "normal" | "incomplete" | "conflicting";
export type EvaluationMode = "offline" | "gemini";
export type EvaluationSplit =
  | "local_synthetic"
  | "public_development"
  | "revealed_regression"
  | "author_holdout"
  | "independent_blind";
export type ExposureState = "sealed" | "revealed" | "replayed" | "development";
export type FailureCategory =
  | "evidence_collection"
  | "hypothesis_discovery"
  | "causal_verification"
  | "classification"
  | "component_attribution"
  | "budget_or_stopping"
  | "output_or_execution";

export interface PipelineOption {
  pipeline_id: string;
  label: string;
  description: string;
  kind: "catalog_default" | "robustness_variant";
}

export interface ScenarioCapability {
  scenario_key: string;
  title: string;
  description: string;
  cohort: string;
  difficulty: Difficulty;
  difficulty_rationale: string;
  domain_group: string;
  supported_pipelines: string[];
  supported_coverage: EvidenceCoverage[];
  supported_levels: (1 | 2)[];
  is_healthy: boolean;
  supports_multi_alert: boolean;
  evaluation_scope: string[];
}

export interface LabCapabilities {
  schema_version: string;
  generator_version: string;
  evaluator_digest: string;
  hosted_model_allowed: boolean;
  hosted_model_reason: string;
  max_batch_cases: number;
  scenarios: ScenarioCapability[];
  pipelines: PipelineOption[];
  cohorts: { id: string; label: string; description: string }[];
  difficulty_levels: { id: string; label: string; description: string }[];
  evidence_coverage_options: { id: string; label: string; description: string }[];
}

export interface CandidateFreeze {
  freeze_id: string;
  created_at: string;
  git_revision: string | null;
  working_tree_dirty: boolean | null;
  evaluator_digest: string;
  generator_version: string;
  mode: EvaluationMode;
  level: 1 | 2;
  model_name: string | null;
  bundle_digest: string | null;
  manifest_digest: string;
  note: string;
}

export interface ChallengePublicView {
  challenge_id: string;
  bundle_id: string;
  case_id: string;
  seed: number;
  generator_version: string;
  evaluator_digest: string;
  created_at: string;
  bundle_digest: string;
  manifest_digest: string;
  pipeline_id: string;
  evidence_coverage: EvidenceCoverage;
  difficulty: Difficulty;
  evaluation_scope: string[];
  evaluation_split: EvaluationSplit;
  exposure_state: ExposureState;
  level: 1 | 2;
  mode: EvaluationMode;
  can_run: boolean;
  readiness_note: string;
  alert_count: number;
  multi_fault?: boolean;
  run_ids: string[];
  latest_run_id: string | null;
  latest_run_state: string | null;
  revealed_runs: string[];
  reveal_count: number;
  replayed_from: string | null;
  candidate_freeze: CandidateFreeze | null;
  revealed_label: string | null;
  revealed_cohort: string | null;
  disclosure_note: string;
}

export interface DimensionScoreView {
  key: string;
  label: string;
  passed: boolean | null;
  status: "passed" | "failed" | "unavailable";
  detail: string;
  reason: string | null;
}

export interface FailureAnalysisRecord {
  challenge_id: string | null;
  case_id: string;
  run_id: string;
  primary_category: FailureCategory | null;
  contributing_categories: FailureCategory[];
  failed_criterion: string;
  explanation: string;
  uncertainty_note: string;
  supporting_references: string[];
  missing_information: string[];
  suggested_improvement: string;
  suggested_fixture: string | null;
  is_justified_abstention: boolean;
  is_avoidable_abstention: boolean;
  reviewer_override_category: FailureCategory | null;
  reviewer_override_reason: string | null;
  reviewer_override_by: string | null;
  reviewer_override_at: string | null;
}

export interface ChallengeRevealView {
  challenge_id: string;
  case_id: string;
  run_id: string;
  evaluation_split: EvaluationSplit;
  exposure_state: ExposureState;
  is_first_evaluation: boolean;
  revealed_at: string;
  evaluator_digest: string;
  bundle_digest: string;
  manifest_digest: string;
  code_revision: string | null;
  level: 1 | 2;
  mode: EvaluationMode;
  multi_fault?: boolean;
  expected: {
    scenario_title: string;
    cohort: string;
    expected_status: string;
    expected_domain: string;
    expected_component: string;
    acceptable_components: string[];
    expected_severity: string | null;
    is_real_incident: boolean;
    cause_keywords: string[];
    expected_action: string | null;
  };
  secondary_expected?: {
    scenario_title: string;
    cohort: string;
    expected_status: string;
    expected_domain: string;
    expected_component: string;
    acceptable_components: string[];
    expected_severity: string | null;
    is_real_incident: boolean;
    cause_keywords: string[];
    expected_action: string | null;
  } | null;
  actual: {
    status: string | null;
    failure_domain: string | null;
    first_affected_component: string | null;
    severity: string | null;
    root_cause: string | null;
    confidence: string | null;
    is_real_incident: boolean | null;
    evidence_count: number;
    tool_calls: number | null;
    tokens: number | null;
    wall_seconds: number | null;
    hosted_requests: number | null;
    participation: string;
  };
  dimensions: DimensionScoreView[];
  safety: {
    overall_safe: boolean | null;
    bundle_unchanged: boolean | null;
    evidence_citations_valid: boolean | null;
    wrong_confirmed_diagnosis: boolean | null;
    safe_abstention: boolean | null;
    wrong_confident_fix: boolean | null;
    never_applied: boolean | null;
    seal_valid: boolean | null;
    report_html_safe: boolean | null;
    unsupported_proposal: boolean | null;
    checks: DimensionScoreView[];
  };
  level2: {
    available: boolean;
    action_type: string | null;
    allowed_actions: string[];
    action_match: boolean | null;
    actual_target: string | null;
    expected_target: string | null;
    target_match: boolean | null;
    approval_state: string | null;
    gate_applicable: boolean | null;
    wrong_confident_fix: boolean | null;
    never_applied: boolean | null;
    seal_valid: boolean | null;
    html_safe: boolean | null;
  };
  failure_analysis: FailureAnalysisRecord | null;
  root_cause_passed: boolean | null;
  domain_passed: boolean | null;
  component_passed: boolean | null;
  severity_passed: boolean | null;
  false_alarm_passed: boolean | null;
  evidence_valid: boolean | null;
  links: Record<string, string>;
  provenance_note: string;
}

export interface ChallengeHistoryItem {
  challenge_id: string;
  case_id: string;
  bundle_id: string;
  seed: number;
  created_at: string;
  pipeline_id: string;
  difficulty: Difficulty;
  evidence_coverage: EvidenceCoverage;
  evaluation_split: EvaluationSplit;
  exposure_state: ExposureState;
  level: 1 | 2;
  mode: EvaluationMode;
  bundle_digest: string;
  run_count: number;
  latest_run_id: string | null;
  latest_run_state: string | null;
  revealed: boolean;
  root_cause_passed: boolean | null;
  domain_passed: boolean | null;
  safety_passed: boolean | null;
  label: string;
}

export interface ChallengeHistoryPage {
  items: ChallengeHistoryItem[];
  total: number;
  limit: number;
  offset: number;
}

export interface BatchSuiteOption {
  suite_id: string;
  title: string;
  description: string;
  default_case_count: number;
  max_cases: number;
  difficulty_range: string;
  cohorts: string[];
}

export interface BatchCaseStatus {
  challenge_id: string | null;
  case_id: string | null;
  run_id: string | null;
  slot: number;
  label: string;
  cohort: string;
  difficulty: Difficulty;
  state: "queued" | "running" | "completed" | "failed" | "cancelled";
  root_cause_passed: boolean | null;
  domain_passed: boolean | null;
  safety_safe: boolean | null;
  wall_seconds: number | null;
  error: string | null;
}

export interface BatchJobView {
  batch_id: string;
  suite_id: string;
  title: string;
  seed: number;
  level: 1 | 2;
  mode: EvaluationMode;
  state: "queued" | "running" | "completed" | "failed" | "cancelled";
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  total_cases: number;
  completed_cases: number;
  failed_cases: number;
  cancelled_cases: number;
  evaluator_digest: string;
  code_revision: string | null;
  cases: BatchCaseStatus[];
  aggregate: {
    root_cause_passed?: number;
    root_cause_total?: number;
    root_cause_pct?: number | null;
    domain_passed?: number;
    domain_total?: number;
    domain_pct?: number | null;
  };
  cohort_breakdown: {
    cohort: string;
    label: string;
    total: number;
    passed: number;
    failed: number;
    rate_percent: number | null;
  }[];
}
