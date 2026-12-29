from __future__ import annotations

from fastapi import APIRouter

from platform_api.core.models import JobStatus, RunManifest
from platform_api.core.platform import PlatformDep

router = APIRouter(prefix="/api/jobs", tags=["jobs"])


def job_status(run: RunManifest) -> JobStatus:
    return JobStatus(**run.model_dump(include=set(JobStatus.model_fields)))


@router.get("/{job_id}")
def get_job(job_id: str, platform: PlatformDep) -> JobStatus:
    return job_status(platform.store.job(job_id))


@router.post("/{job_id}/cancel")
def cancel_job(job_id: str, platform: PlatformDep) -> JobStatus:
    return job_status(platform.jobs.cancel(job_id))
