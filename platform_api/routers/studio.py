"""Mounts the routes of routers/investigation.py on this app's own cases: the map, the timeline, the evidence, version compare and memory."""
from __future__ import annotations

from fastapi import APIRouter

from platform_api.core.investigations import Investigations
from platform_api.core.store import CaseStore
from platform_api.routers.investigation import create_investigation_router

OURS = {"/api/health", "/api/cases"}  # routers/cases.py already answers these.


def connect(store: CaseStore) -> APIRouter:
    router = create_investigation_router(Investigations(store))
    router.routes[:] = [route for route in router.routes if route.path not in OURS]
    return router
