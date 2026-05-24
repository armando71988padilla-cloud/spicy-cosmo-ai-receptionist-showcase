#!/usr/bin/env python3
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse, parse_qs
import urllib.request
import urllib.error

HOST = "0.0.0.0"
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8890
ROOT = Path(__file__).resolve().parent
REQUESTS_FILE = ROOT / "data" / "shop_confirmation_requests.json"
EVENT_LOG_FILE = ROOT / "data" / "activity_log.jsonl"
BARBERS_FILE = ROOT / "config" / "barbers.json"
VIEWER_HEADER_CANDIDATES = [
    "CF-Access-Authenticated-User-Email",
    "Cf-Access-Authenticated-User-Email",
    "X-Auth-Request-Email",
    "X-Forwarded-Email",
    "Remote-User",
]

def append_event(kind, payload):
    rec = {
        "ts": datetime.now().isoformat(timespec="seconds"),
        "kind": kind,
    }
    if isinstance(payload, dict):
        rec.update(payload)

    EVENT_LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    with EVENT_LOG_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")

def read_events(limit=50):
    if not EVENT_LOG_FILE.exists():
        return {"ok": True, "events": [], "count": 0}

    try:
        lines = EVENT_LOG_FILE.read_text(encoding="utf-8").splitlines()
    except Exception:
        return {"ok": False, "error": "could not read activity log"}

    try:
        limit = int(limit)
    except Exception:
        limit = 50

    limit = max(1, min(limit, 500))
    events = []

    for line in lines[-limit:]:
        try:
            events.append(json.loads(line))
        except Exception:
            continue

    events.reverse()
    return {"ok": True, "events": events, "count": len(events)}


