#!/usr/bin/env bash
# The same as: python scripts/setup.py (which also works on Windows)
exec python3 "$(dirname "$0")/setup.py" "$@"
