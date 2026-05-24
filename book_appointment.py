#!/usr/bin/env python3
import json, sys
from pathlib import Path
from datetime import datetime, timedelta

ROOT = Path.home() / "citadel-ai/experiments/spicy-cosmo-ai"
BIZ = json.loads((ROOT / "config/business_profile.json").read_text())
BAR = json.loads((ROOT / "config/barbers.json").read_text())
APPT_PATH = ROOT / "data/appointments.json"
APPTS = json.loads(APPT_PATH.read_text())

def hm(s): return datetime.strptime(s, "%H:%M")
def overlaps(a0, a1, b0, b1): return a0 < b1 and b0 < a1

if len(sys.argv) not in (7, 8):
    print("usage: ./book_appointment.py YYYY-MM-DD barber_id service_id HH:MM client_name phone [notes]")
    sys.exit(1)

date_s, barber_id, service_id, start_s, client_name, phone = sys.argv[1:7]
notes = sys.argv[7] if len(sys.argv) == 8 else ""

svc = next((x for x in BIZ["services"] if x["id"] == service_id), None)
if not svc:
    print(f"ERROR: unknown service_id: {service_id}")
    sys.exit(2)

barber = next((b for b in BAR["barbers"] if b["id"] == barber_id and b.get("active")), None)
if not barber:
    print(f"ERROR: unknown/inactive barber_id: {barber_id}")
    sys.exit(3)

if service_id not in barber.get("supported_service_ids", []):
    print(f"ERROR: barber {barber_id} does not support {service_id}")
    sys.exit(4)

day = datetime.strptime(date_s, "%Y-%m-%d")
weekday = day.strftime("%A").lower()
hours = BIZ["hours"].get(weekday, "closed")
if hours == "closed":
    print("ERROR: shop closed on that date")
    sys.exit(5)

open_s, close_s = hours.split("-")
start_dt = hm(start_s)
end_dt = start_dt + timedelta(minutes=svc["duration_min"])
if start_dt < hm(open_s) or start_dt >= hm(close_s):
    print("ERROR: appointment starts outside shop hours")
    sys.exit(6)

for appt in APPTS.get("appointments", []):
    if appt.get("date") != date_s or appt.get("barber_id") != barber_id:
        continue
    if overlaps(start_dt, end_dt, hm(appt["start_time"]), hm(appt["end_time"])):
        print("ERROR: slot conflict")
        sys.exit(7)

appt_id = f"{barber_id}_{date_s.replace('-','')}_{start_s.replace(':','')}_{service_id}"
APPTS["appointments"].append({
    "id": appt_id,
    "date": date_s,
    "barber_id": barber_id,
    "client_name": client_name,
    "phone": phone,
    "service_id": service_id,
    "start_time": start_s,
    "end_time": end_dt.strftime("%H:%M"),
    "status": "booked",
    "notes": notes
})

APPT_PATH.write_text(json.dumps(APPTS, indent=2) + "\n", encoding="utf-8")
print(f"BOOKED: {appt_id} {date_s} {barber_id} {start_s}-{end_dt.strftime('%H:%M')}")
