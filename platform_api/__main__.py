"""python -m platform_api [--port 8000]"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys

import uvicorn

from platform_api.app import create_app
from platform_api.core.config import REPO, Settings


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m platform_api", description="The local HOLMES app")
    parser.add_argument("--host", default=os.environ.get("HOLMES_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    args = parser.parse_args()
    settings = Settings.from_env()
    if not settings.practice.is_dir():
        print("Preparing the practice incidents (first start only)...", flush=True)
        if subprocess.run([sys.executable, "-m", "benchmark.build_practice_bundles"], cwd=REPO, stdout=subprocess.DEVNULL, check=False).returncode:
            print("The practice incidents could not be prepared. Run: python scripts/setup.py", file=sys.stderr)
            return 1
    app = create_app(settings)
    print(f"HOLMES: http://{args.host}:{args.port}  (Ctrl+C to stop)", flush=True)
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
