"""The shared data format. web/src/shared/api/types.ts mirrors this file, and a test compares the two.

Three different facts stay separate: the job (did HOLMES finish?), the diagnosis (what did it find?) and the
approval (what did a person decide?). Approved never means applied, and a finished job does not mean a right answer.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

SCHEMA_VERSION = "1"
JobState = Literal["queued", "running", "completed", "failed", "cancelled"]
DiagnosisStatus = Literal["diagnosed", "inconclusive", "false_alarm"]
ApprovalState = Literal["proposed", "approved", "rejected", "needs_investigation", "not_applicable"]
Verdict = Literal["right", "half", "wrong"]
Severity = Literal["none", "low", "medium", "high", "critical"]
SourceKind = Literal["synthetic", "authorized_local"]
Mode = Literal["offline", "gemini"]
ArtifactKind = Literal["diagnosis", "trace", "proposal", "package", "report", "l1_report", "integrity", "manifest"]
EvidenceState = Literal["present", "partial", "missing"]


class Alert(BaseModel):
    alert_id: str
    time: str
    signal: str
    source: str | None = None


class BundleSummary(BaseModel):
    bundle_id: str
    display_name: str
    source_kind: SourceKind
    alerts: list[Alert]


class EvidenceCategory(BaseModel):
    id: str
    label: str
    state: EvidenceState
    files: int
    detail: str
    required: bool


class Readiness(BaseModel):
    schema_version: str = SCHEMA_VERSION
    bundle_id: str
    can_run: bool
    note: str
    categories: list[EvidenceCategory]


class RunError(BaseModel):
    category: Literal["timeout", "runner_failed", "invalid_output", "evidence_changed", "interrupted"]
    message: str


class RunManifest(BaseModel):
    schema_version: str = SCHEMA_VERSION
    run_id: str
    job_id: str
    case_id: str
    level: Literal[1, 2]
    mode: Mode
    state: JobState
    synthetic: bool
    created_at: str
    started_at: str | None = None
    finished_at: str | None = None
    code_revision: str | None = None
    bundle_digest: str | None = None
    exit_code: int | None = None
    model_requests: int | None = None
    error: RunError | None = None
    artifacts: list[ArtifactKind] = []


class RunSummary(RunManifest):
    """A manifest plus what its artifacts say right now. Null means unknown, never zero or fine."""
    diagnosis_status: DiagnosisStatus | None = None
    severity: Severity | None = None
    failure_domain: str | None = None
    first_affected_component: str | None = None
    symptom: str | None = None
    root_cause: str | None = None
    plain_cause: str | None = None
    plain_next: str | None = None
    affected_components: list[str] = []
    approval_state: ApprovalState | None = None
    revision: int | None = None
    decided_at: str | None = None


class CaseSummary(BaseModel):
    schema_version: str = SCHEMA_VERSION
    case_id: str
    bundle_id: str
    display_name: str
    source_kind: SourceKind
    created_at: str
    alerts: list[Alert]
    attack: bool = False  # MORIARTY broke this one on purpose, from the Attack page.
    challenge_id: str | None = None  # Made on the "Custom attack" or "Many at once" tab. Its details are in the Lab.
    checked: Verdict | None = None  # Was HOLMES right? Only for an attack whose answer somebody has opened.
    run_count: int = 0
    active_run_id: str | None = None
    latest_run: RunSummary | None = None


class CaseDetail(CaseSummary):
    runs: list[RunSummary] = []


class CasePage(BaseModel):
    items: list[CaseSummary]
    total: int
    limit: int
    offset: int


class JobStatus(BaseModel):
    job_id: str
    case_id: str
    run_id: str
    state: JobState
    created_at: str
    started_at: str | None = None
    finished_at: str | None = None
    error: RunError | None = None


class Activity(BaseModel):
    time: str
    kind: Literal["case_created", "run_started", "run_finished", "run_failed", "run_cancelled", "decision"]
    case_id: str
    case_name: str
    run_id: str | None = None
    text: str


class Counts(BaseModel):
    cases: int
    in_progress: int
    high_severity: int
    waiting_review: int
    inconclusive: int
    no_action: int
    attacks: int = 0  # MORIARTY against HOLMES. Right and missed count only answers that somebody has opened.
    attacks_right: int = 0
    attacks_missed: int = 0  # Wrong or only half right. "Not sure" is neither.


class Overview(BaseModel):
    schema_version: str = SCHEMA_VERSION
    counts: Counts
    attention: list[CaseSummary]
    activity: list[Activity]


class AppInfo(BaseModel):
    schema_version: str = SCHEMA_VERSION
    hosted_model_allowed: bool
    code_revision: str | None
    features: list[str]


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NewCase(_Request):
    bundle_id: str = Field(max_length=64)
    display_name: str | None = Field(default=None, max_length=120)


class NewRun(_Request):
    mode: Mode = "offline"
    level: Literal[1, 2] = 2
