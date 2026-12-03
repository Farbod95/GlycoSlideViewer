#!/usr/bin/env sh
# Linux/macOS launcher (development use): creates .venv on first run.
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  python3 -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt || exit 1
fi
. .venv/bin/activate
exec python -m glycoslide "$@"
