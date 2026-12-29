"""Which bundles may be opened, and what evidence they hold.

The browser only ever sees an ID. Folder names stay on the server because practice folders are named after their answer.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import threading

from agent.safety.masking import mask_text
from agent.tools import BundleAdapter
from agent.tools.base import ToolError
from platform_api.core.config import Settings
from platform_api.core.errors import PlatformError, not_found
from platform_api.core.files import read_json, write_json
from platform_api.core.models import Alert, BundleSummary, EvidenceCategory, Readiness

# id, label, folders or files, required to start, what it is for
CATEGORIES = [
    ("alerts", "Alerts", ["incident.json"], True, "What was reported"),
    ("logs", "Logs", ["logs"], False, "What each step wrote while it ran"),
    ("runs", "Run history", ["runs"], False, "Earlier runs to compare with"),
    ("config", "Settings", ["config"], False, "How the pipeline is set up"),
    ("data", "Data and tables", ["data", "tables"], False, "Delivered files, table copies and the agreed columns"),
    ("lineage", "System map", ["lineage.json"], False, "What depends on what"),
    ("metrics", "Measurements", ["metrics"], False, "Row counts and durations"),
    ("changes", "Code and changes", ["repo", "changes"], False, "What was changed recently"),
    ("past_incidents", "Past incidents", ["past_incidents"], False, "Similar problems from before"),
]
LIMIT = 2000


class Catalog:
    def __init__(self, settings: Settings) -> None:
        self.settings, self._lock = settings, threading.Lock()
        self._file = settings.data / "catalog.json"
        self.lab = settings.data / "lab"  # Where the MORIARTY lab writes its bundles.

    # ---------------------------------------------------------------- finding bundles

    def _roots(self) -> list[tuple[Path, str]]:
        return [(self.settings.practice, "synthetic"), (self.lab, "synthetic"), *((root, "authorized_local") for root in self.settings.local_roots)]

    @staticmethod
    def _id(path: Path) -> str:
        return "bdl_" + hashlib.sha256(str(path).encode()).hexdigest()[:12]

    def _known(self) -> dict[str, tuple[Path, str]]:
        found = {}
        for root, kind in self._roots():
            if not root.is_dir():
                continue
            if root == self.lab:
                folders = [root / name for name in read_json(self._file) or []]  # Lab bundles appear only once registered.
            else:
                folders = [root] if (root / "incident.json").is_file() else sorted(root.iterdir())
            for folder in folders:
                if not folder.is_symlink() and (folder / "incident.json").is_file():
                    found[self._id(folder.resolve())] = (folder.resolve(), kind)
        return found

    def register(self, folder: Path) -> str:
        """For the MORIARTY lab: make a finished synthetic bundle available. It must be inside `catalog.lab`."""
        path = Path(folder).resolve(strict=True)
        if path.parent != self.lab.resolve() or not (path / "incident.json").is_file():
            raise PlatformError(400, "bundle_not_allowed", "This bundle is not in the lab folder.")
        with self._lock:
            names = read_json(self._file) or []
            if path.name not in names:
                write_json(self._file, [*names, path.name])
        return self._id(path)

    def path(self, bundle_id: str) -> Path:
        return self._get(bundle_id)[0]

    def _get(self, bundle_id: str) -> tuple[Path, str]:
        known = self._known()
        if bundle_id not in known:
            raise not_found("bundle")
        return known[bundle_id]

    # ---------------------------------------------------------------- describing them

    @staticmethod
    def _alerts(path: Path) -> list[Alert]:
        try:
            data = BundleAdapter(path).json("incident.json")
        except ToolError:
            return []
        rows = data if isinstance(data, list) else data.get("alerts", [data]) if isinstance(data, dict) else []
        good = [row for row in rows if isinstance(row, dict) and all(isinstance(row.get(key), str) for key in ("alert_id", "time", "signal"))]
        return [Alert(alert_id=mask_text(row["alert_id"]), time=mask_text(row["time"]), signal=mask_text(row["signal"]),
                      source=mask_text(row["source"]) if isinstance(row.get("source"), str) else None) for row in good]

    def _summary(self, bundle_id: str, path: Path, kind: str) -> BundleSummary:
        alerts = self._alerts(path)
        name = alerts[0].signal if alerts else "Bundle without a readable alert"
        return BundleSummary(bundle_id=bundle_id, display_name=name[:120], source_kind=kind, alerts=alerts)

    def list(self) -> list[BundleSummary]:
        """Incidents to pick from. Attacks are left out, because each one already is a case."""
        return [self._summary(bundle_id, path, kind) for bundle_id, (path, kind) in self._known().items() if not (path.parent == self.lab.resolve() and path.name.startswith("attack-"))]

    def get(self, bundle_id: str) -> BundleSummary:
        return self._summary(bundle_id, *self._get(bundle_id))

    def readiness(self, bundle_id: str) -> Readiness:
        """What is there and readable. This says nothing about whether it is enough to find the cause."""
        path = self.path(bundle_id)
        rows = [self._category(path, *item) for item in CATEGORIES]
        alerts = rows[0]
        if alerts.state != "missing" and not self._alerts(path):
            rows[0] = alerts = alerts.model_copy(update={"state": "partial", "detail": "The alert file is there but has no usable alert."})
        gaps = [row.label.lower() for row in rows if row.state != "present"]
        can_run = alerts.state == "present"
        note = ("HOLMES needs at least one readable alert to start." if not can_run
                else f"HOLMES can start. Gaps: {', '.join(gaps)}. It may answer that it is not sure." if gaps
                else "Every kind of evidence is present. That does not guarantee an answer.")
        return Readiness(bundle_id=bundle_id, can_run=can_run, note=note, categories=rows)

    @staticmethod
    def _category(root: Path, name, label, places, required, purpose) -> EvidenceCategory:
        files, bad = 0, 0
        for place in places:
            target = root / place
            if target.is_symlink():
                bad += 1
                continue
            for item in [target] if target.is_file() else sorted(target.rglob("*")) if target.is_dir() else []:
                if ".git" in item.relative_to(root).parts or item.is_dir():
                    continue
                if files >= LIMIT:
                    break
                files += 1
                bad += not Catalog._readable(root, item, empty_ok=name == "changes")  # Empty code files are normal.
        there = [place for place in places if (root / place).exists()]
        if not files:
            return EvidenceCategory(id=name, label=label, state="missing", files=0, detail=f"{purpose}. Nothing was provided.", required=required)
        if bad or len(there) < len(places):
            why = f"{bad} of {files} files could not be read" if bad else f"The {' and '.join(place for place in places if place not in there)} part is missing"
            return EvidenceCategory(id=name, label=label, state="partial", files=files, detail=f"{purpose}. {why}.", required=required)
        return EvidenceCategory(id=name, label=label, state="present", files=files, detail=f"{purpose}.", required=required)

    @staticmethod
    def _readable(root: Path, item: Path, empty_ok: bool = False) -> bool:
        try:
            if item.is_symlink() or not item.resolve(strict=True).is_relative_to(root) or not (empty_ok or item.stat().st_size):
                return False
            if item.suffix == ".json" and item.stat().st_size < 5_000_000:
                json.loads(item.read_text(encoding="utf-8"))
            return True
        except (OSError, ValueError):
            return False
