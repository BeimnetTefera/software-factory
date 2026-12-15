"""The builder half, stand-in version.

For now a new order stands up the fake app (apps/fake) as v1, and a change order stands up v2
beside it and switches traffic (blue-green). No questions to people, no code writing yet:
those replace the body of _build() later, without changing anything around it.
"""
import re
import threading
import traceback
from pathlib import Path

from . import deploy, store

FAKE_APP = Path(__file__).resolve().parent.parent / "apps" / "fake"


def submit_order(args):
    """Accept fast (contract: within 10 s), do the work in the background."""
    order_id = args.get("order_id")
    if not order_id:
        return {"accepted": False, "product_id": None, "message": "order_id is required"}
    kind = args.get("kind", "new_product")
    if kind == "change":
        product_id = args.get("product_id")
        if not product_id or not store.get_product(product_id):
            return {"accepted": False, "product_id": product_id, "message": "change for an unknown product"}
    else:
        product_id = _slug(args.get("client_name") or "product") + "-" + order_id[-6:]
    is_new = store.add_order({**args, "kind": kind, "product_id": product_id})
    if not is_new:  # the same order_id twice is one order
        return {"accepted": True, "product_id": store.get_order(order_id)["product_id"], "message": "already accepted"}
    store.event("order.accepted", product_id, order_id=order_id, kind=kind)
    threading.Thread(target=_build, args=(order_id,), daemon=True).start()
    return {"accepted": True, "product_id": product_id, "message": f"{kind} accepted; building in the background"}


def order_status(args):
    o = store.get_order(args.get("order_id", ""))
    if not o:
        return {"state": "failed", "stage": None, "note": "unknown order", "release": None}
    return {"state": o["state"], "stage": o["stage"], "note": o["note"], "release": store.unj(o["release"])}


def _build(order_id):
    o = store.get_order(order_id)
    pid = o["product_id"]
    try:
        if o["kind"] == "change":
            p = store.get_product(pid)
            n = int((p["live_version"] or "v0").lstrip("v")) + 1
        else:
            store.add_product(pid, o["run_id"], o["client_name"], store.unj(o["world"]))
            n = 1
        version = f"v{n}"
        store.set_order(order_id, state="building", stage="implement", note="stand-in: using the fake app")
        store.set_order(order_id, state="deploying", stage="deploy", note=f"starting {version} beside the live one")
        deploy.start(pid, version, FAKE_APP)
        deploy.switch(pid, version)
        release = {"product_id": pid, "version": version, "repo_url": None, "commit_sha": None,
                   "notes": "stand-in fake app"}
        store.set_order(order_id, state="live", stage="live", note=f"{version} is live", release=release)
        store.event("order.live", pid, order_id=order_id, version=version)
    except Exception as e:
        store.set_order(order_id, state="failed", stage="error", note=str(e))
        store.event("order.failed", pid, order_id=order_id, error=traceback.format_exc())


def _slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:30] or "product"
