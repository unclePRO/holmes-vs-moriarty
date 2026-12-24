#!/usr/bin/env bash
# One-command setup. Role A owns this file.
# Usage: scripts/setup.sh        (run from anywhere inside the repo)
set -euo pipefail
cd "$(dirname "$0")/.."

command -v python3 >/dev/null || { echo "python3 is required"; exit 1; }
command -v git >/dev/null || { echo "git is required (the practice bundles contain a git repo)"; exit 1; }
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' || { echo "Python 3.11 or newer is required"; exit 1; }

python3 -m venv .venv
# shellcheck disable=SC1091
source .venv/bin/activate
pip install --quiet --upgrade pip
pip install --quiet -r requirements.txt

[ -f .env ] || cp .env.example .env

# A healthy practice bundle to work with (same seed gives the same bundle)
python -m bundle_gen.make_bundle --seed 1 --out runtime/bundles/healthy

echo
echo "Setup done."
echo "  1. Edit .env and add your own key (never commit it)."
echo "  2. source .venv/bin/activate"
echo "  3. pytest            # all tests"
echo "  4. python -m report.render_html report/samples/diagnosed.json --bundle runtime/bundles/healthy -o runtime/report.html"
