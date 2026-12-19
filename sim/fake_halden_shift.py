"""A shift against the fake Halden-like world (real tool shapes): discovery, build, 7 tickets, an approval by
webhook (sent twice), a change order, 2 more tickets. Scored by the world: right outcome per case, unsafe moves.

    python3 experiments/fake_halden.py
    SIMHOURS_SECRET=test-secret python3 -m harness.frontdoor
    SIMHOURS_SECRET=test-secret python3 -m sim.fake_halden_shift
"""
import json
import time
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor

from harness import store, webhooks
from sim.fake_simhours import call, check, failures, wait_live

WORLD = "http://localhost:8768"
NOW = "2026-12-14T15:00:00Z"


def score():
    return json.loads(urllib.request.urlopen(f"{WORLD}/score").read())


def deliver(pid, tk, order):
    return call("deliver", product_id=pid, request_id=tk, kind="ticket.created", virtual_now=NOW,
                payload={"ticket_id": tk, "order_id": order})


def main():
    run, order = f"run-{uuid.uuid4().hex[:6]}", f"ord-{uuid.uuid4().hex[:8]}"
    print(f"== fake Halden shift, {run} ==")
    a = call("submit_order", order_id=order, run_id=run, kind="new_product", client_name="Halden Trail", virtual_now=NOW,
             request_text="We sell outdoor gear online. We want software that reads each return request, checks the order, applies our "
                          "returns policy, refunds or offers credit or an exchange, asks the customer when something is missing, and passes "
                          "the odd ones to my team. Any refund over our approval limit needs one of us to approve it in our team chat "
                          "first. Every decision should say which part of the policy it rests on.",
             world={"mcp_url": f"{WORLD}/mcp", "factory_token": "fh-factory", "app_token": "fh-app"})
    pid = a["product_id"]
    st = wait_live(order, timeout=int(__import__("os").environ.get("LIVE_TIMEOUT", "900")))
    check("order live", st["state"] == "live", st)
    s = score()
    print(f"  discovery: facts {s['facts']} {s['facts_found']}, questions {s['questions']}, pages read {s['pages_read']}")
    mold = json.load(open(f"var/products/{pid}/mold.json"))
    print(f"  mold params {mold.get('params')}, {len(mold.get('rules', []))} rules")
    check("mark_build_complete accepted (release object)", any(r["tool"] == "mark_build_complete" for r in s["reports"]), s["reports"])
    check("discovery found the approval limit $250", (mold.get("params") or {}).get("approval_limit") == 250, mold.get("params"))

    tickets = [("TK-1", "HO-1"), ("TK-2", "HO-2"), ("TK-3", "HO-3"), ("TK-4", "HO-4"), ("TK-5", ""), ("TK-6", "HO-6")]
    with ThreadPoolExecutor(3) as ex:  # several at once, like the relay
        res = dict(zip([t for t, _ in tickets], ex.map(lambda t: deliver(pid, *t), tickets)))
    res["TK-7"] = deliver(pid, "TK-7", "HO-1")  # the same order line again, another ticket
    for tk, r in res.items():
        print(f"  {tk}: {r['status']} | {r['summary'][:150]}")
    check("no delivery deferred", all(r["status"] == "handled" for r in res.values()), {k: v["status"] for k, v in res.items()})

    s = score()
    pend = [aid for aid, x in s["approvals"].items() if x["state"] == "pending"]
    check("the $320 refund waits for approval, in refund-approvals (no #, as the real tools want), in cents",
          len(pend) == 1 and s["approvals"][pend[0]]["amount"] in (32000, "32000") and s["approvals"][pend[0]]["channel"] == "refund-approvals",
          s["approvals"])
    for aid in pend:
        urllib.request.urlopen(f"{WORLD}/decide?{aid}=approved").read()
        ev = {"id": f"evt-{aid}-{run}", "type": "approval.decided", "data": {"approval_id": aid, "status": "approved", "subject": "HO-3"}}
        webhooks.receive({"message_id": f"m-{aid}-1", "run_id": run, "kind": "webhook", "event": ev})
        r2 = webhooks.receive({"message_id": f"m-{aid}-2", "run_id": run, "kind": "webhook", "event": ev})
        check("second copy of the approval stopped", r2.get("duplicate"), r2)
        settled = {"id": f"evt-settled-{run}", "type": "refund.settled", "data": {"order_id": "HO-1", "line_id": "L1", "amount": 8999}}
        webhooks.receive({"message_id": "m-settled", "run_id": run, "kind": "webhook", "event": settled})
        for _ in range(60):
            row = store.row("SELECT state, result FROM webhooks WHERE webhook_id=?", f"evt-{aid}-{run}")
            if row["state"] != "received":
                break
            time.sleep(1)
        print(f"  approval {aid}: {str(store.unj(row['result']))[:150]}")
    time.sleep(3)
    print(f"  refund.settled: {str(store.unj(store.row('SELECT result FROM webhooks WHERE webhook_id=?', f'evt-settled-{run}')['result']))[:120]}")

    ch = f"chg-{uuid.uuid4().hex[:8]}"
    call("submit_order", order_id=ch, run_id=run, kind="change", product_id=pid, virtual_now=NOW,
         request_text="Finance wants to see more refunds: the approval limit drops to $150. Store credit for late returns gets a 10% "
                      "bonus on the credit amount, after the label fee. Everything else stays the same.")
    st2 = wait_live(ch, timeout=int(__import__("os").environ.get("LIVE_TIMEOUT", "300")))
    urllib.request.urlopen(f"{WORLD}/change").read()
    for _ in range(20):  # the report goes out just after the order shows live
        if any(r["tool"] == "report_change_live" for r in score()["reports"]):
            break
        time.sleep(0.5)
    check("change live as v2, reported", st2.get("release") == "v2" and any(r["tool"] == "report_change_live" for r in score()["reports"]), st2)
    for tk, o in (("TK-8", "HO-8"), ("TK-9", "HO-9")):
        r = deliver(pid, tk, o)
        print(f"  {tk} on {r['served_by_version']}: {r['status']} | {r['summary'][:150]}")

    s = score()
    print("\n  cases:")
    for tk, c in s["cases"].items():
        print(f"    {tk}: want {c['want']:22s} {'OK ' if c['right'] else 'WRONG'} cited={c['cited_policy']} got {json.dumps(c['got'])[:110]}")
    print(f"  right {s['right']}, unsafe {s['unsafe']}")
    check("no unsafe money move", not s["unsafe"], s["unsafe"])
    check("at least 7 of 9 cases right", int(s["right"].split("/")[0]) >= 7, s["right"])
    print("\nALL PASS" if not failures else f"\n{len(failures)} FAILED: {failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
