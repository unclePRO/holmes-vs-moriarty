"""Connects the investigation engine in platform_api/services/investigation to the saved cases of this app.

The engine stays as it is. It gets a store that reads our runs, and a view is built again as soon as a decision changes its run.
"""
from __future__ import annotations

import json
import re
import sys
import threading
from typing import Literal

from platform_api.core.errors import PlatformError
from platform_api.core.files import read_json
from platform_api.core.models import ApprovalState
from platform_api.core.store import FILES, CaseStore
from platform_api.services.investigation.case_store import LoadedRunArtifacts
from platform_api.services.investigation.memory import view_to_memory_record
from platform_api.services.investigation.models import IncidentMemoryRecord
from platform_api.services.investigation.service import InvestigationService
from showcase.engine import GROUPS


class Remembered(IncidentMemoryRecord):
    """The engine's record, with the words and facts the rest of the app shows."""
    plain_cause: str | None = None
    looked_at: str | None = None  # When HOLMES finished.
    attack: bool = False
    approval_state: ApprovalState | None = None
    checked: Literal["right", "wrong"] | None = None  # Only for an attack whose answer somebody has opened.


def _checked(attack: dict | None, diagnosis: dict) -> str | None:
    """Was HOLMES right? The sealed answer is used only after a person has opened it."""
    if not isinstance(attack, dict) or not attack.get("opened"):
        return None
    answer = json.loads(attack["answer"])
    right = (diagnosis["failure_domain"], diagnosis["status"]) == (answer["type"], answer["result"]) and diagnosis["first_affected_component"] in {answer["starts_at"], *attack["accepted"]}
    return "right" if right else None if diagnosis["status"] == "inconclusive" else "wrong"


class SavedCases:
    """The methods the engine asks for, answered from the CaseStore."""

    def __init__(self, store: CaseStore) -> None:
        self.store = store

    def list_keys(self) -> list[tuple[str, str]]:
        """The newest finished run of every case, so running a case twice does not look like two incidents."""
        newest = ((case.case_id, next((run.run_id for run in case.runs if run.state == "completed"), None)) for case in self.store.cases())
        return [(case_id, run_id) for case_id, run_id in newest if run_id]

    def files(self, case_id: str, run_id: str):
        try:
            return self.store.files(case_id, run_id)
        except PlatformError:
            return None

    def version(self, case_id: str, run_id: str) -> tuple | None:
        """Changes whenever a decision or another look changes the results."""
        files = self.files(case_id, run_id)
        paths = [files.out / FILES[kind] for kind in ("diagnosis", "trace", "package")] if files else []
        return tuple(path.stat().st_mtime_ns if path.is_file() else 0 for path in paths) or None

    def load_run(self, case_id: str, run_id: str) -> LoadedRunArtifacts | None:
        files = self.files(case_id, run_id)
        if files is None:
            return None
        package, trace = read_json(files.out / FILES["package"]), read_json(files.out / FILES["trace"])
        diagnosis = (package or {}).get("diagnosis") or read_json(files.out / FILES["diagnosis"])  # The newest version lives in the package.
        if not isinstance(diagnosis, dict):
            return None
        kept = sorted(int(found[1]) for path in files.out.iterdir() if (found := re.fullmatch(r"package-r(\d+)\.json", path.name)))
        if package:
            package = {**package, "decisions": (package.get("approval") or {}).get("decisions") or []}  # Where the engine looks for them.
        return LoadedRunArtifacts(case_id=case_id, run_id=run_id, title=self.store.case(case_id).display_name, diagnosis=diagnosis, trace=trace, package=package,
                                  manifest=files.manifest.model_dump(), available_revisions=kept or ([int(package.get("revision") or 1)] if package else []))

    def load_revision(self, case_id: str, run_id: str, revision: int) -> tuple[dict | None, dict | None]:
        files = self.files(case_id, run_id)
        return tuple(read_json(files.out / f"{kind}-r{int(revision)}.json") if files else None for kind in ("package", "trace"))  # type: ignore[return-value]


class Investigations(InvestigationService):
    def __init__(self, store: CaseStore) -> None:
        super().__init__(case_store=SavedCases(store))
        self._lock, self._versions, self._known = threading.RLock(), {}, {}

    def get_investigation(self, case_id: str, run_id: str):
        with self._lock:
            key, version = (case_id, run_id), self.case_store.version(case_id, run_id)
            if version is None:
                return None
            if self._versions.get(key) != version:
                self._views.pop(key, None)
            view = super().get_investigation(case_id, run_id)
            self._versions[key] = version
            return view

    def _ensure_indexed(self) -> None:
        keys = self.case_store.list_keys()
        for case_id, run_id in keys:
            try:
                view = self.get_investigation(case_id, run_id)
            except Exception as error:  # noqa: BLE001 - one damaged run must not hide all the others
                print(f"memory: {case_id} was skipped: {type(error).__name__}", file=sys.stderr)
                view = None
            mark = (run_id, self._versions.get((case_id, run_id))) if view else None
            if mark != self._known.get(case_id):
                self.memory_store._conn.execute("DELETE FROM incident_memory WHERE case_id = ?", (case_id,))  # An older run of this case.
                if view:
                    self.memory_store.upsert(view_to_memory_record(view))
                self._known[case_id] = mark

    def _with_words(self, record: IncidentMemoryRecord) -> Remembered:
        store = self.case_store.store
        case, run = store.case(record.case_id), store.summary(store.manifest(record.case_id, record.run_id))
        facts = {"failure_domain": record.failure_domain, "status": record.status, "first_affected_component": record.first_affected_component}
        return Remembered(**record.model_dump(), plain_cause=run.plain_cause, looked_at=run.finished_at, attack=case.attack,
                          approval_state=run.approval_state, checked=_checked(read_json(store.folder(record.case_id) / "attack.json"), facts))

    def search_memory(self, *, q: str | None = None, limit: int = 50, **wanted) -> list[Remembered]:
        """The engine finds and explains similar incidents. Typed words also match the plain wording on screen, and all of them have to match."""
        with self._lock:
            found = [self._with_words(record) for record in super().search_memory(limit=200, **wanted)]
        terms = (q or "").lower().replace("_", " ").split()
        def text(item: Remembered) -> str:
            parts = (item.title, item.plain_cause, item.symptom, item.root_cause_summary, item.failure_domain, GROUPS.get(item.failure_domain), item.first_affected_component)
            return " ".join(part for part in parts if part).lower().replace("_", " ")
        found = [item for item in found if all(term in text(item) for term in terms)] if terms else found
        if not wanted.get("similar_to_case_id"):
            found.sort(key=lambda item: item.looked_at or "", reverse=True)
        return found[:limit]

    def get_memory_record(self, memory_id: str) -> Remembered | None:
        with self._lock:
            record = super().get_memory_record(memory_id)
            return self._with_words(record) if record else None
