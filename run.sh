#!/usr/bin/env bash
# ScrollSnap Desktop launcher. Creates the venv on first run, then launches.
set -euo pipefail
cd "$(dirname "$0")"

PYTHON="${PYTHON:-python3}"
VENV=".venv"

if [ ! -d "$VENV" ]; then
  echo "Creating virtualenv (.venv)…"
  "$PYTHON" -m venv "$VENV"
  "$VENV/bin/python" -m pip install --upgrade pip
  "$VENV/bin/python" -m pip install -r requirements.txt
fi

exec "$VENV/bin/python" -m scrollsnap
