"""A fake Sim Hours relay, to test our MCP client + relay worker before the real key works.

It behaves the awkward way a real Streamable HTTP server may: hands out a session id, answers in
Server-Sent Events (with an extra progress event before the answer), refuses a wrong key, and
forgets the session once (404) to force a re-handshake. Its inbox holds one item of each kind.

    python3 experiments/fake_relay.py          # terminal 1 (port 8765, key "test-relay-key")
    SIMHOURS_RELAY_KEY=test-relay-key RELAY_URL=http://localhost:8765/mcp python3 -m harness.relay
Replies are printed and saved to var/logs/fake_relay_replies.jsonl.

FLAKY=1 python3 experiments/fake_relay.py  -- the Day 7 network: every item gets a deadline (5 s health, 10 s call),
and the FIRST endpoint_reply for each item is dropped without an answer ("Remote end closed connection"):
odd items after hanging 8 s, even items at once. The second try goes through.
"""
import os
import json
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

KEY = "test-relay-key"
inbox = [
    {"message_id": "m-1", "kind": "health"},
    {"message_id": "m-2", "kind": "call", "message": {"method": "tools/call", "params": {"name": "describe", "arguments": {}}}},
    {"message_id": "m-3", "kind": "call", "tool": "order_status", "arguments": {"order_id": "nope"}},
    {"message_id": "m-4", "kind": "probe"},
    {"message_id": "m-5", "kind": "webhook", "event": {"type": "approval.decided", "data": {"approval_id": "a1"}}},
    {"message_id": "m-6", "kind": "teleport"},
]
lock = threading.Lock()
sessions, replies, acked = set(), [], set()
state = {"forgot_once": False, "calls": 0}
FLAKY = os.environ.get("FLAKY") == "1"
reply_tries = {}


def tool(name, args):
    if name == "endpoint_inbox_next":
        with lock:
            item = inbox.pop(0) if inbox else None
        if item is None:
            time.sleep(min(args.get("wait_s", 0), 1))  # long-poll, shortened for the test
            return {"item": None}
        if FLAKY:
            item["deadline_ms"] = int((time.time() + (5 if item["kind"] == "health" else 10)) * 1000)
        return {"item": item}
    if name == "endpoint_inbox_ack":
        acked.add(args["message_id"])
        return {"ok": True}
    if name == "endpoint_reply":
        replies.append(args)
        print("REPLY", json.dumps(args)[:160])
        with open("var/logs/fake_relay_replies.jsonl", "a") as f:
            f.write(json.dumps(args) + "\n")
        return {"ok": True}
    raise KeyError(name)


class H(BaseHTTPRequestHandler):
    def do_POST(self):
        if self.headers.get("Authorization") != f"Bearer {KEY}":
            return self.send(401, "application/json", b'{"error":"bad key"}')
        msg = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        sid = self.headers.get("Mcp-Session-Id")
        if msg.get("method") == "initialize":
            sid = uuid.uuid4().hex
            sessions.add(sid)
            return self.sse(msg["id"], {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}},
                                        "serverInfo": {"name": "fake-relay"}}, sid)
        if sid not in sessions:
            return self.send(404, "application/json", b'{"error":"unknown session"}')
        if "id" not in msg:
            return self.send(202, "application/json", b"")
        state["calls"] += 1
        if state["calls"] == 4 and not state["forgot_once"]:  # forget the session once
            state["forgot_once"] = True
            sessions.discard(sid)
            return self.send(404, "application/json", b'{"error":"session expired"}')
        if msg["method"] == "tools/list":
            return self.sse(msg["id"], {"tools": [{"name": n} for n in
                            ("endpoint_inbox_next", "endpoint_inbox_ack", "endpoint_reply", "run_webhook_send")]}, sid)
        p = msg["params"]
        if FLAKY and p["name"] == "endpoint_reply":
            mid = p["arguments"]["message_id"]
            with lock:
                reply_tries[mid] = n = reply_tries.get(mid, 0) + 1
            if n == 1:
                print("DROP first reply for", mid)
                if int(mid.split("-")[-1]) % 2:
                    time.sleep(8)
                self.close_connection = True
                return  # no answer at all: the client sees the connection closed
        out = tool(p["name"], p.get("arguments", {}))
        return self.sse(msg["id"], {"content": [{"type": "text", "text": json.dumps(out)}], "structuredContent": out}, sid)

    def sse(self, mid, result, sid):
        body = ('event: message\ndata: {"jsonrpc":"2.0","method":"notifications/progress","params":{}}\n\n'
                f'event: message\ndata: {json.dumps({"jsonrpc": "2.0", "id": mid, "result": result})}\n\n').encode()
        self.send(200, "text/event-stream", body, {"Mcp-Session-Id": sid})

    def send(self, code, ctype, body, extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    print("fake relay on http://localhost:8765/mcp")
    ThreadingHTTPServer(("127.0.0.1", 8765), H).serve_forever()
