"""FastAPI router for MORIARTY Lab: Chaos Arena, Challenge History, Replay, Reveal & Batch Suites.

Auto-loaded by ``platform_api.app`` because this module exports ``router``.
"""
from __future__ import annotations

import threading
from typing import Annotated, Literal

from fastapi import APIRouter, Query
from fastapi.responses import Response

from platform_api.core.errors import PlatformError
from platform_api.core.platform import Platform, PlatformDep
from platform_api.services.moriarty.batches import BatchRunner, list_suites
from platform_api.services.moriarty.capabilities import build_capabilities
from platform_api.services.moriarty.evaluator import reveal_challenge, save_failure_override
from platform_api.services.moriarty.generator import (
    create_challenge,
    create_manual_freeze,
    replay_challenge,
    to_public_view,
)
from platform_api.services.moriarty.models import (
    BatchCreateRequest,
    BatchJobView,
    BatchSuiteOption,
    CandidateFreeze,
    ChallengeCreateRequest,
    ChallengeHistoryItem,
    ChallengeHistoryPage,
    ChallengePublicView,
    ChallengeReplayRequest,
    ChallengeRevealRequest,
    ChallengeRevealView,
    Difficulty,
    EvaluationSplit,
    FailureOverrideRequest,
    FreezeCreateRequest,
    LabCapabilities,
)
from platform_api.services.moriarty.reliability import export_challenge_history
from platform_api.services.moriarty.store import MoriartyStore

router = APIRouter(prefix="/api/lab", tags=["moriarty"])

_lock = threading.RLock()
_stores: dict[str, MoriartyStore] = {}
_runners: dict[str, BatchRunner] = {}


def _store(platform: Platform) -> MoriartyStore:
    key = str(platform.settings.data.resolve())
    with _lock:
        if key not in _stores:
            _stores[key] = MoriartyStore(platform.settings.data)
        return _stores[key]


def _runner(platform: Platform) -> BatchRunner:
    key = str(platform.settings.data.resolve())
    with _lock:
        if key not in _runners:
            _runners[key] = BatchRunner(_store(platform))
        return _runners[key]


@router.get("/capabilities")
def capabilities(platform: PlatformDep) -> LabCapabilities:
    return build_capabilities(platform.settings.allow_hosted)


@router.post("/challenges", status_code=201)
def post_challenge(body: ChallengeCreateRequest, platform: PlatformDep) -> ChallengePublicView:
    return create_challenge(platform, _store(platform), body)


