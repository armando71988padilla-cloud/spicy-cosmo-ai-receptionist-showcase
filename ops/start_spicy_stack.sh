#!/usr/bin/env bash
set -u
set -o pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOGDIR="$ROOT/_logs/missions"
mkdir -p "$LOGDIR"

if systemctl --user list-unit-files | grep -Fq 'spicy-cosmo-api.service'; then
  echo "== spicy stack start via systemd =="
  systemctl --user reset-failed spicy-cosmo-scheduler-http.service spicy-cosmo-ui-http.service spicy-cosmo-ollama-api.service spicy-cosmo-api.service || true
  systemctl --user start spicy-cosmo-scheduler-http.service
  systemctl --user start spicy-cosmo-ui-http.service
  systemctl --user start spicy-cosmo-ollama-api.service
  systemctl --user start spicy-cosmo-api.service
  sleep 2
  "$ROOT/ops/check_spicy_stack.sh"
  exit 0
fi

port_pid() {
  local port="$1"
  ss -lntp 2>/dev/null | awk -v p=":$port$" '$4 ~ p {print $NF}' \
    | sed -n 's/.*pid=\([0-9]\+\).*/\1/p' | head -n1
}

start_one() {
  local label="$1"
  local port="$2"
  local cmd="$3"
  local logfile="$4"
  local pid

  pid="$(port_pid "$port")"
  if [ -n "${pid:-}" ]; then
    echo "[already up] $label on $port pid=$pid"
    return 0
  fi

  echo "[starting]   $label on $port"
  nohup bash -lc "cd \"$ROOT\" && $cmd" > "$logfile" 2>&1 &
  sleep 2

  pid="$(port_pid "$port")"
  if [ -n "${pid:-}" ]; then
    echo "[started]    $label on $port pid=$pid"
    return 0
  fi

  echo "[failed]     $label on $port"
  echo "  log: $logfile"
  tail -n 40 "$logfile" 2>/dev/null || true
  return 1
}

echo "== spicy stack start =="

if curl -fsS "http://127.0.0.1:11434/api/tags" >/dev/null 2>&1; then
  echo "[ok]         ollama already available on 11434"
else
  echo "[warn]       ollama not responding on 11434"
  echo "             start Ollama first if receptionist replies depend on LLM fallback"
fi

start_one "scheduler_http" 8890 "python3 ./scheduler_http.py 8890" "$LOGDIR/scheduler_http_start.log" || exit 1
start_one "spicy_ui_http" 8891 "python3 -m http.server 8891 --bind 0.0.0.0 --directory ./ui" "$LOGDIR/spicy_ui_http_start.log" || exit 1
start_one "spicy_ollama_api" 8893 "python3 ./spicy_ollama_api.py 8893" "$LOGDIR/spicy_ollama_api_start.log" || exit 1
start_one "spicy_cosmo_api" 8892 "python3 ./spicy_cosmo_api.py 8892" "$LOGDIR/spicy_cosmo_api_start.log" || exit 1

echo
"$ROOT/ops/check_spicy_stack.sh"
