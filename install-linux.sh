#!/bin/sh
# Install this checkout as a private, unprivileged user service.
set -eu
cd "$(dirname "$0")"
umask 077
fail() { echo "$*" >&2; exit 1; }
[ "$(id -u)" != 0 ] || fail 'Run as your regular user without sudo.'
for program in python3 systemctl ffmpeg curl; do
  command -v "$program" >/dev/null || fail "Missing $program"
done
systemctl --user show-environment >/dev/null || fail 'No user systemd session.'
dir=$(pwd -P)
case "$dir" in *[!a-zA-Z0-9_./-]*) fail 'Use a checkout path without spaces or special characters.';; esac
units="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
unit="$units/relaysynergy.service"
[ ! -e "$unit" ] && [ ! -L "$unit" ] || fail 'A RelaySynergy unit already exists.'
if systemctl --user cat relaysynergy.service >/dev/null 2>&1; then fail 'RelaySynergy already installed.'; fi
python3 - <<'PY'
import socket
with socket.socket() as sock:
    sock.bind(('127.0.0.1',8787))
PY
[ ! -L .venv ] || fail 'Managed environment detected. Use upgrade-linux.sh instead.'
sh setup.sh --local
.venv/bin/python auth.py check >/dev/null || fail 'Set a private AUTH_KEY_FILE and run .venv/bin/python auth.py init before installing.'
host=$(.venv/bin/python auth.py check --json | .venv/bin/python -I -c '
import json, sys
status = json.load(sys.stdin)
if status.get("ready") is not True:
    raise SystemExit("Owner configuration not ready.")
print(status["host"])
')
mkdir -p "$units"
(set -C; cat > "$unit" <<UNIT
[Unit]
Description=RelaySynergy private voice bridge
After=network.target

[Service]
Type=simple
WorkingDirectory=$dir
ExecStart=$dir/.venv/bin/python $dir/server.py
Environment=PATH=$dir/.venv/bin:%h/.local/bin:/usr/local/bin:/usr/bin:/bin
Restart=on-failure
RestartSec=5
NoNewPrivileges=yes
UMask=0077
# Options that work in a user manager without a private mount namespace. See docs/operations.md.
LockPersonality=yes
RestrictRealtime=yes
RestrictSUIDSGID=yes
SystemCallArchitectures=native
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6 AF_NETLINK

[Install]
WantedBy=default.target
UNIT
)
rollback() {
    systemctl --user disable --now relaysynergy.service || true
    rm -f "$unit"
    systemctl --user daemon-reload
}
# The unit's own main process, and no other, must hold the port (as in upgrade-linux.sh).
owns_port() {
    .venv/bin/python -I - "$(systemctl --user show -p MainPID --value relaysynergy.service)" <<'PY'
import os
import sys
from pathlib import Path
port, pid = 8787, sys.argv[1]
rows = [line.split() for line in Path("/proc/net/tcp").read_text().splitlines()[1:]]
listeners = {f"socket:[{row[9]}]" for row in rows
             if row[1] == f"0100007F:{port:04X}" and row[3] == "0A"}
held = set()
try:
    for fd in Path("/proc", pid, "fd").iterdir():
        try:
            held.add(os.readlink(fd))
        except FileNotFoundError:
            pass  # closed since the listing
except OSError:
    sys.exit(1)
sys.exit(not listeners or not listeners <= held)
PY
}
trap rollback EXIT
systemctl --user daemon-reload
systemctl --user enable --now relaysynergy.service
for attempt in $(seq 1 30); do
    if systemctl --user is-active --quiet relaysynergy.service && owns_port &&
       curl -q --noproxy '*' -fs --max-time 2 -H "Host: $host" http://127.0.0.1:8787/health |
         .venv/bin/python -I -c 'import json,sys; sys.exit(json.load(sys.stdin).get("ready") is not True)' 2>/dev/null &&
       owns_port; then
        trap - EXIT
        echo 'RelaySynergy is ready on loopback. Use the configured ORIGIN. Provider settings were not changed.'
        exit 0
    fi
    sleep 1
done
fail 'Startup failed. See journalctl --user -u relaysynergy.service'
