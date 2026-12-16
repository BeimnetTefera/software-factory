"""webhooks.py: events from the client's world (e.g. approval.decided) reach the live app exactly once.

Sim Hours puts a webhook in the relay inbox. The relay calls receive(item):
  1. find the webhook's own id (its id field, a webhook-id header, else a hash of its content)
  2. INSERT OR IGNORE into the webhooks table: a second copy (redelivered, or sent twice on purpose) stops here
  3. answer "received" at once; in a background thread, hand it to the product's LIVE version as a delivery
     (request_id "wh-<id>"), retrying a failed hand-off 3 times. The table keeps the state for the trace.
Exactly once = only the first copy is ever handed over; retries happen only when the app did not answer.
After a restart, resume() hands over any webhook that was received but never handed over.
"""
import hashlib
import json
import threading
import time
import urllib.request

from . import deploy, store

store.execute("""CREATE TABLE IF NOT EXISTS webhooks (
  webhook_id TEXT PRIMARY KEY, run_id TEXT, product_id TEXT, type TEXT, event TEXT, state TEXT,
  tries INTEGER DEFAULT 0, result TEXT, served_by_version TEXT, received_at REAL, done_at REAL, copies INTEGER DEFAULT 1)""")

ID_KEYS = ("webhook_id", "event_id", "id", "delivery_id")
TYPE_KEYS = ("type", "event_type", "event", "name", "topic")


def _event(item):
    for k in ("event", "webhook", "payload", "body", "data", "args", "message"):
        v = item.get(k)
        if isinstance(v, str):
            try:
                v = json.loads(v)
            except json.JSONDecodeError:
                pass
        if v:
            return v
    return {k: v for k, v in item.items() if k not in ("message_id", "kind", "sent_at", "deadline", "deadline_ms", "delivery")}


def _id(item, ev):
    headers = {k.lower(): v for k, v in (item.get("headers") or {}).items()} if isinstance(item.get("headers"), dict) else {}
    if headers.get("webhook-id"):
        return str(headers["webhook-id"])
    if isinstance(ev, dict):
        for k in ID_KEYS:
            if isinstance(ev.get(k), (str, int)):
                return str(ev[k])
    # no id given: the same content is the same webhook
    return "h-" + hashlib.sha256(json.dumps(ev, sort_keys=True, default=str).encode()).hexdigest()[:24]


def _type(item, ev):
    if isinstance(ev, dict):
        for k in TYPE_KEYS:
            if isinstance(ev.get(k), str):
                return ev[k]
    return str(item.get("tool") or "webhook")


def _product(run_id, ev):
    flat = json.dumps(ev, default=str)
    for p in store.rows("SELECT product_id, run_id FROM products WHERE live_version IS NOT NULL ORDER BY created_at DESC"):
        if p["product_id"] in flat:
            return p["product_id"]
    if run_id:
        p = store.row("SELECT product_id FROM products WHERE run_id=? AND live_version IS NOT NULL ORDER BY created_at DESC", run_id)
        if p:
            return p["product_id"]
    p = store.row("SELECT product_id FROM products WHERE live_version IS NOT NULL ORDER BY created_at DESC")
    return p["product_id"] if p else None


def receive(item):
    ev = _event(item)
    wid, typ, run_id = _id(item, ev), _type(item, ev), item.get("run_id")
    seen = store.row("SELECT run_id FROM webhooks WHERE webhook_id=?", wid)
    if seen and run_id and seen["run_id"] and seen["run_id"] != run_id:  # same id, another run: another webhook
        wid = f"{wid}@{run_id[:12]}"
    pid = _product(run_id, ev)
    first = store.execute("""INSERT OR IGNORE INTO webhooks (webhook_id, run_id, product_id, type, event, state, received_at)
                             VALUES (?,?,?,?,?,?,?)""", wid, run_id, pid, typ, store.j(ev), "received", time.time()).rowcount == 1
    if not first:
        store.execute("UPDATE webhooks SET copies=copies+1 WHERE webhook_id=?", wid)
        store.event("webhook.repeat", pid, webhook_id=wid, type=typ)
        return {"received": True, "webhook_id": wid, "duplicate": True}
    store.event("webhook.received", pid, webhook_id=wid, type=typ)
    threading.Thread(target=_hand_over, args=(wid,), daemon=True).start()
    return {"received": True, "webhook_id": wid}


def _hand_over(wid):
    w = store.row("SELECT * FROM webhooks WHERE webhook_id=?", wid)
    ev = store.unj(w["event"])
    payload = ev.get("data", ev) if isinstance(ev, dict) and isinstance(ev.get("data"), dict) else ev
    if isinstance(payload, dict) and isinstance(ev, dict):
        payload = {**payload, **{k: v for k, v in ev.items() if k in ID_KEYS and k not in payload}}
    req = {"request_id": f"wh-{wid}", "kind": w["type"], "virtual_now": ev.get("virtual_now") if isinstance(ev, dict) else None,
           "payload": payload}
    for attempt in range(1, 4):
        v = deploy.live_ready(w["product_id"]) if w["product_id"] else None
        try:
            if not v:
                raise RuntimeError("no live version for this webhook's product")
            body = json.dumps(req).encode()
            r = urllib.request.Request(f"http://127.0.0.1:{v['port']}/deliver", data=body,
                                       headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(r, timeout=120) as resp:
                out = json.loads(resp.read())
            if out.get("status") == "deferred" and "app error" in out.get("summary", ""):
                raise RuntimeError(out["summary"])
            store.execute("UPDATE webhooks SET state='done', tries=?, result=?, served_by_version=?, done_at=? WHERE webhook_id=?",
                          attempt, store.j(out), v["version"], time.time(), wid)
            store.event("webhook.done", w["product_id"], webhook_id=wid, version=v["version"], summary=out.get("summary"))
            return
        except Exception as err:
            store.execute("UPDATE webhooks SET tries=?, result=? WHERE webhook_id=?", attempt, str(err)[:500], wid)
            store.event("webhook.retry", w["product_id"], webhook_id=wid, attempt=attempt, error=str(err)[:300])
            time.sleep(2 ** attempt)
    store.execute("UPDATE webhooks SET state='failed' WHERE webhook_id=?", wid)
    store.event("webhook.failed", w["product_id"], webhook_id=wid)


def resume():
    """After a restart: webhooks received but never handed over get handed over now (still only once)."""
    for w in store.rows("SELECT webhook_id FROM webhooks WHERE state='received'"):
        threading.Thread(target=_hand_over, args=(w["webhook_id"],), daemon=True).start()
