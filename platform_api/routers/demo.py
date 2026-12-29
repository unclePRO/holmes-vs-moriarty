"""The short demo: break a made-up sales report, watch HOLMES, decide. It uses the showcase engine on its own copies."""
from __future__ import annotations

from functools import wraps
import shutil
import threading
from typing import Literal

from fastapi import APIRouter, Response
from pydantic import BaseModel, ConfigDict, Field

from agent.approval import ApprovalError
from platform_api.core.errors import PlatformError
from platform_api.core.platform import Platform, PlatformDep
from platform_api.routers.exports import REPORT_POLICY
from showcase.engine import MAX_NOTE, Room, RoomError

router = APIRouter(prefix="/api/demo", tags=["demo"])
_making = threading.Lock()


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Break(_Request):
    choice: str = Field(max_length=20)
    note: str = Field(default="", max_length=MAX_NOTE)


class Decide(_Request):
    decision: Literal["approve", "reject", "send_back"]
    reviewer: str = Field(max_length=120)
    question: str = Field(max_length=40)
    seen: str = Field(max_length=64)


def _room(platform: Platform) -> Room:
    """Made on first use, so the app starts fast. Copies from the last start are thrown away."""
    with _making:
        if platform.demo is None:
            root = platform.settings.data / "demo"
            shutil.rmtree(root, ignore_errors=True)
            platform.demo = Room(root)
        return platform.demo


def _plainly(route):
    @wraps(route)
    def wrapper(*args, **kwargs):
        try:
            return route(*args, **kwargs)
        except (RoomError, ApprovalError) as error:
            raise PlatformError(409, "demo_refused", str(error)) from None
    return wrapper


@router.get("")
@_plainly
def start(platform: PlatformDep) -> dict:
    return _room(platform).start()


@router.post("/break", status_code=201)
@_plainly
def break_it(body: Break, platform: PlatformDep) -> dict:
    return _room(platform).break_it(body.choice, body.note)


@router.post("/{case_id}/investigate")
@_plainly
def investigate(case_id: str, platform: PlatformDep) -> dict:
    return _room(platform).investigate(case_id)


@router.post("/{case_id}/decide")
@_plainly
def decide(case_id: str, body: Decide, platform: PlatformDep) -> dict:
    return _room(platform).decide(case_id, body.decision, body.reviewer, "", body.question, body.seen)


@router.post("/{case_id}/reveal")
@_plainly
def reveal(case_id: str, platform: PlatformDep) -> dict:
    return _room(platform).reveal(case_id)


@router.get("/{case_id}/report")
@_plainly
def report(case_id: str, platform: PlatformDep) -> Response:
    return Response(_room(platform).report(case_id), media_type="text/html", headers={"Content-Security-Policy": REPORT_POLICY})
