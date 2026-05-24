#!/usr/bin/env bash
set -u
set -o pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BASELINE_DEFAULT="$ROOT/baseline"
BASELINE="${1:-$BASELINE_DEFAULT}"

LIVE_APPTS="$ROOT/data/appointments.json"
LIVE_REQS="$ROOT/data/shop_confirmation_requests.json"
BASE_APPTS="$BASELINE/appointments.json"
BASE_REQS="$BASELINE/shop_confirmation_requests.json"

ts="$(date +%Y%m%d_%H%M%S)"

echo "ROOT=$ROOT"
echo "BASELINE=$BASELINE"

[ -d "$ROOT" ] || { echo "ERROR: root not found: $ROOT"; exit 1; }
[ -f "$BASE_APPTS" ] || { echo "ERROR: baseline appointments missing: $BASE_APPTS"; exit 1; }
[ -f "$BASE_REQS" ] || { echo "ERROR: baseline requests missing: $BASE_REQS"; exit 1; }

mkdir -p "$ROOT/data"

[ -f "$LIVE_APPTS" ] && cp -av "$LIVE_APPTS" "$LIVE_APPTS.bak_$ts"
[ -f "$LIVE_REQS" ] && cp -av "$LIVE_REQS" "$LIVE_REQS.bak_$ts"

cp -av "$BASE_APPTS" "$LIVE_APPTS"
cp -av "$BASE_REQS" "$LIVE_REQS"

python3 - <<PY
import json
from pathlib import Path

root = Path(r"$ROOT") / "data"
ap = json.loads((root / "appointments.json").read_text(encoding="utf-8"))
rq = json.loads((root / "shop_confirmation_requests.json").read_text(encoding="utf-8"))

print("VERIFY_APPOINTMENTS_OK:", isinstance(ap, dict))
print("VERIFY_REQUESTS_OK:", isinstance(rq, dict))
print("APPOINTMENT_COUNT:", len(ap.get("appointments", [])))
print("REQUEST_COUNT:", len(rq.get("requests", [])))
PY

echo "RESET_OK"
