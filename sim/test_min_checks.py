"""A pass on too few checks is not a release (Larkspur t9 was judged on 3 checks after 6 were lost).
No models, no app: the check run is replaced.

    python3 -m sim.test_min_checks
"""
import json
import os
os.environ.setdefault("BUILD_CHECKPOINT", "memory")
from harness import build_graph as B, gate as G, store, worldinfo

ok = True


def check(name, cond, detail=""):
    global ok
    ok &= bool(cond)
    print(("PASS " if cond else "FAIL ") + name + (f"   ({detail})" if detail and not cond else ""))


PID, OID = "mincheck-test", "mincheck-test-order"
(G.CHECKS / PID).mkdir(parents=True, exist_ok=True)
B.store.set_order = lambda *a, **k: None
B._budget = lambda *a, **k: None
B._step = lambda name, s, t0, **kw: kw
B._app_env = lambda *a, **k: {}


def run(n):
    worldinfo.write_atomic(G.CHECKS / PID / f"{OID}.json", json.dumps({"checks": [{"id": f"C{i}"} for i in range(n)]}))
    G.run_checks = lambda *a, **k: {"passed": True, "right": f"{n}/{n}", "results": [{}] * n, "feedback": []}
    return B.gate({"product_id": PID, "order_id": OID, "round": 0, "implement": {"app_dir": "/x"}})["gate"]


few, enough = run(3), run(B.GATE_MIN_CHECKS)
check(f"3/3 right on 3 checks is not released (minimum {B.GATE_MIN_CHECKS})", not few["passed"] and "minimum" in few["note"], few)
check(f"{B.GATE_MIN_CHECKS}/{B.GATE_MIN_CHECKS} right is released", enough["passed"], enough)
print("\nALL PASS" if ok else "\nSOME FAILED")
raise SystemExit(0 if ok else 1)
