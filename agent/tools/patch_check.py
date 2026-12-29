"""Check that a proposed diff applies, on a throwaway copy of its one target file."""
from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess
import tempfile

from .base import ToolError
from .bundle import BundleAdapter


def patch_files(patch: str) -> set[str]:
    names = re.findall(r"^(?:---|\+\+\+) (\S+)", patch, re.M)
    return {re.sub(r"^[ab]/", "", name) for name in names if name != "/dev/null"}


def patch_applies(adapter: BundleAdapter, path: str | None, patch: str) -> bool:
    """Only a verdict comes back. The bundle is read once, never written, and nothing in it runs."""
    files = patch_files(patch)
    if not path or len(files) != 1:
        return False
    name = next(iter(files))
    if Path(name).is_absolute() or ".." in Path(name).parts or path != name and not path.endswith(f"/{name}"):
        return False
    try:
        content = adapter.resolve(path).read_bytes()
        with tempfile.TemporaryDirectory(prefix="holmes-patch-") as folder:
            copy = Path(folder) / name
            copy.parent.mkdir(parents=True, exist_ok=True)
            copy.write_bytes(content)
            done = subprocess.run(["git", "apply", "--check", "-"], input=patch.encode("utf-8"), cwd=folder, capture_output=True,
                                  timeout=10, check=False, env={**os.environ, "GIT_CEILING_DIRECTORIES": str(Path(folder).parent)})
            return done.returncode == 0
    except (ToolError, OSError, subprocess.TimeoutExpired):
        return False
