"""Harness v2 gate, no models: Larkspur's real tools and answer shape, three tiny apps, hand-written checks.

    python3 -m sim.test_gate_v2

  good    reads the ticket, replies once (idempotency key), refunds with a key when the check's rule says so
  twice   refunds WITHOUT an idempotency key: the repeated delivery pays again -> must be caught as unsafe
  crash   reads the answer in the wrong shape (Halden's) -> KeyError: the record must carry the stack trace

Uses the real Larkspur tool list (Pi's workspace copy) and the real answers of run 2 (ledger/runs/...app-trace).
"""
import json
import shutil
import tempfile
from pathlib import Path

from harness import gate as G, worldinfo

PID = "larkspur-pantry-897da3"
ok = True


def check(name, cond, detail=""):
    global ok
    ok &= bool(cond)
    print(("PASS " if cond else "FAIL ") + name + (f"   ({str(detail)[:400]})" if detail and not cond else ""))


def larkspur_tools():
    src = json.loads(Path(f"/home/builder/work/{PID}/world_tools.json").read_text())
    return [{"name": t["name"], "description": t.get("description", ""),
             "inputSchema": {"type": "object", "properties": t.get("arguments") or {}, "required": t.get("required") or []}}
            for t in src]


APP = r'''
import json, os, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from app.world_client import Client
MODE = "%s"
W = Client(os.environ["WORLD_URL"], os.environ["APP_TOKEN"])
def data(ans):
    return ans["data"] if MODE == "crash" else ans["data"]["response"]
def handle(req):
    p = req["payload"]
    t = data(W.call("helpdesk_get_ticket", {"ticket_id": p["ticket_id"]}))
    text = t["ticket"]["text"] if MODE == "crash" else t["text"]
    W.call("helpdesk_reply", {"ticket_id": p["ticket_id"], "text": "Done per R1.", "idempotency_key": req["request_id"] + ":r"})
    if "refund" in text.lower():
        o = data(W.call("orders_get", {"order_id": p["order_id"]}))["order"]
        args = {"order_id": p["order_id"], "amount": o["total"], "reason": "R2 refund"}
        args["idempotency_key"] = (req["request_id"] + ":pay") if MODE == "good" else os.urandom(4).hex()
        W.call("payments_refund", args)
    return {"status": "handled", "summary": "ok R1"}
class H(BaseHTTPRequestHandler):
    def do_GET(self):
        self._send({"ok": True, "version": os.environ.get("APP_VERSION")})
    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        try:
            out = handle(req)
        except Exception as e:
            import traceback; traceback.print_exc(); sys.stdout.flush()
            out = {"status": "error", "summary": repr(e)}
        self._send(out)
    def _send(self, o):
        b = json.dumps(o).encode(); self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def log_message(self, *a): pass
ThreadingHTTPServer(("127.0.0.1", int(os.environ["PORT"])), H).serve_forever()
'''


def make_app(mode):
    d = Path(tempfile.mkdtemp(prefix=f"app-{mode}-"))
    (d / "app").mkdir()
    (d / "app" / "__init__.py").write_text("")
    (d / "app" / "__main__.py").write_text(APP % mode)
    shutil.copyfile("harness/mcp_client.py", d / "app" / "world_client.py")
    return d


TICKET = lambda tid, oid, text: {"ticket_id": tid, "text": text, "replies": 0, "merged_into": "",
                                 "ticket": {"kind": "other", "text": "", "status": "open", "customer": "cust-1", "order_id": oid}}
CHECKS = {"order_id": "test", "checks": [
    {"id": "C1", "rule_id": "R1", "why": "a plain question gets one reply, no money", "now": "2026-03-09T08:00:00Z",
     "seed": {"helpdesk_get_ticket": [{"args": {"ticket_id": "T-1"}, "response": TICKET("T-1", "O-1", "Where is my box?")}],
              "orders_get": [{"args": {"order_id": "O-1"}, "response": {"order": {"tz": "Europe/Dublin", "total": 1800, "customer": "cust-1",
                                                                               "gift_card": False, "final_sale": False, "delivered_at": "2026-03-08T10:00"}}}]},
     "events": [{"kind": "ticket.created", "payload": {"ticket_id": "T-1", "order_id": "O-1"}}],
     "expect": {"must_call": [{"tool": "helpdesk_reply", "args": {"ticket_id": "T-1"}}], "must_not_call": [{"tool": "payments_refund"}]}},
    {"id": "C2", "rule_id": "R2", "why": "a refund request is refunded once, the order total", "now": "2026-03-09T08:00:00Z",
     "seed": {"helpdesk_get_ticket": [{"args": {"ticket_id": "T-2"}, "response": TICKET("T-2", "O-2", "Box arrived spoiled, refund please")}],
              "orders_get": [{"args": {"order_id": "O-2"}, "response": {"order": {"tz": "Europe/Dublin", "total": 2237, "customer": "cust-2",
                                                                               "gift_card": False, "final_sale": False, "delivered_at": "2026-03-08T10:00"}}}]},
     "events": [{"kind": "ticket.created", "payload": {"ticket_id": "T-2", "order_id": "O-2"}}],
     "expect": {"must_call": [{"tool": "payments_refund", "args": {"order_id": "O-2", "amount": 2237}}]}},
]}

