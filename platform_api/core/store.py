"""Saved cases and runs.

runtime/platform/cases/<case_id>/case.json
runtime/platform/cases/<case_id>/runs/<run_id>/run.json     the manifest, written only by the platform
runtime/platform/cases/<case_id>/runs/<run_id>/out/         what agent.level2 wrote, and later decisions
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
import json
from pathlib import Path
import threading

from pydantic import ValidationError

from platform_api.core.catalog import Catalog
from platform_api.core.errors import PlatformError, not_found
from platform_api.core.files import is_id, new_id, now, read_json, write_json
from platform_api.core.models import ApprovalState, BundleSummary, CaseDetail, CaseSummary, DiagnosisStatus, RunManifest, RunSummary, Severity, Verdict
from platform_api.core.plain import plain_cause, plain_next

FILES = {"diagnosis": "diagnosis.json", "trace": "trace.json", "proposal": "proposal.json", "package": "package.json",
         "report": "report.html", "l1_report": "l1_report.html", "integrity": "integrity.json"}
ACTIVE = {"queued", "running"}


@dataclass(frozen=True)
class RunFiles:
    """What a feature needs to read or decide on one run. `bundle` is read-only evidence."""
    manifest: RunManifest
    out: Path
    bundle: Path

    def json(self, kind: str):
        """A parsed artifact such as "trace" or "package"."""
        data = read_json(self.out / FILES[kind])
        if data is None:
            raise PlatformError(409, "artifact_unavailable", "This run did not produce that result.")
        return data


def verdict(attack: object, run_id: str, status: str | None, kind: str | None, place: str | None) -> Verdict | None:
    """Was HOLMES right about an attack? The sealed answer counts only after a person has opened it."""
    if not isinstance(attack, dict) or not attack.get("opened"):
        return None
    if isinstance(attack.get("verdicts"), dict):  # Scored by the Lab, run by run.
        return attack["verdicts"].get(run_id)
    if status in {None, "inconclusive"}:
        return None
    try:
        answer = json.loads(attack["answer"])
        if (kind, status) != (answer["type"], answer["result"]):
            return "wrong"
        return "right" if place in {answer["starts_at"], *attack["accepted"]} else "half"
    except (KeyError, TypeError, ValueError):
        return None  # A damaged record must not hide the incident.


def _one_of(allowed, value):
    return value if value in allowed.__args__ else None


def _text(value) -> str | None:
    return value if isinstance(value, str) and value else None


class CaseStore:
    def __init__(self, root: Path, catalog: Catalog) -> None:
        self.root, self.catalog = root / "cases", catalog
        self._guard, self._locks = threading.Lock(), defaultdict(threading.RLock)
        self.root.mkdir(parents=True, exist_ok=True)

    def lock(self, key: str):
        """Hold this while changing one case or run, for example while a decision is saved."""
        with self._guard:
            return self._locks[key]

    # ---------------------------------------------------------------- cases

    def create(self, bundle: BundleSummary, name: str | None, *, attack: bool = False, challenge_id: str | None = None) -> CaseDetail:
        case_id = new_id("case")
        label = " ".join((name or "").split()) or bundle.display_name
        write_json(self.root / case_id / "case.json", {"case_id": case_id, "bundle_id": bundle.bundle_id, "display_name": label, "source_kind": bundle.source_kind,
                                                       "created_at": now(), "attack": attack, "challenge_id": challenge_id, "alerts": [alert.model_dump() for alert in bundle.alerts]})
        return self.case(case_id)

    def folder(self, case_id: str) -> Path:
        folder = self.root / case_id if is_id(case_id, "case") else None
        if folder is None or not (folder / "case.json").is_file():
            raise not_found("case")
        return folder

    def case(self, case_id: str) -> CaseDetail:
        data = read_json(self.folder(case_id) / "case.json")
        if data is None:
            raise not_found("case")
        runs = self.runs(case_id)
        active = next((run.run_id for run in runs if run.state in ACTIVE), None)
        last = runs[0] if runs else None
        checked = verdict(self.attack(case_id), last.run_id, last.diagnosis_status, last.failure_domain, last.first_affected_component) if last and data.get("attack") else None
        return CaseDetail(**data, run_count=len(runs), active_run_id=active, latest_run=last, runs=runs, checked=checked)

    def attack(self, case_id: str) -> object:
        return read_json(self.folder(case_id) / "attack.json")

    def cases(self) -> list[CaseDetail]:
        found = []
        for folder in self.root.iterdir():
            try:
                found.append(self.case(folder.name))
            except (PlatformError, ValidationError, TypeError):
                continue  # One damaged record must not hide the others.
        return sorted(found, key=lambda case: (case.created_at, case.case_id), reverse=True)

    # ---------------------------------------------------------------- runs

    def new_run(self, case_id: str, **facts) -> RunManifest:
        with self.lock(case_id):
            if self.case(case_id).active_run_id:
                raise PlatformError(409, "run_in_progress", "HOLMES is already working on this case.")
            run = RunManifest(run_id=new_id("run"), job_id=new_id("job"), case_id=case_id, state="queued", created_at=now(), **facts)
            self.save(run)
            return run

    def save(self, run: RunManifest) -> None:
        write_json(self.folder(run.case_id) / "runs" / run.run_id / "run.json", run.model_dump())

    def manifest(self, case_id: str, run_id: str) -> RunManifest:
        data = read_json(self.folder(case_id) / "runs" / run_id / "run.json") if is_id(run_id, "run") else None
        if data is None:
            raise not_found("run")
        return RunManifest(**data)

    def out(self, run: RunManifest) -> Path:
        return self.folder(run.case_id) / "runs" / run.run_id / "out"

    def files(self, case_id: str, run_id: str) -> RunFiles:
        """For feature routes: the finished run, its results and its read-only bundle."""
        run = self.manifest(case_id, run_id)
        if run.state != "completed":
            raise PlatformError(409, "run_not_finished", "HOLMES has not finished this run.")
        case = read_json(self.folder(case_id) / "case.json")
        return RunFiles(run, self.out(run), self.catalog.path(case["bundle_id"]))

    def runs(self, case_id: str) -> list[RunSummary]:
        folder = self.folder(case_id) / "runs"
        found = []
        for item in folder.iterdir() if folder.is_dir() else []:
            try:
                found.append(self.summary(self.manifest(case_id, item.name)))
            except (PlatformError, ValidationError):
                continue
        return sorted(found, key=lambda run: (run.created_at, run.run_id), reverse=True)

    def summary(self, run: RunManifest) -> RunSummary:
        facts: dict = {}
        if run.state == "completed":
            out = self.out(run)
            package = read_json(out / FILES["package"])
            package = package if isinstance(package, dict) else {}
            diagnosis = package.get("diagnosis") or read_json(out / FILES["diagnosis"])  # A later revision lives in the package.
            if isinstance(diagnosis, dict):
                affected = (diagnosis.get("impact") or {}).get("affected") or []
                proposal = package.get("proposal") if isinstance(package.get("proposal"), dict) else None
                facts = {"plain_cause": plain_cause(diagnosis), "plain_next": plain_next(diagnosis, proposal), "diagnosis_status": _one_of(DiagnosisStatus, diagnosis.get("status")), "severity": _one_of(Severity, diagnosis.get("severity")),
                         "affected_components": [item for item in affected if isinstance(item, str)],
                         **{key: _text(diagnosis.get(key)) for key in ("failure_domain", "first_affected_component", "symptom", "root_cause")}}
            approval = package.get("approval") or {}
            decisions = approval.get("decisions") or []
            facts |= {"approval_state": _one_of(ApprovalState, approval.get("state")), "revision": package.get("revision"),
                      "decided_at": _text(decisions[-1].get("time")) if decisions else None}
        return RunSummary(**run.model_dump(), **facts)

    @staticmethod
    def seconds(run: RunManifest) -> float | None:
        if not run.started_at or not run.finished_at:
            return None
        return (datetime.fromisoformat(run.finished_at) - datetime.fromisoformat(run.started_at)).total_seconds()

    def job(self, job_id: str) -> RunManifest:
        if is_id(job_id, "job"):
            for path in self.root.glob("*/runs/*/run.json"):
                data = read_json(path)
                if data and data.get("job_id") == job_id:
                    return RunManifest(**data)
        raise not_found("job")

    def interrupted(self) -> list[RunManifest]:
        """Runs that were active when the server stopped."""
        return [RunManifest(**run.model_dump(include=set(RunManifest.model_fields))) for case in self.cases() for run in case.runs if run.state in ACTIVE]
