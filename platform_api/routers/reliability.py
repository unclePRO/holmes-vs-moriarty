"""FastAPI router for Diagnostic Reliability, Mode Comparisons, Safety, Analytics & Failure Learning.

Auto-loaded by ``platform_api.app`` because this module exports ``router``.
"""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Query
from fastapi.responses import Response

from platform_api.core.platform import Platform, PlatformDep
from platform_api.routers.moriarty import _store
from platform_api.services.moriarty.models import (
    EvaluationMode,
    EvaluationSplit,
    FailureAnalysisRecord,
    ModeComparisonResponse,
    PerformanceAnalyticsResponse,
    SafetyOverviewResponse,
    ScorecardDetail,
    ScorecardSummary,
)
from platform_api.services.moriarty.reliability import (
    build_mode_comparison,
    build_performance_analytics,
    build_safety_overview,
    export_scorecard_payload,
    get_scorecard_detail,
    list_scorecards,
)

router = APIRouter(prefix="/api/reliability", tags=["reliability"])


@router.get("/scorecards")
def scorecards(
    platform: PlatformDep,
    split: EvaluationSplit | None = None,
    mode: EvaluationMode | None = None,
    candidate: str | None = Query(default=None, max_length=64),
) -> list[ScorecardSummary]:
    return list_scorecards(_store(platform), split=split, mode=mode, candidate=candidate)


@router.get("/scorecards/{scorecard_id}")
def scorecard_detail(scorecard_id: str, platform: PlatformDep) -> ScorecardDetail:
    return get_scorecard_detail(_store(platform), scorecard_id)


@router.get("/scorecards/{scorecard_id}/export")
def scorecard_export(
    scorecard_id: str,
    platform: PlatformDep,
    fmt: Literal["json", "csv"] = Query(default="json", alias="format"),
) -> Response:
    body, media_type, filename = export_scorecard_payload(_store(platform), scorecard_id, fmt)
    return Response(content=body, media_type=media_type, headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.get("/comparisons/modes")
def mode_comparison(platform: PlatformDep) -> ModeComparisonResponse:
    return build_mode_comparison(_store(platform), hosted_model_allowed=platform.settings.allow_hosted)


@router.get("/performance")
def performance(platform: PlatformDep) -> PerformanceAnalyticsResponse:
    return build_performance_analytics(_store(platform))


@router.get("/safety")
def safety(platform: PlatformDep) -> SafetyOverviewResponse:
    return build_safety_overview(_store(platform))


@router.get("/failures")
def failure_analyses(platform: PlatformDep) -> list[FailureAnalysisRecord]:
    store = _store(platform)
    items: list[FailureAnalysisRecord] = []
    for ev in store.list_evaluations():
        fa = ev.get("failure_analysis")
        if isinstance(fa, dict):
            items.append(FailureAnalysisRecord(**{**fa, "label": (ev.get("expected") or {}).get("scenario_title")}))
    return items
