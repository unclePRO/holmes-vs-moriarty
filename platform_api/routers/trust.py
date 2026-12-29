from __future__ import annotations

from fastapi import APIRouter

from platform_api.core.platform import PlatformDep
from platform_api.services.remediation import trust_view

router = APIRouter(prefix="/api", tags=["trust"])


@router.get("/cases/{case_id}/runs/{run_id}/trust")
def get_trust(case_id: str, run_id: str, platform: PlatformDep) -> dict:
    return trust_view(platform.store.files(case_id, run_id))
