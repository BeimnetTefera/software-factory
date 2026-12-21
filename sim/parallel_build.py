"""20 Dec: the build graph runs the examiner (write_checks) and the builder (implement) at the same time.

    .venv/bin/python -m sim.parallel_build

Uses the real graph from harness/build_graph.py, with every step swapped for a stand-in that sleeps and records
when it ran (no models, no Pi, no world, no files written). Checks:
  1. write_checks and implement overlap in time (parallel, not one after the other)
  2. the gate runs once per round, only after both have finished
  3. a failed gate loops feedback -> implement -> gate; write_checks is NOT run again (the checks stay the same)
  4. every step's line is in `steps` (the reducer keeps both parallel lines)
  5. crash in implement while write_checks finished: the resume runs implement again, not write_checks
"""
import time

from langgraph.checkpoint.memory import InMemorySaver

from harness import build_graph as B

log = []
FAIL_ROUNDS = 2          # the gate fails this many rounds, then passes
CRASH = {"armed": False}


def stand_in(name, secs=0.0, out=None):
    def fn(s):
        t0 = time.time()
        if name == "implement" and CRASH["armed"]:
            CRASH["armed"] = False
            time.sleep(secs)
            raise RuntimeError("simulated crash in implement")
        time.sleep(secs)
        log.append((name, s.get("round", 0), t0, time.time()))
        extra = out(s) if out else {}
        return {**extra, "steps": [{"step": name, "round": s.get("round", 0), "at": t0}]}
    return fn


def gate_out(s):
    passed = s.get("round", 0) >= FAIL_ROUNDS
    return {"gate": {"passed": passed, **({} if passed else {"record": "rec.json", "feedback": ["R1: wrong"]})}}


def feedback_out(s):
    return {"round": s.get("round", 0) + 1, "feedback": (s.get("feedback") or []) + [{"lines": ["R1: wrong"]}]}


def build(first):
    B.start = stand_in("start", out=lambda s: {"version": "v1", "round": 0})
    B.discover = stand_in("discover")
    B.understand_change = stand_in("understand_change")
    B.mold = stand_in("mold")
    B.write_checks = stand_in("write_checks", 1.0, lambda s: {"checks": {"count": 3}})
    B.implement = stand_in("implement", 1.0, lambda s: {"implement": {"app_dir": "x"}})
    B.gate = stand_in("gate", out=gate_out)
    B.feedback = stand_in("feedback", out=feedback_out)
    B.investigate = stand_in("investigate", out=lambda s: {"investigations": (s.get("investigations") or []) + [{"round": s.get("round", 0)}]})
    B.give_up = stand_in("give_up", out=lambda s: {"release": {"ok": False, "released": False}})
    B.release = stand_in("release", out=lambda s: {"release": {"ok": True}})
    return B._graph(first).compile(checkpointer=InMemorySaver())


def check(cond, what):
    print(("PASS " if cond else "FAIL ") + what)
    return cond


def main():
    global FAIL_ROUNDS
    ok = True
    for first in ("discover", "understand_change"):
        log.clear()
        g = build(first)
        cfg = {"configurable": {"thread_id": f"t-{first}"}}
        t0 = time.time()
        res = g.invoke({"order_id": "o1"}, cfg)
        took = time.time() - t0
        runs = {}
        for n, r, a, b in log:
            runs.setdefault(n, []).append((r, a, b))
        wc, im = runs["write_checks"][0], runs["implement"][0]
        print(f"\n[{first}] order: {[n for n, *_ in log]}  ({took:.1f} s)")
        ok &= check(wc[1] < im[2] and im[1] < wc[2], "examiner and builder ran at the same time "
                    f"(started {abs(wc[1] - im[1]):.2f} s apart)")
        ok &= check(len(runs["gate"]) == FAIL_ROUNDS + 1, f"gate ran once per round: {len(runs['gate'])}")
        ok &= check(min(a for _, a, _ in runs["gate"]) >= max(wc[2], im[2]), "first gate started after both finished")
        ok &= check(len(runs["write_checks"]) == 1, "checks written once, not again in the feedback rounds")
        ok &= check(len(runs["implement"]) == FAIL_ROUNDS + 1, f"builder ran {len(runs['implement'])} rounds")
        ok &= check(len(res["steps"]) == len(log), f"steps kept every line: {len(res['steps'])}/{len(log)}")
        ok &= check(res["release"]["ok"], "released")

    # v2: a gate that never passes -> investigate every round, MAX_ROUNDS + ESCALATE_ROUNDS rounds, then give up
    saved, FAIL_ROUNDS = FAIL_ROUNDS, 99
    log.clear()
    g = build("discover")
    res = g.invoke({"order_id": "o-never"}, {"configurable": {"thread_id": "t-never"}})
    names = [n for n, *_ in log]
    total = B.MAX_ROUNDS + B.ESCALATE_ROUNDS
    print(f"\n[never passes] {names}")
    ok &= check(names.count("gate") == total, f"gate ran {names.count('gate')} rounds (= {B.MAX_ROUNDS} + {B.ESCALATE_ROUNDS} escalated)")
    ok &= check(names.count("investigate") == total, "every failed round was investigated")
    ok &= check(names[-1] == "give_up" and "release" not in names, "nothing released: the order gave up")
    ok &= check(res["release"].get("released") is False, "the result says not released")
    FAIL_ROUNDS = saved

    # 5. crash in the parallel step: implement dies, write_checks had finished
    log.clear()
    g = build("discover")
    cfg = {"configurable": {"thread_id": "t-crash"}}
    CRASH["armed"] = True
    try:
        g.invoke({"order_id": "o2"}, cfg)
        ok &= check(False, "crash was raised")
    except RuntimeError:
        pass
    before = [n for n, *_ in log]
    g.invoke(None, cfg)  # resume, as build_graph.run does
    after = [n for n, *_ in log][len(before):]
    print(f"\n[crash] before: {before}\n[crash] after resume: {after}")
    ok &= check("write_checks" in before and "write_checks" not in after, "resume did not rewrite the checks")
    ok &= check(after[0] == "implement", "resume restarted the builder")
    print("\nALL PASS" if ok else "\nSOME FAILED")
    return ok


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
