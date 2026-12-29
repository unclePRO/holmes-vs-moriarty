#!/usr/bin/env python3
"""Starts the whole app on http://127.0.0.1:8000. Works on Windows, macOS and Linux.

    python scripts/app.py [--port 8000]

The first start also does the setup and builds the web pages. It needs Python 3.11+, Git and Node.js 22+.
"""
from __future__ import annotations

import hashlib
from pathlib import Path
import shutil
import subprocess
import sys

import setup

WEB = setup.ROOT / "web"
BUILT = WEB / "dist" / ".built-from"  # Written after a finished build.
INSTALLED = WEB / "node_modules" / ".installed-from"  # Written after a finished install.


def fingerprint(*places: Path) -> str:
    """Compares contents, not dates: files from a zip or a copy keep their old dates."""
    total = hashlib.sha256()
    for place in places:
        for path in [place] if place.is_file() else sorted(item for item in place.rglob("*") if item.is_file()):
            total.update(path.relative_to(WEB).as_posix().encode() + b"\0" + hashlib.sha256(path.read_bytes()).digest())
    return total.hexdigest()


def sources() -> str:
    return fingerprint(WEB / "src", WEB / "public", *(WEB / name for name in ("index.html", "vite.config.ts", "tsconfig.json", "package.json", "package-lock.json")))


def same(stamp: Path, value: str) -> bool:
    return stamp.is_file() and stamp.read_text(encoding="utf-8") == value


def needs_build() -> bool:
    return not (WEB / "dist" / "index.html").is_file() or not same(BUILT, sources())


def build() -> None:
    npm, node = shutil.which("npm"), shutil.which("node")
    if not npm or not node:
        raise SystemExit("Node.js 22 or newer is required to build the web pages. Get it from https://nodejs.org")
    version = subprocess.run([node, "--version"], capture_output=True, text=True, check=False).stdout.strip()
    if version[1:].split(".")[0].isdigit() and int(version[1:].split(".")[0]) < 22:
        raise SystemExit(f"Node.js 22 or newer is required. This is {version}.")
    print("Building the web pages (the first time takes a minute)...", flush=True)
    packages = fingerprint(WEB / "package-lock.json")
    if not same(INSTALLED, packages):
        setup.run(npm, "ci", "--no-fund", "--no-audit", cwd=WEB)
        INSTALLED.write_text(packages, encoding="utf-8")
    before = sources()
    setup.run(npm, "run", "--silent", "build", cwd=WEB)
    BUILT.write_text(before, encoding="utf-8")


def main() -> int:
    if not setup.is_ready():
        setup.main()
    if needs_build():
        build()
    process = subprocess.Popen([str(setup.venv_python()), "-m", "platform_api", *sys.argv[1:]], cwd=setup.ROOT, env=setup.environment())
    while True:
        try:
            return process.wait()
        except KeyboardInterrupt:
            continue  # Ctrl+C reaches the app too. Wait until it has closed cleanly.


if __name__ == "__main__":
    raise SystemExit(main())
