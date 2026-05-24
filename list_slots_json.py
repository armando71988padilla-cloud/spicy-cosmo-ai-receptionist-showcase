#!/usr/bin/env python3
import json, sys
from pathlib import Path
from datetime import datetime, timedelta

ROOT = Path(".")
BIZ = json.loads((ROOT / "config/business_profile.json").read_text(encoding="utf-8"))
BAR = json.loads((ROOT / "config/barbers.json").read_text(encoding="utf-8"))
APPTS = json.loads((ROOT / "data/appointments.json").read_text(encoding="utf-8"))

def hm(s):
    return datetime.strptime(s, "%H:%M")

def overlaps(a0, a1, b0, b1):
    return a0 < b1 and b0 < a1

def barber_blocks_for_date(barber, target_date):
    rows = []
    for block in barber.get("manual_blocks", []):
        if not isinstance(block, dict):
            continue
        if block.get("date") != target_date:
            continue
        start_time = block.get("start_time")
        end_time = block.get("end_time")
        if not start_time or not end_time:
            continue
        try:
            rows.append((hm(start_time), hm(end_time)))
        except ValueError:
            continue
    return rows

if len(sys.argv) != 3:
    print("usage: ./list_slots_json.py YYYY-MM-DD service_id")
    sys.exit(1)

target_date = sys.argv[1]
service_id = sys.argv[2]

day = datetime.strptime(target_date, "%Y-%m-%d")
weekday = day.strftime("%A").lower()
hours = BIZ["hours"].get(weekday, "closed")

svc = next((x for x in BIZ["services"] if x["id"] == service_id), None)
if not svc:
    print(json.dumps({"ok": False, "error": f"unknown service_id: {service_id}"}))
    sys.exit(2)

if hours == "closed":
    print(json.dumps({
        "ok": True,
        "date": target_date,
        "service_id": service_id,
        "shop_closed": True,
        "barbers": []
    }, indent=2))
    sys.exit(0)

open_s, close_s = hours.split("-")
open_dt = hm(open_s)
close_dt = hm(close_s)
duration = timedelta(minutes=svc["duration_min"])
step = timedelta(minutes=15)

now_local = datetime.now()
is_today = (target_date == now_local.strftime("%Y-%m-%d"))
current_cutoff = now_local.replace(year=1900, month=1, day=1, microsecond=0)

out = {
    "ok": True,
    "date": target_date,
    "weekday": weekday,
    "shop_hours": hours,
    "service": {
        "id": svc["id"],
        "name": svc["name"],
        "duration_min": svc["duration_min"],
        "price_usd": svc["price_usd"]
    },
    "barbers": []
}

for barber in BAR["barbers"]:
    if not barber.get("active") or not barber.get("accepting_bookings"):
        continue
    if service_id not in barber.get("supported_service_ids", []):
        continue

    booked = []
    for appt in APPTS.get("appointments", []):
        if appt.get("date") != target_date or appt.get("barber_id") != barber["id"]:
            continue
        booked.append((hm(appt["start_time"]), hm(appt["end_time"])))

    blocked = barber_blocks_for_date(barber, target_date)

    slots = []
    cur = open_dt
    while cur + duration <= close_dt:
        end = cur + duration
        if is_today and cur < current_cutoff:
            cur += step
            continue
        if not any(overlaps(cur, end, b0, b1) for b0, b1 in booked + blocked):
            slots.append(cur.strftime("%H:%M"))
        cur += step

    out["barbers"].append({
        "id": barber["id"],
        "display_name": barber["display_name"],
        "slots": slots
    })

print(json.dumps(out, indent=2))
