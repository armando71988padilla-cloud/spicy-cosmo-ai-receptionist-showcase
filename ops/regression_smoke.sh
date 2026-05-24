#!/usr/bin/env bash
set -euo pipefail

ROOT="$HOME/citadel-ai/experiments/spicy-cosmo-ai"
cd "$ROOT"

echo "=== LIVE TARGET CHECK (PRE) ==="
if ! bash ops/check_live_spicy_target.sh; then
  echo "PRECHECK_WARN live target not active under systemd yet; continuing to restart"
fi

echo
echo "=== PY_COMPILE ==="
python3 -m py_compile spicy_cosmo_api.py
python3 -m py_compile ops/regression_booking_corrections.py
python3 -m py_compile ops/regression_followup_choices.py

echo
echo "=== STACK RESTART ==="
bash ops/restart_spicy_stack.sh
sleep 2

echo
echo "=== LIVE TARGET CHECK (POST) ==="
bash ops/check_live_spicy_target.sh

echo
echo "=== BASE REGRESSION ==="
python3 ops/regression_booking_corrections.py

echo
echo "=== FOLLOWUP REGRESSION ==="
python3 ops/regression_followup_choices.py
