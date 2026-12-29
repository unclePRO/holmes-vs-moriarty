#!/usr/bin/env python3
"""One-time setup. Works on Windows, macOS and Linux, and needs only Python and Git.

    python scripts/setup.py
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import venv

ROOT = Path(__file__).resolve().parent.parent
VENV = ROOT / ".venv"
STAMP = VENV / "requirements.sha256"


def venv_python(folder: Path = VENV, windows: bool = os.name == "nt") -> Path:
    return folder / ("Scripts/python.exe" if windows else "bin/python")


def wanted() -> str:
    """A fingerprint of every requirements file, so a changed one is noticed."""
    files = sorted(path for path in ROOT.rglob("requirements.txt") if not {".venv", "node_modules", "runtime"} & set(path.relative_to(ROOT).parts))
    return hashlib.sha256(b"".join(path.read_bytes().replace(b"\r\n", b"\n") for path in files)).hexdigest()


def is_ready() -> bool:
    return venv_python().is_file() and STAMP.is_file() and STAMP.read_text(encoding="utf-8") == wanted()


def environment() -> dict[str, str]:
    """Windows would otherwise read and write files in its own old text format."""
    return {**os.environ, "PYTHONUTF8": "1"}


def run(*command: object, cwd: Path = ROOT) -> None:
    done = subprocess.run([str(part) for part in command], cwd=cwd, env=environment(), check=False)
    if done.returncode:
        raise SystemExit(f"This step failed: {' '.join(str(part) for part in command)}")


def main() -> int:
    if sys.version_info < (3, 11):
        raise SystemExit(f"Python 3.11 or newer is required. This is Python {sys.version_info.major}.{sys.version_info.minor}.")
    if not shutil.which("git"):
        raise SystemExit("Git is required, because the practice incidents contain a small Git project. Get it from https://git-scm.com")
    print("Installing the Python packages (the first time takes a minute)...", flush=True)
    works = venv_python().is_file() and subprocess.run([str(venv_python()), "-m", "pip", "--version"], capture_output=True, check=False).returncode == 0
    if not works:  # Missing, or left half made by a stopped setup.
        venv.EnvBuilder(with_pip=True, clear=VENV.exists()).create(VENV)
    run(venv_python(), "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "-r", "requirements.txt")
    if not (ROOT / ".env").exists():
        shutil.copyfile(ROOT / ".env.example", ROOT / ".env")
    run(venv_python(), "-m", "bundle_gen.make_bundle", "--seed", "1", "--out", "runtime/bundles/healthy")
    STAMP.write_text(wanted(), encoding="utf-8")
    print("\nSetup done. Start the app with:  python scripts/app.py")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
