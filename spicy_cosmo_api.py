#!/usr/bin/env python3
import json
import re
import subprocess
import sys
import os
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path.home() / "citadel-ai/experiments/spicy-cosmo-ai"
EVENT_LOG_FILE = ROOT / "data/activity_log.jsonl"
UPSELL_LOG_FILE = ROOT / "data/upsell_log.jsonl"
SEMANTIC_SHADOW_LOG_FILE = ROOT / "data/semantic_shadow_log.jsonl"
RESPONSE_WRAP_LOG_FILE = ROOT / "data/response_wrap_log.jsonl"
SEMANTIC_PROBE = ROOT / "bin/spicy_guest_semantic_probe.py"
ENABLE_SEMANTIC_SHADOW = os.environ.get("SPICY_ENABLE_SEMANTIC_SHADOW", "1") == "1"
ENABLE_RESPONSE_WRAP = os.environ.get("SPICY_ENABLE_RESPONSE_WRAP", "0") == "1"
RESPONSE_WRAP_TIMEOUT = int(os.environ.get("SPICY_RESPONSE_WRAP_TIMEOUT", "20"))


def append_activity_event(kind: str, payload=None):
    rec = {
        "ts": datetime.now().isoformat(timespec="seconds"),
        "kind": kind,
        "source": "chat",
    }
    if isinstance(payload, dict):
        rec.update(payload)

    EVENT_LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    with EVENT_LOG_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def append_semantic_shadow_event(payload=None):
    rec = {
        "ts": datetime.now().isoformat(timespec="seconds"),
        "kind": "semantic_shadow",
        "source": "chat",
    }
    if isinstance(payload, dict):
        rec.update(payload)

    SEMANTIC_SHADOW_LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    with SEMANTIC_SHADOW_LOG_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def append_response_wrap_event(payload=None):
    rec = {
        "ts": datetime.now().isoformat(timespec="seconds"),
        "kind": "response_wrap",
        "source": "chat",
    }
    if isinstance(payload, dict):
        rec.update(payload)

    RESPONSE_WRAP_LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    with RESPONSE_WRAP_LOG_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def semantic_shadow_parse(session_id: str, message: str):
    if not ENABLE_SEMANTIC_SHADOW:
        return None

    if not SEMANTIC_PROBE.exists():
        return {"ok": False, "error": "probe_missing"}

    sess = get_session(session_id)
    shadow_state = {
        "booking": sess.get("booking") or {},
        "last_availability": sess.get("last_availability") or {},
        "last_booked": sess.get("last_booked") or {},
        "pending_upsell": sess.get("pending_upsell") or {},
    }

    try:
        proc = subprocess.run(
            [str(SEMANTIC_PROBE), str(message)],
            input=json.dumps(shadow_state, ensure_ascii=False),
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            timeout=45,
        )
    except Exception as e:
        return {"ok": False, "error": f"probe_call_failed: {e}"}

    out = (proc.stdout or "").strip()
    err = (proc.stderr or "").strip()

    if proc.returncode != 0:
        return {
            "ok": False,
            "error": "probe_nonzero_exit",
            "returncode": proc.returncode,
            "stderr": err[:500],
            "stdout": out[:500],
        }

    try:
        parsed = json.loads(out) if out else {}
    except Exception as e:
        return {
            "ok": False,
            "error": f"probe_bad_json: {e}",
            "stdout": out[:500],
            "stderr": err[:500],
        }

    return {"ok": True, "parsed": parsed}

CFG_PATH = ROOT / "config/business_profile.json"
PROMPT_PATH = ROOT / "config/receptionist_system_prompt.txt"
SCHEDULER_API = ROOT / "scheduler_api.py"
LLM_URL = "http://127.0.0.1:8893/api/chat_any"

HOST = "0.0.0.0"
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8892

SESSIONS = {}

BOOK_WORDS = ("book", "appointment", "schedule", "reserve")
MAX_BOOKINGS_PER_SESSION = 3
AVAIL_WORDS = ("available", "availability", "opening", "openings", "slot", "slots")


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def load_text(path: Path):
    return path.read_text(encoding="utf-8")


def compact_business_facts(cfg: dict) -> dict:
    return {
        "business_name": cfg.get("business", {}).get("name", ""),
        "phone": cfg.get("business", {}).get("phone", ""),
        "address": cfg.get("business", {}).get("address", ""),
        "walk_ins_allowed": cfg.get("business", {}).get("walk_ins_allowed", False),
        "appointments_preferred": cfg.get("business", {}).get("appointments_preferred", False),
        "hours": cfg.get("hours", {}),
        "services": [
            {
                "id": s.get("id"),
                "name": s.get("name"),
                "duration_min": s.get("duration_min"),
                "price_usd": s.get("price_usd"),
            }
            for s in cfg.get("services", [])
        ],
        "faq": cfg.get("faq", []),
    }


def scheduler_json(args):
    safe_args = [str(x) for x in args]
    proc = subprocess.run(
        [str(SCHEDULER_API), *safe_args],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
    )
    body = (proc.stdout or proc.stderr or "").strip()
    try:
        data = json.loads(body) if body else {"ok": False, "error": "empty scheduler response"}
    except Exception:
        data = {"ok": False, "error": body or "invalid scheduler response"}
    return proc.returncode, data


def build_llm_text(cfg: dict, prompt_text: str, message: str, extra_context: str = "") -> str:
    facts_json = json.dumps(compact_business_facts(cfg), ensure_ascii=False)
    extra = f"\n\nSCHEDULER_CONTEXT:\n{extra_context}" if extra_context else ""
    return (
        f"{prompt_text}\n\n"
        f"BUSINESS_FACTS_JSON:{facts_json}{extra}\n\n"
        f"RULES:\n"
        f"- Use only BUSINESS_FACTS_JSON and SCHEDULER_CONTEXT for business facts.\n"
        f"- Sound warm, lively, and natural.\n"
        f"- Be lightly playful, flirty and a little cheeky when it fits,and professional.\n"
        f"- Vary your wording. Do not repeat the same sentence shape over and over.\n"
        f"- Keep replies concise and receptionist-like.\n"
        f"- If live scheduler context is present, trust it.\n\n"
        f"CUSTOMER MESSAGE: {message}\n"
        f"RECEPTIONIST REPLY:"
    )
def llm_reply(cfg: dict, prompt_text: str, message: str, extra_context: str = "", timeout: int = 90) -> str:
    payload = {"text": build_llm_text(cfg, prompt_text, message, extra_context)}
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        LLM_URL,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"LLM HTTP {e.code}: {body[:300]}")
    except Exception as e:
        raise RuntimeError(f"LLM call failed: {e}")

    j = json.loads(body)
    reply = j.get("reply") or j.get("text") or j.get("response")
    if not reply:
        raise RuntimeError("LLM returned no reply")
    return str(reply)


def minutes_from_hhmm(hhmm: str) -> int:
    dt = datetime.strptime(hhmm, "%H:%M")
    return dt.hour * 60 + dt.minute


