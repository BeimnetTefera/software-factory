"""Harness v2, no models: the investigator's routing guards and the lessons store's life cycle.

    python3 -m sim.test_investigator_lessons
"""
import json
import tempfile
from pathlib import Path

from harness import investigator as I, lessons as L

ok = True


def check(name, cond, detail=""):
    global ok
    ok &= bool(cond)
    print(("PASS " if cond else "FAIL ") + name + (f"   ({str(detail)[:300]})" if detail and not cond else ""))


# 1. scrub: no value of the check reaches the builder
c = {"seed": {"orders_get": [{"args": {"order_id": "LKO-77"}, "response": {"order": {"total": 2237, "customer": "cust-9"}}}]},
     "events": [{"kind": "ticket.created", "payload": {"ticket_id": "LK-9"}}],
     "expect": {"must_call": [{"tool": "payments_refund", "args": {"amount": 2237}}]}}
note = "For LKO-77 the app refunded 2237 to cust-9 on LK-9; payments_refund needs the order total from orders_get (R4)."
s = I.scrub(note, c)
check("scrub removes ids and amounts", all(x not in s for x in ("LKO-77", "2237", "cust-9", "LK-9")), s)
check("scrub keeps tool names and rule ids", "payments_refund" in s and "orders_get" in s and "R4" in s, s)

# 2. route: set-asides need confidence and are capped at a third of the checks
v = lambda cid, blame, conf: {"check_id": cid, "blame": blame, "confidence": conf, "fix": "f", "builder_note": "n"}
r = I.route([v("C1", "mold", 0.9), v("C2", "world", 0.95), v("C3", "mold", 0.5), v("C4", "check", 0.8), v("C5", "builder", 0.9)], 6)
check("confident mold/world verdicts set aside, up to the cap (6 checks -> 2)", r["set_aside"] == ["C1", "C2"], r)
check("an unsure mold verdict goes back to the builder", "C3" in r["not_set_aside"] and any(x["check_id"] == "C3" for x in r["builder"]), r)
check("a check verdict goes to the examiner", [x["check_id"] for x in r["check"]] == ["C4"])
r2 = I.route([v(f"C{i}", "world", 0.99) for i in range(1, 7)], 6)
check("six excuses for six checks: only two set aside", len(r2["set_aside"]) == 2 and len(r2["builder"]) == 4, r2)

# 3. lessons: candidate -> proven after 3 clean builds; candidate -> retired after 3 recurrences
L.PATH = Path(tempfile.mkdtemp()) / "lessons.json"
added = L.learn([{"lesson": "Read every tool answer at the payload path shown in world_examples before reading fields",
                  "lesson_for": "builder", "check_id": "C1", "blame": "builder"}], "p/o1")
check("a new lesson is added as candidate", added["added"] == ["L1"])
again = L.learn([{"lesson": "Read each tool answer at the payload path shown in world_examples before using its fields",
                  "lesson_for": "builder"}], "p/o1b")
check("the same lesson from another build counts as seen again, not a duplicate", again["seen_again"] == ["L1"], again)
for b in ("p/o2", "p/o3", "p/o4"):
    loaded = L.load_for("builder", b)
    L.settle(b)
db = json.loads(L.PATH.read_text())
check("loaded in 3 builds without recurrence -> proven", db["lessons"][0]["status"] == "proven", db["lessons"][0])

L.learn([{"lesson": "Use the idempotency key derived from the request id on every write tool", "lesson_for": "builder"}], "q/o1")
for b in ("q/o2", "q/o3", "q/o4"):
    L.load_for("builder", b)
    L.learn([{"lesson": "Use an idempotency key derived from the request id on every write tool", "lesson_for": "builder"}], b)
    L.settle(b)
l2 = next(l for l in json.loads(L.PATH.read_text())["lessons"] if l["id"] == "L2")
check("same mistake back 3 times while loaded -> retired", l2["status"] == "retired", l2)
check("a retired lesson is never loaded again", all(x["id"] != "L2" for x in L.load_for("builder", "q/o5")))
check("every status change is recorded with its reason", l2["history"] and "came back" in l2["history"][-1]["why"], l2["history"])

# scrub cuts whole words only (a check item "Tent" once turned "consistently" into "consis<value>ly")
c2 = {"seed": {"orders_get": [{"response": {"lines": [{"name": "Tent"}]}}]}, "events": [], "expect": {}}
check("scrub leaves words that merely contain a value", I.scrub("Normalize both consistently; the Tent line", c2)
      == "Normalize both consistently; the <value> line", I.scrub("Normalize both consistently; the Tent line", c2))

# lessons are scoped: a client lesson never reaches another client; an 'any' lesson reaches everyone
L.PATH = Path(tempfile.mkdtemp()) / "lessons.json"
L.learn([{"lesson": "Office orders need Tomas approval before any refund", "lesson_for": "builder", "lesson_scope": "client"}], "lk/o1", "Larkspur")
L.learn([{"lesson": "Normalize datetimes to one timezone before subtracting them", "lesson_for": "builder", "lesson_scope": "any"}], "lk/o1", "Larkspur")
to_halden = [l["text"] for l in L.load_for("builder", "hd/o1", "Halden")]
to_lk = [l["text"] for l in L.load_for("builder", "lk/o2", "Larkspur")]
check("a client lesson stays with its client", not any("Office" in t for t in to_halden) and any("Office" in t for t in to_lk), to_halden)
check("a general lesson reaches every client", any("timezone" in t for t in to_halden), to_halden)

# free tier: the investigator splits a big round into batches under its budget, and keeps every batch's verdicts
import os as _os
from harness import llm as _llm
sizes, _real_chat = [], _llm.chat


def _fake_chat(role, msgs, **kw):
    sizes.append(len(msgs[1]["content"]))
    ids = __import__("re").findall(r'"id": "(C\d+)"', msgs[1]["content"])
    return {"data": {"verdicts": [{"check_id": i, "blame": "builder", "confidence": 0.9, "evidence": "e"} for i in ids]}, "model": "fake"}


_llm.chat = _fake_chat
tmp = Path(tempfile.mkdtemp())
big = {"results": [{"check": {"id": f"C{i}", "rule_id": "R1", "seed": {}, "events": [], "expect": {}},
                    "calls": [], "answers": [], "app_log_tail": "x" * 3000} for i in range(8)],
       "judged": {"results": [{"id": f"C{i}", "ok": False, "problems": [{"kind": "missing_call"}]} for i in range(8)]}}
(tmp / "rec.json").write_text(json.dumps(big))
_os.environ["INVESTIGATE_MAX_CHARS"] = "12000"
I.ROOT = tmp
I.G._rules_text = lambda pid: ("R1: do x", {"rules": [{"id": "R1", "rule": "do x"}]})
res_b = I.investigate("p", str(tmp), "rec.json")
check("a big round goes in several batches, each under the budget", res_b["batches"] > 1 and max(sizes) <= 12000 + 200, (res_b["batches"], sizes))
check("every failed check still gets a verdict", sorted(v["check_id"] for v in res_b["verdicts"]) == sorted(f"C{i}" for i in range(8)), [v["check_id"] for v in res_b["verdicts"]])
_llm.chat = _real_chat

print("\nALL PASS" if ok else "\nSOME FAILED")
raise SystemExit(0 if ok else 1)
