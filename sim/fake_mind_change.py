"""The client changes their mind while the product is still being built.

    python3 experiments/fake_world.py
    SIMHOURS_SECRET=test-secret python3 -m harness.frontdoor
    SIMHOURS_SECRET=test-secret python3 -m sim.fake_mind_change

New order, then at once change A ("limit $150"), then change B ("actually, $250"), all before v1 is live.
Expected: both changes accepted (none rejected as "unknown product"), they wait in line, v1 -> v2 -> v3 with no
version built twice, each change reported live once with its own version, the newest change wins ($240 refunded
without approval on v3), older versions stopped.
"""
import json
import time
import urllib.request
import uuid

from harness import store
from sim.fake_simhours import call, check, failures, wait_live

WORLD = "http://localhost:8766"


def main():
    run, order = f"run-{uuid.uuid4().hex[:6]}", f"ord-{uuid.uuid4().hex[:8]}"
    print(f"== client changes their mind mid-build, {run} ==")
    a = call("submit_order", order_id=order, run_id=run, kind="new_product", client_name="Halden Trail",
             request_text="Handle refund requests from our help desk.", virtual_now="2026-12-16T09:00:00Z",
             world={"mcp_url": f"{WORLD}/mcp", "factory_token": "fake-factory-token", "app_token": "fake-app-token"})
    pid = a["product_id"]
    ca, cb = f"chg-a-{uuid.uuid4().hex[:6]}", f"chg-b-{uuid.uuid4().hex[:6]}"
    time.sleep(1)
    ra = call("submit_order", order_id=ca, run_id=run, kind="change", product_id=pid,
              request_text="Refunds up to $150 can go out without approval.")
    time.sleep(1)
    rb = call("submit_order", order_id=cb, run_id=run, kind="change", product_id=pid,
              request_text="Sorry, we changed our minds: refunds up to $250 can go out without approval.")
    check("change A accepted while v1 is still building", ra["accepted"], ra)
    check("change B accepted too", rb["accepted"], rb)
    states = {call("order_status", order_id=c)["state"] for c in (ca, cb)}
    check("the changes wait in line", "queued" in states, states)
    st = [wait_live(o, timeout=400) for o in (order, ca, cb)]
    check("all three orders reach live", all(s["state"] == "live" for s in st), [s.get("note") for s in st])
    check("v1, then v2 for change A, then v3 for change B", [s.get("release") for s in st] == ["v1", "v2", "v3"],
          [s.get("release") for s in st])
    p = store.get_product(pid)
    check("v3 is live", p["live_version"] == "v3", p["live_version"])
    time.sleep(1)
    reps = json.loads(urllib.request.urlopen(f"{WORLD}/score").read()).get("reports", [])
    got = [(r["tool"], r.get("order_id"), r.get("version")) for r in reps if r.get("order_id") in (order, ca, cb)]
    check("each change reported live once, with its own version",
          got == [("mark_build_complete", order, "v1"), ("report_change_live", ca, "v2"), ("report_change_live", cb, "v3")], got)
    for _ in range(30):
        vs = {r["version"]: r["state"] for r in store.rows("SELECT version, state FROM versions WHERE product_id=?", pid)}
        if vs.get("v1") == "stopped" and vs.get("v2") == "stopped":
            break
        time.sleep(1)
    check("v1 and v2 stopped after draining", vs.get("v1") == "stopped" and vs.get("v2") == "stopped", vs)
    urllib.request.urlopen(f"{WORLD}/limit?value=250").read()
    d = call("deliver", product_id=pid, request_id="m-6", kind="ticket.created", payload={"ticket_id": "T-6"})
    print(f"  m-6 T-6 on {d['served_by_version']}: {d['summary'][:140]}")
    check("the newest change wins: $240 refunded without approval", "refund 240 sent on B-6" in d["summary"], d["summary"])
    print("\nALL PASS" if not failures else f"\n{len(failures)} FAILED: {failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