def format_date_ymd(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d")


def resolve_date(text: str):
    low = text.lower().strip()
    now = datetime.now()

    # 2026-03-21
    m = re.search(r"\b(20\d{2}-\d{2}-\d{2})\b", low)
    if m:
        return m.group(1)

    # 3/21/26 or 3/21/2026
    m = re.search(r"\b(\d{1,2})/(\d{1,2})/(\d{2,4})\b", low)
    if m:
        month, day, year = map(int, m.groups())
        if year < 100:
            year += 2000
        return f"{year:04d}-{month:02d}-{day:02d}"

    # 3/21 (assume current year, roll forward if already passed)
    m = re.search(r"\b(\d{1,2})/(\d{1,2})\b", low)
    if m:
        month, day = map(int, m.groups())
        year = now.year
        try:
            dt = datetime(year, month, day)
            if dt.date() < now.date():
                year += 1
        except ValueError:
            return None
        return f"{year:04d}-{month:02d}-{day:02d}"

    months = {
        "january": 1, "february": 2, "march": 3, "april": 4,
        "may": 5, "june": 6, "july": 7, "august": 8,
        "september": 9, "october": 10, "november": 11, "december": 12
    }

    # march 21st [2026]
    m = re.search(
        r"\b(january|february|march|april|may|june|july|august|september|october|november|december)\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s*(\d{2,4}))?\b",
        low
    )
    if m:
        month = months[m.group(1)]
        day = int(m.group(2))
        year_raw = m.group(3)
        if year_raw:
            year = int(year_raw)
            if year < 100:
                year += 2000
        else:
            year = now.year
            try:
                dt = datetime(year, month, day)
                if dt.date() < now.date():
                    year += 1
            except ValueError:
                return None
        return f"{year:04d}-{month:02d}-{day:02d}"

    # 21st of march [2026]
    m = re.search(
        r"\b(\d{1,2})(?:st|nd|rd|th)?\s+of\s+(january|february|march|april|may|june|july|august|september|october|november|december)(?:\s+(\d{2,4}))?\b",
        low
    )
    if m:
        day = int(m.group(1))
        month = months[m.group(2)]
        year_raw = m.group(3)
        if year_raw:
            year = int(year_raw)
            if year < 100:
                year += 2000
        else:
            year = now.year
            try:
                dt = datetime(year, month, day)
                if dt.date() < now.date():
                    year += 1
            except ValueError:
                return None
        return f"{year:04d}-{month:02d}-{day:02d}"

    # on the 14th of this month
    m = re.search(r"\b(?:on\s+)?(?:the\s+)?(\d{1,2})(?:st|nd|rd|th)?\s+of\s+this month\b", low)
    if m:
        day = int(m.group(1))
        month = now.month
        year = now.year
        try:
            dt = datetime(year, month, day)
            if dt.date() < now.date():
                if month == 12:
                    month = 1
                    year += 1
                else:
                    month += 1
        except ValueError:
            return None
        return f"{year:04d}-{month:02d}-{day:02d}"

    if "today" in low:
        return format_date_ymd(now)
    if "tomorrow" in low:
        return format_date_ymd(now + timedelta(days=1))

    weekdays = {
        "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
        "friday": 4, "saturday": 5, "sunday": 6
    }

    for name, idx in weekdays.items():
        if f"next {name}" in low:
            delta = (idx - now.weekday()) % 7
            if delta == 0:
                delta = 7
            return format_date_ymd(now + timedelta(days=delta))

    for name, idx in weekdays.items():
        if f"this {name}" in low or re.search(rf"\b{name}\b", low):
            delta = (idx - now.weekday()) % 7
            return format_date_ymd(now + timedelta(days=delta))

    return None

def resolve_time(text: str):
    low = text.lower().strip()
    clean = (
        low.replace("a.m.", "am")
           .replace("p.m.", "pm")
           .replace("a.m", "am")
           .replace("p.m", "pm")
    )
    clean = re.sub(r"\bo\s*clock\b", "", clean)
    clean = re.sub(r"\s+", " ", clean).strip()

    m = re.search(r"\b(\d{1,2}):(\d{2})\s*(am|pm)\b", clean)
    if m:
        hh = int(m.group(1))
        mm = int(m.group(2))
        ap = m.group(3)
        if ap == "pm" and hh != 12:
            hh += 12
        if ap == "am" and hh == 12:
            hh = 0
        return f"{hh:02d}:{mm:02d}"

    m = re.search(r"\b([01]?\d|2[0-3]):([0-5]\d)\b", clean)
    if m:
        return f"{int(m.group(1)):02d}:{int(m.group(2)):02d}"

    m = re.search(r"\b(\d{1,2})\s*(am|pm)\b", clean)
    if m:
        hh = int(m.group(1))
        ap = m.group(2)
        if ap == "pm" and hh != 12:
            hh += 12
        if ap == "am" and hh == 12:
            hh = 0
        return f"{hh:02d}:00"

    hour_words = {
        "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
        "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
    }

    minute_words = {
        "zero": 0, "oh": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
        "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11,
        "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
        "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30,
        "forty": 40, "fifty": 50,
    }

    m = re.search(
        r"\b(one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\s+"
        r"(zero|oh|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty)"
        r"(?:\s+(one|two|three|four|five|six|seven|eight|nine))?\s*(am|pm)\b",
        clean
    )
    if m:
        hh = hour_words[m.group(1)]
        head = minute_words[m.group(2)]
        tail = minute_words[m.group(3)] if m.group(3) else 0

        if m.group(3):
            if head in (0, 20, 30, 40, 50):
                mm = head + tail
            else:
                mm = head
        else:
            mm = head

        if mm > 59:
            return None

        ap = m.group(4)
        if ap == "pm" and hh != 12:
            hh += 12
        if ap == "am" and hh == 12:
            hh = 0
        return f"{hh:02d}:{mm:02d}"

    m = re.search(r"\b(one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\s*(am|pm)\b", clean)
    if m:
        hh = hour_words[m.group(1)]
        ap = m.group(2)
        if ap == "pm" and hh != 12:
            hh += 12
        if ap == "am" and hh == 12:
            hh = 0
        return f"{hh:02d}:00"

    m = re.search(r"\b(?:(?:around|about|at|for|like)\s+|probably\s+like\s+)?(\d{1,2})(?:\s*|-)?ish\b", clean)
    if m:
        hh = int(m.group(1))
        if "afternoon" in clean or "evening" in clean:
            if hh != 12:
                hh += 12
        elif "morning" in clean:
            if hh == 12:
                hh = 0
        else:
            if 1 <= hh <= 7:
                hh += 12
        return f"{hh:02d}:00"

    m = re.search(r"\b(\d{1,2})\s+in the\s+(morning|afternoon|evening)\b", clean)
    if m:
        hh = int(m.group(1))
        part = m.group(2)
        if part in ("afternoon", "evening") and hh != 12:
            hh += 12
        if part == "morning" and hh == 12:
            hh = 0
        return f"{hh:02d}:00"

    m = re.search(r"\b(?:at|around|about|for|like|probably\s+like)\s+(\d{1,2})(?:\s*o\s*clock)?\b", clean)
    if m:
        hh = int(m.group(1))
        if "afternoon" in clean or "evening" in clean:
            if hh != 12:
                hh += 12
        elif "morning" in clean:
            if hh == 12:
                hh = 0
        else:
            if 1 <= hh <= 7:
                hh += 12
        return f"{hh:02d}:00"

    if re.search(r"\bnoon\b", clean):
        return "12:00"
    if "morning" in clean:
        return "10:00"
    if "afternoon" in clean:
        return "15:00"
    if "evening" in clean:
        return "17:00"

    return None

def extract_phone(text: str):
    m = re.search(r"\b\d{3}[-.\s]?\d{3}[-.\s]?\d{4}\b", text)
    return m.group(0) if m else None


def extract_name(message: str):
    text = (message or "").strip()
    text = (
        text.replace("\u2019", "'")
            .replace("\u2018", "'")
            .replace("\u201c", '"')
            .replace("\u201d", '"')
    )
    if not text:
        return None

    def clean_name(val: str, allow_single: bool = False):
        val = val.strip()
        val = re.sub(
            r"^\s*(?:no|nope|actually|sorry|correction)\s*,?\s*",
            "",
            val,
            flags=re.I,
        )
        val = re.sub(
            r"\s*(?:,|\band\b)?\s*(?:my\s+)?(?:phone|film|number|cell|contact)\b.*$",
            "",
            val,
            flags=re.I,
        )
        val = re.sub(
            r"^\s*(?:(?:today|tomorrow|tonight|monday|tuesday|wednesday|thursday|friday|saturday|sunday|am|pm)\b\s*)+",
            "",
            val,
            flags=re.I,
        )
        val = re.sub(r"\bo'?clock\b", "", val, flags=re.I)
        val = re.sub(r"\s*[,;-]?\s*\d{3}[-.\s]?\d{3}[-.\s]?\d{4}\b.*$", "", val)
        val = re.sub(r"[\.,!?:;\"()\[\]{}]+$", "", val.strip())
        val = re.sub(r"\s+", " ", val).strip()

        if re.search(r"\b(?:classic|haircut|beard|trim|fade|lucy|ryan|am|pm|o'?clock)\b", val, flags=re.I):
            return None

        parts = [w for w in val.split(" ") if w]

        if len(parts) < (1 if allow_single else 2) or len(parts) > 4:
            return None

        cleaned = []
        for p in parts:
            letters = re.sub(r"[^A-Za-z']", "", p)
            if len(letters) < 2:
                return None
            cleaned.append(letters[:1].upper() + letters[1:].lower())

        return " ".join(cleaned)

    patterns = [
        r"\bmy name is\s+([A-Za-z][A-Za-z' -]{0,60})\b",
        r"\bname is\s+([A-Za-z][A-Za-z' -]{0,60})\b",
        r"\bi am\s+([A-Za-z][A-Za-z' -]{0,60})\b",
        r"\bi'm\s+([A-Za-z][A-Za-z' -]{0,60})\b",
        r"\bim\s+([A-Za-z][A-Za-z' -]{0,60})\b",
        r"\bthis is\s+([A-Za-z][A-Za-z' -]{0,60})\b",
        r"\bbook (?:me|it) under\s+([A-Za-z][A-Za-z' -]{0,60})\b",
        r"\bput (?:me|it) under\s+([A-Za-z][A-Za-z' -]{0,60})\b",
        r"\bfor\s+([A-Za-z][A-Za-z' -]{0,60})(?=\s*(?:,|and)?\s*(?:my\s+)?(?:phone|film|number|cell|contact)\b|\s+\d{3}[-.\s]?\d{3}[-.\s]?\d{4}\b)",
    ]

    for pat in patterns:
        for m in re.finditer(pat, text, flags=re.I):
            out = clean_name(m.group(1), allow_single=True)
            if out:
                return out

    cue_matches = list(
        re.finditer(
            r"\b(.{0,100}?)(?=\s+(?:film|phone|number|cell|contact)\b)",
            text,
            flags=re.I,
        )
    )
    for m in reversed(cue_matches):
        prefix = re.sub(r"[^A-Za-z' -]", " ", m.group(1))
        prefix = re.sub(r"\s+", " ", prefix).strip()
        words = [w for w in prefix.split(" ") if w]

        for size in (4, 3, 2, 1):
            if len(words) < size:
                continue
            candidate = " ".join(words[-size:])
            out = clean_name(candidate, allow_single=(size == 1))
            if out:
                return out

    if "\n" in text:
        return None

    if re.search(r"\d", text):
        return None

    candidate = re.sub(r"[^A-Za-z' -]", " ", text)
    candidate = re.sub(r"\s+", " ", candidate).strip()
    low_candidate = candidate.lower()

    phrase_blockers = [
        "did you", "can you", "cancel it", "move it", "change it", "switch it",
        "reschedule it", "your earliest", "your latest", "what time", "what day",
        "i want", "book me", "appointment", "availability", "openings"
    ]
    if any(x in low_candidate for x in phrase_blockers):
        return None

    tokens = [t for t in candidate.split(" ") if t]

    banned = {
        "i","want","book","appointment","haircut","fade","skin","trim","beard","shave",
        "wax","waxing","facial","today","tomorrow","monday","tuesday","wednesday",
        "thursday","friday","saturday","sunday","around","with","for","on","at",
        "yes","yeah","yep","sure","okay","ok","hello","hi","please","thanks","thank",
        "number","phone","call","available","availability","slot","openings",
        "that","one","first","second","third","option","works","did","you","cancel",
        "it","your","earliest","latest","move","change","switch","reschedule",
        "make","time","day","earlier","later","closer","near"
    }

    if 2 <= len(tokens) <= 4 and all(t.lower() not in banned for t in tokens):
        out = clean_name(candidate)
        if out:
            return out

    return None

def extract_barber(text: str):
    low = text.lower()
    if "lucy" in low:
        return "lucy"
    if "ryan" in low:
        return "ryan"
    return None


def extract_notes(text: str):
    m = re.search(r"\bnotes?\s*[:\-]\s*(.+)$", text, flags=re.I)
    if m:
        return m.group(1).strip()
    return None


def service_aliases(cfg: dict):
    out = {}
    for svc in cfg.get("services", []):
        sid = svc["id"]
        name = svc["name"].lower()
        out[name] = sid
    out.update({
        "haircut": "classic_cut",
        "classic haircut": "classic_cut",
        "cut": "classic_cut",
        "skin fade": "skin_fade",
        "fade": "skin_fade",
        "beard trim": "beard_trim",
        "beard": "beard_trim",
        "haircut and beard trim": "cut_and_beard",
        "cut and beard": "cut_and_beard",
    })
    return out


def extract_service_id(text: str, cfg: dict):
    low = text.lower()
    negated_beard = (
        bool(re.search(r"\b(?:no|without|skip|pass on)\s+(?:a\s+)?beard(?:\s+(?:trim|cleanup|clean up|line up|lineup|shape up|shape-up))?\b", low))
        or bool(re.search(r"\b(?:don't|do not|dont)\s+want\s+(?:a\s+)?beard(?:\s+(?:trim|cleanup|clean up|line up|lineup|shape up|shape-up))?\b", low))
    )

    aliases = service_aliases(cfg)
    for phrase, sid in sorted(aliases.items(), key=lambda kv: len(kv[0]), reverse=True):
        if phrase in low:
            if negated_beard and sid in {"beard_trim", "cut_and_beard"}:
                continue
            return sid

    has_skin_fade = "skin fade" in low
    has_beard = (not negated_beard) and any(x in low for x in [
        "beard trim",
        "beard cleanup",
        "beard clean up",
        "beard line up",
        "beard lineup",
        "beard shape up",
        "beard shape-up",
    ])
    has_haircut = any(x in low for x in [
        "classic haircut",
        "classic cut",
        "haircut",
        "hair cut",
    ])

    if has_haircut and has_beard:
        return "cut_and_beard"
    if has_skin_fade:
        return "skin_fade"
    if has_beard:
        return "beard_trim"
    if has_haircut:
        return "classic_cut"

    return None


def service_label(cfg: dict, service_id: str) -> str:
    for svc in cfg.get("services", []):
        if svc.get("id") == service_id:
            return svc.get("name", service_id)
    return service_id


def summarize_slots(slots_data: dict, limit: int = 4) -> str:
    parts = []
    for barber in slots_data.get("barbers", []):
        slots = barber.get("slots", [])
        shown = ", ".join(slots[:limit]) if slots else "no open slots"
        parts.append(f"{barber.get('display_name')}: {shown}")
    return " | ".join(parts)


def summarize_slots_near_time(slots_data: dict, requested_time: str, limit_per_barber: int = 4) -> str:
    target = minutes_from_hhmm(requested_time)
    parts = []

    for barber in slots_data.get("barbers", []):
        slots = barber.get("slots", [])
        ranked = sorted(slots, key=lambda s: abs(minutes_from_hhmm(s) - target))
        ranked = ranked[:limit_per_barber]
        shown = ", ".join(ranked) if ranked else "no open slots"
        parts.append(f"{barber.get('display_name')}: {shown}")

    return " | ".join(parts)


def suggested_slots(slots_data: dict, requested_time, requested_barber, limit: int = 3):
    candidates = []
    target = minutes_from_hhmm(requested_time) if requested_time else None
    for barber in slots_data.get("barbers", []):
        if requested_barber and barber.get("id") != requested_barber:
            continue
        for slot in barber.get("slots", []):
            dist = abs(minutes_from_hhmm(slot) - target) if target is not None else 0
            candidates.append((dist, barber.get("display_name"), barber.get("id"), slot))
    candidates.sort(key=lambda x: (x[0], x[1], x[3]))
    return candidates[:limit]


def exact_slot_barber(slots_data: dict, requested_time: str, requested_barber):
    for barber in slots_data.get("barbers", []):
        if requested_barber and barber.get("id") != requested_barber:
            continue
        if requested_time in barber.get("slots", []):
            return barber.get("id"), barber.get("display_name")
    return None, None


def get_session(session_id: str) -> dict:
    return SESSIONS.setdefault(session_id, {"booking": {}})


def clear_booking(session_id: str):
    SESSIONS.setdefault(session_id, {})["booking"] = {}

def remember_last_booked(session_id: str, appt: dict, appointment_id: str = ""):
    sess = get_session(session_id)
    data = dict(appt or {})
    data["appointment_id"] = appointment_id or data.get("appointment_id") or data.get("id") or (
        f"{data.get('barber_id','')}_{str(data.get('date','')).replace('-','')}_{str(data.get('time') or data.get('start_time') or '').replace(':','')}_{data.get('service_id','')}"
    )
    data["status"] = data.get("status") or "booked"
    sess["last_booked"] = data
    sess.pop("pending_cancel", None)
    sess.pop("pending_reschedule", None)
    clear_pending_upsell(session_id)
    sess.pop("shop_confirm", None)
    clear_booking(session_id)

def session_booked_ids(session_id: str):
    sess = get_session(session_id)
    items = sess.get("booked_ids")
    if not isinstance(items, list):
        items = []
        sess["booked_ids"] = items
    return items

def note_session_booking(session_id: str, appointment_id: str):
    appt_id = (appointment_id or "").strip()
    if not appt_id:
        return
    items = session_booked_ids(session_id)
    if appt_id not in items:
        items.append(appt_id)

def forget_session_booking(session_id: str, appointment_id: str):
    appt_id = (appointment_id or "").strip()
    if not appt_id:
        return
    sess = get_session(session_id)
    items = [x for x in session_booked_ids(session_id) if x != appt_id]
    sess["booked_ids"] = items

def session_booking_limit_reply(session_id: str):
    count = len(session_booked_ids(session_id))
    if count < MAX_BOOKINGS_PER_SESSION:
        return None
    return (
        f"For now, I can only place up to {MAX_BOOKINGS_PER_SESSION} bookings in one chat session. "
        f"If you need more for family or a group, start a fresh session or contact the shop directly."
    )

def customer_notes_ack(notes: str) -> str:
    txt = str(notes or "").strip()
    if not txt:
        return ""

    hidden_prefixes = (
        "upsell add-on tied to appointment ",
    )
    low = txt.lower()
    if any(low.startswith(prefix) for prefix in hidden_prefixes):
        return ""

    return f" I added your note: {txt}."


def apply_reschedule_time_hint(message: str, parsed_time: str, reference_time: str = "") -> str:
    move_time = (parsed_time or "").strip()
    if not move_time:
        return ""

    low_msg = (message or "").lower()
    if re.search(r"\b(?:am|pm|morning|afternoon|evening)\b", low_msg):
        return move_time

    try:
        hh, mm = map(int, move_time.split(":"))
        current_hh = int(reference_time.split(":")[0]) if ":" in reference_time else 0
        if 1 <= hh <= 7 and current_hh >= 12:
            return f"{hh + 12:02d}:{mm:02d}"
    except Exception:
        return move_time

    return move_time


def recent_booking_reply(cfg: dict, session_id: str, message: str):
    sess = get_session(session_id)
    recent = sess.get("last_booked") or {}
    pending = sess.get("pending_cancel") or {}
    pending_move = sess.get("pending_reschedule") or {}

    low = (message or "").lower()

    name_guess = extract_name(message) or ""
    low_for_actions = low
    if name_guess:
        low_for_actions = re.sub(r"\b" + re.escape(name_guess.lower()) + r"\b", " ", low_for_actions)
        low_for_actions = re.sub(r"\s+", " ", low_for_actions).strip()

    cancelish = bool(re.search(r"\b(cancel|delete|remove|drop)\b", low_for_actions)) or "call it off" in low_for_actions or "scratch it" in low_for_actions
    statusish = bool(re.search(r"\b(did you cancel|is it canceled|was that canceled|is that canceled|am i still booked|do i still have|is that still booked)\b", low_for_actions))
    moved_statusish = bool(re.search(r"\b(did you move|did you reschedule|is that moved|was that moved|did that get moved)\b", low_for_actions))
    confirmish = is_affirmative(message) or bool(re.search(r"\b(confirm|yes cancel|cancel it|cancel my booking|yes move|yes reschedule|go ahead|do it|do that|please do|yes please|sounds good|that works)\b", low_for_actions))
    negative = bool(re.search(r"\b(no|nope|never mind|keep it|leave it|leave it alone|don't cancel|do not cancel|don't move|do not move|keep the original|keep it where it is)\b", low_for_actions))
    rescheduleish = bool(re.search(r"\b(reschedule|move|change|switch)\b", low_for_actions)) or "make it" in low_for_actions

    new_date = resolve_date(message)
    new_time = resolve_time(message)
    new_barber = extract_barber(message)

    if (cancelish or rescheduleish) and not recent and not pending and not pending_move:
        if rescheduleish:
            return "For now, I can only move the most recent booking made in this same chat session."
        return "For now, I can only cancel the most recent booking made in this same chat session."

    if not recent and not pending and not pending_move:
        return None

    if statusish and recent.get("status") == "canceled":
        return f"Yes — I canceled your {service_label(cfg, recent.get('service_id',''))} with {recent.get('barber_id','').title()} on {recent.get('date','')} at {display_time(recent.get('time',''))}."

    if statusish and recent.get("status") == "booked":
        return f"Not yet — your recent {service_label(cfg, recent.get('service_id',''))} with {recent.get('barber_id','').title()} on {recent.get('date','')} at {display_time(recent.get('time',''))} is still booked."

    if moved_statusish and recent.get("_was_rescheduled"):
        return f"Yes — I moved your {service_label(cfg, recent.get('service_id',''))} with {recent.get('barber_id','').title()} to {recent.get('date','')} at {display_time(recent.get('time',''))}."

    if moved_statusish:
        return "Not yet — I haven't moved that booking."

    if pending:
        if negative:
            sess.pop("pending_cancel", None)
            return "Okay — I left that booking as-is."

        if not confirmish:
            return (
                f"I can cancel your recent {service_label(cfg, pending.get('service_id',''))} with "
                f"{pending.get('barber_id','').title()} on {pending.get('date','')} at {pending.get('time','')}. "
                f"Reply yes to confirm or no to keep it."
            )

        appt_id = pending.get("appointment_id")
        if not appt_id:
            sess.pop("pending_cancel", None)
            return "I couldn't tell which recent booking to cancel."

        rc, out = scheduler_json(["cancel", appt_id])
        if rc == 0 and out.get("ok"):
            pending["status"] = "canceled"
            sess["last_booked"] = pending
            forget_session_booking(session_id, appt_id)
            sess.pop("pending_cancel", None)
            clear_booking(session_id)
            clear_pending_upsell(session_id)
            sess.pop("shop_confirm", None)
            append_activity_event("cancel", {
                "ok": True,
                "source": "chat",
                "session_id": session_id,
                "appointment_id": appt_id,
                "client_name": pending.get("client_name", ""),
                "phone": pending.get("phone", ""),
                "date": pending.get("date", ""),
                "barber_id": pending.get("barber_id", ""),
                "service_id": pending.get("service_id", ""),
                "start_time": pending.get("time", ""),
                "response": {"ok": True, "appointment_id": appt_id},
            })
            return f"Done — you're all set. I canceled your {service_label(cfg, pending.get('service_id',''))} with {pending.get('barber_id','').title()} on {pending.get('date','')} at {display_time(pending.get('time',''))}."
        sess.pop("pending_cancel", None)
        return "I couldn't cancel that just yet. Try me again in a moment."

    if pending_move:
        if new_date:
            pending_move["date"] = new_date
        if new_time:
            reference_time = (
                pending_move.get("time", "")
                or pending_move.get("_meridiem_hint_time", "")
                or (sess.get("last_booked", {}) or {}).get("time", "")
            )
            move_time = apply_reschedule_time_hint(message, new_time, reference_time)
            pending_move["time"] = move_time
            pending_move["_meridiem_hint_time"] = move_time
        if new_barber:
            pending_move["barber_id"] = new_barber
        if negative or cancelish:
            sess.pop("pending_reschedule", None)
            return "Okay — I left that booking where it was."

        if not confirmish:
            return (
                f"I can move your recent {service_label(cfg, pending_move.get('service_id',''))} with "
                f"{pending_move.get('barber_id','').title()} to {pending_move.get('date','')} at {display_time(pending_move.get('time',''))}. "
                f"Reply yes to confirm or no to keep it where it is."
            )
        appt_id = pending_move.get("appointment_id")
        if not appt_id:
            sess.pop("pending_reschedule", None)
            return "I couldn't tell which recent booking to move."

        rc, out = scheduler_json([
            "reschedule",
            appt_id,
            pending_move.get("date", ""),
            pending_move.get("barber_id", ""),
            pending_move.get("time", ""),
        ])
        if rc == 0 and out.get("ok"):
            msg = out.get("message", "")
            m = re.search(r"NEW_ID:\s*(\S+)", msg)
            new_id = m.group(1) if m else appt_id
            forget_session_booking(session_id, appt_id)
            note_session_booking(session_id, new_id)
            pending_move["appointment_id"] = new_id
            pending_move["status"] = "booked"
            pending_move["_was_rescheduled"] = True
            sess["last_booked"] = pending_move
            sess.pop("pending_reschedule", None)
            clear_booking(session_id)
            clear_pending_upsell(session_id)
            sess.pop("shop_confirm", None)
            append_activity_event("reschedule", {
                "ok": True,
                "source": "chat",
                "session_id": session_id,
                "appointment_id": new_id,
                "previous_appointment_id": appt_id,
                "client_name": pending_move.get("client_name", ""),
                "phone": pending_move.get("phone", ""),
                "date": pending_move.get("date", ""),
                "barber_id": pending_move.get("barber_id", ""),
                "service_id": pending_move.get("service_id", ""),
                "start_time": pending_move.get("time", ""),
                "response": out,
            })
            return (
                f"Done — you're all set. I moved your {service_label(cfg, pending_move.get('service_id',''))} with "
                f"{pending_move.get('barber_id','').title()} to {pending_move.get('date','')} at {display_time(pending_move.get('time',''))}."
            )
        err = (out.get("error") or out.get("message") or "").strip()
        low_err = err.lower()

        if "slot conflict" in low_err:
            prev_time = pending_move.get("time", "")
            if prev_time:
                pending_move["_meridiem_hint_time"] = prev_time
            pending_move.pop("time", None)
            return "That new time got taken before I could finish checking it. Give me another time and I will check what is still open."

        if "appointment starts outside shop hours" in low_err:
            prev_time = pending_move.get("time", "")
            if prev_time:
                pending_move["_meridiem_hint_time"] = prev_time
            pending_move.pop("time", None)
            return "That time is outside shop hours. Give me another time and I will check what is still open."

        if "shop closed on that date" in low_err:
            return "We're closed that day. Give me another day and I’ll check what’s open."

        sess.pop("pending_reschedule", None)
        return "I couldn't move that booking just yet. Try me again in a moment."

    if rescheduleish:
        if recent.get("status") == "canceled":
            return "That booking is already canceled."

        target = dict(recent)
        if new_date:
            target["date"] = new_date
        if new_time:
            reference_time = target.get("time", "") or recent.get("time", "")
            move_time = apply_reschedule_time_hint(message, new_time, reference_time)
            target["time"] = move_time
            target["_meridiem_hint_time"] = move_time
        if new_barber:
            target["barber_id"] = new_barber

        if not any([new_date, new_time, new_barber]):
            return "Tell me the new day, time, or barber you'd like for that booking."

        sess["pending_reschedule"] = target
        return (
            f"I can move your recent {service_label(cfg, target.get('service_id',''))} with "
            f"{target.get('barber_id','').title()} to {target.get('date','')} at {display_time(target.get('time',''))}. "
            f"Reply yes to confirm or no to keep it where it is."
        )
    if not cancelish:
        return None

    if recent.get("status") == "canceled":
        return "That booking is already canceled."

    sess["pending_cancel"] = dict(recent)
    return (
        f"I can cancel your recent {service_label(cfg, recent.get('service_id',''))} with "
        f"{recent.get('barber_id','').title()} on {recent.get('date','')} at {display_time(recent.get('time',''))}. "
        f"Reply yes to confirm or no to keep it."
    )

def soften_frontdesk_reply(text: str) -> str:
    if not text:
        return text

    out = str(text).strip()

    swaps = [
        ("I can help with that.", "Absolutely — I can help with that."),
        ("You got it. Which service should I put you down for:", "You got it. Which service do you want me to line up:"),
        ("First thing I need is the service:", "First thing I need is the service you want:"),
        ("What day were you thinking for your", "What day were you hoping to come in for your"),
        ("What date would you like for your", "What day works best for your"),
        ("What time works for you on", "What time works best for you on"),
        ("What time would you like on", "What time were you aiming for on"),
        ("I can check that for you. Tell me the service and the date you want.", "Absolutely — I can check that for you. Tell me the service and the day you want, and I’ll take a look."),
        ("Would you like to book an appointment or just drop by as a walk-in?", "Want me to help you book a spot, or are you thinking walk-in?"),
        ("We'd be happy to have you in.", "We'd be glad to get you in."),
        ("appointments are always preferred", "appointments are usually the best bet"),
        ("I saved a note for the shop team", "Got it — I saved a note for the shop team"),
        ("What’s the best phone number I should attach to that note?", "What’s the best phone number to attach to that note?"),
        ("What name should I put on the note for the shop team?", "Got it. What name should I put on the note for the shop team?"),
        ("Reply yes to confirm or no to keep it.", "Just reply yes to confirm, or no to keep it."),
        ("Reply yes to confirm or no to keep it where it is.", "Just reply yes to confirm, or no to leave it where it is."),
        ("Tell me the new day, time, or barber for that recent booking.", "Tell me the new day, time, or barber you'd like for that booking."),
        ("For now, I can only cancel", "Right now, I can only cancel"),
        ("For now, I can only move", "Right now, I can only move"),
        ("I don’t see", "I don't see"),
        ("I’m", "I'm"),
        ("We’re", "We're"),
    ]

    for old, new in swaps:
        out = out.replace(old, new)

    return out.strip()


def build_response_wrap_text(prompt_text: str, source_reply: str, audience: str = "guest") -> str:
    return (
        f"{prompt_text}\n\n"
        f"SOURCE_REPLY:\n{source_reply}\n\n"
        f"WRAP RULES:\n"
        f"- Rewrite SOURCE_REPLY so it sounds natural, warm, concise, and human.\n"
        f"- Preserve every factual detail from SOURCE_REPLY exactly.\n"
        f"- Do not add or remove dates, times, barber names, services, prices, availability, or confirmations.\n"
        f"- Do not invent new facts.\n"
        f"- Keep the same meaning and the same number of questions.\n"
        f"- Output only the final rewritten reply.\n\n"
        f"AUDIENCE: {audience}\n"
        f"FINAL REPLY:"
    )


def response_wrap_reply(prompt_text: str, source_reply: str, audience: str = "guest", timeout: int = 20) -> str:
    payload = {"text": build_response_wrap_text(prompt_text, source_reply, audience)}
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        LLM_URL,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"LLM HTTP {e.code}: {body[:300]}")
    except Exception as e:
        raise RuntimeError(f"LLM call failed: {e}")

    j = json.loads(body)
    reply = j.get("reply") or j.get("text") or j.get("response")
    if not reply:
        raise RuntimeError("LLM returned no reply")
    return str(reply).strip()


