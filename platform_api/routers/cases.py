from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Query

from platform_api.core.models import AppInfo, BundleSummary, CaseDetail, CasePage, CaseSummary, JobStatus, NewCase, NewRun, Overview, Readiness, RunSummary
from platform_api.core.overview import is_high, is_waiting, overview
from platform_api.core.platform import PlatformDep
from platform_api.routers.jobs import job_status
from showcase.engine import GROUPS

router = APIRouter(prefix="/api", tags=["cases"])
VIEWS = {"attacks": lambda case: case.attack, "in_progress": lambda case: case.active_run_id is not None, "high_severity": is_high, "waiting_review": is_waiting,
         "diagnosed": lambda case: bool(case.latest_run and case.latest_run.diagnosis_status == "diagnosed"),
         "inconclusive": lambda case: bool(case.latest_run and case.latest_run.diagnosis_status == "inconclusive"),
         "no_action": lambda case: bool(case.latest_run and case.latest_run.diagnosis_status == "false_alarm"),
         "failed": lambda case: bool(case.latest_run and case.latest_run.state == "failed"), "not_started": lambda case: case.latest_run is None}


@router.get("/app")
def app_info(platform: PlatformDep) -> AppInfo:
    return AppInfo(hosted_model_allowed=platform.settings.allow_hosted, code_revision=platform.jobs.revision, features=platform.features)


@router.get("/overview")
def get_overview(platform: PlatformDep) -> Overview:
    return overview(platform.store.cases())


@router.get("/bundles")
def bundles(platform: PlatformDep) -> list[BundleSummary]:
    return platform.catalog.list()


@router.get("/bundles/{bundle_id}/readiness")
def readiness(bundle_id: str, platform: PlatformDep) -> Readiness:
    return platform.catalog.readiness(bundle_id)


@router.post("/cases", status_code=201)
def create_case(body: NewCase, platform: PlatformDep) -> CaseDetail:
    return platform.store.create(platform.catalog.get(body.bundle_id), body.display_name)


@router.get("/cases")
def list_cases(platform: PlatformDep, view: Literal["attacks", "in_progress", "high_severity", "waiting_review", "diagnosed", "inconclusive", "no_action", "failed", "not_started"] | None = None,
               search: Annotated[str, Query(max_length=100)] = "", kind: Annotated[str, Query(max_length=40)] = "", limit: Annotated[int, Query(ge=1, le=200)] = 50, offset: Annotated[int, Query(ge=0)] = 0) -> CasePage:
    words = search.lower().replace("_", " ").split()

    def matches(case) -> bool:
        run = case.latest_run
        text = " ".join([case.display_name, case.case_id, *(alert.signal for alert in case.alerts), *filter(None, (run.first_affected_component, run.root_cause, run.plain_cause, GROUPS.get(run.failure_domain) if run.diagnosis_status == "diagnosed" else None) if run else ())])
        text = text.lower().replace("_", " ")
        return all(word in text for word in words) and (view is None or VIEWS[view](case)) and (not kind or bool(run and run.diagnosis_status == "diagnosed" and run.failure_domain == kind))

    found = [case for case in platform.store.cases() if matches(case)]
    items = [CaseSummary(**case.model_dump(exclude={"runs"})) for case in found[offset:offset + limit]]
    return CasePage(items=items, total=len(found), limit=limit, offset=offset)


@router.get("/cases/{case_id}")
def get_case(case_id: str, platform: PlatformDep) -> CaseDetail:
    return platform.store.case(case_id)


@router.post("/cases/{case_id}/runs", status_code=202)
def start_run(case_id: str, body: NewRun, platform: PlatformDep) -> JobStatus:
    return job_status(platform.jobs.start(case_id, body.level, body.mode))


@router.get("/cases/{case_id}/runs/{run_id}")
def get_run(case_id: str, run_id: str, platform: PlatformDep) -> RunSummary:
    return platform.store.summary(platform.store.manifest(case_id, run_id))
