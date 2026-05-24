#!/usr/bin/env bash
set -u
set -o pipefail

if systemctl --user list-unit-files | grep -Fq 'spicy-cosmo-api.service'; then
  echo "== spicy stack stop via systemd =="
  systemctl --user stop spicy-cosmo-api.service spicy-cosmo-ollama-api.service spicy-cosmo-scheduler-http.service || true
  exit 0
fi

kill_port() {
  local label="$1"
  local port="$2"
  local pid

  pid="$(ss -lntp 2>/dev/null | awk -v p="127.0.0.1:$port" '$4 ~ p {print $NF}' \
    | sed -n 's/.*pid=\([0-9]\+\).*/\1/p' | head -n1)"

  if [ -z "${pid:-}" ]; then
    echo "[already down] $label on $port"
    return 0
  fi

  echo "[stopping]     $label on $port pid=$pid"
  kill "$pid" || true
  sleep 1

  pid="$(ss -lntp 2>/dev/null | awk -v p="127.0.0.1:$port" '$4 ~ p {print $NF}' \
    | sed -n 's/.*pid=\([0-9]\+\).*/\1/p' | head -n1)"

  if [ -n "${pid:-}" ]; then
    echo "[force kill]   $label on $port pid=$pid"
    kill -9 "$pid" || true
    sleep 1
  fi
}

echo "== spicy stack stop =="
kill_port "spicy_cosmo_api" 8892
kill_port "spicy_ollama_api" 8893
kill_port "scheduler_http" 8890
