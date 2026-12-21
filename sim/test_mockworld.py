"""Harness v2: the stand-in world learns each client's answer shape and records every call.

    python3 -m sim.test_mockworld

Uses REAL recorded answers: Larkspur's (discovery looks and the app trace of run 2) and Halden's (world_examples.json).
"""
import json
from pathlib import Path

from harness import mockworld as M
from harness.mcp_client import Client, MCPError

ok = True


def check(name, cond, detail=""):
    global ok
    ok &= bool(cond)
    print(("PASS " if cond else "FAIL ") + name + (f"   ({detail})" if detail and not cond else ""))


def larkspur_samples():
    out = []
    for line in open("ledger/runs/larkspur-pantry-897da3-app-trace.jsonl"):
        d = json.loads(line)
        for r in d.get("reads") or []:
            out.append((r["tool"], r["out"]))
    return out


def halden_samples():
    ex = json.loads(Path("harness/world_examples.json").read_text())["examples"]
    return [(e["call"], e["answer"]) for e in ex]


# 1. the envelope, learned from each client's own answers
lk = larkspur_samples()
env_lk = M.learn_envelope(lk)
check("Larkspur payload found at data.response", env_lk["path"] == ["data", "response"], env_lk)
env_h = M.learn_envelope(halden_samples())
check("Halden payload found at data", env_h["path"] == ["data"], env_h)

# 2. wrapping a payload gives back the real shape
tool, real = lk[0]
again = M.wrap(env_lk, tool, M.unwrap(env_lk, real))
check("Larkspur answer rebuilt exactly from its payload", again == real, json.dumps(again)[:300])
hs = halden_samples()
check("Halden answer rebuilt exactly", M.wrap(env_h, hs[0][0], M.unwrap(env_h, hs[0][1])) == hs[0][1])

# 3. a world built from tools only: reads answer from the seed, writes are recorded, a repeat key is a replay
tools = [{"name": "orders_get", "inputSchema": {"type": "object", "properties": {"order_id": {"type": "string"}}, "required": ["order_id"]}},
         {"name": "payments_refund", "inputSchema": {"type": "object", "properties": {
             "order_id": {"type": "string"}, "amount": {"type": "integer"}, "idempotency_key": {"type": "string"}},
             "required": ["order_id", "amount", "idempotency_key"]}}]
w = M.MockWorld(tools, env_lk)
try:
    w.reset({"orders_get": [{"args": {"order_id": "O-1"}, "response": {"order": {"total": 2237}}}],
             "payments_refund": [{"response": {"refund_id": "RF-1"}}]})
    c = Client(w.url, "any-token", name="test")
    w.mark(0)
    got = c.call("orders_get", {"order_id": "O-1"})
    check("seeded read answers in Larkspur's shape", got["data"]["response"]["order"]["total"] == 2237 and got["data"]["tool"] == "orders_get", got)
    try:
        c.call("orders_get", {"order_id": "O-404"})
        check("unseeded read is an error", False)
    except MCPError as e:
        check("unseeded read is an error (not_found)", "not_found" in str(e), str(e))
    r1 = c.call("payments_refund", {"order_id": "O-1", "amount": 2237, "idempotency_key": "k1"})
    w.mark(1)
    r2 = c.call("payments_refund", {"order_id": "O-1", "amount": 2237, "idempotency_key": "k1"})
    check("first write answered", r1["data"]["response"]["refund_id"] == "RF-1")
    check("repeat key marked as replay", r2["data"]["replayed"] is True and w.calls[-1]["replay"] is True)
    try:
        c.call("payments_refund", {"order_id": "O-1"})
        check("missing required args refused", False)
    except MCPError as e:
        check("missing required args refused (invalid_args)", "invalid_args" in str(e), str(e))
    writes = [x for x in w.calls if x["write"]]
    check("every call recorded with its delivery", [x["delivery"] for x in writes] == [0, 1, 1], writes)
finally:
    w.close()

# 4. matching rules used by the judge
check("numbers match across int/str", M.same(2237, "2237"))
check("$contains matches text", M.same({"$contains": "r3"}, "Per R3, refunded"))
check("subset match on dicts", M.same({"a": 1}, {"a": 1, "b": 2}) and not M.same({"a": 1}, {"a": 2}))

print("\nALL PASS" if ok else "\nSOME FAILED")
raise SystemExit(0 if ok else 1)
