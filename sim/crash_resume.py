"""Day 5 failure experiment (D3): kill the harness in the MIDDLE of discovery, start it again, and check that the
build resumes from its checkpoint without asking the people the same questions again.

    python3 experiments/fake_halden.py                       # fake world on :8768
    python3 -m sim.crash_resume                              # starts/kills/restarts the front door itself

Pass = the order goes live after the restart, LangGraph logged a resume at "discover", no (person, question) pair
was asked twice, and the total stays within discovery's limit of 50.
"""
import json
import os
import signal
import subprocess
import sys
import time
import uuid
from collections import Counter
from pathlib import Path

from harness import store
from sim.fake_simhours import call

WORLD = "http://localhost:8768"
PY = os.path.abspath(".venv/bin/python")  # not resolve(): that follows the symlink out of the venv
KILL_AFTER = int(os.environ.get("KILL_AFTER", "8"))  # questions asked before the crash


def front_door(log):
    env = {**os.environ, "SIMHOURS_SECRET": "test-secret"}
    p = subprocess.Popen([PY, "-u", "-m", "harness.frontdoor"], env=env, stdout=log, stderr=subprocess.STDOUT,
                         start_new_session=True)
    for _ in range(300):  # langgraph import from the OneDrive folder: ~10-20 s
        try:
            call("describe")
            return p
        except Exception:
            time.sleep(0.3)
    raise SystemExit("front door did not start")


def asks(path):
    if not path.exists():
        return []
    return [json.loads(l) for l in path.read_text().splitlines() if '"kind": "ask"' in l]


def main():
    log = open("/tmp/claude-1000/s/785069590917/scratchpad/crash_fd.log", "ab")
    run, order = f"run-{uuid.uuid4().hex[:6]}", f"ord-{uuid.uuid4().hex[:8]}"
    p = front_door(log)
    a = call("submit_order", order_id=order, run_id=run, kind="new_product", client_name="Halden Trail",
             virtual_now="2026-12-14T15:00:00Z",
             request_text="We sell outdoor gear online. We want software that handles return requests under our returns "
                          "policy; refunds over our approval limit need one of us to approve in team chat.",
             world={"mcp_url": f"{WORLD}/mcp", "factory_token": "fh-factory", "app_token": "fh-app"})
    pid = a["product_id"]
    convo = Path("conversations") / pid / f"{order}.jsonl"
    print(f"order {order} -> {pid}; waiting for {KILL_AFTER} questions, then killing the harness")
    t0 = time.time()
    while len(asks(convo)) < KILL_AFTER:
        if time.time() - t0 > 600:
            raise SystemExit("discovery never reached the kill point")
        time.sleep(0.2)
    before = len(asks(convo))
    os.killpg(p.pid, signal.SIGKILL)  # no clean shutdown: like a crash or a closed laptop
    p.wait()
    print(f"KILLED after {before} questions (state in db: {store.get_order(order)['stage']})")
    time.sleep(1)
    p = front_door(log)
    print("restarted; waiting for the order to go live")
    t1 = time.time()
    while True:
        o = store.get_order(order)
        if o["state"] in ("live", "failed") or time.time() - t1 > 900:
            break
        time.sleep(1)
    qs = asks(convo)
    pairs = Counter((q["person"], q["question"].strip().lower()) for q in qs)
    dupes = [k for k, n in pairs.items() if n > 1]
    resumed = store.rows("SELECT data FROM events WHERE kind='build.resumed' AND json_extract(data,'$.order_id')=?", order)
    disc = store.row("SELECT data FROM events WHERE kind='build.discover' AND json_extract(data,'$.order_id')=?", order)
    print(f"state: {o['state']} ({o['note']})")
    print(f"questions before the crash: {before}, total after: {len(qs)}, asked twice: {len(dupes)}")
    print(f"LangGraph resumed at: {[json.loads(r['data'])['at'] for r in resumed]}")
    ok = o["state"] == "live" and not dupes and len(qs) <= 50 and resumed and disc
    for k in dupes:
        print("  twice:", k)
    print("PASS" if ok else "FAIL")
    os.killpg(p.pid, signal.SIGTERM)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
