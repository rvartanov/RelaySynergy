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
unit="$units/viberelay.service"
[ ! -e "$unit" ] && [ ! -L "$unit" ] || fail 'A VibeRelay unit already exists.'
if systemctl --user cat viberelay.service >/dev/null 2>&1; then fail 'VibeRelay already installed.'; fi
python3 - <<'PY'
import socket
with socket.socket() as sock:
    sock.bind(('127.0.0.1',8787))
PY
sh setup.sh --local
.venv/bin/python - <<'PY'
import server
if server.origin!='http://127.0.0.1:8787' or not server.b.demo or len(server.password)<24:
    raise SystemExit('Existing settings differ from private demo defaults. Review .env before installing.')
PY
mkdir -p "$units"
(set -C; cat > "$unit" <<UNIT
[Unit]
Description=VibeRelay private voice bridge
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

[Install]
WantedBy=default.target
UNIT
)
rollback() {
    systemctl --user disable --now viberelay.service || true
    rm -f "$unit"
    systemctl --user daemon-reload
}
trap rollback EXIT
systemctl --user daemon-reload
systemctl --user enable --now viberelay.service
for attempt in $(seq 1 30); do
    if curl --noproxy '*' -fsS --max-time 2 http://127.0.0.1:8787/info 2>/dev/null | grep -q '"oidc"' && systemctl --user is-active --quiet viberelay.service; then
        trap - EXIT
        echo "VibeRelay is running in demo mode at http://127.0.0.1:8787. Use BRIDGE_PASSWORD from $dir/.env"
        exit 0
    fi
    sleep 1
done
fail 'Startup failed. See journalctl --user -u viberelay.service'