def maybe_wrap_guest_reply(prompt_text: str, source_reply: str) -> str:
    out = soften_frontdesk_reply(source_reply)
    if not ENABLE_RESPONSE_WRAP:
        append_response_wrap_event({"status": "disabled"})
        return out

    append_response_wrap_event({
        "status": "begin",
        "source_reply": out,
    })

    try:
        wrapped = response_wrap_reply(prompt_text, out, audience="guest", timeout=RESPONSE_WRAP_TIMEOUT)
        append_response_wrap_event({
            "status": "ok",
            "changed": wrapped.strip() != out.strip(),
            "source_reply": out,
            "wrapped_reply": wrapped,
        })
        return wrapped
    except Exception as e:
        append_response_wrap_event({
            "status": "fallback",
            "error": str(e),
            "source_reply": out,
        })
        return out


def reply_variant(session_id: str, key: str, options):
    sess = get_session(session_id)
    bank = sess.setdefault("_reply_variants", {})
    idx = bank.get(key, 0)
    bank[key] = idx + 1
    return options[idx % len(options)]


def message_has_booking_bits(message: str, cfg: dict) -> bool:
    return any([
        extract_service_id(message, cfg),
        resolve_date(message),
        resolve_time(message),
        extract_name(message),
        extract_phone(message),
        extract_barber(message),
        extract_notes(message),
    ])


