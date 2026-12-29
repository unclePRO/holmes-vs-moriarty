#!/usr/bin/env bash
# The same as: python scripts/app.py (which also works on Windows)
exec python3 "$(dirname "$0")/app.py" "$@"
