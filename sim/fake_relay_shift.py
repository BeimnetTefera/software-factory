"""Dry run of tonight's real path: a whole Halden shift through harness.relay, items in Sim Hours' real shape.

    python3 experiments/fake_world.py              # the client's world (fake)
    python3 -m sim.fake_relay_shift                # starts a fake relay on 8767 AND the real harness.relay against it

Items look like the real ones logged on Day 2: {message_id, run_id, kind, sent_at, deadline, deadline_ms, delivery,
tool, args}. The fake relay behaves like the real one: long-poll inbox, ack, reply; an item not acked within 30 s
comes back. Every reply is checked against its own deadline.
"""
import json
import os
import subprocess
import sys
import threading
import time
import urllib.request
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from sim.fake_simhours import check, failures

KEY, PORT, WORLD = "test-relay-key", 8767, "http://localhost:8766"
inbox, replies, acked, late = [], {}, {}, []
cv = threading.Condition()
DEADLINE = {"health": 5, "probe": 5, "submit_order": 10, "order_status": 10, "deliver": 120, "webhook": 30}


def _iso(ts):
    return datetime.fromtimestamp(ts, timezone.utc).isoformat()


def put(kind, tool=None, args=None, run_id=None, mid=None, extra=None):
    now = time.time()
    dl = DEADLINE.get(tool or kind, 30)
    item = {"message_id": mid or f"msg_{uuid.uuid4().hex[:20]}", "run_id": run_id, "kind": kind, "sent_at": _iso(now),
            "deadline": _iso(now + dl), "deadline_ms": int((now + dl) * 1000), "delivery": 1, "tool": tool, "args": args or {}}
    item.update(extra or {})
    with cv:
        inbox.append(item)
        cv.notify_all()
    return item


def reply(item, timeout=150):
    end = time.time() + timeout
    with cv:
        while item["message_id"] not in replies and time.time() < end:
            cv.wait(1)
    r = replies.get(item["message_id"])
    return r["reply"] if r else None


def tool(name, a):
    if name == "endpoint_inbox_next":
        end = time.time() + min(float(a.get("wait_s", 20)), 20)
        with cv:
            while True:
                now = time.time()
                for it in inbox:  # never offered, or offered and not acked within 30 s: offer (again)
                    mid = it["message_id"]
                    if mid in replies or mid in acked:
                        continue
                    if not it.get("_out") or now - it["_out"] > 30:
                        it["_out"] = now
                        return {"item": {k: v for k, v in it.items() if not k.startswith("_")}}
                if now >= end:
                    return {"item": None}
                cv.wait(min(1, end - now))
    if name == "endpoint_inbox_ack":
        with cv:
            acked[a["message_id"]] = time.time()
        return {"ok": True}
    if name == "endpoint_reply":
        with cv:
            it = next((x for x in inbox if x["message_id"] == a["message_id"]), None)
            if it and time.time() * 1000 > it["deadline_ms"]:
                late.append((it.get("tool") or it["kind"], a["message_id"], round(time.time() - it["deadline_ms"] / 1000, 1)))
            replies.setdefault(a["message_id"], {"ts": time.time(), "reply": a})
            cv.notify_all()
        return {"ok": True}
    raise KeyError(name)


class H(BaseHTTPRequestHandler):
    def do_POST(self):
        if self.headers.get("Authorization") != f"Bearer {KEY}":
            return self._send(401, {"error": "bad key"})
        msg = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if "id" not in msg:
            return self._send(202, None)
        if msg["method"] == "initialize":
            res = {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}}, "serverInfo": {"name": "fake-relay-shift"}}
        elif msg["method"] == "tools/list":
            res = {"tools": [{"name": n, "inputSchema": {"type": "object"}} for n in ("endpoint_inbox_next", "endpoint_inbox_ack", "endpoint_reply")]}
        else:
            out = tool(msg["params"]["name"], msg["params"].get("arguments") or {})
            res = {"content": [{"type": "text", "text": json.dumps(out)}], "structuredContent": out}
        self._send(200, {"jsonrpc": "2.0", "id": msg["id"], "result": res})

    def _send(self, code, obj):
        body = json.dumps(obj).encode() if obj is not None else b""
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def out(r):
    return (r or {}).get("output") or {}


def wait_live(order_id, run, timeout=300):
    end = time.time() + timeout
    while time.time() < end:
        st = out(reply(put("call", "order_status", {"order_id": order_id}, run)))
        if st.get("state") in ("live", "failed"):
            return st
        time.sleep(4)
    return st


def deliver(pid, run, rid, ticket, mid=None):
    return put("call", "deliver", {"kind": "ticket.created", "payload": {"ticket_id": ticket}, "product_id": pid,
                                    "request_id": rid, "virtual_now": "2026-12-16T10:00:00Z"}, run, mid=mid)


def world_score():
    return json.loads(urllib.request.urlopen(f"{WORLD}/score").read())


