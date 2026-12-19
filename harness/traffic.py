"""The traffic half: the four steps for every live request (chapter 4).

  1. Seen this request_id before?  -> give back the first answer, change nothing
  2. Which version is live?        -> one lookup in memory
  3. Send it to that version, wait -> answer within the deadline, or say "deferred"
  4. Record the answer and who served it, then reply

Step 1 is atomic: "INSERT OR IGNORE" lets exactly one copy of a request_id in, even if two
copies arrive at the same instant. The second copy waits for the first copy's answer.
"""
import json
import os
import threading
import time
import urllib.request

from . import deploy, store

MARGIN_S = 10  # answer this long before Sim Hours' deadline, to be safe


def deliver(args):
    product_id, request_id = args.get("product_id"), args.get("request_id")
    product = store.get_product(product_id) if product_id else None
    if not product or not request_id:
        return {"request_id": request_id, "status": "rejected", "served_by_version": None,
                "summary": "unknown product or missing request_id"}
    req = {"request_id": request_id, "kind": args.get("kind", ""), "virtual_now": args.get("virtual_now"),
           "payload": args.get("payload") or {}}
    budget = float(product["deadline_s"] or 60) - MARGIN_S
    if args.get("_deadline_ms"):  # the relay passes the item's own deadline: answer before it, the reply needs time
        # Day 7 (Larkspur): 5 s was too little; 50 answers ready at 50-55 s never reached Sim Hours over a slow link
        budget = float(args["_deadline_ms"]) / 1000 - time.time() - float(os.environ.get("REPLY_MARGIN_S", "20"))

    # Step 1: the order book. Only one copy of a request_id can insert the row.
    first = store.execute("""INSERT OR IGNORE INTO deliveries (product_id, request_id, kind, virtual_now, payload,
                             state, received_at) VALUES (?,?,?,?,?,?,?)""",
                          product_id, request_id, req["kind"], req["virtual_now"], store.j(req["payload"]),
                          "in_flight", time.time()).rowcount == 1
    if not first:
        store.execute("UPDATE deliveries SET repeats=repeats+1 WHERE product_id=? AND request_id=?",
                      product_id, request_id)
        store.event("delivery.repeat", product_id, request_id=request_id)
        return _first_answer(product_id, request_id, budget)

    # Steps 2 and 3: the live version, in a background thread so a slow app can't make us miss the deadline.
    box, done = {}, threading.Event()

    def work():
        try:
            v = deploy.live_ready(product_id)
            if not v:
                raise RuntimeError("no live version")
            box["version"] = v["version"]
            box["result"] = _post(v["port"], req, timeout=300)
        except Exception as e:
            box["error"] = str(e)
        finally:
            done.set()
            store.execute("UPDATE deliveries SET state='done' WHERE product_id=? AND request_id=?", product_id, request_id)
            store.event("delivery.done", product_id, request_id=request_id, **box)

    threading.Thread(target=work, daemon=True).start()
    done.wait(max(1.0, budget))

    if "result" in box:
        r = box["result"]
        answer = {"request_id": request_id, "status": r.get("status", "handled"),
                  "served_by_version": box["version"], "summary": r.get("summary", "")}
    elif "error" in box:
        answer = {"request_id": request_id, "status": "deferred", "served_by_version": box.get("version"),
                  "summary": f"accepted; will retry ({box['error']})"}
    else:  # the app is still working: say so in time, it keeps working in the background
        answer = {"request_id": request_id, "status": "deferred", "served_by_version": box.get("version"),
                  "summary": "accepted; still working on it"}

    # Step 4: record the answer we gave. Repeats will get exactly this.
    store.execute("""UPDATE deliveries SET answer=?, served_by_version=?, answered_at=? WHERE product_id=? AND request_id=?""",
                  store.j(answer), answer["served_by_version"], time.time(), product_id, request_id)
    return answer


def _first_answer(product_id, request_id, wait_s):
    """A repeat: wait (if needed) for the first copy's answer and return it unchanged."""
    end = time.time() + max(1.0, wait_s)
    while time.time() < end:
        d = store.row("SELECT answer FROM deliveries WHERE product_id=? AND request_id=?", product_id, request_id)
        if d and d["answer"]:
            return store.unj(d["answer"])
        time.sleep(0.1)
    return {"request_id": request_id, "status": "deferred", "served_by_version": None,
            "summary": "accepted; the first copy of this request is still being worked on"}


def _post(port, req, timeout):
    r = urllib.request.Request(f"http://127.0.0.1:{port}/deliver", data=json.dumps(req).encode(), method="POST")
    r.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(r, timeout=timeout) as resp:
        return json.loads(resp.read())
