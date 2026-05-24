#!/usr/bin/env python3
import json
import sys
from pathlib import Path

ROOT = Path(".")
BAR = json.loads((ROOT / "config/barbers.json").read_text(encoding="utf-8"))
APPTS = json.loads((ROOT / "data/appointments.json").read_text(encoding="utf-8"))

if len(sys.argv) not in (2, 3):
    print(json.dumps({
        "ok": False,
        "error": "usage: ./day_schedule_json.py YYYY-MM-DD [barber_id]"
    }, indent=2))
    sys.exit(1)

target_date = sys.argv[1]
barber_filter = sys.argv[2] if len(sys.argv) == 3 else None

barbers = BAR.get("barbers", [])
barber_map = {b["id"]: b.get("display_name", b["id"]) for b in barbers if isinstance(b, dict) and b.get("id")}

rows = []

for appt in APPTS.get("appointments", []):
    if appt.get("date") != target_date:
        continue
    if barber_filter and appt.get("barber_id") != barber_filter:
        continue

    rows.append({
        "entry_type": "appointment",
        "id": appt.get("id"),
        "date": appt.get("date"),
        "barber_id": appt.get("barber_id"),
        "barber_name": barber_map.get(appt.get("barber_id"), appt.get("barber_id")),
        "client_name": appt.get("client_name"),
        "phone": appt.get("phone"),
        "service_id": appt.get("service_id"),
        "start_time": appt.get("start_time"),
        "end_time": appt.get("end_time"),
        "status": appt.get("status"),
        "notes": appt.get("notes", "")
    })

for barber in barbers:
    if not isinstance(barber, dict):
        continue

    barber_id = barber.get("id")
    if not barber_id:
        continue
    if barber_filter and barber_id != barber_filter:
        continue

    display_name = barber.get("display_name", barber_id)
    manual_blocks = barber.get("manual_blocks", [])
    if not isinstance(manual_blocks, list):
        continue

    for idx, block in enumerate(manual_blocks):
        if not isinstance(block, dict):
            continue
        if block.get("date") != target_date:
            continue

        start_time = block.get("start_time")
        end_time = block.get("end_time")
        if not start_time or not end_time:
            continue

        label = (
            block.get("label")
            or block.get("reason")
            or block.get("type")
            or "Blocked time"
        )

        notes = block.get("notes", "")
        status = block.get("status") or "blocked"
        block_id = block.get("id") or f"block:{barber_id}:{target_date}:{start_time}:{end_time}:{idx}"

        rows.append({
            "entry_type": "manual_block",
            "id": block_id,
            "date": target_date,
            "barber_id": barber_id,
            "barber_name": display_name,
            "client_name": f"[BLOCK] {label}",
            "phone": "",
            "service_id": "",
            "start_time": start_time,
            "end_time": end_time,
            "status": status,
            "notes": notes,
            "block_label": label
        })

rows.sort(key=lambda x: (
    x.get("barber_id") or "",
    x.get("start_time") or "",
    x.get("entry_type") != "manual_block",
    x.get("client_name") or ""
))

appointment_count = sum(1 for row in rows if row.get("entry_type") == "appointment")
block_count = sum(1 for row in rows if row.get("entry_type") == "manual_block")

print(json.dumps({
    "ok": True,
    "date": target_date,
    "barber_id": barber_filter,
    "count": len(rows),
    "appointment_count": appointment_count,
    "block_count": block_count,
    "appointments": rows
}, indent=2))
