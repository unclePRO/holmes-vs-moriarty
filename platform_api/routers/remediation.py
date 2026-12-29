from __future__ import annotations

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from agent.approval import ApprovalError
from agent.approval.decisions import QUESTIONS
from agent.approval.review import Case
from platform_api.core.errors import PlatformError
from platform_api.core.platform import PlatformDep
from platform_api.services.remediation import remediation_view
from platform_api.services.remediation.simulator import ALLOWED_CHECKS, MAX_REQUEST_BYTES, simulate

router = APIRouter(prefix="/api", tags=["remediation"])


class ReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["approve", "reject", "send_back"] | None = None
    decision: Literal["approve", "reject", "send_back"] | None = None
    reviewer: str = Field(min_length=1, max_length=120)
    reason: str = Field(default="", max_length=2000)
    comment: str = Field(default="", max_length=2000)
    question: Literal["recent_changes", "config", "data", "dependency", "other"] = "other"
    seen: str = Field(min_length=1, max_length=64)
    revision: int | None = Field(default=None, ge=1)


class SimulateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    proposal_id: str | None = Field(default=None, max_length=128)
    revision: int | None = Field(default=None, ge=1)
    check_categories: list[Literal["package_integrity", "patch_applicability", "static_semantics", "synthetic_fixture"]] = Field(default_factory=list, max_length=4)


@router.get("/cases/{case_id}/runs/{run_id}/remediation")
def get_remediation(case_id: str, run_id: str, platform: PlatformDep) -> dict:
    files = platform.store.files(case_id, run_id)
    return remediation_view(files)


@router.post("/cases/{case_id}/runs/{run_id}/review")
def review(case_id: str, run_id: str, body: ReviewRequest, platform: PlatformDep) -> dict:
    action = body.action or body.decision
    if action is None:
        raise PlatformError(422, "invalid_request", "Check these values: action.")
    if len((body.reason + body.comment).encode("utf-8")) > MAX_REQUEST_BYTES:
        raise PlatformError(413, "request_too_large", "The review text is too large.")
    with platform.store.lock(run_id):
        files = platform.store.files(case_id, run_id)
        package = files.json("package")
        if body.revision is not None and body.revision != package.get("revision"):
            raise PlatformError(409, "stale_revision", "The proposal revision changed. Reload the latest review.")
        try:
            message = Case(files.out, files.bundle).record(
                action, body.reviewer, body.comment or body.reason,
                body.question if action == "send_back" else QUESTIONS[-1], body.seen)
        except ApprovalError as error:
            raise PlatformError(409, "decision_refused", str(error)) from None
        return {"message": message, "run": platform.store.summary(files.manifest), "revision": files.json("package").get("revision")}


@router.post("/cases/{case_id}/runs/{run_id}/simulate")
def get_simulation(case_id: str, run_id: str, body: SimulateRequest, platform: PlatformDep) -> dict:
    if body.revision is not None:
        package = platform.store.files(case_id, run_id).json("package")
        if body.revision != package.get("revision"):
            raise PlatformError(409, "stale_revision", "The proposal revision changed. Reload the latest proposal.")
    with platform.store.lock(run_id):
        files = platform.store.files(case_id, run_id)
        package = files.json("package")
        if body.proposal_id and body.proposal_id != package.get("package_id"):
            raise PlatformError(409, "stale_revision", "The proposal identifier changed.")
        try:
            return simulate(files, body.check_categories or None)
        except ValueError as error:
            raise PlatformError(422, "invalid_request", str(error)) from None


@router.get("/cases/{case_id}/runs/{run_id}/revisions")
def revisions(case_id: str, run_id: str, platform: PlatformDep) -> dict:
    files = platform.store.files(case_id, run_id)
    view = remediation_view(files)
    return {"schema_version": "1", "current_revision": view["revision"], "revisions": view["revision_links"],
            "applied": False}


@router.get("/cases/{case_id}/runs/{run_id}/revisions/compare-fix")  # revisions/compare is in investigation.py and compares the answers.
def compare_revisions(case_id: str, run_id: str, base: int, target: int, platform: PlatformDep) -> dict:
    import json
    files = platform.store.files(case_id, run_id)
    if base < 1 or target < 1:
        raise PlatformError(422, "invalid_request", "Revision numbers must be positive.")

    def package(revision: int):
        path = files.out / f"package-r{revision}.json"
        if not path.is_file():
            if revision == (files.json("package").get("revision")):
                return files.json("package")
            raise PlatformError(404, "revision_not_found", "That revision is not available.")
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
            return value if isinstance(value, dict) else None
        except (OSError, json.JSONDecodeError):
            raise PlatformError(409, "revision_unavailable", "That revision could not be read.") from None

    before, after = package(base), package(target)
    if before is None or after is None:
        raise PlatformError(409, "revision_unavailable", "Revision data is unavailable.")

    def fields(left, right):
        compared = {}
        for name in ("status", "failure_domain", "first_affected_component", "root_cause",
                     "confidence", "verifier"):
            old, new = left.get(name), right.get(name)
            if old != new:
                compared[name] = {"before": old, "after": new}
        return compared
    before_diagnosis, after_diagnosis = before.get("diagnosis") or {}, after.get("diagnosis") or {}
    before_proposal, after_proposal = before.get("proposal") or {}, after.get("proposal") or {}
    proposal_changes = {}
    for name in ("action_type", "summary", "target", "patch", "patch_applies", "prerequisites",
                 "fix_proof", "gate", "alternatives", "rollback"):
        old, new = before_proposal.get(name), after_proposal.get(name)
        if old != new:
            proposal_changes[name] = {"before": old, "after": new}
    before_evidence = before_proposal.get("evidence") or []
    after_evidence = after_proposal.get("evidence") or []
    before_decisions = (before.get("approval") or {}).get("decisions") or []
    after_decisions = (after.get("approval") or {}).get("decisions") or []
    return {
        "schema_version": "1",
        "case_id": case_id,
        "run_id": run_id,
        "base_revision": base,
        "target_revision": target,
        "diagnosis_changes": fields(before_diagnosis, after_diagnosis),
        "proposal_changes": proposal_changes,
        "evidence_added": [item for item in after_evidence if item not in before_evidence],
        "evidence_removed": [item for item in before_evidence if item not in after_evidence],
        "decision_states": {
            "before": (before.get("approval") or {}).get("state"),
            "after": (after.get("approval") or {}).get("state"),
        },
        "decisions_added": [item for item in after_decisions if item not in before_decisions],
        "applied": False,
    }
