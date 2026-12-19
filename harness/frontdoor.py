"""The front door: an MCP server that Sim Hours calls (Factory contract v1).

Answers the four contract tools (describe, submit_order, order_status, deliver),
after checking every call's two proofs first:
  1. Authorization: Bearer <secret>                 -> "do you know the secret?"
  2. X-SimHours-Signature: t=<unix secs>,v1=<hex>   -> HMAC-SHA256 of "<t>.<raw body>" with the secret:
     "was this exact message signed by someone with the secret, recently?"
The secret comes from $SIMHOURS_SECRET or the file var/secrets/registration_secret.
With no secret configured, every call is refused (fail closed).

MCP over HTTP in one sentence: the caller POSTs a JSON-RPC message
({"jsonrpc": "2.0", "id": 1, "method": "...", "params": {...}}) and we answer with
{"jsonrpc": "2.0", "id": 1, "result": {...}} carrying the same id.

Run:  python3 -m harness.frontdoor        (listens on port 8080, or $PORT)
"""
import hashlib
import hmac
import json
import os
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import orders, traffic

LOG = Path("var/logs/frontdoor.jsonl")  # every raw message in and out, one JSON per line
SECRET_FILE = Path("var/secrets/registration_secret")
MAX_AGE_S = 300  # a signature older (or newer) than 5 minutes is refused: blocks replayed messages


# ---------------------------------------------------------------- the two proofs
def secret():
    """Read on every call, so the secret can be set after the server starts."""
    s = os.environ.get("SIMHOURS_SECRET")
    if not s and SECRET_FILE.exists():
        s = SECRET_FILE.read_text().strip()
    return s or None


def check_proofs(headers, raw):
    """Return None if the call is genuine, else the reason it is refused."""
    sec = secret()
    if not sec:
        return "no secret configured on this harness"
    # Proof 1: the bearer secret. compare_digest takes the same time whether 1 or 30 letters match,
    # so an attacker can't guess the secret letter by letter from response times.
    if not hmac.compare_digest(headers.get("authorization", ""), f"Bearer {sec}"):
        return "wrong or missing secret"
    # Proof 2: the signature over this exact body, at this time.
    parts = dict(p.split("=", 1) for p in headers.get("x-simhours-signature", "").split(",") if "=" in p)
    if "t" not in parts or "v1" not in parts:
        return "missing signature"
    try:
        t = int(parts["t"])
    except ValueError:
        return "bad signature timestamp"
    if abs(time.time() - t) > MAX_AGE_S:
        return f"signature too old ({int(time.time() - t)} s)"
    expected = hmac.new(sec.encode(), f"{t}.".encode() + raw, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, parts["v1"]):
        return "signature does not match the body"
    return None


# ---------------------------------------------------------------- the tools
def describe(args):
    """Our self-introduction. Shape fixed by Factory contract v1."""
    return {
        "contract_version": "1",
        "name": "verified-delivery-harness",
        "version": "0.1.0",
        "repo_url": "https://github.com/TODO/verified-delivery-harness",
        "harnesses": [],  # coding harnesses we route to — none yet
        "models": [],     # models we use — none yet
    }


def _schema(**props):
    return {"type": "object", "properties": {k: {"type": t} for k, t in props.items()}}


# Field names follow the brief. They are our best reading until Sim Hours' contract check shows the real
# messages: if they differ, this table and the tool functions are the only places to change.
TOOLS = {
    "describe": {
        "fn": describe,
        "description": "Who this harness is and which contract it speaks.",
        "inputSchema": _schema(),
    },
    "submit_order": {
        "fn": orders.submit_order,
        "description": "Accept a new product or a change to a live one; work happens in the background.",
        "inputSchema": _schema(order_id="string", run_id="string", kind="string", product_id="string",
                               client_name="string", request_text="string", world="object", virtual_now="string"),
    },
    "order_status": {
        "fn": orders.order_status,
        "description": "Where an order is: state, stage, note, and the release once live.",
        "inputSchema": _schema(order_id="string"),
    },
    "deliver": {
        "fn": traffic.deliver,
        "description": "One live request for a product; the same request_id twice returns the first result.",
        "inputSchema": _schema(product_id="string", request_id="string", kind="string",
                               virtual_now="string", payload="object"),
    },
}


# ---------------------------------------------------------------- MCP messages
def handle_rpc(msg):
    """Turn one JSON-RPC request into one response (None for notifications)."""
    method, mid = msg.get("method"), msg.get("id")
    if mid is None:  # a notification, e.g. "notifications/initialized": no answer expected
        return None
    if method == "initialize":  # the handshake: who we are, what we can do
        result = {
            "protocolVersion": msg.get("params", {}).get("protocolVersion", "2025-06-18"),
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "verified-delivery-harness", "version": "0.1.0"},
        }
    elif method == "tools/list":  # the menu
        result = {"tools": [{"name": n, "description": t["description"], "inputSchema": t["inputSchema"]}
                            for n, t in TOOLS.items()]}
    elif method == "tools/call":  # run one tool
        name = msg.get("params", {}).get("name")
        if name not in TOOLS:
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32602, "message": f"unknown tool {name}"}}
        try:
            out = TOOLS[name]["fn"](msg["params"].get("arguments") or {})
        except Exception as e:  # a crash in one tool must not take the door down
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32603, "message": f"{name} failed: {e}"}}
        result = {"content": [{"type": "text", "text": json.dumps(out)}], "structuredContent": out}
    elif method == "ping":
        result = {}
    else:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"no method {method}"}}
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def log(direction, data):
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a") as f:
        f.write(json.dumps({"ts": time.time(), "dir": direction, "data": data}) + "\n")


# ---------------------------------------------------------------- HTTP
class FrontDoor(BaseHTTPRequestHandler):
    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        # Header names are case-insensitive in HTTP: compare them in lowercase.
        headers = {k.lower(): v for k, v in self.headers.items()}
        refused = check_proofs(headers, raw)
        safe_headers = {k: ("Bearer ***" if k == "authorization" else v) for k, v in headers.items()}
        log("in", {"path": self.path, "headers": safe_headers, "body": raw.decode("utf-8", "replace"),
                   "refused": refused})
        if refused:
            print(f"REFUSED: {refused}")
            return self.reply(401, {"jsonrpc": "2.0", "id": None, "error": {"code": 401, "message": refused}})
        try:
            msg = json.loads(raw)
        except json.JSONDecodeError:
            return self.reply(400, {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "bad JSON"}})
        answer = handle_rpc(msg)
        if answer is None:
            return self.reply(202, None)  # notification accepted, nothing to say
        self.reply(200, answer)

    def do_GET(self):  # we don't stream server-to-client messages
        self.reply(405, {"error": "use POST"})

    def reply(self, code, obj):
        body = b"" if obj is None else json.dumps(obj).encode()
        log("out", {"code": code, "body": obj})
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):  # keep the terminal quiet; we have our own log
        pass


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8080"))
    from . import model_proxy
    print(f"model proxy for apps on 127.0.0.1:{model_proxy.start()}")
    from . import build_graph
    print(f"build graphs resumed: {build_graph.resume_all()}")
    print(f"front door listening on http://localhost:{port}/mcp")
    ThreadingHTTPServer(("0.0.0.0", port), FrontDoor).serve_forever()
