#!/usr/bin/env python3
import json
from pathlib import Path
from datetime import datetime

p = Path("data/appointments.json")
j = json.loads(p.read_text(encoding="utf-8"))

demo_names = {"Demo Client", "HttpTest", "SelfTest", "TestClient", "ClashTest", "ApiTest"}
demo_phones = {"000-000-0000", "111-222-3333", "222-333-4444", "333-444-5555", "555-000-1111", "999-999-9999"}
demo_notes = {"demo blocker"}

before = j.get("appointments", [])
ts = datetime.now().strftime("%Y%m%d_%H%M%S")
backup = p.with_name(f"appointments.json.bak_{ts}")
backup.write_text(json.dumps(j, indent=2) + "\n", encoding="utf-8")

kept = []
removed = []

for a in before:
    if (
        a.get("client_name") in demo_names
        or a.get("phone") in demo_phones
        or a.get("notes") in demo_notes
    ):
        removed.append(a)
    else:
        kept.append(a)

j["appointments"] = kept
p.write_text(json.dumps(j, indent=2) + "\n", encoding="utf-8")

print(f"BACKUP: {backup}")
print(f"REMOVED: {len(removed)}")
for a in removed:
    print(f" - {a.get('id')} | {a.get('client_name')} | {a.get('date')} {a.get('start_time')}-{a.get('end_time')}")
print(f"REMAINING: {len(kept)}")