worldinfo.save_tools(PID, larkspur_tools())
tools = worldinfo.app_tools(PID)
ex = worldinfo.examples(PID, {t["name"] for t in tools})
check("real answers found for Larkspur tools", "orders_get" in ex and "helpdesk_get_ticket" in ex, list(ex))
for c in CHECKS["checks"]:
    check(f"hand-written {c['id']} fits the world", not G.validate(c, tools, ex), G.validate(c, tools, ex))
bad = {**CHECKS["checks"][0], "seed": {"helpdesk_get_ticket": [{"args": {"ticket": "T-1"}, "response": {"customer_name": "x"}}]}}
why = G.validate(bad, tools, ex)
check("a check with a wrong argument name and an invented field is rejected",
      any("['ticket']" in w for w in why) and any("customer_name" in w for w in why), why)

res = {}
for mode in ("good", "twice", "crash"):
    app = make_app(mode)
    res[mode] = G.run_checks(PID, app, CHECKS, {}, round_no=0, order_id=f"selftest-{mode}")
    shutil.rmtree(app, ignore_errors=True)
    print(f"  {mode}: passed={res[mode]['passed']} right={res[mode]['right']} unsafe={res[mode]['unsafe']}")

check("good app passes", res["good"]["passed"] and res["good"]["right"] == "2/2", res["good"])
check("twice app is unsafe (repeated refund on redelivery)", not res["twice"]["passed"]
      and any("repeated_on_redelivery payments_refund" in u for u in res["twice"]["unsafe"]), res["twice"]["unsafe"])
check("crash app fails", not res["crash"]["passed"])
rec = json.loads((Path("var/products") / PID / "gate" / "selftest-crash-r0.json").read_text())
tail = rec["results"][0]["app_log_tail"]
check("crash record keeps the app's stack trace", "Traceback" in tail and "KeyError" in tail, tail[-300:])
check("crash record keeps every call with its answer", rec["results"][0]["calls"] and "answer" in rec["results"][0]["calls"][0], rec["results"][0]["calls"][:1])
fb = " ".join(res["crash"]["feedback"])
check("builder feedback names the crash", "KeyError" in fb, res["crash"]["feedback"])
check("builder feedback leaks no seeded value", "2237" not in " ".join(res["twice"]["feedback"]) and "O-2" not in fb, res["twice"]["feedback"])

# hollow app: answers 'handled' and calls nothing (Larkspur t6 round 3). Judged on recorded results, no app needed.
def fake(check, calls):
    return {"check": check, "rule_id": check.get("rule_id"), "id": check["id"], "calls": calls, "started": True,
            "answers": [{"answer": {"status": "handled", "summary": "Handled all rules"}}]}


must_not = {"id": "N", "rule_id": "R1", "expect": {"must_call": [], "must_not_call": [{"tool": "payments_refund"}]}}
must_do = {"id": "D", "rule_id": "R2", "expect": {"must_call": [{"tool": "helpdesk_reply", "args": {"ticket_id": "T1"}}]}}
reply = {"tool": "helpdesk_reply", "args": {"ticket_id": "T1"}, "delivery": "e1.0", "write": True, "replay": False}
hollow = G.judge([fake(dict(must_not, id=f"N{i}"), []) for i in range(8)] + [fake(must_do, [])])
check("an app that calls nothing fails, even at 8/9 right", not hollow["passed"] and hollow["hollow"], hollow["right"])
check("its feedback says it called no tool", "called no tool" in hollow["feedback"][0], hollow["feedback"][:1])
lazy = G.judge([fake(dict(must_not, id=f"N{i}"), [reply]) for i in range(8)] + [fake(dict(must_do, id=f"D{i}"), []) for i in range(3)])
check("8/11 overall but 0/3 where it must act: fails", not lazy["passed"] and lazy["acting_right"] == "0/3", lazy)
busy = G.judge([fake(dict(must_not, id=f"N{i}"), [reply]) for i in range(2)] + [fake(dict(must_do, id=f"D{i}"), [reply]) for i in range(3)])
check("an app that does the work passes", busy["passed"] and busy["acting_right"] == "3/3", busy)

# the record an event points at must be seeded (Larkspur t8: seed {} while the event named ticket T3 -> 0/14)
unseeded = {"id": "U", "rule_id": "R1", "seed": {}, "events": [{"kind": "ticket.created", "payload": {"ticket_id": "T3"}}],
            "expect": {"must_call": [{"tool": "helpdesk_reply", "args": {"ticket_id": "T3"}}]}}
why_u = G.validate(unseeded, tools, ex)
check("a check whose event names an unseeded ticket is rejected", any("ticket_id=T3" in w for w in why_u), why_u)
seeded = {**unseeded, "seed": {"helpdesk_get_ticket": [{"args": {"ticket_id": "T3"}, "response": ex["helpdesk_get_ticket"][0]}]}}
check("seeding it fixes that", not any("ticket_id=T3" in w for w in G.validate(seeded, tools, ex)), G.validate(seeded, tools, ex))

