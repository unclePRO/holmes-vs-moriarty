#!/usr/bin/env bash
# Builds the web app when needed and starts everything on http://127.0.0.1:8000
# Usage: bash scripts/app.sh        (run scripts/setup.sh once before)
set -euo pipefail
cd "$(dirname "$0")/.."
[ -f .venv/bin/activate ] || { echo "Run this first: bash scripts/setup.sh"; exit 1; }
# shellcheck disable=SC1091
source .venv/bin/activate
python -c "import fastapi, uvicorn" 2>/dev/null || pip install --quiet -r requirements.txt

if [ ! -f web/dist/index.html ] || [ -n "$(find web/src web/public web/index.html web/package-lock.json web/vite.config.ts -newer web/dist/index.html -print -quit)" ]; then
  command -v npm >/dev/null || { echo "Node.js 22 or newer is required to build the web app"; exit 1; }
  echo "Building the web app (the first time takes a minute)..."
  # npm writes node_modules/.package-lock.json last, so a stopped install is repeated.
  (cd web && { [ node_modules/.package-lock.json -nt package-lock.json ] || npm ci --no-fund --no-audit; } && npm run --silent build)
fi
exec python -m platform_api "$@"