def read_request_store():
    if not REQUESTS_FILE.exists():
        return {"requests": []}
    try:
        data = json.loads(REQUESTS_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {"requests": []}
    if not isinstance(data, dict):
        return {"requests": []}
    reqs = data.get("requests", [])
    if not isinstance(reqs, list):
        reqs = []
    data["requests"] = reqs
    return data

def write_request_store(data):
    REQUESTS_FILE.parent.mkdir(parents=True, exist_ok=True)
    REQUESTS_FILE.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

def list_requests(status_filter="open"):
    data = read_request_store()
    reqs = list(data.get("requests", []))

    if status_filter and status_filter not in ("all", "*"):
        if status_filter == "open":
            reqs = [r for r in reqs if (r.get("status") or "").strip().lower() != "handled"]
        else:
            want = status_filter.strip().lower()
            reqs = [r for r in reqs if (r.get("status") or "").strip().lower() == want]

    reqs.sort(key=lambda r: (r.get("created_at") or "", r.get("id") or ""), reverse=True)
    return {"ok": True, "requests": reqs, "count": len(reqs)}

def update_request(request_id, status=None, staff_notes=None):
    data = read_request_store()
    reqs = data.get("requests", [])
    now = datetime.now().isoformat(timespec="seconds")

    for r in reqs:
        if r.get("id") != request_id:
            continue

        if status is not None:
            r["status"] = status
            if str(status).strip().lower() == "handled":
                r["handled_at"] = now
            else:
                r.pop("handled_at", None)

        if staff_notes is not None:
            r["staff_notes"] = staff_notes

        r["updated_at"] = now
        write_request_store(data)
        return {"ok": True, "request": r}

    return {"ok": False, "error": "request not found"}

def create_request(payload):
    data = read_request_store()
    reqs = data.get("requests", [])
    now = datetime.now()
    req_id = "confirm_" + now.strftime("%Y%m%d_%H%M%S_%f")[:-3]

    rec = {
        "id": req_id,
        "created_at": now.isoformat(timespec="seconds"),
        "session_id": str(payload.get("session_id") or "voice_review"),
        "status": str(payload.get("status") or "needs_shop_confirmation"),
        "unlisted_service": str(payload.get("unlisted_service") or ""),
        "listed_service_id": str(payload.get("listed_service_id") or ""),
        "date": str(payload.get("date") or ""),
        "time": str(payload.get("time") or ""),
        "barber_id": str(payload.get("barber_id") or ""),
        "client_name": str(payload.get("client_name") or ""),
        "phone": str(payload.get("phone") or ""),
        "notes": str(payload.get("notes") or "")
    }

    if "staff_notes" in payload:
        rec["staff_notes"] = str(payload.get("staff_notes") or "")

    reqs.insert(0, rec)
    data["requests"] = reqs
    write_request_store(data)
    return {"ok": True, "request": rec}

def run_json(cmd):
    proc = subprocess.run(cmd, capture_output=True, text=True)
    body = (proc.stdout or proc.stderr or "").strip()
    try:
        data = json.loads(body) if body else {"ok": False, "error": "empty response"}
    except Exception:
        data = {"ok": False, "error": body or "invalid json response"}
    return proc.returncode, data



def proxy_json(url, payload):
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            try:
                data = json.loads(raw) if raw else {"ok": False, "error": "empty response"}
            except Exception:
                data = {"ok": False, "error": raw or "invalid json response"}
            return resp.status, data
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")
        try:
            data = json.loads(raw) if raw else {"ok": False, "error": f"http {e.code}"}
        except Exception:
            data = {"ok": False, "error": raw or f"http {e.code}"}
        return e.code, data
    except Exception as e:
        return 502, {"ok": False, "error": str(e)}

def read_barber_store():
    if not BARBERS_FILE.exists():
        return {"barbers": []}
    try:
        data = json.loads(BARBERS_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {"barbers": []}
    if not isinstance(data, dict):
        return {"barbers": []}
    barbers = data.get("barbers", [])
    if not isinstance(barbers, list):
        barbers = []
    data["barbers"] = barbers
    return data

def admin_email_set():
    data = read_barber_store()
    raw = data.get("admin_emails", [])
    if not isinstance(raw, list):
        return set()
    return {str(x).strip().lower() for x in raw if str(x).strip()}

def list_staff(active_only=False):
    data = read_barber_store()
    staff = []

    for raw in data.get("barbers", []):
        if not isinstance(raw, dict):
            continue

        barber_id = str(raw.get("id") or "").strip()
        if not barber_id:
            continue

        item = {
            "id": barber_id,
            "barber_id": barber_id,
            "display_name": str(raw.get("display_name") or barber_id.replace("_", " ").title()).strip(),
            "email": str(raw.get("email") or "").strip(),
            "phone": str(raw.get("phone") or "").strip(),
            "role": str(raw.get("role") or "barber").strip() or "barber",
            "active": bool(raw.get("active", True)),
        }

        if active_only and not item["active"]:
            continue

        staff.append(item)

    staff.sort(key=lambda s: (0 if s.get("role") == "owner_admin" else 1, s.get("display_name", "").lower(), s.get("barber_id", "")))
    return {"ok": True, "staff": staff, "count": len(staff)}

def find_staff_by_email(email):
    want = (email or "").strip().lower()
    if not want:
        return None

    for item in list_staff(active_only=False).get("staff", []):
        if (item.get("email") or "").strip().lower() == want:
            return item

    return None

def request_host(handler):
    return (handler.headers.get("Host") or "").strip().lower()

def request_origin(handler):
    return (handler.headers.get("Origin") or "").strip().lower()

def is_local_request(handler):
    host = request_host(handler)
    origin = request_origin(handler)
    return (
        host.startswith("127.0.0.1")
        or host.startswith("localhost")
        or origin.startswith("http://127.0.0.1")
        or origin.startswith("http://localhost")
    )

def viewer_from_request(handler, qs=None):
    qs = qs or {}
    header_email = ""

    for header in VIEWER_HEADER_CANDIDATES:
        value = handler.headers.get(header)
        if value and value.strip():
            header_email = value.strip().lower()
            break

    if header_email and header_email in admin_email_set():
        viewer = {
            "id": "",
            "barber_id": "",
            "display_name": "Owner / Admin",
            "email": header_email,
            "phone": "",
            "role": "owner_admin",
            "active": True,
            "source": "admin_email_match",
        }
        return {"ok": True, "viewer": viewer}

    matched = find_staff_by_email(header_email)
    if matched:
        viewer = dict(matched)
        viewer["email"] = header_email or viewer.get("email", "")
        viewer["source"] = "header_match"
        return {"ok": True, "viewer": viewer}

    viewer = {
        "id": "",
        "barber_id": "",
        "display_name": "",
        "email": header_email,
        "phone": "",
        "role": "unknown",
        "active": False,
        "source": "unknown",
    }

    if is_local_request(handler):
        dev_email = (qs.get("viewer_email", [None])[0] or "").strip().lower()
        dev_role = (qs.get("viewer_role", [None])[0] or "").strip().lower()
        dev_barber_id = (qs.get("viewer_barber_id", [None])[0] or "").strip()

        if dev_email:
            viewer["email"] = dev_email
            matched = find_staff_by_email(dev_email)
            if matched:
                viewer.update(matched)
                viewer["email"] = dev_email
                viewer["source"] = "local_email_match"

        if dev_role in {"owner_admin", "barber"}:
            viewer["role"] = dev_role
            viewer["active"] = True
            viewer["source"] = "local_override"

        if dev_barber_id:
            viewer["id"] = dev_barber_id
            viewer["barber_id"] = dev_barber_id
            if not viewer.get("display_name"):
                viewer["display_name"] = dev_barber_id.replace("_", " ").title()
            if viewer.get("role") == "unknown":
                viewer["role"] = "barber"
            viewer["active"] = True
            viewer["source"] = "local_override"

        if viewer["role"] == "unknown":
            viewer.update({
                "display_name": "Local Owner / Admin",
                "role": "owner_admin",
                "active": True,
                "source": "local_fallback",
            })

    return {"ok": True, "viewer": viewer}

class Handler(BaseHTTPRequestHandler):

    def _send(self, code, data):
        raw = json.dumps(data, indent=2).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        origin = self.headers.get("Origin", "")
        if origin == "https://admin.example.com":
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Credentials", "true")
        else:
            self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, CF-Access-Authenticated-User-Email, X-Auth-Request-Email, X-Forwarded-Email, Remote-User")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, fmt, *args):
        return

    def do_OPTIONS(self):
        self.send_response(204)
        origin = self.headers.get("Origin", "")
        if origin == "https://admin.example.com":
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Credentials", "true")
        else:
            self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, CF-Access-Authenticated-User-Email, X-Auth-Request-Email, X-Forwarded-Email, Remote-User")
        self.end_headers()

    def do_GET(self):
        u = urlparse(self.path)
        qs = parse_qs(u.query)

        if u.path == "/health":
            return self._send(200, {"ok": True, "service": "spicy-cosmo-scheduler-http"})

        if u.path == "/slots":
            date_s = qs.get("date", [None])[0]
            service_id = qs.get("service_id", [None])[0]
            if not date_s or not service_id:
                return self._send(400, {"ok": False, "error": "missing date or service_id"})
            rc, data = run_json(["./scheduler_api.py", "slots", date_s, service_id])
            return self._send(200 if rc == 0 else 400, data)

        if u.path == "/schedule":
            date_s = qs.get("date", [None])[0]
            barber_id = qs.get("barber_id", [None])[0]
            viewer_info = viewer_from_request(self, qs)
            viewer = viewer_info.get("viewer", {})

            if viewer.get("role") == "barber" and viewer.get("barber_id"):
                forced_barber_id = viewer.get("barber_id")
                if barber_id and barber_id != forced_barber_id:
                    return self._send(403, {
                        "ok": False,
                        "error": "barber scope mismatch",
                        "viewer": viewer,
                        "requested_barber_id": barber_id,
                    })
                barber_id = forced_barber_id

            if not date_s:
                return self._send(400, {"ok": False, "error": "missing date"})

            cmd = ["./scheduler_api.py", "schedule", date_s]
            if barber_id:
                cmd.append(barber_id)

            rc, data = run_json(cmd)
            if isinstance(data, dict):
                data.setdefault("viewer", viewer)
                data.setdefault("staff", list_staff(active_only=True).get("staff", []))
                data.setdefault("enforced_barber_id", barber_id or "")
            return self._send(200 if rc == 0 else 400, data)

        if u.path == "/staff":
            active_only = (qs.get("active_only", ["1"])[0] or "1").strip().lower() not in ("0", "false", "no")
            data = list_staff(active_only=active_only)
            return self._send(200, data)

        if u.path == "/viewer":
            data = viewer_from_request(self, qs)
            return self._send(200, data)

        if u.path == "/requests":
            status_filter = qs.get("status", ["open"])[0]
            data = list_requests(status_filter)
            return self._send(200, data)

        if u.path == "/events":
            limit = qs.get("limit", ["50"])[0]
            data = read_events(limit)
            return self._send(200 if data.get("ok") else 500, data)

        return self._send(404, {"ok": False, "error": "not found"})

    def do_POST(self):
        u = urlparse(self.path)
        qs = parse_qs(u.query)

        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length).decode("utf-8", errors="replace")

        try:
            body = json.loads(raw) if raw else {}
        except Exception:
            return self._send(400, {"ok": False, "error": "invalid json body"})

        if u.path == "/transcribe_audio":
            code, data = proxy_json("http://127.0.0.1:8895/transcribe_audio", body)
            return self._send(code if isinstance(code, int) and 100 <= code <= 599 else 502, data)

        if u.path == "/book":
            required = ["date", "barber_id", "service_id", "start_time", "client_name", "phone"]
            missing = [k for k in required if not body.get(k)]
            if missing:
                return self._send(400, {"ok": False, "error": f"missing fields: {', '.join(missing)}"})

            cmd = [
                "./scheduler_api.py", "book",
                body["date"],
                body["barber_id"],
                body["service_id"],
                body["start_time"],
                body["client_name"],
                body["phone"],
            ]
            if body.get("notes"):
                cmd.append(body["notes"])

            rc, data = run_json(cmd)
            append_event("book", {
                "ok": rc == 0,
                "client_name": body["client_name"],
                "phone": body["phone"],
                "date": body["date"],
                "barber_id": body["barber_id"],
                "service_id": body["service_id"],
                "start_time": body["start_time"],
                "response": data,
            })
            return self._send(200 if rc == 0 else 400, data)

        if u.path == "/cancel":
            appt_id = body.get("appointment_id")
            if not appt_id:
                return self._send(400, {"ok": False, "error": "missing appointment_id"})

            rc, data = run_json(["./scheduler_api.py", "cancel", appt_id])
            append_event("cancel", {
                "ok": rc == 0,
                "appointment_id": appt_id,
                "response": data,
            })
            return self._send(200 if rc == 0 else 400, data)

        if u.path == "/reschedule":
            required = ["appointment_id", "date", "barber_id", "start_time"]
            missing = [k for k in required if not body.get(k)]
            if missing:
                return self._send(400, {"ok": False, "error": f"missing fields: {', '.join(missing)}"})

            rc, data = run_json([
                "./scheduler_api.py", "reschedule",
                body["appointment_id"],
                body["date"],
                body["barber_id"],
                body["start_time"],
            ])
            append_event("reschedule", {
                "ok": rc == 0,
                "appointment_id": body["appointment_id"],
                "date": body["date"],
                "barber_id": body["barber_id"],
                "start_time": body["start_time"],
                "response": data,
            })
            return self._send(200 if rc == 0 else 400, data)

        if u.path == "/update_notes":
            appt_id = body.get("appointment_id")
            if not appt_id:
                return self._send(400, {"ok": False, "error": "missing appointment_id"})

            cmd = ["./scheduler_api.py", "update_notes", appt_id]
            if "notes" in body:
                cmd.append(body.get("notes", ""))

            rc, data = run_json(cmd)
            append_event("update_notes", {
                "ok": rc == 0,
                "appointment_id": appt_id,
                "notes": body.get("notes", ""),
                "response": data,
            })
            return self._send(200 if rc == 0 else 400, data)

        if u.path == "/block_time":
            required = ["date", "barber_id", "start_time", "end_time", "label"]
            missing = [k for k in required if not body.get(k)]
            if missing:
                return self._send(400, {"ok": False, "error": f"missing fields: {', '.join(missing)}"})

            viewer_info = viewer_from_request(self, qs)
            viewer = viewer_info.get("viewer", {})

            if viewer.get("role") == "barber" and viewer.get("barber_id"):
                if body["barber_id"] != viewer.get("barber_id"):
                    return self._send(403, {
                        "ok": False,
                        "error": "barber scope mismatch",
                        "viewer": viewer,
                        "requested_barber_id": body["barber_id"],
                    })

            cmd = [
                "./scheduler_api.py", "block_time",
                body["date"],
                body["barber_id"],
                body["start_time"],
                body["end_time"],
                body["label"],
                body.get("status", "blocked"),
            ]
            if body.get("notes"):
                cmd.append(body["notes"])

            rc, data = run_json(cmd)
            append_event("block_time", {
                "ok": rc == 0,
                "date": body["date"],
                "barber_id": body["barber_id"],
                "start_time": body["start_time"],
                "end_time": body["end_time"],
                "label": body["label"],
                "status": body.get("status", "blocked"),
                "notes": body.get("notes", ""),
                "response": data,
            })
            return self._send(200 if rc == 0 else 400, data)

        if u.path == "/request_create":
            data = create_request(body or {})
            req = data.get("request", {}) if isinstance(data, dict) else {}
            append_event("request_create", {
                "ok": bool(data.get("ok")),
                "request_id": req.get("id", ""),
                "status": req.get("status", ""),
                "client_name": req.get("client_name", ""),
                "phone": req.get("phone", ""),
                "date": req.get("date", ""),
                "time": req.get("time", ""),
                "barber_id": req.get("barber_id", ""),
                "listed_service_id": req.get("listed_service_id", ""),
                "unlisted_service": req.get("unlisted_service", ""),
                "notes": req.get("notes", ""),
                "response": data,
            })
            return self._send(200 if data.get("ok") else 400, data)

        if u.path == "/remove_block":
            required = ["barber_id", "block_id"]
            missing = [k for k in required if not body.get(k)]
            if missing:
                return self._send(400, {"ok": False, "error": f"missing fields: {', '.join(missing)}"})

            viewer_info = viewer_from_request(self, qs)
            viewer = viewer_info.get("viewer", {})

            if viewer.get("role") == "barber" and viewer.get("barber_id"):
                if body["barber_id"] != viewer.get("barber_id"):
                    return self._send(403, {
                        "ok": False,
                        "error": "barber scope mismatch",
                        "viewer": viewer,
                        "requested_barber_id": body["barber_id"],
                    })

            rc, data = run_json([
                "./scheduler_api.py", "remove_block",
                body["barber_id"],
                body["block_id"],
            ])
            append_event("remove_block", {
                "ok": rc == 0,
                "barber_id": body["barber_id"],
                "block_id": body["block_id"],
                "response": data,
            })
            return self._send(200 if rc == 0 else 400, data)

            viewer_info = viewer_from_request(self, qs)
            viewer = viewer_info.get("viewer", {})

            if viewer.get("role") == "barber" and viewer.get("barber_id"):
                if body["barber_id"] != viewer.get("barber_id"):
                    return self._send(403, {
                        "ok": False,
                        "error": "barber scope mismatch",
                        "viewer": viewer,
                        "requested_barber_id": body["barber_id"],
                    })

            rc, data = run_json([
                "./scheduler_api.py", "remove_block",
                body["barber_id"],
                body["block_id"],
            ])
            append_event("remove_block", {
                "ok": rc == 0,
                "barber_id": body["barber_id"],
                "block_id": body["block_id"],
                "response": data,
            })
            return self._send(200 if rc == 0 else 400, data)

        if u.path == "/request_update":
            request_id = body.get("request_id")
            if not request_id:
                return self._send(400, {"ok": False, "error": "missing request_id"})

            status = body["status"] if "status" in body else None
            staff_notes = body["staff_notes"] if "staff_notes" in body else None

            data = update_request(request_id, status=status, staff_notes=staff_notes)
            append_event("request_update", {
                "ok": bool(data.get("ok")),
                "request_id": request_id,
                "status": status,
                "staff_notes": staff_notes,
                "response": data,
            })
            return self._send(200 if data.get("ok") else 404, data)

        return self._send(404, {"ok": False, "error": "not found"})

HTTPServer((HOST, PORT), Handler).serve_forever()