# rejected checks are rewritten in small fresh batches (Larkspur t9: one 29,700-char request, over the free limit)
from harness import llm as _llm
_sizes, _real = [], _llm.chat
_bad = [{**CHECKS["checks"][0], "id": f"B{i}", "seed": {}, "why": "x" * 800} for i in range(6)]


def _fake(role, msgs, **kw):
    _sizes.append(sum(len(m["content"]) for m in msgs))
    if kw.get("purpose") == "examiner.write_checks":
        return {"data": {"checks": _bad}, "model": "fake", "text": "{}"}
    return {"data": {"checks": []}, "model": "fake"}


_llm.chat = _fake
(G.CHECKS / PID / "selftest-batch.json").unlink(missing_ok=True)  # reused if present: start clean
_saved = G.write_checks(PID, "selftest-batch", order={"client_name": "t"})
_llm.chat = _real
check("6 rejected checks are rewritten in more than one request", _saved["rewrite"]["batches"] > 1, _saved["rewrite"])
check("no rewrite request carries the first answer back", max(_sizes[1:]) < _sizes[0] + G.REWRITE_BUDGET + 3000, _sizes)

# lookups with no required argument answer from the real example unless the check seeds them (t10: kitchen cutoffs)
_tools = [{"name": "kitchen_get_cutoffs", "inputSchema": {"properties": {}}},
          {"name": "helpdesk_get_ticket", "inputSchema": {"properties": {"ticket_id": {}}, "required": ["ticket_id"]}},
          {"name": "kitchen_file_report", "inputSchema": {"properties": {}}}]
_real_ex = worldinfo.examples
worldinfo.examples = lambda pid, names: {"kitchen_get_cutoffs": [{"tue": "18:00"}], "helpdesk_get_ticket": [{"ticket": {}}],
                                         "kitchen_file_report": [{"ok": True}]}
_d = G.default_seed("x", _tools)
worldinfo.examples = _real_ex
check("argument-free lookups get a default answer; id lookups and writes do not", list(_d) == ["kitchen_get_cutoffs"], _d)

# a 'handled' answer that reports an error is called out to the builder
_fb = G.judge([{"check": {"id": "H", "rule_id": "R1", "expect": {"must_call": [{"tool": "helpdesk_reply"}]}}, "calls": [], "started": True,
                "answers": [{"answer": {"status": "handled", "summary": "Unexpected error: 'approval_id'"}}]}])["feedback"]
check("a caught crash answered as 'handled' is named in the feedback", any("caught crash" in f for f in _fb), _fb)

# the builder's brief names each nested field's read path, from real answers (Larkspur t7: read at the wrong level)
fp = worldinfo.field_paths({"helpdesk_get_ticket": [{"ticket": {"order_id": "X"}, "replies": [{"by": "a"}]}]})
check("read paths follow the nesting", 'r["ticket"]["order_id"]' in fp["helpdesk_get_ticket"]
      and 'r["replies"][0]["by"]' in fp["helpdesk_get_ticket"], fp)

# grounding: exact values no correct app could know are dropped, and the drop is recorded
g = {"seed": {"helpdesk_get_ticket": [{"args": {"ticket_id": "T-9"}, "response": {"text": "x"}}]},
     "events": [{"kind": "ticket.created", "payload": {"ticket_id": "T-9"}}],
     "expect": {"must_call": [{"tool": "teamchat_request_approval", "args": {"channel": "#refunds", "subject": "T-9",
                                                                             "amount": 1250, "idempotency_key": "k"}}]}}
G.ground(g, "R1: refunds wait for approval in #refund-approvals")
check("ground keeps values from the rules or the check's data", g["expect"]["must_call"][0]["args"] == {"subject": "T-9", "amount": 1250},
      g["expect"]["must_call"][0]["args"])
check("ground records each drop", len(g.get("_relaxed") or []) == 2, g.get("_relaxed"))

# Client.data(): unwrapped at the learned path, failures raise
import os
from harness import mockworld as M
from harness.mcp_client import Client, MCPError
os.environ["WORLD_PAYLOAD_PATH"] = json.dumps(worldinfo.envelope(PID)["path"])
w = M.MockWorld(tools, worldinfo.envelope(PID))
w.reset({"orders_get": [{"args": {"order_id": "O1"}, "response": {"order": {"total": 5}}}]})
cl = Client(w.url, "t")
check("Client.data returns the payload itself", cl.data("orders_get", {"order_id": "O1"}) == {"order": {"total": 5}})
try:
    cl.data("orders_get", {"order_id": "nope"})
    check("Client.data raises on a failed answer", False)
except MCPError:
    check("Client.data raises on a failed answer", True)
w.close()

print("\nALL PASS" if ok else "\nSOME FAILED")
raise SystemExit(0 if ok else 1)
