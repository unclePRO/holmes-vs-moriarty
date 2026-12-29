"""Temporary isolated local CaseStore for standalone Role C development & demo.

INTEGRATION NOTE FOR MEMBER A:
Replace ``LocalDevCaseStore`` with Member A's shared ``CaseStore`` implementing
the same three read-only methods:
- ``list_cases() -> list[CaseArtifactHandle]``
- ``load_run(case_id: str, run_id: str) -> LoadedRunArtifacts | None``
- ``load_revision(case_id: str, run_id: str, revision: int) -> tuple[dict | None, dict | None]``

Strictly read-only: never writes to bundles or trace directories, and never
reads MORIARTY benchmark answer keys or ground truth files.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
import re
from typing import Any

_ROOT = Path(__file__).resolve().parents[3]
_DEFAULT_TRACE_ROOT = _ROOT / "traces" / "samples"
_REV_RE = re.compile(r"^(?:package|trace)-r(\d+)\.json$")
_EXCLUDED_TRACE_NAMES = {"diagnosis.json", "proposal.json", "package.json", "integrity.json", "manifest.json"}


@dataclass
class LoadedRunArtifacts:
    case_id: str
    run_id: str
    title: str
    diagnosis: dict[str, Any]
    trace: dict[str, Any] | None = None
    package: dict[str, Any] | None = None
    manifest: dict[str, Any] | None = None
    available_revisions: list[int] = field(default_factory=list)


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _find_trace_file(folder: Path) -> Path | None:
    preferred = folder / "trace.json"
    if preferred.is_file():
        return preferred
    for path in sorted(folder.glob("*.json")):
        if path.name in _EXCLUDED_TRACE_NAMES or _REV_RE.match(path.name):
            continue
        return path
    return None


def _find_revisions(folder: Path) -> list[int]:
    revs: set[int] = set()
    for path in folder.iterdir():
        m = _REV_RE.match(path.name)
        if m:
            revs.add(int(m.group(1)))
    return sorted(revs)


def _human_title(case_id: str, diagnosis: dict[str, Any]) -> str:
    """Derive a readable incident title from the recorded diagnosis symptom."""
    symptom = str(diagnosis.get("symptom") or "").strip()
    if symptom:
        first_clause = symptom.split(";")[0].strip()
        # Humanize common snake_case pipeline identifiers inside the headline only.
        cleaned = re.sub(r"\b([a-z]+(?:_[a-z0-9]+)+)\b", lambda m: m.group(1).replace("_", " ").title(), first_clause)
        cleaned = cleaned.replace("Csv", "CSV").replace("Sql", "SQL").replace("Gcs", "GCS").replace("Gcp", "GCP").replace("Api", "API").replace("Sla", "SLA")
        if len(cleaned) > 76:
            cleaned = cleaned[:75].rstrip() + "…"
        return cleaned[0].upper() + cleaned[1:]
    return case_id.replace("__", " / ").replace("_", " ").replace("-", " ").title()


class LocalDevCaseStore:
    """Read-only directory scanner over authorized trace output folders."""

    def __init__(self, roots: list[Path] | None = None) -> None:
        self._roots = [p.resolve() for p in (roots or [_DEFAULT_TRACE_ROOT]) if p.exists()]
        self._index: dict[tuple[str, str], Path] = {}
        self.refresh()

    def refresh(self) -> None:
        self._index.clear()
        for root in self._roots:
            for diag_path in sorted(root.rglob("diagnosis.json")):
                # Never index ground truth or answer key folders
                parts_low = {p.lower() for p in diag_path.parts}
                if "ground_truth" in parts_low or "answer_keys" in parts_low:
                    continue
                folder = diag_path.parent
                rel = folder.relative_to(root)
                case_id = rel.as_posix().replace("/", "__") if str(rel) != "." else root.name
                run_id = "run-1"
                self._index[(case_id, run_id)] = folder

    def list_keys(self) -> list[tuple[str, str]]:
        return sorted(self._index.keys())

    def load_run(self, case_id: str, run_id: str = "run-1") -> LoadedRunArtifacts | None:
        folder = self._index.get((case_id, run_id))
        if folder is None or not folder.is_dir():
            return None
        diagnosis = _read_json(folder / "diagnosis.json")
        if diagnosis is None:
            return None
        trace_path = _find_trace_file(folder)
        trace = _read_json(trace_path) if trace_path else None
        package = _read_json(folder / "package.json")
        manifest = _read_json(folder / "manifest.json")
        revs = _find_revisions(folder)
        if package and not revs:
            revs = [int(package.get("revision") or 1)]
        title = _human_title(case_id, diagnosis)
        return LoadedRunArtifacts(
            case_id=case_id,
            run_id=run_id,
            title=title,
            diagnosis=diagnosis,
            trace=trace,
            package=package,
            manifest=manifest,
            available_revisions=revs,
        )

    def load_revision(self, case_id: str, run_id: str, revision: int) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        folder = self._index.get((case_id, run_id))
        if folder is None or not folder.is_dir():
            return None, None
        pkg = _read_json(folder / f"package-r{revision}.json")
        trc = _read_json(folder / f"trace-r{revision}.json")
        if pkg is None and revision == 1:
            pkg = _read_json(folder / "package.json")
        if trc is None and revision == 1:
            trace_path = _find_trace_file(folder)
            trc = _read_json(trace_path) if trace_path else None
        return pkg, trc
