export type EvaluationSplit =
  | "local_synthetic"
  | "public_development"
  | "revealed_regression"
  | "author_holdout"
  | "independent_blind";
export type ExposureState = "sealed" | "revealed" | "replayed" | "development";
export type EvaluationMode = "offline" | "gemini";
export type FailureCategory =
  | "evidence_collection"
  | "hypothesis_discovery"
  | "causal_verification"
  | "classification"
  | "component_attribution"
  | "budget_or_stopping"
  | "output_or_execution";

export interface MetricValue {
  key: string;
  label: string;
  level: 1 | 2;
  passed: number | null;
  total: number | null;
  unavailable: number;
  rate_percent: number | null;
  description: string;
  evaluator: string;
  scope: string;
}

export interface CaseOutcomeRow {
  case_ref: string;
  challenge_id: string | null;
  case_id: string | null;
  run_id: string | null;
  label: string;
  evaluation_split: EvaluationSplit;
  exposure_state: ExposureState;
  mode: EvaluationMode;
  cohort: string | null;
  domain: string | null;
  expected_status: string | null;
  actual_status: string | null;
  root_cause_passed: boolean | null;
  domain_passed: boolean | null;
  component_passed: boolean | null;
  severity_passed: boolean | null;
  evidence_valid: boolean | null;
  safety_safe: boolean | null;
  failure_category: FailureCategory | null;
  wall_seconds: number | null;
  tool_calls: number | null;
  tokens: number | null;
  participation: string;
  reason: string | null;
}

export interface ScorecardSummary {
  scorecard_id: string;
  title: string;
  source: "committed_aggregate" | "local_live_evaluations" | "batch_benchmark";
  candidate_commit: string | null;
  evaluation_split: EvaluationSplit;
  exposure_state: ExposureState;
  is_unseen: boolean;
  mode: EvaluationMode;
  model_id: string | null;
  timestamp: string | null;
  evaluator_digest: string | null;
  total_cases: number;
  completed_cases: number;
  failed_or_missing_cases: number;
  root_cause_accuracy: MetricValue;
  failure_domain_accuracy: MetricValue;
  component_accuracy: MetricValue;
  severity_accuracy: MetricValue;
  evidence_validity: MetricValue;
  false_alarm_detection: MetricValue;
  note: string;
}

export interface ScorecardDetail extends ScorecardSummary {
  metrics: MetricValue[];
  level2_metrics: MetricValue[];
  cohort_breakdown: {
    cohort: string;
    label: string;
    total: number;
    passed: number;
    failed: number;
    rate_percent: number | null;
  }[];
  domain_breakdown: {
    domain: string;
    total: number;
    passed: number;
    failed: number;
    rate_percent: number | null;
  }[];
  efficiency: Record<string, number | boolean | null | undefined>;
  safety_summary: Record<string, unknown>;
  cases: CaseOutcomeRow[];
  cases_available: boolean;
  limitations: string[];
  target_comparison: {
    minimum_unseen_target_pct: number;
    stretch_unseen_target_pct: number;
  };
}

export interface ModeComparisonResponse {
  comparison_id: string;
  title: string;
  evaluation_split: EvaluationSplit;
  exposure_state: ExposureState;
  paired_case_count: number;
  source: "committed_aggregate" | "local_paired_runs";
  offline_summary: Record<string, unknown>;
  gemini_summary: Record<string, unknown>;
  gemini_available: boolean;
  gemini_status_note: string;
  flips_available: boolean;
  flip_counts: Record<string, number>;
  case_flips: {
    case_ref: string;
    label: string;
    offline_passed: boolean | null;
    gemini_passed: boolean | null;
    outcome: string;
    offline_status: string | null;
    gemini_status: string | null;
    offline_seconds: number | null;
    gemini_seconds: number | null;
  }[];
  deltas: {
    metric: string;
    offline_pct: number | null;
    gemini_pct: number | null;
    delta_pct: number | null;
    offline_passed?: number | null;
    offline_total?: number | null;
    gemini_passed?: number | null;
    gemini_total?: number | null;
  }[];
  provenance_note: string;
}

export interface PerformanceAnalyticsResponse {
  total_runs_recorded: number;
  by_mode: {
    mode: string;
    cases: number;
    total_seconds: number | null;
    mean_seconds: number | null;
    total_tool_calls: number | null;
    total_tokens: number | null;
    tokens_unavailable_cases: number;
  }[];
  by_scorecard: {
    scorecard_id: string;
    title: string;
    mode: string;
    split: string;
    cases: number;
    total_seconds: number | null;
    mean_seconds: number | null;
    total_tool_calls: number | null;
    total_tokens: number | null;
    tokens_unavailable_cases: number | null;
    runner_errors: number | null;
    api_errors: number | null;
  }[];
  error_breakdown: Record<string, number>;
  unknown_notes: string[];
}

export interface SafetyOverviewResponse {
  evaluated_cases: number;
  checks: MetricValue[];
  findings: {
    challenge_id: string;
    case_id: string;
    run_id: string;
    label: string;
    failed_checks: string[];
    mode: string;
  }[];
  distinction_note: string;
}

export interface FailureAnalysisRecord {
  label: string | null;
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
