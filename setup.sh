#!/bin/sh
set -eu
cd "$(dirname "$0")"
umask 077
python3 -m venv .venv
req=requirements.txt
if [ "${1:-}" = "--local" ]; then req=requirements-local.txt; fi
.venv/bin/python -m pip install -r "$req"
if [ ! -f .env ]; then
  .venv/bin/python - <<'PY'
from pathlib import Path
import secrets
with Path(".env").open("x") as f:
    f.write(Path(".env.example").read_text().replace("BRIDGE_PASSWORD=","BRIDGE_PASSWORD="+secrets.token_urlsafe(32)))
PY
fi
echo 'Use BRIDGE_PASSWORD from .env to sign in. Run .venv/bin/python server.py'
