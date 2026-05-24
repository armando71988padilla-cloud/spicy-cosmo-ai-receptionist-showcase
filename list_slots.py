#!/usr/bin/env python3
import json, sys
from pathlib import Path
from datetime import datetime, timedelta

ROOT = Path.home() / "citadel-ai/experiments/spicy-cosmo-ai"
BIZ = json.loads((ROOT / "config/business_profile.json").read_text())
BAR = json.loads((ROOT / "config/barbers.json").read_text())
APPTS = json.loads((ROOT / "data/appointments.json").read_text())

def hm(s):
    return datetime.strptime(s, "%H:%M")

def overlaps(a_start, a_end, b_start, b_end):
    return a_start < b_end and b_start < a_end

if len(sys.argv) != 3:
    print("usage: ./list_slots.py YYYY-MM-DD service_id")
    sys.exit(1)

target_date = sys.argv[1]
service_id = sys.argv[2]

day = datetime.strptime(target_date, "%Y-%m-%d")
weekday = day.strftime("%A").lower()
hours = BIZ["hours"].get(weekday, "closed")

svc = next((x for x in BIZ["services"] if x["id"] == service_id), None)
if not svc:
    print(f"ERROR: unknown service_id: {service_id}")
    sys.exit(2)

if hours == "closed":
    print("SHOP_CLOSED")
    sys.exit(0)

open_s, close_s = hours.split("-")
open_dt = hm(open_s)
close_dt = hm(close_s)
duration = timedelta(minutes=svc["duration_min"])
step = timedelta(minutes=15)

print(f"date: {target_date}")
print(f"service: {svc['name']} ({svc['duration_min']} min)")
print(f"shop_hours: {hours}")
print()

for barber in BAR["barbers"]:
    if not barber.get("active") or not barber.get("accepting_bookings"):
        continue
    if service_id not in barber.get("supported_service_ids", []):
        continue

    booked = []
    for appt in APPTS.get("appointments", []):
        if appt.get("date") != target_date or appt.get("barber_id") != barber["id"]:
            continue
        st = hm(appt["start_time"])
        en = hm(appt["end_time"])
        booked.append((st, en))

    slots = []
    cur = open_dt
    while cur + duration <= close_dt:
        end = cur + duration
        if not any(overlaps(cur, end, b0, b1) for b0, b1 in booked):
            slots.append(cur.strftime("%H:%M"))
        cur += step

    print(f"{barber['display_name']}:")
    if slots:
        print("  " + ", ".join(slots))
    else:
        print("  NO_SLOTS")
    print()
