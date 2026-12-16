"""model_proxy.py: how an app version reaches a model without holding any key.

Apps are separate processes and (by design, deploy.py) get none of the harness's keys. When an app needs a model
it POSTs to this proxy on 127.0.0.1; the proxy calls llm.chat() with the harness's keys. So:
  - keys stay in the harness process (a model-written app can't leak what it doesn't have)
  - every app model call lands in the same ledger (var/ledger/llm_calls.jsonl), tagged with product + request
  - the rate-limit waits and fallbacks (8,000 tokens/min on Groq's free tier) live in one place

POST http://127.0.0.1:$MODEL_PROXY_PORT/chat
  {"product_id", "request_id", "purpose", "messages", "json_mode", "required", "max_tokens", "deadline_s", "reasoning"}
-> {"text", "data", "provider", "model", ...}  or 502 {"error": "..."}
Only role "A" is offered to apps. Listens on 127.0.0.1 only: nothing outside this machine can use it.
"""
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import llm

PORT = int(os.environ.get("MODEL_PROXY_PORT", "8090"))


class Proxy(BaseHTTPRequestHandler):
    def do_POST(self):
        if self.path != "/chat":
            return self._send(404, {"error": "not found"})
        try:
            d = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            out = llm.chat("A", d["messages"], json_mode=bool(d.get("json_mode")), required=tuple(d.get("required") or ()),
                           purpose=f"app.{d.get('purpose', '')}", run_id=f"{d.get('product_id', '')}/{d.get('request_id', '')}",
                           max_tokens=int(d.get("max_tokens") or 2000), deadline_s=d.get("deadline_s"),
                           reasoning=d.get("reasoning"), timeout=int(d.get("timeout") or 60))
            self._send(200, out)
        except Exception as err:
            self._send(502, {"error": str(err)[:500]})

    def _send(self, code, obj):
        body = json.dumps(obj, default=str).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


_started = False


def start():
    """Start once, in a background thread of whichever harness process runs (front door or relay)."""
    global _started
    if _started:
        return PORT
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Proxy)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    _started = True
    return PORT
