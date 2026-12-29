#!/usr/bin/env python3
"""Starts the whole app on http://127.0.0.1:8000. Works on Windows, macOS and Linux.

    python scripts/app.py [--port 8000]

The first start also does the setup and builds the web pages. It needs Python 3.11+, Git and Node.js 22+.
"""
from __future__ import annotations

from pathlib import Path
import shutil
import subprocess
import sys

import setup

WEB = setup.ROOT / "web"
BUILT = WEB / "dist" / "index.html"


def newest(*places: Path) -> float:
    return max(path.stat().st_mtime for place in places for path in ([place] if place.is_file() else place.rglob("*")) if path.is_file())


def needs_build() -> bool:
    return not BUILT.is_file() or newest(WEB / "src", WEB / "public", WEB / "index.html", WEB / "vite.config.ts", WEB / "package-lock.json") > BUILT.stat().st_mtime


def build() -> None:
    npm, node = shutil.which("npm"), shutil.which("node")
    if not npm or not node:
        raise SystemExit("Node.js 22 or newer is required to build the web pages. Get it from https://nodejs.org")
    version = subprocess.run([node, "--version"], capture_output=True, text=True, check=False).stdout.strip()
    if version[1:].split(".")[0].isdigit() and int(version[1:].split(".")[0]) < 22:
        raise SystemExit(f"Node.js 22 or newer is required. This is {version}.")
    print("Building the web pages (the first time takes a minute)...", flush=True)
    done = WEB / "node_modules" / ".package-lock.json"  # npm writes this file last, so a stopped install is repeated.
    if not done.is_file() or done.stat().st_mtime < (WEB / "package-lock.json").stat().st_mtime:
        setup.run(npm, "ci", "--no-fund", "--no-audit", cwd=WEB)
    setup.run(npm, "run", "--silent", "build", cwd=WEB)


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
