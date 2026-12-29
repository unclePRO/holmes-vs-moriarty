"""Attacks: MORIARTY breaks a copy of a made-up shop, and it becomes a normal incident in this app.

The case, the run, the results and the decision are the same ones every other page uses. Only MORIARTY's sealed answer
is extra. It stays in attack.json, outside the evidence, and is sent to the browser only after HOLMES has finished.
"""
from __future__ import annotations

from pathlib import Path
import shutil
import threading
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from agent.approval import ApprovalError
from faults.base import get_catalog_fault, list_catalog_faults
from platform_api.core import false_clues
from platform_api.core.errors import PlatformError, not_found
from platform_api.core.files import read_json, write_json
from platform_api.core.models import RunSummary
from platform_api.core.platform import Platform, PlatformDep
from platform_api.core.store import ACTIVE
from showcase.engine import GROUPS, MAX_NOTE, Room, RoomError
from showcase.words import MORIARTY

router = APIRouter(prefix="/api", tags=["attack"])
_making = threading.Lock()


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NewAttack(_Request):
    choice: str = Field(max_length=20)
    note: str = Field(default="", max_length=MAX_NOTE)
    fault: str = Field(default="", max_length=60)  # One exact problem from the list. It wins over `choice`.
    clues: bool = False


class Decision(_Request):
    decision: Literal["approve", "reject", "send_back"]
    reviewer: str = Field(max_length=120)
    question: str = Field(max_length=40)
    seen: str = Field(max_length=64)


def _room(platform: Platform) -> Room:
    """The healthy shop. Made on first use, so the app starts fast."""
    with _making:
        if platform.shop is None:
            root = platform.settings.data / "shop"
            shutil.rmtree(root, ignore_errors=True)
            platform.shop = Room(root)
        return platform.shop


def _file(platform: Platform, case_id: str) -> Path:
    return platform.store.folder(case_id) / "attack.json"


def _saved(platform: Platform, case_id: str) -> dict:
    data = read_json(_file(platform, case_id))
    if not isinstance(data, dict) or "seal" not in data:  # An attack from the other Lab tabs has its own page.
        raise not_found("attack")
    return data


def _load(platform: Platform, case_id: str, run: RunSummary) -> Room:
    """Point the showcase engine at this case, so both use the same evidence, results and wording."""
    room, saved, files = _room(platform), _saved(platform, case_id), platform.store.files(case_id, run.run_id)
    seconds = platform.store.seconds(files.manifest) or 0.0
    room.cases[case_id] = {"bundle": files.bundle, "out": files.out, "done": True, "answer": saved["answer"], "accepted": saved["accepted"],
                           "note": saved["note"], "seconds": seconds, "unchanged": files.json("integrity")["unchanged"]}
    return room


def _latest(platform: Platform, case_id: str) -> RunSummary | None:
    return platform.store.case(case_id).latest_run


@router.get("/attack")
def menu(platform: PlatformDep) -> dict:
    kinds: dict[str, list] = {}
    for name in list_catalog_faults():
        kinds.setdefault(GROUPS[get_catalog_fault(name).DOMAIN], []).append({"id": name, "title": MORIARTY[name]})
    return {**_room(platform).start(), "kinds": [{"name": kind, "problems": kinds[kind]} for kind in sorted(kinds)], "clues": false_clues.COUNT}


@router.post("/attack", status_code=201)
def attack(body: NewAttack, platform: PlatformDep) -> dict:
    room = _room(platform)
    if body.fault and body.fault not in list_catalog_faults():
        raise PlatformError(422, "attack_refused", "Choose a problem from the list.")
    try:
        made = room.break_it(body.choice, body.note, fault=body.fault)
    except RoomError as error:
        raise PlatformError(422, "attack_refused", str(error)) from None
    broken = room.cases.pop(made["id"])
    if body.clues:
        false_clues.plant(broken["bundle"], room.healthy)
    platform.catalog.lab.mkdir(parents=True, exist_ok=True)
    bundle = platform.catalog.lab / f"attack-{made['id']}"
    shutil.move(broken["bundle"], bundle)
    case = platform.store.create(platform.catalog.get(platform.catalog.register(bundle)), None, attack=True)
    write_json(_file(platform, case.case_id), {"answer": broken["answer"], "accepted": broken["accepted"], "note": broken["note"], "seal": made["seal"], "clues": body.clues, "opened": False})
    platform.jobs.start(case.case_id, 2, "offline")
    return state(case.case_id, platform)


@router.get("/cases/{case_id}/attack")
def state(case_id: str, platform: PlatformDep) -> dict:
    """Everything the attack page shows. `answer` stays null until somebody opens it."""
    saved, run = _saved(platform, case_id), _latest(platform, case_id)
    case = platform.store.case(case_id)
    done = run is not None and run.state == "completed"
    room = _load(platform, case_id, run) if done else _room(platform)
    return {"case_id": case_id, "seal": saved["seal"], "clues": false_clues.COUNT if saved.get("clues") else 0, "report": room._report(platform.catalog.path(case.bundle_id)), "questions": room.start()["questions"],
            "run_state": run.state if run else None, "error": run.error.message if run and run.error else None,
            "view": room._view(room.cases[case_id]) if done else None, "answer": room.reveal(case_id) if done and saved["opened"] else None}


@router.post("/cases/{case_id}/attack/decide")
def decide(case_id: str, body: Decision, platform: PlatformDep) -> dict:
    run = _latest(platform, case_id)
    if run is None or run.state in ACTIVE:
        raise PlatformError(409, "run_not_finished", "HOLMES has not finished this run.")
    with platform.store.lock(run.run_id):
        room = _load(platform, case_id, run)
        try:
            room.decide(case_id, body.decision, body.reviewer, "", body.question, body.seen)
        except (RoomError, ApprovalError) as error:
            raise PlatformError(409, "decision_refused", str(error)) from None
    return state(case_id, platform)


@router.post("/cases/{case_id}/attack/open")
def open_answer(case_id: str, platform: PlatformDep) -> dict:
    run = _latest(platform, case_id)
    if run is None or run.state != "completed":
        raise PlatformError(409, "answer_locked", "The answer stays locked until HOLMES has finished.")
    with platform.store.lock(case_id):
        write_json(_file(platform, case_id), {**_saved(platform, case_id), "opened": True})
    return state(case_id, platform)
