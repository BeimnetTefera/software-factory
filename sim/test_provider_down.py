"""Harness v2: a provider outage is not the builder's mistake (Larkspur t5, round 4: 3 empty answers, the round
was counted as a failed build and the order gave up). No models, no Pi: pi_task is replaced.

    python3 -m sim.test_provider_down
"""
import tempfile
from pathlib import Path

from harness import pi_builder as P

ok = True


def check(name, cond, detail=""):
    global ok
    ok &= bool(cond)
    print(("PASS " if cond else "FAIL ") + name + (f"   ({detail})" if detail and not cond else ""))


slept = []
P.time.sleep = lambda s: slept.append(s)
P.workspace = lambda pid: Path(tempfile.mkdtemp())
log = Path(tempfile.mkdtemp()) / "pi.log"


def fake(answers):
    it = iter(answers)

    def pi_task(ws, prompt, model, timeout_s, name, paid=False, metadata=None):
        err = next(it)
        return {"ok": err is None, "code": 0, "text": "", "events": [], "turns": 1, "tokens": {}, "cost": 0,
                "seconds": 1, "error": err, "model": model, "key": "test", "trace_url": None}
    return pi_task


P.pi_task = fake(["Provider returned an empty response"] * 3)
try:
    P.run_pi("p", log, models=["openrouter/x"])
    check("three empty answers raise ProviderDown", False)
except P.ProviderDown:
    check("three empty answers raise ProviderDown (not a builder failure)", True)
check("it backed off 15 s then 45 s, not 10 s", slept[:2] == [15, 45], slept)

slept.clear()
P.pi_task = fake(["SyntaxError in your code", "SyntaxError in your code", "SyntaxError in your code"])
try:
    P.run_pi("p", log, models=["openrouter/x"])
except P.ProviderDown:
    check("a builder failure is not called a provider outage", False)
except P.BuildError:
    check("a builder failure stays a BuildError", True)
check("no back-off for the builder's own failures", slept == [], slept)

print("\nALL PASS" if ok else "\nSOME FAILED")
raise SystemExit(0 if ok else 1)
