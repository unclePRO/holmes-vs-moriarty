"""Persistent atomic JSON store for MORIARTY Lab and Reliability metadata.

Layout under ``runtime/platform/moriarty/``:
  challenges/<challenge_id>.json     Public-safe metadata ONLY (never contains sealed truth).
  sealed/<challenge_id>.json         Private evaluator manifest (outside bundles & case dirs).
  evaluations/<chg>__<run>.json      Scored evaluation outputs per challenge+run.
  overrides/<chg>__<run>.json        Human reviewer overrides for failure analysis.
  batches/<batch_id>.json            Batch benchmark job states and summaries.
  freezes/<freeze_id>.json           Candidate freeze records.
"""
from __future__ import annotations

from pathlib import Path
import re
import threading
from typing import Any

from platform_api.core.files import is_id, read_json, write_json


def _safe_pair(a: str, b: str) -> str | None:
    if is_id(a, "chg") and is_id(b, "run"):
        return f"{a}__{b}"
    return None


def _is_batch_id(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(r"bat_[0-9a-f]{12}", value) is not None


class MoriartyStore:
    def __init__(self, data_root: Path) -> None:
        self.root = data_root / "moriarty"
        self.challenges_dir = self.root / "challenges"
        self.sealed_dir = self.root / "sealed"
        self.evaluations_dir = self.root / "evaluations"
        self.overrides_dir = self.root / "overrides"
        self.batches_dir = self.root / "batches"
        self.freezes_dir = self.root / "freezes"
        self._lock = threading.RLock()
        for folder in (
            self.challenges_dir,
            self.sealed_dir,
            self.evaluations_dir,
            self.overrides_dir,
            self.batches_dir,
            self.freezes_dir,
        ):
            folder.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------ challenges

    def save_challenge(self, challenge_id: str, record: dict[str, Any]) -> None:
        if not is_id(challenge_id, "chg"):
            raise ValueError("Invalid challenge ID")
        with self._lock:
            write_json(self.challenges_dir / f"{challenge_id}.json", record)

    def get_challenge(self, challenge_id: str) -> dict[str, Any] | None:
        if not is_id(challenge_id, "chg"):
            return None
        return read_json(self.challenges_dir / f"{challenge_id}.json")

    def list_challenges(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for path in self.challenges_dir.glob("chg_*.json"):
            data = read_json(path)
            if isinstance(data, dict) and data.get("challenge_id"):
                rows.append(data)
        return sorted(rows, key=lambda r: (str(r.get("created_at", "")), str(r.get("challenge_id", ""))), reverse=True)

    # ------------------------------------------------------------------ sealed truth (PRIVATE)

    def save_sealed(self, challenge_id: str, manifest: dict[str, Any]) -> None:
        if not is_id(challenge_id, "chg"):
            raise ValueError("Invalid challenge ID")
        with self._lock:
            write_json(self.sealed_dir / f"{challenge_id}.json", manifest)

    def get_sealed(self, challenge_id: str) -> dict[str, Any] | None:
        if not is_id(challenge_id, "chg"):
            return None
        return read_json(self.sealed_dir / f"{challenge_id}.json")

    # ------------------------------------------------------------------ evaluations

    def save_evaluation(self, challenge_id: str, run_id: str, data: dict[str, Any]) -> None:
        key = _safe_pair(challenge_id, run_id)
        if key is None:
            raise ValueError("Invalid evaluation key")
        with self._lock:
            write_json(self.evaluations_dir / f"{key}.json", data)

    def get_evaluation(self, challenge_id: str, run_id: str) -> dict[str, Any] | None:
        key = _safe_pair(challenge_id, run_id)
        if key is None:
            return None
        return read_json(self.evaluations_dir / f"{key}.json")

    def list_evaluations(self, challenge_id: str | None = None) -> list[dict[str, Any]]:
        pattern = f"{challenge_id}__run_*.json" if (challenge_id and is_id(challenge_id, "chg")) else "chg_*__run_*.json"
        rows: list[dict[str, Any]] = []
        for path in self.evaluations_dir.glob(pattern):
            data = read_json(path)
            if isinstance(data, dict) and data.get("challenge_id") and data.get("run_id"):
                rows.append(data)
        return sorted(rows, key=lambda r: str(r.get("revealed_at", "")), reverse=True)

    # ------------------------------------------------------------------ overrides

    def save_override(self, challenge_id: str, run_id: str, data: dict[str, Any]) -> None:
        key = _safe_pair(challenge_id, run_id)
        if key is None:
            raise ValueError("Invalid override key")
        with self._lock:
            write_json(self.overrides_dir / f"{key}.json", data)

    def get_override(self, challenge_id: str, run_id: str) -> dict[str, Any] | None:
        key = _safe_pair(challenge_id, run_id)
        if key is None:
            return None
        return read_json(self.overrides_dir / f"{key}.json")

    # ------------------------------------------------------------------ batches

    def save_batch(self, batch_id: str, data: dict[str, Any]) -> None:
        if not _is_batch_id(batch_id):
            raise ValueError("Invalid batch ID")
        with self._lock:
            write_json(self.batches_dir / f"{batch_id}.json", data)

    def get_batch(self, batch_id: str) -> dict[str, Any] | None:
        if not _is_batch_id(batch_id):
            return None
        return read_json(self.batches_dir / f"{batch_id}.json")

    def list_batches(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for path in self.batches_dir.glob("bat_*.json"):
            data = read_json(path)
            if isinstance(data, dict) and data.get("batch_id"):
                rows.append(data)
        return sorted(rows, key=lambda r: str(r.get("created_at", "")), reverse=True)

    # ------------------------------------------------------------------ freezes

    def save_freeze(self, freeze_id: str, data: dict[str, Any]) -> None:
        if not re.fullmatch(r"frz_[0-9a-f]{12}", freeze_id):
            raise ValueError("Invalid freeze ID")
        with self._lock:
            write_json(self.freezes_dir / f"{freeze_id}.json", data)

    def get_freeze(self, freeze_id: str) -> dict[str, Any] | None:
        if not re.fullmatch(r"frz_[0-9a-f]{12}", freeze_id):
            return None
        return read_json(self.freezes_dir / f"{freeze_id}.json")

    def list_freezes(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for path in self.freezes_dir.glob("frz_*.json"):
            data = read_json(path)
            if isinstance(data, dict) and data.get("freeze_id"):
                rows.append(data)
        return sorted(rows, key=lambda r: (str(r.get("created_at", "")), str(r.get("freeze_id", ""))), reverse=True)