def detect_intent(message: str, session: dict, cfg: dict) -> str:
    low = message.lower()

    explicit_book = any(word in low for word in BOOK_WORDS) or any(
        phrase in low for phrase in (
            "i want", "i'd like", "id like", "i’ll take", "i'll take",
            "put me down", "lock it in", "take that", "that works",
            "book that", "book me", "go ahead", "yes please", "sounds good"
        )
    )
    explicit_avail = any(word in low for word in AVAIL_WORDS)

    has_service = bool(extract_service_id(message, cfg))
    has_date = bool(resolve_date(message))
    has_time = bool(resolve_time(message))
    has_name = bool(extract_name(message))
    has_phone = bool(extract_phone(message))
    has_barber = bool(extract_barber(message))
    has_notes = bool(extract_notes(message))

    has_bits = any([has_service, has_date, has_time, has_name, has_phone, has_barber, has_notes])

    affirmative = bool(re.search(
        r"\b(yes|yeah|yep|sure|ok|okay|sounds good|that works|that one|book it|do it|go ahead|yes please|do that|let's do it|lets do it)\b",
        low
    ))

    last_avail = session.get("last_availability") or {}

    # Direct availability questions
    if explicit_avail and not explicit_book:
        return "availability"

    # Fresh availability pivots that should NOT stay trapped in stale booking suggestions
    if (
        not explicit_book
        and not has_name
        and not has_phone
        and (
            (has_barber and has_date)
            or (has_barber and re.search(r"\b(instead|rather|prefer|what about|can i do)\b", low))
            or re.search(r"\b(what do you have|what about|do you have anything|anything for)\b", low)
        )
    ):
        return "availability"

    # Follow-up availability: "anything later", "around 2pm?", etc.
    if last_avail and not explicit_book and not has_name and not has_phone:
        if explicit_avail:
            return "availability"
        if has_service:
            return "availability"
        if has_time and re.search(r"\b(anything|later|earlier|around|about|closer|near)\b", low):
            return "availability"
        if has_barber and re.search(r"\b(not available|available|with|instead|rather|prefer|book with)\b", low):
            return "availability"

    # Clear booking intent
    if explicit_book:
        return "booking"

    # Continuing an in-progress booking
    pending_booking = session.get("booking") or {}
    slot_choiceish = bool(re.search(
        r"\b(first|1st|second|2nd|third|3rd|last|final|middle|earlier|earliest|later|latest|soonest|first available|last available)\b",
        low
    )) or "closest to noon" in low or "closest to midday" in low or "closest to lunch" in low

    date_changeish = any(x in low for x in [
        "another day", "different day", "another date", "different date"
    ])
    time_changeish = any(x in low for x in [
        "another time", "different time", "another slot", "different slot"
    ])

    if pending_booking.get("_suggested_slots") and (has_bits or affirmative or slot_choiceish or date_changeish or time_changeish):
        return "booking"

    if pending_booking and (has_bits or affirmative):
        return "booking"

    # Follow-up to recent availability: "Ryan at 10:15"
    if last_avail and (has_time or has_barber or has_name or has_phone):
        return "booking"

    # Fresh booking phrasing without the word "book"
    if has_service and (has_date or has_time or has_barber):
        return "booking"

    return "general"

def bookingish(message: str, session: dict) -> bool:
    low = message.lower()
    return bool(session.get("booking")) or any(word in low for word in BOOK_WORDS)


def availabilityish(message: str) -> bool:
    low = message.lower()
    return any(word in low for word in AVAIL_WORDS)


def display_time(hhmm: str) -> str:
    if not hhmm:
        return ""
    dt = datetime.strptime(hhmm, "%H:%M")
    return dt.strftime("%I:%M %p").lstrip("0")

def format_suggested_slots(items):
    return "; ".join(f"{x['barber_label']} at {display_time(x['time'])}" for x in items)

def store_suggested_slots(booking: dict, sugg):
    booking["_suggested_slots"] = [
        {
            "barber_id": barber_id,
            "barber_label": barber_label,
            "time": slot,
        }
        for _dist, barber_label, barber_id, slot in sugg
    ]

