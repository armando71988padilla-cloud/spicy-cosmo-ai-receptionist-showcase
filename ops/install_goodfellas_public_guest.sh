#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
UNITDIR="$HOME/.config/systemd/user"
UNIT="$UNITDIR/spicy-public-ui-http.service"
LOGDIR="$ROOT/_logs/missions"
PYTHON_BIN="$(command -v python3)"

mkdir -p "$UNITDIR" "$LOGDIR" "$ROOT/ui_public"

cat > "$UNIT" <<UNITFILE
[Unit]
Description=Spicy Goodfellas Public Guest UI
After=network.target

[Service]
Type=simple
WorkingDirectory=$ROOT
ExecStart=$PYTHON_BIN -m http.server 8894 --bind 127.0.0.1 --directory $ROOT/ui_public
Restart=on-failure
RestartSec=2
StandardOutput=append:$LOGDIR/systemd_spicy_public_ui_http.log
StandardError=append:$LOGDIR/systemd_spicy_public_ui_http.log

[Install]
WantedBy=default.target
UNITFILE

systemctl --user daemon-reload
systemctl --user enable --now spicy-public-ui-http.service >/dev/null
sleep 1
systemctl --user status --no-pager spicy-public-ui-http.service
