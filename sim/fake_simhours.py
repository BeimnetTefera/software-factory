"""Fake Sim Hours: plays a short shift against our front door and checks the results.

It follows the brief's sequence: describe -> submit_order -> poll order_status until live ->
deliveries (including duplicates, and two copies at the same instant) -> a change order while
traffic keeps flowing -> check nothing was lost or done twice.

    SIMHOURS_SECRET=test-secret python3 -m harness.frontdoor      # terminal 1
    SIMHOURS_SECRET=test-secret python3 -m sim.fake_simhours      # terminal 2

Each check prints PASS or FAIL. Exit code 1 if any check failed.
"""
import hashlib
import hmac
import json
import os
import sys
import threading
import time
import urllib.request
import uuid
from pathlib import Path

URL = os.environ.get("HARNESS_URL", "http://localhost:8080/mcp")
SECRET = os.environ.get("SIMHOURS_SECRET", "test-secret")
failures = []


def call(tool, **args):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                       "params": {"name": tool, "arguments": args}}).encode()
    t = int(time.time())
    sig = hmac.new(SECRET.encode(), f"{t}.".encode() + body, hashlib.sha256).hexdigest()
    req = urllib.request.Request(URL, data=body, method="POST", headers={
        "Content-Type": "application/json", "Authorization": f"Bearer {SECRET}",
        "X-SimHours-Signature": f"t={t},v1={sig}"})
    with urllib.request.urlopen(req, timeout=120) as r:
        msg = json.loads(r.read())
    if "error" in msg:
        raise RuntimeError(f"{tool}: {msg['error']}")
    return msg["result"]["structuredContent"]


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"  ({detail})" if detail else ""))
    if not ok:
        failures.append(name)


def wait_live(order_id, timeout=60):
    end = time.time() + timeout
    while time.time() < end:
        st = call("order_status", order_id=order_id)
        if st["state"] in ("live", "failed"):
            return st
        time.sleep(0.5)
    return st


def main():
    run = "run-" + uuid.uuid4().hex[:6]
    print(f"\n== fake Sim Hours, {run} ==\n")

    print("1. registration")
    d = call("describe")
    check("describe says contract 1", d.get("contract_version") == "1", d.get("name"))

    print("2. new product order")
    order = f"ord-{uuid.uuid4().hex[:8]}"
    t0 = time.time()
    a = call("submit_order", order_id=order, run_id=run, kind="new_product", client_name="Halden Trail",
             request_text="Handle refund requests from our help desk.", virtual_now="2026-12-16T09:00:00Z",
             # FAKE_WORLD=1: point the order at experiments/fake_world.py so discovery runs inside the shift
             **({"world": {"mcp_url": "http://localhost:8766/mcp", "factory_token": "fake-factory-token",
                           "app_token": "fake-app-token"}} if os.environ.get("FAKE_WORLD") else {}))
    check("accepted fast (< 10 s)", a["accepted"] and time.time() - t0 < 10, f"{time.time() - t0:.2f} s")
    pid = a["product_id"]
    again = call("submit_order", order_id=order, run_id=run, kind="new_product", client_name="Halden Trail")
    check("same order twice = one order", again["product_id"] == pid, again["message"])
    st = wait_live(order, timeout=240)  # discovery runs first now (about 40-50 s on the fake world)
    check("order reaches live", st["state"] == "live", st["note"])

    print("3. deliveries")
    r1 = call("deliver", product_id=pid, request_id="r-17", kind="ticket.created", payload={"ticket": "T-1"})
    check("r-17 handled", r1["status"] == "handled", f"served by {r1['served_by_version']}")
    r1b = call("deliver", product_id=pid, request_id="r-17", kind="ticket.created", payload={"ticket": "T-1"})
    check("r-17 again returns the first answer", r1b == r1)

    # Two copies of the same request at the same instant (the hard case).
    same = []
    th = [threading.Thread(target=lambda: same.append(call("deliver", product_id=pid, request_id="r-18",
                                                            kind="ticket.created", payload={})))
          for _ in range(2)]
    [x.start() for x in th]
    [x.join() for x in th]
    check("r-18 sent twice at once: same answer", len(same) == 2 and same[0] == same[1])

    print("4. change order while traffic flows")
    stop, seen = threading.Event(), []

    def traffic():
        i = 100
        while not stop.is_set():
            r = call("deliver", product_id=pid, request_id=f"r-{i}", kind="ticket.created", payload={})
            seen.append(r)
            i += 1
            time.sleep(0.05)

    tt = threading.Thread(target=traffic)
    tt.start()
    ch = f"ord-{uuid.uuid4().hex[:8]}"
    call("submit_order", order_id=ch, run_id=run, kind="change", product_id=pid,
         request_text="Approval limit is now $150.")
    st2 = wait_live(ch)
    time.sleep(1)
    stop.set()
    tt.join()
    check("change reaches live", st2["state"] == "live", st2["note"])
    versions = [r["served_by_version"] for r in seen]
    check("no request lost during the switch", all(r["status"] == "handled" for r in seen), f"{len(seen)} requests")
    check("traffic moved from v1 to v2", versions[:1] == ["v1"] and versions[-1:] == ["v2"],
          f"v1 x{versions.count('v1')}, v2 x{versions.count('v2')}")
    first_v2 = versions.index("v2") if "v2" in versions else len(versions)
    check("never went back to v1 after the switch", "v1" not in versions[first_v2:])

    print("5. the kitchen's own count")
    calls = Path("var/products") / pid / "data" / "calls.jsonl"
    counts = {}
    for line in calls.read_text().splitlines():
        rid = json.loads(line)["request_id"]
        counts[rid] = counts.get(rid, 0) + 1
    check("r-17 cooked once", counts.get("r-17") == 1, f"{counts.get('r-17')}x")
    check("r-18 cooked once", counts.get("r-18") == 1, f"{counts.get('r-18')}x")
    check("nothing cooked twice", max(counts.values()) == 1)

    print(f"\n{'ALL PASS' if not failures else f'{len(failures)} FAILED: ' + ', '.join(failures)}\n")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