def consume_suggested_slot_choice(message: str, booking: dict):
    suggestions = booking.get("_suggested_slots") or []
    if not suggestions:
        return None

    booking.pop("_suggested_slot_feedback", None)
    low = (message or "").lower()

    chosen_time = resolve_time(message)
    chosen_barber = extract_barber(message)
    relative_time_phrase = bool(re.search(
        r"\b(?:before|earlier than|after|later than|closest to|closer to|around|near)\b",
        low
    ))

    if chosen_time and not relative_time_phrase:
        matches = [x for x in suggestions if x["time"] == chosen_time]
        if chosen_barber:
            matches = [x for x in matches if x["barber_id"] == chosen_barber]
        if matches:
            return matches[0]
        if not re.search(r"(?:am|pm)", low):
            try:
                hh, mm = map(int, chosen_time.split(":"))
                if 1 <= hh <= 7:
                    pm_time = f"{hh + 12:02d}:{mm:02d}"
                    matches = [x for x in suggestions if x["time"] == pm_time]
                    if chosen_barber:
                        matches = [x for x in matches if x["barber_id"] == chosen_barber]
                    if matches:
                        return matches[0]
            except Exception:
                pass

    if chosen_barber and not chosen_time:
        barber_is_excluded = bool(re.search(
            rf"\b(not|no|nope|anyone but|someone other than|except)\s+{re.escape(chosen_barber)}\b",
            low
        ))

        if barber_is_excluded:
            others = [x for x in suggestions if x["barber_id"] != chosen_barber]
            if others:
                return sorted(others, key=lambda x: minutes_from_hhmm(x.get("time", "00:00")))[0]
            only = sorted(suggestions, key=lambda x: minutes_from_hhmm(x.get("time", "00:00")))[0]
            booking["_suggested_slot_feedback"] = (
                f"I don't have anyone except {only['barber_label']} in those nearby options. "
                f"The only nearby opening I have is {only['barber_label']} at {only['time']}. "
                f"If that works, say yes, or give me another day."
            )
            return None

        matches = [x for x in suggestions if x["barber_id"] == chosen_barber]
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            return sorted(matches, key=lambda x: minutes_from_hhmm(x.get("time", "00:00")))[0]
        fallback = sorted(suggestions, key=lambda x: minutes_from_hhmm(x.get("time", "00:00")))[0]
        booking["_suggested_slot_feedback"] = (
            f"I don't have {chosen_barber.title()} in those nearby options. "
            f"The closest I can do is {fallback['barber_label']} at {fallback['time']}. "
            f"If that works, say yes, or give me another day."
        )
        return None

    if re.search(r"\b(whoever is earliest|any barber is fine|anyone is fine|either barber is fine)\b", low):
        return sorted(suggestions, key=lambda x: minutes_from_hhmm(x.get("time", "00:00")))[0]

    if re.search(r"\b(anyone else|someone else|any other barber|different barber)\b", low):
        current_barber = (booking.get("barber_id") or "").strip().lower()
        others = [x for x in suggestions if x.get("barber_id", "").strip().lower() != current_barber]
        if others:
            return sorted(others, key=lambda x: minutes_from_hhmm(x.get("time", "00:00")))[0]
        only = sorted(suggestions, key=lambda x: minutes_from_hhmm(x.get("time", "00:00")))[0]
        booking["_suggested_slot_feedback"] = (
            f"I don't have another barber in those nearby options. "
            f"The only nearby opening I have is {only['barber_label']} at {only['time']}. "
            f"If that works, say yes, or give me another day."
        )
        return None

    ordinal_checks = [
        (r"\b(first|1st|option 1|number 1|the first one|that one|this one)\b", 0),
        (r"\b(second|2nd|option 2|number 2|the second one)\b", 1),
        (r"\b(third|3rd|option 3|number 3|the third one)\b", 2),
    ]
    for pat, idx in ordinal_checks:
        if re.search(pat, low) and len(suggestions) > idx:
            return suggestions[idx]

    if re.search(r"\b(last|final|last one|the last one)\b", low):
        return suggestions[-1]

    if re.search(r"\b(middle|middle one|the middle one)\b", low) and suggestions:
        return suggestions[len(suggestions) // 2]

    by_time = sorted(
        suggestions,
        key=lambda x: minutes_from_hhmm(x.get("time", "00:00"))
    )

    if re.search(r"\b(earliest|soonest|first available)\b", low):
        return by_time[0]

    if re.search(r"\b(latest|last available)\b", low):
        return by_time[-1]

    if re.search(r"\b(a little later|bit later|something later|anything later|later one|later option|go later)\b", low):
        return by_time[-1]

    if re.search(r"\b(a little earlier|bit earlier|something earlier|anything earlier|earlier one|earlier option|go earlier)\b", low):
        return by_time[0]

    target_time = None
    if "noon" in low or "midday" in low or "lunch" in low:
        target_time = "12:00"
    else:
        m = re.search(r"\b(?:closest to|closer to|around|near)\s+(\d{1,2}(?::\d{2})?\s*(?:am|pm)?)\b", low)
        if m:
            target_time = resolve_time(m.group(1))

    after_match = re.search(r"\b(?:after|later than)\s+(\d{1,2}(?::\d{2})?\s*(?:am|pm)?)\b", low)
    if after_match:
        after_time = resolve_time(after_match.group(1))
        if after_time:
            after_min = minutes_from_hhmm(after_time)
            later = [x for x in by_time if minutes_from_hhmm(x.get("time", "00:00")) > after_min]
            if later:
                return later[0]
            booking["_suggested_slot_feedback"] = (
                f"I don't have anything after {after_time} in those nearby options. "
                f"The latest I can offer there is {by_time[-1]['barber_label']} at {by_time[-1]['time']}. "
                f"If that works, say yes, or give me another day."
            )
            return None

    before_match = re.search(r"\b(?:before|earlier than)\s+(\d{1,2}(?::\d{2})?\s*(?:am|pm)?)\b", low)
    if before_match:
        before_time = resolve_time(before_match.group(1))
        if before_time:
            before_min = minutes_from_hhmm(before_time)
            earlier = [x for x in by_time if minutes_from_hhmm(x.get("time", "00:00")) < before_min]
            if earlier:
                return earlier[-1]
            booking["_suggested_slot_feedback"] = (
                f"I don't have anything before {before_time} in those nearby options. "
                f"The earliest I can offer there is {by_time[0]['barber_label']} at {by_time[0]['time']}. "
                f"If that works, say yes, or give me another day."
            )
            return None

    if target_time:
        target = minutes_from_hhmm(target_time)
        return min(
            by_time,
            key=lambda x: abs(minutes_from_hhmm(x.get("time", "00:00")) - target)
        )

    if is_affirmative(message):
        if len(suggestions) == 1:
            return suggestions[0]
        booking["_suggested_slot_feedback"] = "Just tell me which slot you want from the options I gave you."
        return None

    return None

def booking_flow(cfg: dict, session_id: str, message: str):
    sess = get_session(session_id)
    booking = sess.setdefault("booking", {})
    last_avail = sess.get("last_availability") or {}

    chosen_suggestion = consume_suggested_slot_choice(message, booking)
    suggestions_pending = bool(booking.get("_suggested_slots"))

    original_date = booking.get("date")
    updates = {
        "service_id": extract_service_id(message, cfg),
        "date": resolve_date(message),
        "time": resolve_time(message),
        "client_name": extract_name(message),
        "phone": extract_phone(message),
        "barber_id": extract_barber(message),
        "notes": extract_notes(message),
    }

    low_msg = (message or "").lower()
    explicit_name_msg = bool(re.search(r"\b(my name is|name is|i am|i'm|this is)\b", low_msg))
    refinement_like_msg = bool(re.search(
        r"\b(anything|later|earlier|before noon|after noon|afternoon|morning|instead|how about|what about|someone else|not ryan|not lucy|with lucy|with ryan)\b",
        low_msg
    ))
    if booking.get("client_name") and updates.get("client_name") and refinement_like_msg and not explicit_name_msg:
        updates["client_name"] = None

    restart_stale_suggestions = False
    if suggestions_pending:
        low_msg = (message or "").lower()
        explicit_book = any(word in low_msg for word in BOOK_WORDS)
        strong_bits = sum(bool(updates.get(k)) for k in ("service_id", "date", "time", "client_name", "phone", "barber_id"))
        changed_identity = any(
            updates.get(k) and booking.get(k) and updates.get(k) != booking.get(k)
            for k in ("client_name", "phone")
        )
        changed_plan = any(
            updates.get(k) and booking.get(k) and updates.get(k) != booking.get(k)
            for k in ("service_id", "date", "time", "barber_id")
        )
        restart_stale_suggestions = (
            chosen_suggestion is None and (
                (explicit_book and strong_bits >= 2 and (changed_identity or changed_plan))
                or (changed_identity and strong_bits >= 3)
                or (changed_plan and strong_bits >= 2)
            )
        )

    if restart_stale_suggestions:
        booking.clear()
        chosen_suggestion = None
        suggestions_pending = False
        original_date = None

    protected_while_choosing_slot = {"service_id", "time", "barber_id"} if suggestions_pending else set()
    for k, v in updates.items():
        if not v or k in protected_while_choosing_slot:
            continue
        if suggestions_pending and k in {"client_name", "phone"} and booking.get(k):
            continue
        booking[k] = v

    if suggestions_pending and updates.get("date") and booking.get("date") != original_date:
        booking["_date_switched"] = True
        booking.pop("_suggested_slots", None)
        booking.pop("_slot_choice_confirmed", None)
        booking.pop("_suggested_slot_feedback", None)

    if not booking.get("service_id") and last_avail.get("service_id"):
        booking["service_id"] = last_avail["service_id"]
    if not booking.get("date") and last_avail.get("date"):
        booking["date"] = last_avail["date"]
    if not booking.get("client_name") and last_avail.get("client_name"):
        booking["client_name"] = last_avail["client_name"]
    if not booking.get("phone") and last_avail.get("phone"):
        booking["phone"] = last_avail["phone"]

    if chosen_suggestion:
        booking["time"] = chosen_suggestion["time"]
        booking["barber_id"] = chosen_suggestion["barber_id"]
        booking["_slot_choice_confirmed"] = True
        booking.pop("_suggested_slots", None)

    if not booking.get("service_id"):
        return reply_variant(session_id, "ask_service", [
            "Absolutely — I can help with that. What would you like to come in for: Classic Haircut, Skin Fade, Beard Trim, or Haircut and Beard Trim?",
            "Happy to help. Which service should I get lined up for you: Classic Haircut, Skin Fade, Beard Trim, or Haircut and Beard Trim?",
            "You got it. Tell me what you'd like to book: Classic Haircut, Skin Fade, Beard Trim, or Haircut and Beard Trim."
        ]), booking

    if not booking.get("date"):
        return reply_variant(session_id, "ask_date", [
            f"Nice choice. What day were you hoping to come by for your {service_label(cfg, booking['service_id'])}?",
            f"Sounds good. What day should I check for your {service_label(cfg, booking['service_id'])}?",
            f"Perfect. What date works best for your {service_label(cfg, booking['service_id'])}?"
        ]), booking

    if not booking.get("time"):
        return reply_variant(session_id, "ask_time", [
            f"Got it — what time feels best for you on {booking['date']}?",
            f"Sounds good. What time should I look for on {booking['date']}?",
            f"Perfect. What time were you hoping for on {booking['date']}?"
        ]), booking

    if booking.get("_suggested_slots") and not chosen_suggestion:
        low_msg = (message or "").lower()
        if any(x in low_msg for x in ["another day", "different day", "another date", "different date"]):
            booking["_date_switched"] = True
            booking.pop("_suggested_slots", None)
            booking.pop("_slot_choice_confirmed", None)
            booking.pop("_suggested_slot_feedback", None)
            return reply_variant(session_id, "ask_new_date_after_slots", [
                "No problem — what day do you want me to check instead?",
                "Got it — give me the new date you want and I’ll check it.",
                "Sure thing. What day should I look at instead?"
            ]), booking

        if any(x in low_msg for x in ["another time", "different time", "another slot", "different slot"]):
            booking.pop("_suggested_slots", None)
            booking.pop("_slot_choice_confirmed", None)
            booking.pop("_suggested_slot_feedback", None)
            booking.pop("time", None)
            return reply_variant(session_id, "ask_new_time_after_slots", [
                f"No problem — what time on {booking['date']} do you want me to check instead?",
                f"Got it — what time should I look for on {booking['date']}?",
                f"Sure thing. What time do you want me to check instead on {booking['date']}?"
            ]), booking

        pretty = format_suggested_slots(booking["_suggested_slots"])
        saved = []
        if booking.get("client_name"):
            saved.append(f"name {booking['client_name']}")
        if booking.get("phone"):
            saved.append(f"phone {booking['phone']}")
        saved_txt = ""
        if saved and not booking.get("_saved_identity_ack"):
            saved_txt = " I already saved your " + " and ".join(saved) + "."
            booking["_saved_identity_ack"] = True
        feedback = str(booking.pop("_suggested_slot_feedback", "") or "").strip()
        if feedback:
            return feedback, booking
        return f"Got you — I just need the slot you want: {pretty}.{saved_txt}", booking

    rc, slots_data = scheduler_json(["slots", booking["date"], booking["service_id"]])
    if rc != 0 or not slots_data.get("ok"):
        return "I hit a scheduler snag while checking that. Give me one more try in a moment.", booking

    if slots_data.get("shop_closed"):
        return f"We're closed on {booking['date']}. Give me another day and I'll check it for you.", booking

    if chosen_suggestion:
        barber_id = chosen_suggestion["barber_id"]
        barber_label = chosen_suggestion["barber_label"]
    else:
        barber_id, barber_label = exact_slot_barber(slots_data, booking["time"], booking.get("barber_id"))

    if not barber_id:
        sugg = suggested_slots(slots_data, booking.get("time"), booking.get("barber_id"))
        if not sugg:
            sugg = suggested_slots(slots_data, booking.get("time"), None)

        if sugg:
            store_suggested_slots(booking, sugg)
            booking.pop("_slot_choice_confirmed", None)
            pretty = format_suggested_slots(booking["_suggested_slots"])

            if chosen_suggestion:
                return f"That slot just got scooped up. The best nearby openings now are {pretty}. Which one works best for you?", booking

            saved = []
            if booking.get("client_name"):
                saved.append(f"name {booking['client_name']}")
            if booking.get("phone"):
                saved.append(f"phone {booking['phone']}")
            saved_txt = ""
            if saved:
                saved_txt = " I've already got your " + " and ".join(saved) + " saved."
            if booking.pop("_date_switched", False):
                return reply_variant(session_id, "nearby_slots_new_date", [
                    f"For {booking['date']}, the closest opening I have is {pretty}. Does that one work for you?" if len(booking.get('_suggested_slots') or []) == 1 else f"For {booking['date']}, the closest openings I have are {pretty}. Which one works best for you?",
                    f"On {booking['date']}, I can get you in at {pretty}. Does that one work for you?" if len(booking.get('_suggested_slots') or []) == 1 else f"On {booking['date']}, I can get you in at {pretty}. Which one works best for you?",
                    f"For {booking['date']}, the best opening I have is {pretty}. Does that one work for you?" if len(booking.get('_suggested_slots') or []) == 1 else f"For {booking['date']}, the best nearby options are {pretty}. Which one works best for you?"
                ]), booking

            if booking.get("_upsell_context"):
                upsell_ctx = dict(booking.get("_upsell_context") or {})
                base_sid = upsell_ctx.get("base_service_id", "")
                added_sid = upsell_ctx.get("added_service_id", "")
                base_label = service_label(cfg, base_sid) if base_sid else "original booking"
                added_label = service_label(cfg, added_sid) if added_sid else "add-on"

                return reply_variant(session_id, "upsell_move_needed", [
                    f"You're still booked for your {base_label} on {booking['date']} at {display_time(booking['time'])}. To add the {added_label}, I'd need to move that appointment to {pretty}. {'Want me to switch it?' if len(booking.get('_suggested_slots') or []) == 1 else 'Which one works best for you?'}{saved_txt}",
                    f"Your original {base_label} is still set for {display_time(booking['time'])} on {booking['date']}. To fit the {added_label}, I'd need to move you to {pretty}. {'Want me to switch it?' if len(booking.get('_suggested_slots') or []) == 1 else 'Pick the one you want and I will move it over.'}{saved_txt}",
                    f"I can add the {added_label}, but not at the current {display_time(booking['time'])} start. Your current booking is still set, and to fit both services I'd need to move it to {pretty}. {'Want me to switch it?' if len(booking.get('_suggested_slots') or []) == 1 else 'Which option works best for you?'}{saved_txt}",
                ]), booking

            nearby_line = f"That exact time won't fit, but I can still get you in at {pretty}. {'Does that one work for you?' if len(booking.get('_suggested_slots') or []) == 1 else 'Which one works best for you?'}{saved_txt}"

            return reply_variant(session_id, "nearby_slots", [
                f"I don't have {display_time(booking['time'])} open, but I can do {pretty}. {'Does that one work for you?' if len(booking.get('_suggested_slots') or []) == 1 else 'Which one works best for you?'}{saved_txt}",
                nearby_line,
                f"{display_time(booking['time'])} is already booked, but {'the closest opening I have is' if len(booking.get('_suggested_slots') or []) == 1 else 'the best nearby options are'} {pretty}. {'Does that one work for you?' if len(booking.get('_suggested_slots') or []) == 1 else 'Which one works best for you?'}{saved_txt}"
            ]), booking

        booking.pop("_slot_choice_confirmed", None)
        return f"I don't have openings for that service on {booking['date']}. Give me another day and I'll check again.", booking

    booking["barber_id"] = barber_id
    booking.pop("_slot_choice_confirmed", None)
    booking.pop("_suggested_slots", None)

    if not booking.get("client_name"):
        return reply_variant(session_id, "ask_name", [
            f"I can do {barber_label} at {display_time(booking['time'])} on {booking['date']}. What name should I put on it?",
            f"Good news — {barber_label} has {display_time(booking['time'])} on {booking['date']}. What name should I book it under?",
            f"That works. I've got {barber_label} at {display_time(booking['time'])} on {booking['date']}. What's the name for the booking?"
        ]), booking

    if not booking.get("phone"):
        return reply_variant(session_id, "ask_phone", [
            "Perfect. What's the best phone number for the appointment?",
            "Lovely. Now I just need the best phone number for the booking.",
            "Nice. Send me the best phone number to attach to it."
        ]), booking

    limit_reply = session_booking_limit_reply(session_id)
    if limit_reply:
        return limit_reply, booking

    cmd = [
        "book",
        booking["date"],
        barber_id,
        booking["service_id"],
        booking["time"],
        booking["client_name"],
        booking["phone"],
    ]
    if booking.get("notes"):
        cmd.append(booking["notes"])

    rc, booked = scheduler_json(cmd)
    if rc != 0 or not booked.get("ok"):
        rc2, sched = scheduler_json(["schedule", booking["date"], barber_id])
        if rc2 == 0 and sched.get("ok"):
            for a in sched.get("appointments", []):
                if (
                    a.get("barber_id") == barber_id
                    and a.get("service_id") == booking["service_id"]
                    and a.get("start_time") == booking["time"]
                    and a.get("client_name") == booking["client_name"]
                    and a.get("phone") == booking["phone"]
                    and a.get("status") == "booked"
                ):
                    reply = reply_variant(session_id, "booked", [
                        f"You're booked for a {service_label(cfg, booking['service_id'])} with {barber_label} on {booking['date']} at {display_time(booking['time'])}. I have {booking['client_name']} at {booking['phone']} on the calendar.",
                        f"All set — {booking['client_name']} is booked for a {service_label(cfg, booking['service_id'])} with {barber_label} on {booking['date']} at {display_time(booking['time'])}. I've got {booking['phone']} attached to it.",
                        f"Locked in. I've got {booking['client_name']} booked for a {service_label(cfg, booking['service_id'])} with {barber_label} on {booking['date']} at {display_time(booking['time'])}, with {booking['phone']} on file."
                    ])
                    reply += customer_notes_ack(booking.get("notes", ""))
                    remember_last_booked(session_id, {
                        "date": booking["date"], "time": booking["time"], "barber_id": barber_id,
                        "service_id": booking["service_id"], "client_name": booking["client_name"],
                        "phone": booking["phone"], "notes": booking.get("notes", "")
                    }, a.get("id", ""))
                    note_session_booking(session_id, a.get("id", ""))
                    upsell_ctx = dict(booking.get("_upsell_context") or {})
                    suppress_upsell = bool(booking.get("_suppress_upsell"))
                    if upsell_ctx:
                        append_upsell_event("upsell_completed", {
                            "session_id": session_id,
                            "client_name": booking.get("client_name", ""),
                            "phone": booking.get("phone", ""),
                            "base_service_id": upsell_ctx.get("base_service_id", ""),
                            "added_service_id": upsell_ctx.get("added_service_id", ""),
                            "base_appointment_id": upsell_ctx.get("base_appointment_id", ""),
                            "appointment_id": a.get("id", ""),
                            "date": booking.get("date", ""),
                            "time": booking.get("time", ""),
                            "barber_id": barber_id,
                            "result": "already_booked",
                        })
                        base_appt_id = upsell_ctx.get("base_appointment_id", "")
                        if base_appt_id and base_appt_id != a.get("id", ""):
                            rc_cancel, out_cancel = scheduler_json(["cancel", base_appt_id])
                            if rc_cancel == 0 and out_cancel.get("ok"):
                                forget_session_booking(session_id, base_appt_id)
                                append_upsell_event("upsell_base_canceled", {
                                    "session_id": session_id,
                                    "base_appointment_id": base_appt_id,
                                    "appointment_id": a.get("id", ""),
                                })
                            else:
                                append_upsell_event("upsell_base_cancel_failed", {
                                    "session_id": session_id,
                                    "base_appointment_id": base_appt_id,
                                    "appointment_id": a.get("id", ""),
                                    "rc": rc_cancel,
                                    "error": out_cancel.get("error", "") if isinstance(out_cancel, dict) else "",
                                })
                    clear_booking(session_id)
                    if suppress_upsell:
                        return reply, {}
                    return maybe_append_upsell(
                        reply,
                        booking.get("service_id", ""),
                        session_id=session_id,
                        client_name=booking.get("client_name", "")
                    ), {}

        sugg = suggested_slots(slots_data, booking.get("time"), booking.get("barber_id"))
        if not sugg:
            sugg = suggested_slots(slots_data, booking.get("time"), None)

        if sugg:
            store_suggested_slots(booking, sugg)
            pretty = format_suggested_slots(booking["_suggested_slots"])
            return f"That slot just got taken. The best nearby openings now are {pretty}. Which one do you want?", booking

        return booked.get("error", "Booking failed. Try another slot."), booking

    reply = reply_variant(session_id, "booked", [
        f"You're booked for a {service_label(cfg, booking['service_id'])} with {barber_label} on {booking['date']} at {display_time(booking['time'])}. I have {booking['client_name']} at {booking['phone']} on the calendar.",
        f"All set — {booking['client_name']} is booked for a {service_label(cfg, booking['service_id'])} with {barber_label} on {booking['date']} at {display_time(booking['time'])}. I've got {booking['phone']} attached to it.",
        f"Locked in. I've got {booking['client_name']} booked for a {service_label(cfg, booking['service_id'])} with {barber_label} on {booking['date']} at {display_time(booking['time'])}, with {booking['phone']} on file."
    ])

    reply += customer_notes_ack(booking.get("notes", ""))

    appt_id = booked.get("appointment_id", "") or (
        f"{barber_id}_{str(booking['date']).replace('-', '')}_{str(booking['time']).replace(':', '')}_{booking['service_id']}"
    )
    remember_last_booked(session_id, {
        "date": booking["date"], "time": booking["time"], "barber_id": barber_id,
        "service_id": booking["service_id"], "client_name": booking["client_name"],
        "phone": booking["phone"], "notes": booking.get("notes", "")
    }, appt_id)
    note_session_booking(session_id, appt_id)
    append_activity_event("book", {
        "ok": True,
        "source": "chat",
        "session_id": session_id,
        "appointment_id": appt_id,
        "client_name": booking.get("client_name", ""),
        "phone": booking.get("phone", ""),
        "date": booking.get("date", ""),
        "barber_id": barber_id,
        "service_id": booking.get("service_id", ""),
        "start_time": booking.get("time", ""),
        "response": {"ok": True, "appointment_id": appt_id},
    })
    suppress_upsell = bool(booking.get("_suppress_upsell"))
    upsell_ctx = dict(booking.get("_upsell_context") or {})
    clear_booking(session_id)
    if upsell_ctx:
        append_upsell_event("upsell_completed", {
            "session_id": session_id,
            "client_name": booking.get("client_name", ""),
            "phone": booking.get("phone", ""),
            "base_service_id": upsell_ctx.get("base_service_id", ""),
            "added_service_id": upsell_ctx.get("added_service_id", ""),
            "base_appointment_id": upsell_ctx.get("base_appointment_id", ""),
            "appointment_id": appt_id,
            "date": booking.get("date", ""),
            "time": booking.get("time", ""),
            "barber_id": barber_id,
            "result": "booked",
        })
        base_appt_id = upsell_ctx.get("base_appointment_id", "")
        if base_appt_id and base_appt_id != appt_id:
            rc_cancel, out_cancel = scheduler_json(["cancel", base_appt_id])
            if rc_cancel == 0 and out_cancel.get("ok"):
                forget_session_booking(session_id, base_appt_id)
                append_upsell_event("upsell_base_canceled", {
                    "session_id": session_id,
                    "base_appointment_id": base_appt_id,
                    "appointment_id": appt_id,
                })
            else:
                append_upsell_event("upsell_base_cancel_failed", {
                    "session_id": session_id,
                    "base_appointment_id": base_appt_id,
                    "appointment_id": appt_id,
                    "rc": rc_cancel,
                    "error": out_cancel.get("error", "") if isinstance(out_cancel, dict) else "",
                })
    if suppress_upsell:
        return reply, {}
    return maybe_append_upsell(
            reply,
            booking.get("service_id", ""),
            session_id=session_id,
            client_name=booking.get("client_name", "")
        ), {}

def availability_flow(cfg: dict, session_id: str, message: str) -> str:
    sess = get_session(session_id)
    last_avail = sess.get("last_availability") or {}

    booking_ctx = sess.get("booking") or {}

    service_id = (
        extract_service_id(message, cfg)
        or last_avail.get("service_id")
        or booking_ctx.get("service_id")
    )
    date_s = resolve_date(message) or last_avail.get("date") or booking_ctx.get("date")
    requested_time = resolve_time(message)
    requested_barber = extract_barber(message) or last_avail.get("barber_id") or booking_ctx.get("barber_id")

    sess["last_availability"] = {
        "service_id": service_id or "",
        "date": date_s or "",
        "barber_id": requested_barber or "",
        "requested_time": requested_time or "",
        "client_name": last_avail.get("client_name") or booking_ctx.get("client_name") or "",
        "phone": last_avail.get("phone") or booking_ctx.get("phone") or "",
    }

    if not service_id and not date_s:
        return reply_variant(session_id, "avail_need_both", [
            "I can check that for you. Tell me the service and the date you want.",
            "Happy to check. I just need the service and the day you're after.",
            "I can look that up — give me the service and the date you want."
        ])

    if not service_id:
        return reply_variant(session_id, "avail_need_service", [
            "Which service should I check for you?",
            "What service do you want me to look up?",
            "Tell me the service and I’ll check the openings."
        ])

    if not date_s:
        return reply_variant(session_id, "avail_need_date", [
            f"What date should I check for your {service_label(cfg, service_id)}?",
            f"Got it. What day do you want me to check for your {service_label(cfg, service_id)}?",
            f"Which date should I look at for your {service_label(cfg, service_id)}?"
        ])

    rc, slots_data = scheduler_json(["slots", date_s, service_id])
    if rc != 0 or not slots_data.get("ok"):
        return "I hit a scheduler problem while checking that. Try me again in a moment."

    if slots_data.get("shop_closed"):
        return f"We're closed on {date_s}. Give me another date and I'll check it."

    if requested_barber:
        filtered_barbers = [b for b in (slots_data.get("barbers") or []) if b.get("id") == requested_barber]
        if filtered_barbers:
            slots_data = dict(slots_data)
            slots_data["barbers"] = filtered_barbers

    sess["last_availability"] = {
        "service_id": service_id,
        "date": date_s,
        "barber_id": requested_barber or "",
        "requested_time": requested_time or last_avail.get("requested_time") or "",
        "client_name": last_avail.get("client_name") or booking_ctx.get("client_name") or "",
        "phone": last_avail.get("phone") or booking_ctx.get("phone") or "",
    }

    if requested_time:
        summary = summarize_slots_near_time(slots_data, requested_time)
        return reply_variant(session_id, "avail_summary_near_time", [
            f"Around {display_time(requested_time)}, the closest openings for {service_label(cfg, service_id)} on {date_s} are {summary}. Which one works best for you?",
            f"If you're aiming for around {requested_time}, here are the best openings for {service_label(cfg, service_id)} on {date_s}: {summary}. Which one works best for you?",
            f"Near {requested_time}, I can get you into {service_label(cfg, service_id)} on {date_s} at {summary}. Which one works best for you?"
        ])

    summary = summarize_slots(slots_data)
    return reply_variant(session_id, "avail_summary", [
        f"For {service_label(cfg, service_id)} on {date_s}, I currently have {summary}. Which one works best for you?",
        f"Good news — for {service_label(cfg, service_id)} on {date_s}, openings right now are {summary}. Which one works best for you?",
        f"Here’s what I can do for {service_label(cfg, service_id)} on {date_s}: {summary}. Which one works best for you?"
    ])
def detect_unlisted_service(message: str):
    low = message.lower()

    # Supported beard wording should NOT trigger the unlisted guard
    supported_beard_aliases = [
        "beard trim",
        "beard cleanup",
        "beard clean up",
        "beard line up",
        "beard lineup",
        "beard shape up",
        "beard shape-up",
    ]
    if any(x in low for x in supported_beard_aliases):
        return None

    flagged = [
        ("straight razor shave", "straight razor shave"),
        ("straight razor", "straight razor shave"),
        ("razor shave", "razor shave"),
        ("clean shave", "clean shave"),
        ("head shave", "head shave"),
        ("waxing", "waxing"),
        ("wax", "waxing"),
        ("eyebrow", "eyebrow service"),
    ]

    for needle, label in flagged:
        if needle in low:
            return label

    # Generic "shave" only if it's not clearly beard-trim language
    if "shave" in low:
        return "shave"

    return None


def general_fallback_reply(cfg: dict, session_id: str, message: str) -> str:
    low = message.lower()
    biz = cfg.get("business", {})
    hours = cfg.get("hours", {})

    if "address" in low or "located" in low or "where" in low:
        return f"We're located at {biz.get('address', 'the shop address on file')}. Want me to help with a booking too?"

    if "phone" in low or "number" in low or "call" in low:
        return f"You can reach the shop at {biz.get('phone', 'the phone number on file')}. Want me to check openings while you're here?"

    if "hour" in low or "open" in low or "close" in low:
        return (
            f"Our hours are Monday {hours.get('monday', 'closed')}, Tuesday {hours.get('tuesday', 'closed')}, "
            f"Wednesday {hours.get('wednesday', 'closed')}, Thursday {hours.get('thursday', 'closed')}, "
            f"Friday {hours.get('friday', 'closed')}, Saturday {hours.get('saturday', 'closed')}, "
            f"Sunday {hours.get('sunday', 'closed')}."
        )

    if "walk" in low:
        if biz.get("walk_ins_allowed"):
            return "Yes — walk-ins are welcome when availability allows, but appointments are preferred."
        return "Appointments are preferred. I can help you lock one in."

    return reply_variant(session_id, "general_fallback", [
        "I can help with bookings, openings, hours, the shop address, and service questions. Tell me what you need and I’ll point you in the right direction.",
        "I’m here for bookings, availability, hours, address, and service questions. Give me the details and I’ll take it from there.",
        "I can help with openings, bookings, and general shop info. Tell me what you need and we’ll get it sorted."
    ])


def is_affirmative(message: str) -> bool:
    low = message.lower()
    return bool(re.search(
        r"\b(yes|yeah|yep|sure|ok|okay|sounds good|that works|that one|book it|do it|go ahead|lets do it|let's do it|book the haircut|book the cut)\b",
        low
    ))


def hours_summary(cfg: dict) -> str:
    h = cfg.get("hours", {})
    days = [
        ("monday", "Mon"),
        ("tuesday", "Tue"),
        ("wednesday", "Wed"),
        ("thursday", "Thu"),
        ("friday", "Fri"),
        ("saturday", "Sat"),
        ("sunday", "Sun"),
    ]
    return ", ".join(f"{label} {h.get(day, 'closed')}" for day, label in days)


def services_summary(cfg: dict) -> str:
    parts = []
    for svc in cfg.get("services", []):
        parts.append(f"{svc.get('name')} (${svc.get('price_usd')}, {svc.get('duration_min')} min)")
    return "; ".join(parts)


def deterministic_info_reply(cfg: dict, session_id: str, message: str):
    low = message.lower()
    biz = cfg.get("business", {})

    asks_hours = bool(
        re.search(r"\b(hours|hour)\b", low)
        or "what time do you open" in low
        or "what time do you close" in low
        or "when are you open" in low
        or "when do you close" in low
    )
    asks_walkins = bool(
        "walk-in" in low or "walk in" in low or "walkins" in low or "walk ins" in low
    )
    asks_address = bool(
        "address" in low or "where are you" in low or "where yall" in low or "located" in low
    )
    asks_phone = bool(
        re.search(r"\b(phone|number|call)\b", low)
    )
    asks_services = bool(
        re.search(r"\bservices\b", low)
        or "service list" in low
        or "what do you offer" in low
        or "what services do you offer" in low
        or "menu" in low
    )
    asks_help = bool(
        "what can you help me with" in low
        or "what can you do" in low
        or "how can you help" in low
        or re.search(r"\bhelp\b", low)
    )

    if asks_help:
        return reply_variant(session_id, "det_help", [
            "I can help with bookings, openings, hours, the shop address, phone number, walk-in questions, and service info. If you want, I can also get an appointment lined up for you.",
            "I can help with appointments, availability, hours, address, walk-in questions, and the service menu. If you're ready, I can start a booking for you now.",
            "I can help with bookings, availability, hours, address, phone number, and basic service questions. Tell me what you need and I’ll take it from there."
        ])

    if asks_hours and asks_walkins:
        walk = "Yes, walk-ins are welcome when availability allows." if biz.get("walk_ins_allowed") else "Appointments are preferred."
        return f"Our hours are {hours_summary(cfg)}. {walk}"

    if asks_hours:
        return f"Our hours are {hours_summary(cfg)}."

    if asks_walkins:
        if biz.get("walk_ins_allowed"):
            pref = "Appointments are preferred." if biz.get("appointments_preferred") else ""
            return f"Yes, walk-ins are welcome when availability allows. {pref}".strip()
        return "Appointments are preferred. I can help you lock in a time."

    if asks_address and asks_phone:
        return f"We're at {biz.get('address', 'the address on file')} and the shop number is {biz.get('phone', 'the phone number on file')}."

    if asks_address:
        return f"We're at {biz.get('address', 'the address on file')}."

    if asks_phone:
        return f"The shop number is {biz.get('phone', 'the phone number on file')}."

    if asks_services:
        return f"We currently have {services_summary(cfg)}."

    return None




def append_upsell_event(kind: str = "upsell_offer", payload=None):
    rec = {
        "ts": datetime.now().isoformat(timespec="seconds"),
        "kind": (kind or "upsell_offer").strip() or "upsell_offer",
    }
    if isinstance(payload, dict):
        rec.update(payload)

    UPSELL_LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    with UPSELL_LOG_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def clear_pending_upsell(session_id: str):
    get_session(session_id).pop("pending_upsell", None)


def start_pending_upsell(session_id: str, service_id: str, client_name: str = "") -> dict:
    plan = booking_upsell_plan(service_id)
    suggested = [x for x in (plan.get("suggested_service_ids") or []) if x]
    if not session_id or not suggested:
        return {}

    sess = get_session(session_id)
    recent = dict(sess.get("last_booked") or {})

    pending = {
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "base_service_id": service_id,
        "suggested_service_ids": suggested,
        "offer_text": (plan.get("offer_text") or "").strip(),
        "client_name": client_name or recent.get("client_name", ""),
        "phone": recent.get("phone", ""),
        "base_appointment_id": recent.get("appointment_id", ""),
        "date": recent.get("date", ""),
        "time": recent.get("time", ""),
        "barber_id": recent.get("barber_id", ""),
    }
    sess["pending_upsell"] = pending
    return pending


def choose_pending_upsell_service(cfg: dict, message: str, pending: dict) -> str:
    suggested = [x for x in (pending.get("suggested_service_ids") or []) if x]
    if not suggested:
        return ""

    explicit = extract_service_id(message, cfg)
    if explicit and explicit in suggested:
        return explicit

    low = (message or "").lower()
    label_map = {sid: service_label(cfg, sid).lower() for sid in suggested}

    for sid, label in label_map.items():
        if label and label in low:
            return sid

    return ""


def booking_upsell_plan(service_id: str) -> dict:
    sid = (service_id or "").strip()

    if sid == "classic_cut":
        return {
            "suggested_service_ids": ["beard_trim"],
            "offer_text": "Since I've already got you on the books, want to add a Beard Trim too?",
        }

    if sid == "beard_trim":
        return {
            "suggested_service_ids": ["classic_cut", "skin_fade"],
            "offer_text": "Nice choice. Want to add a Classic Haircut or Skin Fade while you're here too?",
        }

    if sid == "skin_fade":
        return {
            "suggested_service_ids": ["beard_trim"],
            "offer_text": "Looks good. Want to tack on a Beard Trim too?",
        }

    return {
        "suggested_service_ids": [],
        "offer_text": "",
    }


def maybe_append_upsell(reply: str, service_id: str, session_id: str = "", client_name: str = "") -> str:
    plan = booking_upsell_plan(service_id)
    extra = (plan.get("offer_text") or "").strip()

    if not extra:
        clear_pending_upsell(session_id)
        return reply

    pending = start_pending_upsell(session_id, service_id, client_name=client_name)

    append_upsell_event("upsell_offer", {
        "session_id": session_id,
        "client_name": pending.get("client_name", client_name),
        "phone": pending.get("phone", ""),
        "base_service_id": service_id,
        "suggested_service_ids": plan.get("suggested_service_ids", []),
        "base_appointment_id": pending.get("base_appointment_id", ""),
        "date": pending.get("date", ""),
        "time": pending.get("time", ""),
        "barber_id": pending.get("barber_id", ""),
        "offer_text": extra,
    })

    return reply.rstrip() + " " + extra



def is_new_booking_request_while_upsell_pending(cfg: dict, pending: dict, message: str) -> bool:
    msg = message or ""
    low = msg.lower()

    service_id = extract_service_id(msg, cfg)
    date = resolve_date(msg)
    time = resolve_time(msg)
    client_name = extract_name(msg)
    phone = extract_phone(msg)
    barber_id = extract_barber(msg)

    explicit_book = any(word in low for word in BOOK_WORDS)
    strong_bits = sum(bool(x) for x in [service_id, date, time, client_name, phone, barber_id])

    if strong_bits >= 4:
        return True

    if not explicit_book:
        return False

    if client_name or phone:
        return True

    base_service = pending.get("base_service_id", "")
    suggested = set(pending.get("suggested_service_ids") or [])
    if service_id and service_id != base_service and service_id not in suggested:
        return True

    return False


def pending_upsell_reply(cfg: dict, session_id: str, message: str):

    sess = get_session(session_id)
    pending = sess.get("pending_upsell") or {}
    if not pending:
        return None

    if is_new_booking_request_while_upsell_pending(cfg, pending, message):
        clear_pending_upsell(session_id)
        return None

    low = (message or "").lower()
    if re.search(r"\b(clean shave|clean shaven|no beard|don't have a beard|do not have a beard)\b", low):
        negative = True
    else:
        negative = bool(re.search(r"\b(no|nope|nah|not now|maybe later|no thanks|don't|do not|pass|skip)\b", low))
    affirmative = is_affirmative(message) or bool(
        re.search(r"\b(add it|add that|book it|book that|include it|include that|sounds good|that works|lets do it|let's do it)\b", low)
    )
    chosen_service_id = choose_pending_upsell_service(cfg, message, pending)
    suggested = [x for x in (pending.get("suggested_service_ids") or []) if x]

    if negative:
        append_upsell_event("upsell_decline", {
            "session_id": session_id,
            "client_name": pending.get("client_name", ""),
            "phone": pending.get("phone", ""),
            "base_service_id": pending.get("base_service_id", ""),
            "suggested_service_ids": suggested,
            "base_appointment_id": pending.get("base_appointment_id", ""),
            "date": pending.get("date", ""),
            "time": pending.get("time", ""),
            "barber_id": pending.get("barber_id", ""),
        })
        clear_pending_upsell(session_id)
        return reply_variant(session_id, "upsell_decline", [
            "No problem — you're all set as is.",
            "You got it — I’ll leave it just the way it is.",
            "All good — we’ll keep it to the original booking."
        ])

    if not affirmative and not chosen_service_id:
        return None

    if not chosen_service_id:
        if len(suggested) > 1:
            labels = [service_label(cfg, sid) for sid in suggested]
            if len(labels) == 2:
                choices = f"{labels[0]} or {labels[1]}"
            else:
                choices = ", ".join(labels[:-1]) + f", or {labels[-1]}"
            return f"Absolutely — I can add that for you. Which sounds better: {choices}?"
        chosen_service_id = suggested[0] if suggested else ""

    if not chosen_service_id:
        clear_pending_upsell(session_id)
        return None

    append_upsell_event("upsell_accept", {
        "session_id": session_id,
        "client_name": pending.get("client_name", ""),
        "phone": pending.get("phone", ""),
        "base_service_id": pending.get("base_service_id", ""),
        "added_service_id": chosen_service_id,
        "base_appointment_id": pending.get("base_appointment_id", ""),
        "date": pending.get("date", ""),
        "time": pending.get("time", ""),
        "barber_id": pending.get("barber_id", ""),
    })

    recent = dict(sess.get("last_booked") or {})
    final_service_id = chosen_service_id
    if pending.get("base_service_id") == "classic_cut" and chosen_service_id == "beard_trim":
        final_service_id = "cut_and_beard"
    booking = sess.setdefault("booking", {})
    booking.clear()
    booking.update({
        "service_id": final_service_id,
        "date": pending.get("date") or recent.get("date", ""),
        "time": pending.get("time") or recent.get("time", ""),
        "barber_id": pending.get("barber_id") or recent.get("barber_id", ""),
        "client_name": pending.get("client_name") or recent.get("client_name", ""),
        "phone": pending.get("phone") or recent.get("phone", ""),
        "_suppress_upsell": True,
        "_upsell_context": {
            "base_service_id": pending.get("base_service_id", ""),
            "added_service_id": chosen_service_id,
            "base_appointment_id": pending.get("base_appointment_id", ""),
        },
    })

    note_bits = []
    existing_notes = str(recent.get("notes", "")).strip()
    if existing_notes:
        note_bits.append(existing_notes)
    if pending.get("base_appointment_id"):
        note_bits.append(f"Upsell add-on tied to appointment {pending.get('base_appointment_id', '')}")
    if note_bits:
        booking["notes"] = "; ".join(dict.fromkeys(note_bits))

    clear_pending_upsell(session_id)
    reply, _state = booking_flow(cfg, session_id, "")
    return reply


def save_shop_confirmation_request(session_id: str, req: dict) -> str:
    path = ROOT / "data/shop_confirmation_requests.json"
    path.parent.mkdir(parents=True, exist_ok=True)

    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            data = {"requests": []}
    else:
        data = {"requests": []}

    requests = data.setdefault("requests", [])

    for entry in requests:
        if (
            entry.get("status") == "needs_shop_confirmation"
            and entry.get("session_id") == session_id
            and entry.get("unlisted_service") == req.get("unlisted_service", "")
            and entry.get("listed_service_id") == req.get("listed_service_id", "")
            and entry.get("date") == req.get("date", "")
            and entry.get("time") == req.get("time", "")
            and entry.get("phone") == req.get("phone", "")
        ):
            entry["created_at"] = datetime.now().isoformat(timespec="seconds")
            entry["barber_id"] = req.get("barber_id", "")
            entry["client_name"] = req.get("client_name", "")
            entry["notes"] = req.get("notes", "")
            path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
            append_activity_event("request_update", {
                "ok": True,
                "session_id": session_id,
                "request_id": entry["id"],
                "status": entry.get("status", "needs_shop_confirmation"),
                "client_name": entry.get("client_name", ""),
                "phone": entry.get("phone", ""),
                "unlisted_service": entry.get("unlisted_service", ""),
                "response": {"ok": True, "request": entry},
            })
            return entry["id"]

    req_id = f"confirm_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:8]}"

    entry = {
        "id": req_id,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "session_id": session_id,
        "status": "needs_shop_confirmation",
        "unlisted_service": req.get("unlisted_service", ""),
        "listed_service_id": req.get("listed_service_id", ""),
        "date": req.get("date", ""),
        "time": req.get("time", ""),
        "barber_id": req.get("barber_id", ""),
        "client_name": req.get("client_name", ""),
        "phone": req.get("phone", ""),
        "notes": req.get("notes", ""),
    }

    requests.append(entry)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    append_activity_event("request_create", {
        "ok": True,
        "session_id": session_id,
        "request_id": req_id,
        "status": entry.get("status", "needs_shop_confirmation"),
        "client_name": entry.get("client_name", ""),
        "phone": entry.get("phone", ""),
        "unlisted_service": entry.get("unlisted_service", ""),
        "response": {"ok": True, "request": entry},
    })
    return req_id

def extract_unlisted_service(text: str) -> str:
    low = (text or "").lower()

    patterns = [
        (r"\bfacials?\b", "facials"),
        (r"\bhead\s*spa\b", "head spa"),
        (r"\bwax(?:ing)?\b", "waxing"),
        (r"\beyebrow(?:s)?\b", "eyebrows"),
        (r"\bblackhead(?:\s+removal)?\b", "blackhead removal"),
    ]

    for pat, label in patterns:
        if re.search(pat, low):
            return label

    return ""

def unsupported_service_flow(cfg: dict, session_id: str, message: str, unlisted: str) -> str:
    sess = get_session(session_id)
    flow = sess.setdefault("shop_confirm", {})

    low = message.lower()

    listed_service_id = extract_service_id(message, cfg)
    if listed_service_id:
        flow["listed_service_id"] = listed_service_id

    flow["unlisted_service"] = unlisted

    updates = {
        "date": resolve_date(message),
        "time": resolve_time(message),
        "client_name": extract_name(message),
        "phone": extract_phone(message),
        "barber_id": extract_barber(message),
        "notes": extract_notes(message),
    }
    for k, v in updates.items():
        if v:
            flow[k] = v

    asks_only_about_offering = (
        not flow.get("date")
        and not flow.get("time")
        and not flow.get("client_name")
        and not flow.get("phone")
        and bool(re.search(r"\b(do you|do yall|do you all|offer|have|got)\b", low))
    )

    if asks_only_about_offering:
        if flow.get("listed_service_id"):
            return (
                f"I do see {service_label(cfg, flow['listed_service_id'])} listed, "
                f"but I don’t see {unlisted} in the shop profile."
            )
        return f"I don’t see {unlisted} listed in the shop profile."

    if not flow.get("date"):
        if flow.get("listed_service_id"):
            return (
                f"I can help with the {service_label(cfg, flow['listed_service_id'])} part, "
                f"but I don’t see {unlisted} listed in the shop profile. What day should I note for this?"
            )
        return f"I don’t see {unlisted} listed on the shop menu right now. What day should I note for the shop team?"

    if not flow.get("time"):
        return f"Got it. About what time should I note for {flow['date']}?"

    if not flow.get("client_name"):
        if flow.get("listed_service_id"):
            return (
                f"I don’t see {unlisted} listed in the shop profile, "
                f"but I can still book the {service_label(cfg, flow['listed_service_id'])} portion. "
                f"What name should I put on the note for the shop team?"
            )
        return "Got you. What name should I put on the note for the shop team?"

    if not flow.get("phone"):
        if flow.get("listed_service_id"):
            return (
                f"What’s the best phone number I should attach to that note? "
                f"After that, I can still book the {service_label(cfg, flow['listed_service_id'])} portion."
            )
        return "What’s the best phone number to attach to that note?"

    if not flow.get("request_id"):
        flow["request_id"] = save_shop_confirmation_request(session_id, flow)

    reply = (
        f"I saved a note for the shop team for {flow['unlisted_service']} "
        f"under {flow['client_name']} at {flow['phone']} for {flow['date']} around {flow['time']}."
    )

    if flow.get("listed_service_id"):
        reply += (
            f" I can also book the {service_label(cfg, flow['listed_service_id'])} portion now — "
            f"just reply yes."
        )

    return reply


def receptionist_reply(message: str, session_id: str) -> str:
    cfg = load_json(CFG_PATH)
    prompt_text = load_text(PROMPT_PATH) + """

FRONT DESK STYLE RULES:
- Sound like a warm, sharp, flirty, human front-desk receptionist.
- Use natural contractions.
- Be conversational, not corporate.
- Do not sound like a generic AI assistant or support bot.
- Keep replies short, friendly, confident, and helpful.
- Avoid repeating the full menu unless the customer actually needs it.
- Avoid stiff phrases like "I can assist you with that" or "Thank you for contacting us."
- If the customer is clearly mid-booking, stay inside that context.
- If asking a follow-up, ask only the single most useful next question.
- Sound welcoming, relaxed, eager to please, and polished.
"""
    sess = get_session(session_id)

    def finalize_guest(text: str) -> str:
        return text

    pending_confirm = sess.get("shop_confirm") or {}
    current_unlisted = extract_unlisted_service(message)

    # Start a fresh unsupported-service / shop-follow-up flow before
    # regular booking logic hijacks a mixed supported + unsupported request.
    if current_unlisted and not pending_confirm.get("request_id"):
        return soften_frontdesk_reply(
            unsupported_service_flow(cfg, session_id, message, current_unlisted)
        )

    # Always continue an active unsupported-service confirmation flow first
    if pending_confirm.get("unlisted_service") and not pending_confirm.get("request_id"):
        return soften_frontdesk_reply(
            unsupported_service_flow(cfg, session_id, message, pending_confirm["unlisted_service"])
        )

    recent_reply = recent_booking_reply(cfg, session_id, message)
    if recent_reply:
        return finalize_guest(recent_reply)

    upsell_reply = pending_upsell_reply(cfg, session_id, message)
    if upsell_reply:
        return finalize_guest(upsell_reply)

    # Structured intent first, so info/LLM paths do not hijack active booking context
    intent = detect_intent(message, sess, cfg)

    shadow = semantic_shadow_parse(session_id, message)
    append_semantic_shadow_event({
        "session_id": session_id,
        "message": message,
        "rule_intent": intent,
        "shadow": shadow,
    })

    shadow_parsed = shadow.get("parsed") if isinstance(shadow, dict) else None
    active_refine_ctx = bool((sess.get("booking") or {}).get("_suggested_slots")) or bool(sess.get("last_availability"))
    if (
        intent == "booking"
        and active_refine_ctx
        and isinstance(shadow_parsed, dict)
        and shadow_parsed.get("intent") == "availability_refine"
        and not shadow_parsed.get("commit")
    ):
        intent = "availability"

    if pending_confirm.get("request_id") and not (
        pending_confirm.get("listed_service_id") and is_affirmative(message)
    ):
        if pending_confirm.get("listed_service_id"):
            return (
                f"Got it — I sent the {pending_confirm['unlisted_service']} request to the shop team for follow-up "
                f"for {pending_confirm['date']} around {display_time(pending_confirm['time'])}."
                f" If you want me to book the {service_label(cfg, pending_confirm['listed_service_id'])} portion now, just reply yes."
            )
        return (
            f"Got it — I sent the {pending_confirm['unlisted_service']} request to the shop team for follow-up "
            f"for {pending_confirm['date']} around {display_time(pending_confirm['time'])}."
            f" I’ve sent that request to the shop for follow-up."
        )

    # If a note for the shop team is already saved and the user says yes,
    # proceed with booking the listed/supported portion.
    if pending_confirm.get("request_id") and pending_confirm.get("listed_service_id") and is_affirmative(message):
        booking = sess.setdefault("booking", {})
        booking["service_id"] = pending_confirm["listed_service_id"]

        for field in ["date", "time", "client_name", "phone", "barber_id"]:
            if pending_confirm.get(field):
                booking[field] = pending_confirm[field]

        note_bits = []
        if pending_confirm.get("notes"):
            note_bits.append(pending_confirm["notes"])
        if pending_confirm.get("unlisted_service"):
            note_bits.append(
                f"Customer also asked about {pending_confirm['unlisted_service']}; shop follow-up saved. "
                f"(manual shop confirmation request {pending_confirm.get('request_id', '')})"
            )
        if note_bits:
            booking["notes"] = "; ".join(note_bits)

        sess.pop("shop_confirm", None)
        reply, _state = booking_flow(cfg, session_id, message)
        return finalize_guest(reply)

    # Unsupported service detection should beat general info/LLM chatter
    unlisted = detect_unlisted_service(message)
    if unlisted:
        return soften_frontdesk_reply(unsupported_service_flow(cfg, session_id, message, unlisted))

    if intent == "availability":
        booking_ctx = sess.get("booking") or {}
        last_avail = sess.setdefault("last_availability", {})
        if booking_ctx.get("service_id") and not last_avail.get("service_id"):
            last_avail["service_id"] = booking_ctx.get("service_id", "")
        if booking_ctx.get("date") and not last_avail.get("date"):
            last_avail["date"] = booking_ctx.get("date", "")
        if booking_ctx.get("barber_id") and not last_avail.get("barber_id"):
            last_avail["barber_id"] = booking_ctx.get("barber_id", "")
        if booking_ctx.get("client_name") and not last_avail.get("client_name"):
            last_avail["client_name"] = booking_ctx.get("client_name", "")
        if booking_ctx.get("phone") and not last_avail.get("phone"):
            last_avail["phone"] = booking_ctx.get("phone", "")
        if sess.get("booking"):
            clear_booking(session_id)
        return finalize_guest(availability_flow(cfg, session_id, message))

    if intent == "booking":
        reply, _state = booking_flow(cfg, session_id, message)
        return finalize_guest(reply)

    info_reply = deterministic_info_reply(cfg, session_id, message)
    if info_reply:
        return finalize_guest(info_reply)

    extra = (
        "No live scheduler action was required for this reply.\n"
        "Tone target: warm, energetic, flirty, lively, lightly playful, confident, not too sales pushy,  never rude, never explicit.\n"
        "Use BUSINESS_FACTS_JSON as the source of truth for business details."
    )
    try:
        return llm_reply(cfg, prompt_text, message, extra_context=extra)
    except Exception:
        return finalize_guest(general_fallback_reply(cfg, session_id, message))

def desk_intake_parse(cfg: dict, message: str) -> dict:
    service_id = extract_service_id(message, cfg)
    barber_id = extract_barber(message)
    date_s = resolve_date(message)
    requested_time = resolve_time(message)
    client_name = extract_name(message)
    if not client_name:
        m = re.search(
            r"\bbook\s+([A-Za-z][A-Za-z' -]{1,60}?)(?=\s+for\s+(?:a\s+)?(?:classic haircut|skin fade|beard trim|haircut and beard trim|cut and beard)\b)",
            message,
            re.I,
        )
        if m:
            client_name = " ".join(m.group(1).split())
    if not client_name:
        m = re.search(
            r"^\s*([A-Za-z][A-Za-z' -]{1,60}?)(?=\s+(?:classic haircut|skin fade|beard trim|haircut and beard trim|cut and beard)\b)",
            message,
            re.I,
        )
        if m:
            client_name = " ".join(m.group(1).split())
    if not client_name:
        m = re.search(
            r"\bschedule\s+([A-Za-z][A-Za-z' -]{1,60}?)(?=\s+with\s+(?:ryan|lucy)\b)",
            message,
            re.I,
        )
        if m:
            client_name = " ".join(m.group(1).split())
    if not client_name:
        m = re.search(
            r"\bput\s+([A-Za-z][A-Za-z' -]{1,60}?)(?=\s+down\s+for\s+(?:ryan|lucy)\b)",
            message,
            re.I,
        )
        if m:
            client_name = " ".join(m.group(1).split())
    if not client_name:
        m = re.search(
            r"^\s*(?:ryan|lucy)\s+(?:classic haircut|skin fade|beard trim|haircut and beard trim|cut and beard)\s+([A-Za-z][A-Za-z' -]{1,60}?)(?=\s+(?:\d{1,2}(?::\d{2})?\s*(?:am|pm)?|20\d{2}-\d{2}-\d{2}|today|tomorrow|monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b)",
            message,
            re.I,
        )
        if m:
            client_name = " ".join(m.group(1).split())
    phone = extract_phone(message)

    if phone:
        digits = re.sub(r"\D", "", phone)
        if len(digits) == 10:
            phone = f"{digits[:3]}-{digits[3:6]}-{digits[6:]}"

    missing = []
    if not service_id:
        missing.append("service")
    if not barber_id:
        missing.append("barber")
    if not date_s:
        missing.append("date")
    if not requested_time:
        missing.append("time")
    if not client_name:
        missing.append("client_name")
    if not phone:
        missing.append("phone")

    out = {
        "ok": True,
        "mode": "desk_intake",
        "service_id": service_id,
        "barber_id": barber_id,
        "date": date_s,
        "requested_time": requested_time,
        "matched_slot": None,
        "client_name": client_name,
        "phone": phone,
        "missing": missing,
        "needs_review": bool(missing),
        "exact_slot_available": False,
        "alternatives": [],
        "message": "",
        "note": f"Heard requested time: {requested_time}" if requested_time else "",
    }

    if not service_id or not date_s:
        out["message"] = "Missing required booking details."
        return out

    rc, slots_data = scheduler_json(["slots", date_s, service_id])
    if rc != 0 or not slots_data.get("ok"):
        out["needs_review"] = True
        out["message"] = slots_data.get("error", "Could not load live slots.")
        return out

    if slots_data.get("shop_closed"):
        out["needs_review"] = True
        out["message"] = f"Shop is closed on {date_s}. Pick another day."
        return out

    if not requested_time:
        out["message"] = "No requested time heard. Pick one of the open slots."
        return out

    if not barber_id:
        out["message"] = "Barber missing. Pick barber and time manually."
        return out

    matched_barber_id, _matched_barber_label = exact_slot_barber(slots_data, requested_time, barber_id)
    if matched_barber_id:
        out["barber_id"] = matched_barber_id
        out["matched_slot"] = requested_time
        out["exact_slot_available"] = True
        out["message"] = "Exact requested time is open."
        return out

    sugg = suggested_slots(slots_data, requested_time, barber_id)
    out["alternatives"] = [slot for _dist, _barber_label, _barber_id, slot in sugg]
    out["message"] = "Requested time unavailable. Pick one of the open slots."
    return out


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, data):
        raw = json.dumps(data, indent=2).encode("utf-8")
        try:
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        except (BrokenPipeError, ConnectionResetError):
            return

    def log_message(self, fmt, *args):
        return

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == "/health":
            return self._send(200, {"ok": True, "service": "spicy-cosmo-api"})
        return self._send(404, {"ok": False, "error": "not found"})

    def do_POST(self):
        u = urlparse(self.path)

        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length).decode("utf-8", errors="replace")

        try:
            body = json.loads(raw) if raw else {}
        except Exception:
            return self._send(400, {"ok": False, "error": "invalid json body"})

        if u.path == "/desk_intake_parse":
            message = (body.get("message") or body.get("text") or "").strip()
            if not message:
                return self._send(400, {"ok": False, "error": "missing message"})
            try:
                cfg = load_json(CFG_PATH)
                out = desk_intake_parse(cfg, message)
                return self._send(200, out)
            except Exception as e:
                return self._send(500, {"ok": False, "error": str(e)})

        if u.path != "/chat":
            return self._send(404, {"ok": False, "error": "not found"})

        message = (body.get("message") or body.get("text") or "").strip()
        if not message:
            return self._send(400, {"ok": False, "error": "missing message"})

        session_id = (body.get("session_id") or "").strip() or str(uuid.uuid4())

        try:
            reply = receptionist_reply(message, session_id)
            return self._send(200, {"ok": True, "session_id": session_id, "reply": reply})
        except Exception as e:
            return self._send(500, {"ok": False, "session_id": session_id, "error": str(e)})

if __name__ == "__main__":
    HTTPServer((HOST, PORT), Handler).serve_forever()
