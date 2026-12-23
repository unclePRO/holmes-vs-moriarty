"""Safe adapter for the agreed incident-bundle layout."""
from __future__ import annotations

import json
from pathlib import Path

from .base import ToolError

_ALLOWED_TOP_LEVEL = {"incident.json", "lineage.json", "logs", "data", "metrics", "runs", "config", "repo", "tables", "past_incidents", "tickets", "changes"}


class BundleAdapter:
    """Read-only, symlink-safe access to one authorized evidence bundle."""

    def __init__(self, bundle_path: str | Path) -> None:
        root = Path(bundle_path).expanduser()
        if not root.exists() or not root.is_dir():
            raise ToolError("invalid_bundle_path")
        self.root = root.resolve(strict=True)

    def resolve(self, relative: str, allowed_roots: set[str] | None = None) -> Path:
        if not isinstance(relative, str) or not relative.strip():
            raise ToolError("invalid_path")
        supplied = Path(relative)
        if supplied.is_absolute() or ".." in supplied.parts:
            raise ToolError("path_not_allowed")
        if not supplied.parts or supplied.parts[0] not in (allowed_roots or _ALLOWED_TOP_LEVEL):
            raise ToolError("path_not_allowed")
        candidate = self.root.joinpath(supplied)
        try:
            resolved = candidate.resolve(strict=True)
            resolved.relative_to(self.root)
        except (FileNotFoundError, ValueError, OSError) as exc:
            raise ToolError("file_not_found_or_outside_bundle") from exc
        if not resolved.is_file():
            raise ToolError("not_a_file")
        return resolved

    def directory(self, relative: str = ".", allowed_roots: set[str] | None = None) -> Path:
        if relative in ("", "."):
            return self.root
        supplied = Path(relative)
        if supplied.is_absolute() or ".." in supplied.parts or not supplied.parts:
            raise ToolError("path_not_allowed")
        if supplied.parts[0] not in (allowed_roots or _ALLOWED_TOP_LEVEL):
            raise ToolError("path_not_allowed")
        candidate = self.root.joinpath(supplied)
        try:
            resolved = candidate.resolve(strict=True); resolved.relative_to(self.root)
        except (FileNotFoundError, ValueError, OSError) as exc:
            raise ToolError("directory_not_found_or_outside_bundle") from exc
        if not resolved.is_dir():
            raise ToolError("not_a_directory")
        return resolved

    def text(self, relative: str, allowed_roots: set[str] | None = None) -> str:
        try:
            return self.resolve(relative, allowed_roots).read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            raise ToolError("file_read_failed") from exc

    def json(self, relative: str, allowed_roots: set[str] | None = None):
        try:
            return json.loads(self.text(relative, allowed_roots))
        except json.JSONDecodeError as exc:
            raise ToolError("invalid_json") from exc
