#!/usr/bin/env python3
import json, sys
from pathlib import Path
from datetime import datetime

ROOT = Path.home() / "citadel-ai/experiments/spicy-cosmo-ai"
BIZ = json.loads((ROOT / "config/business_profile.json").read_text())
BAR = json.loads((ROOT / "config/barbers.json").read_text())
APPTS = json.loads((ROOT / "data/appointments.json").read_text())

if len(sys.argv) != 3:
    print("usage: ./check_availability.py YYYY-MM-DD service_id")
    sys.exit(1)

target_date = sys.argv[1]
service_id = sys.argv[2]

dt = datetime.strptime(target_date, "%Y-%m-%d")
weekday = dt.strftime("%A").lower()
hours = BIZ["hours"].get(weekday, "closed")

svc = next((x for x in BIZ["services"] if x["id"] == service_id), None)
if not svc:
    print(f"ERROR: unknown service_id: {service_id}")
    sys.exit(2)

print(f"date: {target_date}")
print(f"weekday: {weekday}")
print(f"shop_hours: {hours}")
print(f"service: {svc['name']} ({svc['duration_min']} min, ${svc['price_usd']})")
print()

if hours == "closed":
    print("SHOP_CLOSED")
    sys.exit(0)

for barber in BAR["barbers"]:
    if not barber.get("active") or not barber.get("accepting_bookings"):
        continue
    if service_id not in barber.get("supported_service_ids", []):
        continue

    count = 0
    for appt in APPTS.get("appointments", []):
        if appt.get("date") == target_date and appt.get("barber_id") == barber["id"]:
            count += 1

    print(f"{barber['display_name']}: OPEN {hours} | bookings_on_date={count}")