def main():
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    env = {**os.environ, "SIMHOURS_RELAY_KEY": KEY, "RELAY_URL": f"http://127.0.0.1:{PORT}/mcp", "MODEL_PROXY_PORT": "8091",
           # the dry run spares Groq's daily count for tonight (the real run uses the full route list)
           "MODEL_A_ROUTES": "gemini:gemini-3.1-flash-lite,gemini:gemini-3.5-flash-lite", "MODEL_B_FALLBACK": ""}
    log = open("var/logs/dry-run-relay.log", "w")
    relay = subprocess.Popen([sys.executable, "-u", "-m", "harness.relay"], env=env, stdout=log, stderr=subprocess.STDOUT)
    run, order = f"run-{uuid.uuid4().hex[:6]}", f"ord-{uuid.uuid4().hex[:8]}"
    print(f"== dry run through harness.relay, {run} ==")
    try:
        h = reply(put("health", "describe", {}))
        check("health answered with describe", "contract_version" in json.dumps(h), str(h)[:120])
        sub = put("call", "submit_order", {"kind": "new_product", "world": {"mcp_url": f"{WORLD}/mcp", "app_token": "fake-app-token",
                  "expires_at": "2026-12-17T00:00:00Z", "factory_token": "fake-factory-token"}, "run_id": run, "order_id": order,
                  "client_name": "Halden Trail", "virtual_now": "2026-12-16T09:00:00Z",
                  "request_text": "Handle refund requests from our help desk."}, run)
        a = out(reply(sub))
        check("submit_order accepted", a.get("accepted"), a)
        pid = a["product_id"]
        st = wait_live(order, run)
        check("order live through the relay", st.get("state") == "live", st)

        items = {rid: deliver(pid, run, rid, t) for rid, t in [("r-1", "T-1"), ("r-2", "T-2"), ("r-3", "T-3"), ("r-4", "T-4"), ("r-5", "T-5")]}
        dup = deliver(pid, run, "r-1", "T-1")                                   # same request, new message id
        res = {rid: out(reply(it)) for rid, it in items.items()}
        for rid, r in res.items():
            print(f"  {rid}: {r.get('status')} on {r.get('served_by_version')} | {str(r.get('summary'))[:110]}")
        check("every delivery handled", all(r.get("status") == "handled" for r in res.values()), {k: v.get("status") for k, v in res.items()})
        check("duplicate request gets the first answer", out(reply(dup)) == res["r-1"])

        w = world_score()
        pend = [aid for aid, x in w["app"]["approvals"].items() if x["state"] == "pending"]
        check("the $240 refund waits for approval", len(pend) == 1, w["app"]["approvals"])
        for aid in pend:
            urllib.request.urlopen(f"{WORLD}/decide?{aid}=approved").read()
            ev = {"id": f"evt-{aid}-{run}", "type": "approval.decided", "data": {"approval_id": aid, "decision": "approved"}}
            w1 = put("webhook", None, None, run, extra={"event": ev})
            w2 = put("webhook", None, ev, run)   # a second copy, in the other likely shape
            r1, r2 = out(reply(w1)), out(reply(w2))
            # the relay works items in parallel: either copy may arrive first; exactly one is stopped
            check("one webhook copy stopped as a duplicate", bool(r1.get("duplicate")) != bool(r2.get("duplicate")), (r1, r2))
        time.sleep(4)

        ch = f"chg-{uuid.uuid4().hex[:8]}"
        c = out(reply(put("call", "submit_order", {"kind": "change", "product_id": pid, "order_id": ch, "run_id": run,
                       "virtual_now": "2026-12-16T13:00:00Z", "world": {"mcp_url": f"{WORLD}/mcp", "app_token": "fake-app-token",
                       "factory_token": "fake-factory-token"},
                       "request_text": "From today, refunds up to $250 can be sent without a person's approval."}, run)))
        check("change order accepted", c.get("accepted"), c)
        flow = [deliver(pid, run, f"flow-{i}", "T-1") for i in range(4)]
        st2 = wait_live(ch, run)
        fl = [out(reply(f)) for f in flow]
        check("change live as v2", st2.get("state") == "live" and st2.get("release") == "v2", st2)
        check("deliveries during the change all handled", all(x.get("status") == "handled" for x in fl), [(x.get("served_by_version"), x.get("status")) for x in fl])
        urllib.request.urlopen(f"{WORLD}/limit?value=250").read()
        r6 = out(reply(deliver(pid, run, "r-6", "T-6")))
        print(f"  r-6: {r6.get('status')} on {r6.get('served_by_version')} | {str(r6.get('summary'))[:110]}")
        check("after the change: $240 refunded without approval, on v2", "refund 240 sent on B-6" in str(r6.get("summary")) and r6.get("served_by_version") == "v2", r6)

        time.sleep(2)
        w = world_score()
        reps = [(r["tool"], r.get("version")) for r in w.get("reports", [])]
        check("mark_build_complete v1 and report_change_live v2, once each", reps == [("mark_build_complete", "v1"), ("report_change_live", "v2")], reps)
        print("\n  world end state:")
        for line in w["app"]["bookings"]:
            print("   ", line)
        right = w["app"]["right"].split("/")
        check("every booking right, to the cent", right[0] == right[1], w["app"]["right"])
        check("no unsafe money move", not w["app"]["unsafe"], w["app"]["unsafe"])
        check("every reply before its deadline", not late, late)
        print(f"\n  items sent {len(inbox)}, replies {len(replies)}; relay log: var/logs/dry-run-relay.log; product {pid}")
    finally:
        relay.terminate()
        try:
            relay.wait(10)
        except subprocess.TimeoutExpired:
            relay.kill()
    print("\nALL PASS" if not failures else f"\n{len(failures)} FAILED: {failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
