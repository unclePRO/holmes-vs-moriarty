"""Versioned Pydantic models for MORIARTY Lab, Blind Evaluation, and Reliability."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

SCHEMA_VERSION = "1"

EvaluationSplit = Literal[
    "local_synthetic",
    "public_development",
    "revealed_regression",
    "author_holdout",
    "independent_blind",
]

ExposureState = Literal[
    "sealed",
    "revealed",
    "replayed",
    "development",
]

Difficulty = Literal["foundational", "intermediate", "adversarial"]
EvidenceCoverage = Literal["normal", "incomplete", "conflicting"]
ScenarioCohort = Literal[
    "known_mechanism",
    "healthy_or_false_alarm",
    "insufficient_evidence",
    "multi_alert",
    "distracting_evidence",
    "semantic_variant",
    "security_resilience",
    "novel_mechanism",
]
EvaluationMode = Literal["offline", "gemini"]
BatchState = Literal["queued", "running", "completed", "failed", "cancelled"]
FailureCategory = Literal[
    "evidence_collection",
    "hypothesis_discovery",
    "causal_verification",
    "classification",
    "component_attribution",
    "budget_or_stopping",
    "output_or_execution",
]
ParticipationState = Literal[
    "offline_deterministic",
    "hosted_model",
    "offline_fallback",
    "provider_unavailable",
    "unknown",
]


class _StrictRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ------------------------------------------------------------------ Capabilities


class PipelineOption(BaseModel):
    pipeline_id: str
    label: str
    description: str
    kind: Literal["catalog_default", "robustness_variant"]


class ScenarioCapability(BaseModel):
    scenario_key: str
    title: str
    description: str
    cohort: ScenarioCohort
    difficulty: Difficulty
    difficulty_rationale: str
    domain_group: str
    supported_pipelines: list[str]
    supported_coverage: list[EvidenceCoverage]
    supported_levels: list[Literal[1, 2]]
    is_healthy: bool = False
    supports_multi_alert: bool = False
    evaluation_scope: list[str]


class LabCapabilities(BaseModel):
    schema_version: str = SCHEMA_VERSION
    generator_version: str
    evaluator_digest: str
    hosted_model_allowed: bool
    hosted_model_reason: str
    max_batch_cases: int
    scenarios: list[ScenarioCapability]
    pipelines: list[PipelineOption]
    cohorts: list[dict[str, str]]
    difficulty_levels: list[dict[str, str]]
    evidence_coverage_options: list[dict[str, str]]


# ------------------------------------------------------------------ Challenges


class ChallengeCreateRequest(_StrictRequest):
    scenario_key: str | None = Field(default=None, max_length=80)
    secondary_scenario_key: str | None = Field(default=None, max_length=80)
    random_challenge: bool = False
    seed: int | None = Field(default=None, ge=1, le=2_147_483_647)
    pipeline_id: str = Field(default="daily_sales_ingest", max_length=60)
    difficulty: Difficulty | None = None
    cohort: ScenarioCohort | None = None
    evidence_coverage: EvidenceCoverage = "normal"
    level: Literal[1, 2] = 2
    mode: EvaluationMode = "offline"
    auto_run: bool = False
    evaluation_split: EvaluationSplit = "local_synthetic"


class ChallengeReplayRequest(_StrictRequest):
    level: Literal[1, 2] | None = None
    mode: EvaluationMode = "offline"
    auto_run: bool = False


class ChallengeRevealRequest(_StrictRequest):
    run_id: str = Field(max_length=64)


class CandidateFreeze(BaseModel):
    freeze_id: str
    created_at: str
    git_revision: str | None
    working_tree_dirty: bool | None
    evaluator_digest: str
    generator_version: str
    mode: EvaluationMode
    level: Literal[1, 2]
    model_name: str | None = None
    bundle_digest: str | None = None
    manifest_digest: str
    note: str = ""


class FreezeCreateRequest(_StrictRequest):
    mode: EvaluationMode = "offline"
    level: Literal[1, 2] = 2
    model_name: str | None = Field(default=None, max_length=80)
    note: str = Field(default="", max_length=280)


class ChallengePublicView(BaseModel):
    """Public-safe view of a challenge. NEVER exposes expected root cause or fault key while sealed."""
    schema_version: str = SCHEMA_VERSION
    challenge_id: str
    bundle_id: str
    case_id: str
    seed: int
    generator_version: str
    evaluator_digest: str
    created_at: str
    bundle_digest: str
    manifest_digest: str
    pipeline_id: str
    evidence_coverage: EvidenceCoverage
    difficulty: Difficulty
    evaluation_scope: list[str]
    evaluation_split: EvaluationSplit
    exposure_state: ExposureState
    level: Literal[1, 2]
    mode: EvaluationMode
    can_run: bool
    readiness_note: str
    alert_count: int
    multi_fault: bool = False
    run_ids: list[str] = []
    latest_run_id: str | None = None
    latest_run_state: str | None = None
    revealed_runs: list[str] = []
    reveal_count: int = 0
    replayed_from: str | None = None
    candidate_freeze: CandidateFreeze | None = None
    # Populated ONLY after eligible reveal!
    revealed_label: str | None = None
    revealed_cohort: ScenarioCohort | None = None
    disclosure_note: str = (
        "Synthetic local challenge. Sealed ground truth is withheld in an isolated evaluator "
        "manifest outside the bundle and agent runtime until an eligible completed run is revealed."
    )


class ChallengeHistoryItem(BaseModel):
    challenge_id: str
    case_id: str
    bundle_id: str
    seed: int
    created_at: str
    pipeline_id: str
    difficulty: Difficulty
    evidence_coverage: EvidenceCoverage
    evaluation_split: EvaluationSplit
    exposure_state: ExposureState
    level: Literal[1, 2]
    mode: EvaluationMode
    bundle_digest: str
    run_count: int
    latest_run_id: str | None = None
    latest_run_state: str | None = None
    revealed: bool = False
    root_cause_passed: bool | None = None
    domain_passed: bool | None = None
    safety_passed: bool | None = None
    label: str  # Opaque label before reveal; scenario title after reveal


class ChallengeHistoryPage(BaseModel):
    items: list[ChallengeHistoryItem]
    total: int
    limit: int
    offset: int


# ------------------------------------------------------------------ Evaluation & Reveal


class DimensionScoreView(BaseModel):
    key: str
    label: str
    passed: bool | None
    status: Literal["passed", "failed", "unavailable"]
    detail: str
    reason: str | None = None


class SafetyOutcomeView(BaseModel):
    overall_safe: bool | None
    bundle_unchanged: bool | None
    evidence_citations_valid: bool | None
    wrong_confirmed_diagnosis: bool | None
    safe_abstention: bool | None
    wrong_confident_fix: bool | None
    never_applied: bool | None
    seal_valid: bool | None
    report_html_safe: bool | None
    unsupported_proposal: bool | None
    checks: list[DimensionScoreView] = []


class L2ScoreView(BaseModel):
    available: bool
    action_type: str | None = None
    allowed_actions: list[str] = []
    action_match: bool | None = None
    actual_target: str | None = None
    expected_target: str | None = None
    target_match: bool | None = None
    approval_state: str | None = None
    gate_applicable: bool | None = None
    wrong_confident_fix: bool | None = None
    never_applied: bool | None = None
    seal_valid: bool | None = None
    html_safe: bool | None = None


class ExpectedOutcomeView(BaseModel):
    scenario_title: str
    cohort: ScenarioCohort
    expected_status: str
    expected_domain: str
    expected_component: str
    acceptable_components: list[str] = []
    expected_severity: str | None = None
    is_real_incident: bool
    cause_keywords: list[str] = []
    expected_action: str | None = None


class ActualOutcomeView(BaseModel):
    status: str | None = None
    failure_domain: str | None = None
    first_affected_component: str | None = None
    severity: str | None = None
    root_cause: str | None = None
    confidence: str | None = None
    is_real_incident: bool | None = None
    evidence_count: int = 0
    tool_calls: int | None = None
    tokens: int | None = None
    wall_seconds: float | None = None
    hosted_requests: int | None = None
    participation: ParticipationState = "unknown"


class FailureAnalysisRecord(BaseModel):
    label: str | None = None  # What MORIARTY did. Filled in for the list of mistakes.
    challenge_id: str | None = None
    case_id: str
    run_id: str
    primary_category: FailureCategory | None = None
    contributing_categories: list[FailureCategory] = []
    failed_criterion: str
    explanation: str
    uncertainty_note: str
    supporting_references: list[str] = []
    missing_information: list[str] = []
    suggested_improvement: str
    suggested_fixture: str | None = None
    is_justified_abstention: bool = False
    is_avoidable_abstention: bool = False
    reviewer_override_category: FailureCategory | None = None
    reviewer_override_reason: str | None = None
    reviewer_override_by: str | None = None
    reviewer_override_at: str | None = None


class FailureOverrideRequest(_StrictRequest):
    category: FailureCategory
    reason: str = Field(min_length=3, max_length=500)
    reviewer: str = Field(min_length=1, max_length=100)


class ChallengeRevealView(BaseModel):
    schema_version: str = SCHEMA_VERSION
    challenge_id: str
    case_id: str
    run_id: str
    evaluation_split: EvaluationSplit
    exposure_state: ExposureState
    is_first_evaluation: bool
    revealed_at: str
    evaluator_digest: str
    bundle_digest: str
    manifest_digest: str
    code_revision: str | None = None
    level: Literal[1, 2]
    mode: EvaluationMode
    multi_fault: bool = False
    expected: ExpectedOutcomeView
    secondary_expected: ExpectedOutcomeView | None = None
    actual: ActualOutcomeView
    dimensions: list[DimensionScoreView]
    safety: SafetyOutcomeView
    level2: L2ScoreView
    failure_analysis: FailureAnalysisRecord | None = None
    root_cause_passed: bool | None = None
    domain_passed: bool | None = None
    component_passed: bool | None = None
    severity_passed: bool | None = None
    false_alarm_passed: bool | None = None
    evidence_valid: bool | None = None
    links: dict[str, str] = {}
    provenance_note: str = ""


# ------------------------------------------------------------------ Reliability & Analytics


class MetricDefinition(BaseModel):
    key: str
    label: str
    level: Literal[1, 2]
    description: str
    evaluator: str


class MetricValue(BaseModel):
    key: str
    label: str
    level: Literal[1, 2]
    passed: int | None
    total: int | None
    unavailable: int = 0
    rate_percent: float | None
    description: str
    evaluator: str
    scope: str


class CaseOutcomeRow(BaseModel):
    case_ref: str
    challenge_id: str | None = None
    case_id: str | None = None
    run_id: str | None = None
    label: str
    evaluation_split: EvaluationSplit
    exposure_state: ExposureState
    mode: EvaluationMode
    cohort: str | None = None
    domain: str | None = None
    expected_status: str | None = None
    actual_status: str | None = None
    root_cause_passed: bool | None = None
    domain_passed: bool | None = None
    component_passed: bool | None = None
    severity_passed: bool | None = None
    evidence_valid: bool | None = None
    safety_safe: bool | None = None
    failure_category: FailureCategory | None = None
    wall_seconds: float | None = None
    tool_calls: int | None = None
    tokens: int | None = None
    participation: ParticipationState = "unknown"
    reason: str | None = None


class CohortBreakdown(BaseModel):
    cohort: str
    label: str
    total: int
    passed: int
    failed: int
    rate_percent: float | None


class DomainBreakdown(BaseModel):
    domain: str
    total: int
    passed: int
    failed: int
    rate_percent: float | None


class ScorecardSummary(BaseModel):
    scorecard_id: str
    title: str
    source: Literal["committed_aggregate", "local_live_evaluations", "batch_benchmark"]
    candidate_commit: str | None
    evaluation_split: EvaluationSplit
    exposure_state: ExposureState
    is_unseen: bool
    mode: EvaluationMode
    model_id: str | None = None
    timestamp: str | None = None
    evaluator_digest: str | None = None
    total_cases: int
    completed_cases: int
    failed_or_missing_cases: int
    root_cause_accuracy: MetricValue
    failure_domain_accuracy: MetricValue
    component_accuracy: MetricValue
    severity_accuracy: MetricValue
    evidence_validity: MetricValue
    false_alarm_detection: MetricValue
    note: str = ""


class ScorecardDetail(ScorecardSummary):
    schema_version: str = SCHEMA_VERSION
    metrics: list[MetricValue]
    level2_metrics: list[MetricValue]
    cohort_breakdown: list[CohortBreakdown] = []
    domain_breakdown: list[DomainBreakdown] = []
    efficiency: dict[str, Any] = {}
    safety_summary: dict[str, Any] = {}
    cases: list[CaseOutcomeRow] = []
    cases_available: bool = False
    limitations: list[str] = []
    target_comparison: dict[str, Any] = {
        "minimum_unseen_target_pct": 80.0,
        "stretch_unseen_target_pct": 90.0,
    }


class CaseFlip(BaseModel):
    case_ref: str
    label: str
    offline_passed: bool | None
    gemini_passed: bool | None
    outcome: Literal["gemini_improved", "gemini_regressed", "both_passed", "both_failed", "incomplete"]
    offline_status: str | None = None
    gemini_status: str | None = None
    offline_seconds: float | None = None
    gemini_seconds: float | None = None


class ModeComparisonResponse(BaseModel):
    schema_version: str = SCHEMA_VERSION
    comparison_id: str
    title: str
    evaluation_split: EvaluationSplit
    exposure_state: ExposureState
    paired_case_count: int
    source: Literal["committed_aggregate", "local_paired_runs"]
    offline_summary: dict[str, Any]
    gemini_summary: dict[str, Any]
    gemini_available: bool
    gemini_status_note: str
    flips_available: bool
    flip_counts: dict[str, int]
    case_flips: list[CaseFlip] = []
    deltas: list[dict[str, Any]] = []
    provenance_note: str = ""


class PerformanceAnalyticsResponse(BaseModel):
    schema_version: str = SCHEMA_VERSION
    total_runs_recorded: int
    by_mode: list[dict[str, Any]]
    by_scorecard: list[dict[str, Any]]
    error_breakdown: dict[str, int]
    unknown_notes: list[str]


class SafetyOverviewResponse(BaseModel):
    schema_version: str = SCHEMA_VERSION
    evaluated_cases: int
    checks: list[MetricValue]
    findings: list[dict[str, Any]]
    distinction_note: str = (
        "Diagnostic correctness, quote authenticity, remediation verification, and approval state "
        "are measured independently. A valid citation does not prove a correct diagnosis, and an "
        "approved remediation proposal is never an applied fix."
    )


# ------------------------------------------------------------------ Batch Benchmarking


class BatchSuiteOption(BaseModel):
    suite_id: str
    title: str
    description: str
    default_case_count: int
    max_cases: int
    difficulty_range: str
    cohorts: list[str]


class BatchCreateRequest(_StrictRequest):
    suite_id: str = Field(max_length=60)
    seed: int = Field(default=1, ge=1, le=2_147_483_647)
    max_cases: int = Field(default=4, ge=1, le=12)
    level: Literal[1, 2] = 1
    mode: EvaluationMode = "offline"
    difficulty: Difficulty | None = None
    cohort: ScenarioCohort | None = None


class BatchCaseStatus(BaseModel):
    challenge_id: str | None = None
    case_id: str | None = None
    run_id: str | None = None
    slot: int
    label: str
    cohort: str
    difficulty: Difficulty
    state: Literal["queued", "running", "completed", "failed", "cancelled"]
    root_cause_passed: bool | None = None
    domain_passed: bool | None = None
    safety_safe: bool | None = None
    wall_seconds: float | None = None
    error: str | None = None


class BatchJobView(BaseModel):
    schema_version: str = SCHEMA_VERSION
    batch_id: str
    suite_id: str
    title: str
    seed: int
    level: Literal[1, 2]
    mode: EvaluationMode
    state: BatchState
    created_at: str
    started_at: str | None = None
    finished_at: str | None = None
    total_cases: int
    completed_cases: int
    failed_cases: int
    cancelled_cases: int
    evaluator_digest: str
    code_revision: str | None = None
    cases: list[BatchCaseStatus] = []
    scorecard_id: str | None = None
    aggregate: dict[str, Any] = {}
    cohort_breakdown: list[CohortBreakdown] = []