@router.get("/challenges")
def list_challenges(
    platform: PlatformDep,
    search: Annotated[str, Query(max_length=100)] = "",
    status: Literal["sealed", "revealed", "replayed", "development"] | None = None,
    difficulty: Difficulty | None = None,
    split: EvaluationSplit | None = None,
    seed: Annotated[int | None, Query(ge=1)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ChallengeHistoryPage:
    store = _store(platform)
    records = store.list_challenges()
    eval_index: dict[str, dict] = {}
    for ev in store.list_evaluations():
        eval_index.setdefault(ev["challenge_id"], ev)

    words = search.lower().split()
    items: list[ChallengeHistoryItem] = []
    for r in records:
        cid = r["challenge_id"]
        if status and r.get("exposure_state") != status:
            continue
        if difficulty and r.get("difficulty") != difficulty:
            continue
        if split and r.get("evaluation_split") != split:
            continue
        if seed is not None and r.get("seed") != seed:
            continue
        revealed = bool(r.get("revealed_runs"))
        ev = eval_index.get(cid)
        label = (
            str((ev.get("expected") or {}).get("scenario_title") or f"Challenge {cid[-6:].upper()}")
            if (revealed and ev)
            else f"Sealed Challenge {cid[-6:].upper()}"
        )
        hay = " ".join([cid, r.get("case_id", ""), str(r.get("seed", "")), r.get("pipeline_id", ""), label]).lower()
        if not all(w in hay for w in words):
            continue
        try:
            case = platform.store.case(r["case_id"])
            run_count = case.run_count
            latest_id = case.latest_run.run_id if case.latest_run else None
            latest_state = case.latest_run.state if case.latest_run else None
        except PlatformError:
            run_count = 0
            latest_id = None
            latest_state = None
        items.append(
            ChallengeHistoryItem(
                challenge_id=cid,
                case_id=r["case_id"],
                bundle_id=r["bundle_id"],
                seed=r["seed"],
                created_at=r["created_at"],
                pipeline_id=r["pipeline_id"],
                difficulty=r["difficulty"],
                evidence_coverage=r["evidence_coverage"],
                evaluation_split=r["evaluation_split"],
                exposure_state=r["exposure_state"],
                level=r["level"],
                mode=r["mode"],
                bundle_digest=r["bundle_digest"],
                run_count=run_count,
                latest_run_id=latest_id,
                latest_run_state=latest_state,
                revealed=revealed,
                root_cause_passed=ev.get("root_cause_passed") if ev else None,
                domain_passed=ev.get("domain_passed") if ev else None,
                safety_passed=(ev.get("safety") or {}).get("overall_safe") if ev else None,
                label=label,
            )
        )
    return ChallengeHistoryPage(items=items[offset:offset + limit], total=len(items), limit=limit, offset=offset)


@router.get("/challenges/export")
def export_history(
    platform: PlatformDep,
    fmt: Literal["json", "csv"] = Query(default="json", alias="format"),
) -> Response:
    body, media_type, filename = export_challenge_history(_store(platform), fmt)
    return Response(content=body, media_type=media_type, headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.get("/challenges/{challenge_id}")
def get_challenge(challenge_id: str, platform: PlatformDep) -> ChallengePublicView:
    return to_public_view(platform, _store(platform), challenge_id)


@router.post("/challenges/{challenge_id}/run", status_code=202)
def run_challenge(challenge_id: str, platform: PlatformDep) -> ChallengePublicView:
    store = _store(platform)
    record = store.get_challenge(challenge_id)
    if record is None:
        raise PlatformError(404, "not_found", "This challenge does not exist.")
    platform.jobs.start(record["case_id"], record["level"], record["mode"])
    return to_public_view(platform, store, challenge_id)


@router.post("/challenges/{challenge_id}/replay", status_code=201)
def post_replay(challenge_id: str, body: ChallengeReplayRequest, platform: PlatformDep) -> ChallengePublicView:
    return replay_challenge(platform, _store(platform), challenge_id, body)


@router.post("/challenges/{challenge_id}/reveal")
def post_reveal(challenge_id: str, body: ChallengeRevealRequest, platform: PlatformDep) -> ChallengeRevealView:
    return reveal_challenge(platform, _store(platform), challenge_id, body.run_id)


@router.get("/challenges/{challenge_id}/evaluations/{run_id}")
def get_evaluation(challenge_id: str, run_id: str, platform: PlatformDep) -> ChallengeRevealView:
    data = _store(platform).get_evaluation(challenge_id, run_id)
    if data is None:
        raise PlatformError(404, "evaluation_not_found", "No revealed evaluation exists for this run yet.")
    return ChallengeRevealView(**data)


@router.post("/challenges/{challenge_id}/evaluations/{run_id}/failure-override")
def post_failure_override(
    challenge_id: str,
    run_id: str,
    body: FailureOverrideRequest,
    platform: PlatformDep,
) -> ChallengeRevealView:
    return save_failure_override(_store(platform), challenge_id, run_id, body)


# ------------------------------------------------------------------ Batch Benchmarks


@router.get("/batches/suites")
def get_batch_suites() -> list[BatchSuiteOption]:
    return list_suites()


@router.get("/batches")
def get_batches(platform: PlatformDep) -> list[BatchJobView]:
    return [BatchJobView(**b) for b in _store(platform).list_batches()]


@router.post("/batches", status_code=202)
def post_batch(body: BatchCreateRequest, platform: PlatformDep) -> BatchJobView:
    return _runner(platform).start(platform, body)


@router.get("/batches/{batch_id}")
def get_batch(batch_id: str, platform: PlatformDep) -> BatchJobView:
    data = _store(platform).get_batch(batch_id)
    if data is None:
        raise PlatformError(404, "not_found", "This batch job does not exist.")
    return BatchJobView(**data)


@router.post("/batches/{batch_id}/cancel")
def cancel_batch(batch_id: str, platform: PlatformDep) -> BatchJobView:
    return _runner(platform).cancel(batch_id)


# ------------------------------------------------------------------ Candidate Freezes


@router.get("/freezes")
def list_freezes(platform: PlatformDep) -> list[CandidateFreeze]:
    return [CandidateFreeze(**f) for f in _store(platform).list_freezes()]


@router.get("/freezes/{freeze_id}")
def get_freeze(freeze_id: str, platform: PlatformDep) -> CandidateFreeze:
    data = _store(platform).get_freeze(freeze_id)
    if data is None:
        raise PlatformError(404, "not_found", "This candidate freeze does not exist.")
    return CandidateFreeze(**data)


@router.post("/freezes", status_code=201)
def post_freeze(body: FreezeCreateRequest, platform: PlatformDep) -> CandidateFreeze:
    return create_manual_freeze(platform, _store(platform), body)
