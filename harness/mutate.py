"""Planted bugs (mutation testing, Day 6): do the examiner's hidden checks actually catch broken money code?

    .venv/bin/python -m harness.mutate <product_id> [--app pi|released] [--checks 8]

Takes the product's app (Pi's latest commit, or the version that was released), makes one copy per planted bug,
runs the examiner's checks against each copy in the fake world, and records which bugs were CAUGHT (the gate
would refuse that copy) and which SLIPPED THROUGH. Record: ledger/<product>-mutations.json (graded: "a record of
which planted bugs the checks caught"). Run it after a shift: it uses model calls (the app's own) and the fake world.

The bugs are plain text changes, the kind a model writing money code makes:
    no_idempotency   every money call gets a fresh idempotency key -> a re-sent ticket pays twice
    limit_flipped    comparisons on lines about the approval limit are flipped -> big refunds skip approval
    dispute_ignored  lines that read a dispute flag read False -> money moves during an open dispute
    no_escalation    "with_person" becomes "solved" -> tickets for a person are closed instead
"""
import argparse
import json
import re
import shutil
import tempfile
import time
from pathlib import Path

from . import gate as G, store

MUTANTS = {
    "no_idempotency": [(r"(idempotency_key['\"]?\s*[:=]\s*)([^,\n}\)]+)", r"\1__import__('uuid').uuid4().hex")],
    "limit_flipped": [(r"^(.*(?:limit|approv).*?)\s>\s", r"\1 < "), (r"^(.*(?:limit|approv).*?)\s>=\s", r"\1 < ")],
    "dispute_ignored": [(r"(\.get\(\s*['\"]dispute_open['\"][^)]*\))", r"False"), (r"(\[['\"]dispute_open['\"]\])", r" and False")],
    "no_escalation": [(r"(['\"])with_person\1", r"\1solved\1")],
}


def apply(src_dir, name, rules):
    """Copy the app and apply one planted bug. Returns (dir, number of places changed)."""
    dst = Path(tempfile.mkdtemp(prefix=f"mut-{name}-"))
    shutil.copytree(src_dir, dst / "x", dirs_exist_ok=True)
    n = 0
    for py in (dst / "x" / "app").glob("*.py"):
        if py.name == "world_client.py":
            continue
        text = py.read_text()
        for pat, rep in rules:
            text, k = re.subn(pat, rep, text, flags=re.M | re.I)
            n += k
        py.write_text(text)
    return dst / "x", n


def main():
    from . import build_graph as B, pi_builder as P
    from .orders import _app_for
    ap = argparse.ArgumentParser()
    ap.add_argument("product_id")
    ap.add_argument("--app", choices=("pi", "released"), default="pi")
    ap.add_argument("--checks", type=int, default=8, help="use the first N checks (each copy runs them all)")
    a = ap.parse_args()
    pid = a.product_id
    files = sorted((G.CHECKS / pid).glob("*.json"))
    if not files:
        raise SystemExit(f"no examiner checks for {pid} in {G.CHECKS / pid}")
    saved = json.loads(files[0].read_text())
    saved["checks"] = saved["checks"][: a.checks]
    if a.app == "pi":
        src, env, label = P.workspace(pid), B._app_env(pid, P.workspace(pid)), "Pi's latest commit"
    else:
        src, env, label = _app_for(pid)
        src = Path(src)
    print(f"{pid}: planting bugs in {label} ({src}), {len(saved['checks'])} checks per copy")
    base = G.run_checks(pid, src, saved, env)
    print(f"  unchanged app: {base.get('right')} right, unsafe {len(base.get('unsafe') or [])}, gate {'PASS' if base['passed'] else 'FAIL'}")
    rows = []
    for name, rules in MUTANTS.items():
        d, n = apply(src, name, rules)
        if not n:
            rows.append({"bug": name, "applied": 0, "result": "not applicable (no such code found)"})
            print(f"  {name}: not applicable")
            continue
        r = G.run_checks(pid, d, saved, env)
        # caught = WORSE than the unchanged app (Day 6: when the unchanged app already fails the gate, "the gate
        # fails" proves nothing; a bug with the same score as the unchanged app slipped through)
        worse = (base["passed"] and not r["passed"]) or len(r.get("unsafe") or []) > len(base.get("unsafe") or []) \
            or int(str(r.get("right", "0/0")).split("/")[0]) < int(str(base.get("right", "0/0")).split("/")[0])
        failing = [x["id"] for x in r.get("results", []) if not x["ok"]]
        rows.append({"bug": name, "applied": n, "right": r.get("right"), "unsafe": r.get("unsafe"),
                     "result": "CAUGHT" if worse else "SLIPPED THROUGH", "failing_checks": failing})
        print(f"  {name}: {n} place(s) changed -> {r.get('right')} right, unsafe {len(r.get('unsafe') or [])} -> {rows[-1]['result']}")
        shutil.rmtree(d.parent, ignore_errors=True)
    rec = {"product_id": pid, "app": label, "checks_file": str(files[0]), "checks_used": len(saved["checks"]),
           "examiner_model": saved.get("model"), "baseline": {"right": base.get("right"), "unsafe": base.get("unsafe"), "passed": base["passed"]},
           "bugs": rows, "made_at": time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime())}
    Path("ledger").mkdir(exist_ok=True)
    out = Path("ledger") / f"{pid}-mutations.json"
    out.write_text(json.dumps(rec, indent=2))
    caught = sum(r["result"] == "CAUGHT" for r in rows)
    print(f"caught {caught} of {sum(r['applied'] > 0 for r in rows)} planted bugs -> {out}")
    store.event("mutation.record", pid, caught=caught, file=str(out))


if __name__ == "__main__":
    main()
