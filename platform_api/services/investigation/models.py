"""Normalized Role C view models for Investigation Studio, Memory, and Playbooks.

These models never alter the authoritative ``diagnosis.json`` or ``trace.json``
contracts. Instead they expose a validated, masked, ID-stable projection with
explicit null/unknown semantics wherever source metadata is unavailable.
"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

SCHEMA_VERSION = "1.0.0"

NodeStatus = Literal[
    "first_affected",
    "observed_degraded",
    "evidenced_healthy",
    "unknown",
]

EvidenceCategory = Literal[
    "logs",
    "code_diff",
    "config",
    "schema",
    "metrics_runs",
    "data_observations",
    "lineage",
    "past_incidents",
    "alerts",
    "listing",
    "other",
]

EventLane = Literal["incident", "investigator", "review"]

HypothesisDisplayStatus = Literal[
    "supported",
    "contradicted",
    "not_verified",
    "proposed",
    "unavailable",
]


class AlertItem(BaseModel):
    alert_key: str
    alert_id: str
    time: str | None = None
    source: str | None = None
    signal: str
    component: str | None = None
    role: Literal["primary", "grouped_secondary", "ungrouped", "unknown"] = "unknown"
    group_id: str | None = None
    justification_evidence_ids: list[str] = Field(default_factory=list)
    justification_call_ids: list[int] = Field(default_factory=list)
    justification: str = ""


class AlertGroupSummary(BaseModel):
    group_id: str
    label: str
    kind: Literal["primary_group", "ungrouped", "unknown"]
    alert_keys: list[str] = Field(default_factory=list)
    alert_ids: list[str] = Field(default_factory=list)
    reason: str
    corroborated_by_evidence_ids: list[str] = Field(default_factory=list)


class PipelineNode(BaseModel):
    node_id: str
    component_id: str
    label: str
    type: str = "component"
    role: str = "unknown"
    layer: int = 0
    x: float = 0.0
    y: float = 0.0
    status: NodeStatus = "unknown"
    status_label: str = "Unknown"
    status_reason: str = "No explicit check recorded for this component."
    is_first_affected: bool = False
    is_observed_affected: bool = False
    is_potential_blast_radius: bool = False
    is_explicitly_healthy: bool = False
    criticality: str | None = None
    location: str | None = None
    description: str | None = None
    expected_behavior: str | None = None
    business_impact: str | None = None
    evidence_ids: list[str] = Field(default_factory=list)
    call_ids: list[int] = Field(default_factory=list)


class PipelineEdge(BaseModel):
    edge_id: str
    source: str  # PipelineNode.node_id
    target: str  # PipelineNode.node_id
    source_component: str
    target_component: str
    relation: str = "feeds"
    provenance: str = "recorded_lineage"
    is_observed_propagation: bool = False
    is_potential_propagation: bool = False
    evidence_ids: list[str] = Field(default_factory=list)
    call_ids: list[int] = Field(default_factory=list)


class PipelineGraph(BaseModel):
    lineage_available: bool = False
    lineage_source: str = "unavailable"
    limitation: str | None = None
    has_cycles: bool = False
    disconnected_components: list[str] = Field(default_factory=list)
    nodes: list[PipelineNode] = Field(default_factory=list)
    edges: list[PipelineEdge] = Field(default_factory=list)


class EvidenceCitationRef(BaseModel):
    call_id: int | None = None
    evidence_id: str | None = None
    quote: str
    location: str | None = None
    why_it_supports: str = ""
    claim_id: str | None = None
    resolved: bool = False


class EvidenceItem(BaseModel):
    evidence_id: str
    call_id: int | None = None
    tool: str
    category: EvidenceCategory = "other"
    args: dict[str, Any] = Field(default_factory=dict)
    locator: str = "unknown"
    ok: bool = True
    truncated: bool = False
    availability: Literal["observed", "observed_partial", "observed_failed", "available_unread"] = "observed"
    inventory_status: str | None = None
    output_masked: str = ""
    output_preview: str = ""
    line_count: int = 0
    char_count: int = 0
    flags: list[str] = Field(default_factory=list)
    has_security_flag: bool = False
    component_ids: list[str] = Field(default_factory=list)
    claim_ids: list[str] = Field(default_factory=list)
    event_ids: list[str] = Field(default_factory=list)
    timestamp: str | None = None


class ClaimItem(BaseModel):
    claim_id: str
    raw_id: str
    type: str
    statement: str
    citation_verified: bool | None = None
    evidence: list[EvidenceCitationRef] = Field(default_factory=list)
    component_ids: list[str] = Field(default_factory=list)


class ScoredEvidenceItem(BaseModel):
    call_ids: list[int] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    observation: str
    classification: str


class HypothesisItem(BaseModel):
    hypothesis_id: str
    name: str
    raw_status: str
    display_status: HypothesisDisplayStatus
    test: str
    call_ids: list[int] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    support_weight: float = 0.0
    contradiction_weight: float = 0.0
    recorded_score: float | None = None
    score_semantics: str = "Heuristic rubric score recorded by HOLMES; not a calibrated probability."
    scored_evidence: list[ScoredEvidenceItem] = Field(default_factory=list)


class CausalNode(BaseModel):
    id: str
    kind: Literal[
        "hypothesis",
        "evidence",
        "counterevidence",
        "component",
        "symptom",
        "missing_evidence",
        "root_cause",
    ]
    label: str
    detail: str = ""
    status: str = "unknown"
    ref_id: str | None = None
    layer: int = 0
    x: float = 0.0
    y: float = 0.0


class CausalEdge(BaseModel):
    id: str
    source: str
    target: str
    relation: Literal[
        "supports",
        "contradicts",
        "depends_on",
        "observed_effect",
        "suspected_effect",
        "missing_for",
    ]
    label: str
    evidence_ids: list[str] = Field(default_factory=list)


class CausalGraph(BaseModel):
    nodes: list[CausalNode] = Field(default_factory=list)
    edges: list[CausalEdge] = Field(default_factory=list)
    note: str = "Links are constructed strictly from recorded diagnosis and trace outputs."


class TimelineEvent(BaseModel):
    event_id: str
    sequence: int
    lane: EventLane
    event_type: str
    summary: str
    detail: str = ""
    observed_at: str | None = None
    time_display: str = "time unavailable"
    timezone: str | None = None
    clock_source: str = "recorded_sequence"
    severity: Literal["info", "warn", "error", "critical", "success"] = "info"
    component_ids: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    call_ids: list[int] = Field(default_factory=list)
    claim_ids: list[str] = Field(default_factory=list)
    hypothesis_ids: list[str] = Field(default_factory=list)
    stage: str | None = None


class ImpactView(BaseModel):
    measured: list[str] = Field(default_factory=list)
    potential_downstream: list[str] = Field(default_factory=list)
    unaffected_verified: list[str] = Field(default_factory=list)
    unknowns: list[str] = Field(default_factory=list)
    business_impact: str | None = None
    sla_status: str = "unknown"
    severity_status: str | None = None
    evidence_call_ids: list[int] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    business_value_note: str = (
        "Financial loss, affected customer counts, and operational savings are not inferred "
        "from pipeline metrics without authoritative business source data."
    )


class BudgetView(BaseModel):
    mode: str = "unknown"
    tool_mode: str | None = None
    execution_kind: Literal["recorded_replay", "live_stream"] = "recorded_replay"
    tool_calls_used: int | None = None
    tool_calls_limit: int | None = None
    tool_calls_remaining: int | None = None
    seconds_elapsed: float | None = None
    seconds_limit: float | None = None
    tokens_reported: int | None = None
    tokens_limit: int | None = None
    usage_reported: bool | None = None
    hosted_requests: int | None = None
    hosted_responses_validated: int | None = None
    model_directed_reads: int | None = None
    provider_fallback: bool | None = None
    fallback_reason: str | None = None
    stopped_reason: str | None = None
    termination_status: str = "unknown"


class GroundingView(BaseModel):
    confirmed: bool | None = None
    admissible: bool | None = None
    reason: str | None = None
    outcome_call_ids: list[int] = Field(default_factory=list)
    outcome_evidence_ids: list[str] = Field(default_factory=list)


class VerifierView(BaseModel):
    claims_checked: int | None = None
    dropped: int | None = None
    note: str = (
        "A valid citation confirms that the quoted observation exists in retrieved evidence; "
        "it does not automatically prove causal sufficiency."
    )


class ReviewContext(BaseModel):
    has_package: bool = False
    revision: int | None = None
    approval_state: str | None = None
    proposal_action_type: str | None = None
    proposal_actionable: bool | None = None
    seal_sha256: str | None = None
    available_revisions: list[int] = Field(default_factory=list)
    loops: list[dict[str, Any]] = Field(default_factory=list)


class DiagnosisSummary(BaseModel):
    incident_id: str
    status: str
    is_real_incident: bool | None = None
    failure_domain: str
    severity: str
    first_affected_component: str
    symptom: str
    root_cause: str
    causal_chain: list[str] = Field(default_factory=list)
    missing_evidence: list[str] = Field(default_factory=list)
    confidence_level: str | None = None
    confidence_score: float | None = None
    confidence_breakdown: dict[str, Any] = Field(default_factory=dict)
    confidence_semantics: str = (
        "Recorded heuristic confidence from HOLMES; not a calibrated real-world probability."
    )


class InvestigationView(BaseModel):
    schema_version: str = SCHEMA_VERSION
    case_id: str
    run_id: str
    title: str
    execution_mode: Literal["recorded_replay", "live_stream"] = "recorded_replay"
    execution_label: str = "Recorded Investigation Replay"
    status: str
    diagnosis: DiagnosisSummary
    alerts: list[AlertItem] = Field(default_factory=list)
    alert_groups: list[AlertGroupSummary] = Field(default_factory=list)
    pipeline: PipelineGraph = Field(default_factory=PipelineGraph)
    events: list[TimelineEvent] = Field(default_factory=list)
    evidence: list[EvidenceItem] = Field(default_factory=list)
    claims: list[ClaimItem] = Field(default_factory=list)
    hypotheses: list[HypothesisItem] = Field(default_factory=list)
    causal_graph: CausalGraph = Field(default_factory=CausalGraph)
    impact: ImpactView = Field(default_factory=ImpactView)
    budget: BudgetView = Field(default_factory=BudgetView)
    grounding: GroundingView = Field(default_factory=GroundingView)
    verifier: VerifierView = Field(default_factory=VerifierView)
    review: ReviewContext = Field(default_factory=ReviewContext)
    playbooks_used: list[str] = Field(default_factory=list)
    security_flags: list[dict[str, Any]] = Field(default_factory=list)
    missing_fields: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    original_diagnosis_fields: dict[str, Any] = Field(default_factory=dict)


class CaseSummary(BaseModel):
    case_id: str
    run_id: str
    title: str
    status: str
    failure_domain: str
    severity: str
    first_affected_component: str
    alert_count: int = 0
    evidence_count: int = 0
    available_revisions: list[int] = Field(default_factory=list)
    has_package: bool = False
    mode: str = "unknown"
    source_kind: str = "authorized_local_trace"


class EvidenceDetailPage(BaseModel):
    case_id: str
    run_id: str
    total: int
    offset: int
    limit: int
    category_counts: dict[str, int] = Field(default_factory=dict)
    items: list[EvidenceItem] = Field(default_factory=list)


class IncidentFingerprint(BaseModel):
    algorithm_version: str = "fp-v1.0"
    signature: str
    features: dict[str, Any] = Field(default_factory=dict)


class MemoryMatchExplanation(BaseModel):
    feature: str
    weight: float
    matched_value: str
    reason: str


class IncidentMemoryRecord(BaseModel):
    memory_id: str
    case_id: str
    run_id: str
    title: str
    status: str
    failure_domain: str
    severity: str
    first_affected_component: str
    symptom: str
    root_cause_summary: str
    evidence_categories: list[str] = Field(default_factory=list)
    playbooks_used: list[str] = Field(default_factory=list)
    proposal_action_type: str | None = None
    review_state: str | None = None
    recorded_outcome: str = "outcome_not_recorded"
    outcome_verified: bool = False
    fingerprint: IncidentFingerprint
    similarity_score: float | None = None
    match_explanations: list[MemoryMatchExplanation] = Field(default_factory=list)
    provenance: str = "authorized_case_summary"
    caveat: str = (
        "Similarity is a candidate lead based on normalized features, not proof of an "
        "identical root cause. Past remedies are never assumed successful without a recorded outcome."
    )


class PlaybookSummary(BaseModel):
    playbook_id: str
    name: str
    kind: Literal["diagnostic", "remediation"] = "diagnostic"
    failure_class: str
    description: str
    first_evidence_to_gather: list[str] = Field(default_factory=list)
    typical_hypotheses: list[dict[str, Any]] = Field(default_factory=list)
    error_signature_count: int = 0
    clue_count: int = 0
    allowed_tools: list[str] = Field(default_factory=list)
    provenance: str
    limitations: str = (
        "Read-only reference view. Playbooks cannot be executed or edited through the UI."
    )
    raw_fields: dict[str, Any] = Field(default_factory=dict)


class FieldChange(BaseModel):
    field: str
    before: Any = None
    after: Any = None
    changed: bool = False


class RevisionComparison(BaseModel):
    case_id: str
    run_id: str
    base_revision: int
    target_revision: int
    available_revisions: list[int] = Field(default_factory=list)
    diagnosis_changes: list[FieldChange] = Field(default_factory=list)
    unchanged_findings: list[FieldChange] = Field(default_factory=list)
    evidence_added: list[dict[str, Any]] = Field(default_factory=list)
    evidence_removed: list[dict[str, Any]] = Field(default_factory=list)
    evidence_unchanged_count: int = 0
    review_questions: list[dict[str, Any]] = Field(default_factory=list)
    approval_state_change: FieldChange | None = None
    note: str = (
        "Original revision artifacts remain immutable. A new revision does not imply a fix was applied."
    )
