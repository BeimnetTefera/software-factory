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

ROOT = Path(__file__).resolve().parent.parent
FAKE_APP = ROOT / "apps" / "fake"
REFUND_APP = ROOT / "apps" / "refund"  # interim: hand-written with Claude; the builder will write this from Thursday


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
    # Contract check "idempotent": the same order again must get the SAME answer, word for word.
    # So the answer is built only from the stored order, never from "is this the first time?".
    o = store.get_order(order_id)
    answer = {"accepted": True, "product_id": o["product_id"], "message": f"{o['kind']} accepted"}
    if is_new:  # the same order_id twice is one order: only the first one starts work
        store.event("order.accepted", product_id, order_id=order_id, kind=kind)
        threading.Thread(target=_build, args=(order_id,), daemon=True).start()
    return answer


def order_status(args):
    """Contract output schema: state (required); stage, note, release optional, and release is the
    version as a STRING (e.g. "1.0.0"). Optional fields are left out when empty, never sent as null."""
    o = store.get_order(args.get("order_id", ""))
    if not o:
        return {"state": "failed", "note": "unknown order"}
    out = {"state": o["state"], "stage": o["stage"], "note": o["note"]}
    rel = store.unj(o["release"])
    if rel:
        out["release"] = rel["version"]
    return {k: v for k, v in out.items() if v is not None}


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
        if o["kind"] != "change":
            _discover(o)
        app_dir, env, notes = _app_for(pid)
        store.set_order(order_id, state="building", stage="implement", note=notes)
        store.set_order(order_id, state="deploying", stage="deploy", note=f"starting {version} beside the live one")
        deploy.start(pid, version, app_dir, extra_env=env)
        deploy.switch(pid, version)
        release = {"product_id": pid, "version": version, "repo_url": None, "commit_sha": None, "notes": notes}
        store.set_order(order_id, state="live", stage="live", note=f"{version} is live", release=release)
        store.event("order.live", pid, order_id=order_id, version=version)
    except Exception as e:
        store.set_order(order_id, state="failed", stage="error", note=str(e))
        store.event("order.failed", pid, order_id=order_id, error=traceback.format_exc())


def _app_for(product_id):
    """Which app to run, with what. The refund app needs a real world and a mold; otherwise the stand-in."""
    from . import model_proxy
    p = store.get_product(product_id)
    world = store.unj(p["world"]) or {}
    mold = Path("var/products") / product_id / "mold.json"
    if not str(world.get("mcp_url", "")).startswith("http") or not world.get("app_token"):
        return FAKE_APP, {}, "stand-in fake app (no real world address)"
    env = {"WORLD_URL": world["mcp_url"], "APP_TOKEN": world["app_token"], "MOLD_PATH": str(mold.resolve()),
           "MODEL_PROXY_URL": f"http://127.0.0.1:{model_proxy.PORT}/chat", "PYTHONPATH": str(ROOT)}
    note = "refund app (interim, hand-written)" + ("" if mold.exists() else ", NO mold: every refund waits for a person")
    return REFUND_APP, env, note


def _discover(o):
    """Builder stage 1: ask the client's people, write the mold. Never blocks the rest of the build: if it fails,
    the reason is recorded and the build goes on without a mold (the app then falls back to safe defaults).
    Skipped when the world isn't a real address (the contract check sends placeholders like "check-mcp_url")."""
    from .discovery import Discovery
    world = store.unj(o["world"]) or {}
    if not str(world.get("mcp_url", "")).startswith("http"):
        store.event("discovery.skipped", o["product_id"], order_id=o["order_id"], why="no real world address")
        return None
    store.set_order(o["order_id"], state="building", stage="analyse", note="asking the client's people")
    try:
        result = Discovery({**o, "world": world}).run()
        store.event("discovery.done", o["product_id"], order_id=o["order_id"], **result)
        return result
    except Exception:
        store.event("discovery.failed", o["product_id"], order_id=o["order_id"], error=traceback.format_exc())
        return None


def _slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:30] or "product"
