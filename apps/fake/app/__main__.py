"""The stand-in app (chapter 5): answers "handled" to every delivery. No rules, no refunds.

It writes one line per delivery it receives to $DATA_DIR/calls.jsonl, so a test can count
how many times "the kitchen cooked" each request.
"""
import json
import os
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

VERSION = os.environ.get("APP_VERSION", "dev")
CALLS = Path(os.environ.get("DATA_DIR", ".")) / "calls.jsonl"
SLOW_S = float(os.environ.get("FAKE_SLOW_S", "0"))  # for experiments: pretend to work slowly


class App(BaseHTTPRequestHandler):
    def do_GET(self):
        self._send({"ok": True, "version": VERSION} if self.path.startswith("/health") else {"error": "not found"})

    def do_POST(self):
        d = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        with CALLS.open("a") as f:
            f.write(json.dumps({"ts": time.time(), "version": VERSION, "request_id": d.get("request_id")}) + "\n")
        time.sleep(SLOW_S)
        self._send({"status": "handled", "summary": f"stand-in {VERSION}: handled {d.get('kind')}"})

    def _send(self, obj):
        body = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


ThreadingHTTPServer(("127.0.0.1", int(os.environ.get("PORT", "9100"))), App).serve_forever()
