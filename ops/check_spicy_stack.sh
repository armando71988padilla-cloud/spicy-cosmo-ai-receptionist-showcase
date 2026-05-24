#!/usr/bin/env bash
set -u
set -o pipefail

check_port() {
  local port="$1"
  local label="$2"
  local line
  line="$(ss -lntp 2>/dev/null | awk -v p=":$port" '$4 ~ p {print; exit}')"
  if [ -n "$line" ]; then
    echo "[LISTENING] $label : $port"
    echo "  $line"
  else
    echo "[DOWN]      $label : $port"
  fi
}

check_http_health() {
  local url="$1"
  local label="$2"
  local body
  if body="$(curl -fsS "$url" 2>/dev/null)"; then
    echo "[HEALTHY]   $label"
    echo "  $body"
  else
    echo "[UNHEALTHY] $label"
  fi
}

echo "== spicy cosmo stack check =="
date
echo

echo "== listeners =="
check_port 8890 "scheduler_http"
check_port 8891 "spicy_ui_http"
check_port 8892 "spicy_cosmo_api"
check_port 8893 "spicy_ollama_api"
check_port 11434 "ollama"
echo

echo "== health endpoints =="
check_http_health "http://127.0.0.1:8890/health" "scheduler_http /health"
check_http_health "http://127.0.0.1:8891/scheduler_view.html" "spicy_ui_http /scheduler_view.html"
check_http_health "http://127.0.0.1:8892/health" "spicy_cosmo_api /health"
check_http_health "http://127.0.0.1:8893/health" "spicy_ollama_api /health"
echo

echo "== ollama tags probe =="
if curl -fsS "http://127.0.0.1:11434/api/tags" >/tmp/spicy_ollama_tags.$$ 2>/dev/null; then
  echo "[OK]        ollama /api/tags"
  sed -n '1,40p' /tmp/spicy_ollama_tags.$$
  rm -f /tmp/spicy_ollama_tags.$$
else
  echo "[FAIL]      ollama /api/tags"
fi
