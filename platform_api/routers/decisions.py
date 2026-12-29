"""Records what a person decides about any finished run. agent.approval does every check, and nothing is ever applied."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from agent.approval import ApprovalError
from agent.approval.decisions import QUESTIONS
from agent.approval.review import Case
from platform_api.core.errors import PlatformError
from platform_api.core.models import RunSummary
from platform_api.core.platform import PlatformDep

router = APIRouter(prefix="/api", tags=["decisions"])


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["approve", "reject", "send_back"]
    reviewer: str = Field(max_length=120)
    comment: str = Field(default="", max_length=2000)
    question: str = Field(default=QUESTIONS[-1], max_length=40)
    seen: str = Field(max_length=64)  # The seal of the version that was on screen.


@router.post("/cases/{case_id}/runs/{run_id}/decision")
def decide(case_id: str, run_id: str, body: Decision, platform: PlatformDep) -> RunSummary:
    with platform.store.lock(run_id):
        files = platform.store.files(case_id, run_id)
        files.json("package")  # A plain error for a run that looked only for the cause.
        try:
            Case(files.out, files.bundle).record(body.decision, body.reviewer, body.comment, body.question, body.seen)
        except ApprovalError as error:
            raise PlatformError(409, "decision_refused", str(error)) from None
        return platform.store.summary(files.manifest)
