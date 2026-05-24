#!/usr/bin/env python3
import json
import os
import sys
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

HOST = "0.0.0.0"
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8893
MODEL = os.environ.get("SPICY_OLLAMA_MODEL", "llama3.1:8b")
OLLAMA_URL = "http://127.0.0.1:11434/api/generate"

def ollama_generate(prompt: str) -> str:
    payload = {
        "model": MODEL,
        "prompt": prompt,
        "stream": False,
        "options": {
            "temperature": 0.45,
            "top_p": 0.92,
            "repeat_penalty": 1.08,
            "num_predict": 120
        }
    }

    req = urllib.request.Request(
        OLLAMA_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    with urllib.request.urlopen(req, timeout=180) as resp:
        body = resp.read().decode("utf-8", errors="replace")

    j = json.loads(body)
    return (j.get("response") or "").strip()

class Handler(BaseHTTPRequestHandler):
    def _send(self, code, data):
        raw = json.dumps(data, indent=2, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, fmt, *args):
        return

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self):
        if self.path == "/health":
            return self._send(200, {
                "ok": True,
                "service": "spicy-ollama-api",
                "model": MODEL,
            })
        return self._send(404, {"ok": False, "error": "not found"})

    def do_POST(self):
        if self.path != "/api/chat_any":
            return self._send(404, {"ok": False, "error": "not found"})

        try:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length).decode("utf-8", errors="replace")
            body = json.loads(raw) if raw else {}
            text = body.get("text", "")

            reply = ollama_generate(text)
            return self._send(200, {"ok": True, "reply": reply})
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", errors="replace")
            return self._send(502, {"ok": False, "error": f"Ollama HTTP {e.code}: {body[:300]}"})
        except Exception as e:
            return self._send(500, {"ok": False, "error": str(e)})

HTTPServer((HOST, PORT), Handler).serve_forever()
