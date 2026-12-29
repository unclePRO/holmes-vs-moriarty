"""FastAPI router for Role C Investigation Studio, Incident Memory & Playbooks.

INTEGRATION NOTE FOR MEMBER A:
Mount inside the shared FastAPI app with:
    from platform_api.routers.investigation import create_investigation_router
    app.include_router(create_investigation_router(service))

FastAPI is imported lazily inside ``create_investigation_router`` so unit tests
and the stdlib dev server work even before ``fastapi`` is added to the root env.
"""
from __future__ import annotations

from typing import Any

from platform_api.services.investigation.service import InvestigationService


def create_investigation_router(service: InvestigationService | None = None) -> Any:
    """Return a FastAPI ``APIRouter`` exposing Role C's read-only API endpoints."""
    from fastapi import APIRouter, HTTPException, Query

    svc = service or InvestigationService()
    router = APIRouter(prefix="/api", tags=["investigation"])

    @router.get("/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "module": "role_c_investigation_studio", "execution_mode": "recorded_replay"}

    @router.get("/cases")
    def list_cases() -> dict[str, Any]:
        return {"cases": [c.model_dump() for c in svc.list_cases()]}

    @router.get("/cases/{case_id}/runs/{run_id}/investigation")
    def get_investigation(case_id: str, run_id: str) -> dict[str, Any]:
        view = svc.get_investigation(case_id, run_id)
        if view is None:
            raise HTTPException(status_code=404, detail={"code": "CASE_NOT_FOUND", "message": "Investigation not found."})
        return view.model_dump()

    @router.get("/cases/{case_id}/runs/{run_id}/evidence")
    def get_evidence_page(
        case_id: str,
        run_id: str,
        category: str | None = Query(default=None),
        q: str | None = Query(default=None),
        component: str | None = Query(default=None),
        offset: int = Query(default=0, ge=0),
        limit: int = Query(default=50, ge=1, le=200),
    ) -> dict[str, Any]:
        page = svc.get_evidence_page(
            case_id,
            run_id,
            category=category,
            q=q,
            component=component,
            offset=offset,
            limit=limit,
        )
        if page is None:
            raise HTTPException(status_code=404, detail={"code": "CASE_NOT_FOUND", "message": "Investigation not found."})
        return page.model_dump()

    @router.get("/cases/{case_id}/runs/{run_id}/revisions/compare")
    def compare_revisions(
        case_id: str,
        run_id: str,
        base: int | None = Query(default=None, ge=1),
        target: int | None = Query(default=None, ge=1),
    ) -> dict[str, Any]:
        diff = svc.compare_revisions(case_id, run_id, base_revision=base, target_revision=target)
        if diff is None:
            raise HTTPException(
                status_code=404,
                detail={"code": "REVISIONS_NOT_FOUND", "message": "Comparable revisions are not available for this run."},
            )
        return diff.model_dump()

    @router.get("/memory/incidents")
    def search_memory(
        q: str | None = Query(default=None),
        domain: str | None = Query(default=None),
        status: str | None = Query(default=None),
        similar_to: str | None = Query(default=None),
        similar_run: str | None = Query(default=None),
        limit: int = Query(default=50, ge=1, le=200),
    ) -> dict[str, Any]:
        records = svc.search_memory(
            q=q,
            domain=domain,
            status=status,
            similar_to_case_id=similar_to,
            similar_to_run_id=similar_run,
            limit=limit,
        )
        return {"items": [r.model_dump() for r in records], "total": len(records)}

    @router.get("/memory/incidents/{memory_id}")
    def get_memory_record(memory_id: str) -> dict[str, Any]:
        rec = svc.get_memory_record(memory_id)
        if rec is None:
            raise HTTPException(status_code=404, detail={"code": "MEMORY_NOT_FOUND", "message": "Memory record not found."})
        return rec.model_dump()

    @router.get("/memory/playbooks")
    def get_playbooks(include_remediation: bool = Query(default=True)) -> dict[str, Any]:
        items = svc.list_playbooks(include_remediation=include_remediation)
        return {"items": [p.model_dump() for p in items], "total": len(items)}

    return router
