"""Unified Role C InvestigationService façade.

Consumed by:
- ``platform_api/routers/investigation.py`` (FastAPI APIRouter for Member A)
- ``platform_api/dev_server.py`` (zero-dependency standalone dev server)
- Role C automated tests
"""
from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any

from platform_api.services.investigation.adapter import build_investigation_view
from platform_api.services.investigation.case_store import LocalDevCaseStore
from platform_api.services.investigation.memory import IncidentMemoryStore, view_to_memory_record
from platform_api.services.investigation.models import (
    CaseSummary,
    EvidenceDetailPage,
    IncidentMemoryRecord,
    InvestigationView,
    PlaybookSummary,
    RevisionComparison,
)
from platform_api.services.investigation.playbooks import list_playbooks
from platform_api.services.investigation.revision_diff import compare_revisions


class InvestigationService:
    """Orchestrates normalized investigation views, memory search, playbooks, and revision diffs."""

    def __init__(
        self,
        case_store: Any | None = None,
        memory_store: IncidentMemoryStore | None = None,
        trace_roots: list[Path] | None = None,
    ) -> None:
        self.case_store = case_store or LocalDevCaseStore(roots=trace_roots)
        self.memory_store = memory_store or IncidentMemoryStore()
        self._views: dict[tuple[str, str], InvestigationView] = {}
        self._indexed = False

    def _ensure_indexed(self) -> None:
        if self._indexed:
            return
        for case_id, run_id in self.case_store.list_keys():
            view = self.get_investigation(case_id, run_id)
            if view is not None:
                self.memory_store.upsert(view_to_memory_record(view))
        self._indexed = True

    def list_cases(self) -> list[CaseSummary]:
        summaries: list[CaseSummary] = []
        for case_id, run_id in self.case_store.list_keys():
            view = self.get_investigation(case_id, run_id)
            if view is None:
                continue
            summaries.append(
                CaseSummary(
                    case_id=view.case_id,
                    run_id=view.run_id,
                    title=view.title,
                    status=view.status,
                    failure_domain=view.diagnosis.failure_domain,
                    severity=view.diagnosis.severity,
                    first_affected_component=view.diagnosis.first_affected_component,
                    alert_count=len(view.alerts),
                    evidence_count=len(view.evidence),
                    available_revisions=list(view.review.available_revisions),
                    has_package=view.review.has_package,
                    mode=view.budget.mode,
                )
            )
        return summaries

    def get_investigation(self, case_id: str, run_id: str) -> InvestigationView | None:
        key = (case_id, run_id)
        if key in self._views:
            return self._views[key]
        loaded = self.case_store.load_run(case_id, run_id)
        if loaded is None:
            return None
        view = build_investigation_view(
            case_id=loaded.case_id,
            run_id=loaded.run_id,
            diagnosis=loaded.diagnosis,
            trace=loaded.trace,
            package=loaded.package,
            available_revisions=loaded.available_revisions,
            manifest=loaded.manifest,
            title=loaded.title,
        )
        self._views[key] = view
        return view

    def get_evidence_page(
        self,
        case_id: str,
        run_id: str,
        *,
        category: str | None = None,
        q: str | None = None,
        component: str | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> EvidenceDetailPage | None:
        view = self.get_investigation(case_id, run_id)
        if view is None:
            return None
        cat_counts = dict(Counter(e.category for e in view.evidence))
        filtered = view.evidence
        if category and category != "all":
            filtered = [e for e in filtered if e.category == category]
        if component:
            filtered = [e for e in filtered if component in e.component_ids]
        if q:
            ql = q.lower()
            filtered = [
                e for e in filtered
                if ql in e.locator.lower() or ql in e.tool.lower() or ql in e.output_masked.lower()
            ]
        safe_offset = max(0, offset)
        safe_limit = max(1, min(limit, 200))
        return EvidenceDetailPage(
            case_id=case_id,
            run_id=run_id,
            total=len(filtered),
            offset=safe_offset,
            limit=safe_limit,
            category_counts=cat_counts,
            items=filtered[safe_offset : safe_offset + safe_limit],
        )

    def search_memory(
        self,
        *,
        q: str | None = None,
        domain: str | None = None,
        status: str | None = None,
        similar_to_case_id: str | None = None,
        similar_to_run_id: str | None = None,
        limit: int = 50,
    ) -> list[IncidentMemoryRecord]:
        self._ensure_indexed()
        return self.memory_store.search(
            q=q,
            domain=domain,
            status=status,
            similar_to_case_id=similar_to_case_id,
            similar_to_run_id=similar_to_run_id,
            limit=limit,
        )

    def get_memory_record(self, memory_id: str) -> IncidentMemoryRecord | None:
        self._ensure_indexed()
        return self.memory_store.get(memory_id)

    def list_playbooks(self, include_remediation: bool = True) -> list[PlaybookSummary]:
        return list_playbooks(include_remediation=include_remediation)

    def compare_revisions(
        self,
        case_id: str,
        run_id: str,
        *,
        base_revision: int | None = None,
        target_revision: int | None = None,
    ) -> RevisionComparison | None:
        loaded = self.case_store.load_run(case_id, run_id)
        if loaded is None:
            return None
        revs = loaded.available_revisions
        if len(revs) < 2:
            if base_revision is None or target_revision is None:
                return None
        b_rev = base_revision if base_revision is not None else revs[0]
        t_rev = target_revision if target_revision is not None else revs[-1]
        b_pkg, b_trc = self.case_store.load_revision(case_id, run_id, b_rev)
        t_pkg, t_trc = self.case_store.load_revision(case_id, run_id, t_rev)
        if b_pkg is None and t_pkg is None:
            return None
        return compare_revisions(
            case_id=case_id,
            run_id=run_id,
            base_revision=b_rev,
            target_revision=t_rev,
            base_package=b_pkg,
            target_package=t_pkg,
            base_trace=b_trc,
            target_trace=t_trc,
            available_revisions=revs,
        )
