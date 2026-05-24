#!/usr/bin/env python3
import json, sys
from pathlib import Path

p = Path("data/appointments.json")
j = json.loads(p.read_text(encoding="utf-8"))

if len(sys.argv) != 2:
    print("usage: ./cancel_appointment.py appointment_id")
    sys.exit(1)

appt_id = sys.argv[1]
before = len(j.get("appointments", []))

j["appointments"] = [
    a for a in j.get("appointments", [])
    if a.get("id") != appt_id
]

after = len(j["appointments"])

if after == before:
    print(f"ERROR: appointment not found: {appt_id}")
    sys.exit(2)

p.write_text(json.dumps(j, indent=2) + "\n", encoding="utf-8")
print(f"CANCELED: {appt_id}")
