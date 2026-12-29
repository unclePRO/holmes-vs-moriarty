"""Where things live. Everything the app writes goes under runtime/platform, which git ignores."""
from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Settings:
    data: Path = REPO / "runtime" / "platform"
    practice: Path = REPO / "runtime" / "practice_bundles"
    web: Path = REPO / "web" / "dist"
    local_roots: tuple[Path, ...] = ()  # Folders with your own bundles. Set HOLMES_BUNDLE_ROOTS.
    allow_hosted: bool = False  # Set HOLMES_ALLOW_HOSTED=1. Synthetic bundles only, even then.
    timeout: float = 180
    dev_origins: tuple[str, ...] = field(default=("http://localhost:5173", "http://127.0.0.1:5173"))

    @classmethod
    def from_env(cls) -> "Settings":
        roots = [Path(item).expanduser() for item in os.environ.get("HOLMES_BUNDLE_ROOTS", "").split(os.pathsep) if item.strip()]
        return cls(local_roots=tuple(roots), allow_hosted=os.environ.get("HOLMES_ALLOW_HOSTED") == "1")
