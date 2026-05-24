#!/usr/bin/env python3
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(".")
BARBERS_FILE = ROOT / "config" / "barbers.json"


def fail(message, code=1):
    print(json.dumps({
        "ok": False,
        "error": message
    }, indent=2))
    sys.exit(code)


def load_barbers():
    if not BARBERS_FILE.exists():
        fail(f"missing file: {BARBERS_FILE}", 2)
    try:
        data = json.loads(BARBERS_FILE.read_text(encoding="utf-8"))
    except Exception as e:
        fail(f"could not read {BARBERS_FILE}: {e}", 2)
    if not isinstance(data, dict):
        fail("barbers config is not a JSON object", 2)
    barbers = data.get("barbers", [])
    if not isinstance(barbers, list):
        fail("barbers config is missing a valid barbers list", 2)
    return data, barbers


def save_barbers(data):
    BARBERS_FILE.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8"
    )


def valid_date(value):
    try:
        datetime.strptime(value, "%Y-%m-%d")
        return True
    except ValueError:
        return False


def valid_time(value):
    try:
        datetime.strptime(value, "%H:%M")
        return True
    except ValueError:
        return False


def time_obj(value):
    return datetime.strptime(value, "%H:%M")


def block_id_for(barber_id, date_s, start_s, end_s):
    return f"block:{barber_id}:{date_s}:{start_s}:{end_s}"


if len(sys.argv) not in (7, 8):
    fail("usage: ./block_time.py YYYY-MM-DD barber_id HH:MM HH:MM label status [notes]")

date_s = sys.argv[1].strip()
barber_id = sys.argv[2].strip()
start_s = sys.argv[3].strip()
end_s = sys.argv[4].strip()
label = sys.argv[5].strip()
status = sys.argv[6].strip() or "blocked"
notes = sys.argv[7].strip() if len(sys.argv) == 8 else ""

if not valid_date(date_s):
    fail("date must be YYYY-MM-DD")

if not valid_time(start_s) or not valid_time(end_s):
    fail("start_time and end_time must be HH:MM")

if time_obj(end_s) <= time_obj(start_s):
    fail("end_time must be after start_time")

if not barber_id:
    fail("barber_id is required")

if not label:
    fail("label is required")

data, barbers = load_barbers()

target = None
for barber in barbers:
    if isinstance(barber, dict) and barber.get("id") == barber_id:
        target = barber
        break

if target is None:
    fail(f"unknown barber_id: {barber_id}", 3)

manual_blocks = target.get("manual_blocks", [])
if not isinstance(manual_blocks, list):
    manual_blocks = []

block_id = block_id_for(barber_id, date_s, start_s, end_s)

existing = None
for block in manual_blocks:
    if not isinstance(block, dict):
        continue
    if (
        block.get("date") == date_s and
        block.get("start_time") == start_s and
        block.get("end_time") == end_s
    ):
        existing = block
        break

if existing is not None:
    existing["id"] = existing.get("id") or block_id
    existing["date"] = date_s
    existing["start_time"] = start_s
    existing["end_time"] = end_s
    existing["label"] = label
    existing["status"] = status
    existing["notes"] = notes
    result = existing
    message = "Blocked time updated."
else:
    result = {
        "id": block_id,
        "date": date_s,
        "start_time": start_s,
        "end_time": end_s,
        "label": label,
        "status": status,
        "notes": notes
    }
    manual_blocks.append(result)
    message = "Blocked time added."

target["manual_blocks"] = manual_blocks
save_barbers(data)

print(json.dumps({
    "ok": True,
    "message": message,
    "barber_id": barber_id,
    "block": result
}, indent=2))
