#!/usr/bin/env bash
# One-command setup. Role A owns this file.
set -euo pipefail
cd "$(dirname "$0")/.."

python3 -m venv .venv
# shellcheck disable=SC1091
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt

[ -f .env ] || cp .env.example .env
echo "Setup done. Edit .env (add your key), then: source .venv/bin/activate"
