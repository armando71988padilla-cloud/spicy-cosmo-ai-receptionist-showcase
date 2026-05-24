#!/usr/bin/env bash
set -u
set -o pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

UNIT_STATE="$(systemctl --user show -p LoadState --value spicy-cosmo-api.service 2>/dev/null || true)"

if [[ "$UNIT_STATE" != "not-found" && -n "$UNIT_STATE" ]]; then
  echo "== spicy stack restart via systemd =="
  "$ROOT/ops/stop_spicy_stack.sh" || true
  sleep 1
  systemctl --user reset-failed spicy-cosmo-scheduler-http.service spicy-cosmo-ollama-api.service spicy-cosmo-api.service || true
  systemctl --user restart spicy-cosmo-scheduler-http.service
  systemctl --user restart spicy-cosmo-ollama-api.service
  systemctl --user restart spicy-cosmo-api.service
  sleep 2

  api_pid="$(systemctl --user show -p MainPID --value spicy-cosmo-api.service 2>/dev/null || true)"
  if [[ -z "${api_pid:-}" || "$api_pid" == "0" ]]; then
    echo "[FAIL] spicy-cosmo-api.service did not stay up under systemd"
    systemctl --user --no-pager --full status spicy-cosmo-api.service || true
    exit 1
  fi

  "$ROOT/ops/check_spicy_stack.sh"
  exit 0
fi

echo "== spicy stack restart =="
"$ROOT/ops/stop_spicy_stack.sh" || true
sleep 1
"$ROOT/ops/start_spicy_stack.sh"
