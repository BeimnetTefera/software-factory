"""The builder half, interim version.

New order: discovery (ask people, write the mold), then the refund app as v1, then mark_build_complete.
Change order: read the change into rules (change.py), start v2 beside v1 with ALL changes so far, switch the live
pointer only when v2 is healthy, report_change_live, then let v1 finish its in-flight work and stop it.
Every change-over step is timed in var/products/<pid>/changeover.jsonl. The builder (LangGraph + Pi) replaces the
"which app" part from Thursday, without changing anything around it.
"""
import hashlib
import json
import re
import threading
import time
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
    # Day 3, real run 2: Sim Hours reuses order ids across runs (every Halden run's order is "halden-order-1").
    # We took run 2's order for a repeat of run 1's, answered with run 1's product and built nothing. A known
    # order_id from ANOTHER run is a new order: the old one is renamed out of the way (it stays in the record).
    old = store.get_order(order_id)
    if old and old["run_id"] and args.get("run_id") and old["run_id"] != args["run_id"]:
        store.execute("UPDATE orders SET order_id=? WHERE order_id=?", f"{order_id}@{old['run_id'][:12]}", order_id)
        store.event("order.renamed_old_run", old["product_id"], order_id=order_id, old_run=old["run_id"], new_run=args["run_id"])
    if kind == "change":
        product_id = args.get("product_id")
        # Day 3: a change can arrive while the product's first build is still running (the product row is only
        # written when that build starts). An accepted new-product order for it is enough: the change waits in line.
        known = product_id and (store.get_product(product_id) or store.row(
            "SELECT 1 FROM orders WHERE product_id=? AND kind!='change' AND state!='failed'", product_id))
        if not known:
            return {"accepted": False, "product_id": product_id, "message": "change for an unknown product"}
    else:
        # one product per run: a second run must never share the first run's money record or versions
        tag = hashlib.sha1(f"{args.get('run_id') or ''}:{order_id}".encode()).hexdigest()[:6]
        product_id = _slug(args.get("client_name") or "product") + "-" + tag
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


_locks, _locks_guard = {}, threading.Lock()


def _lock(pid):
    with _locks_guard:
        return _locks.setdefault(pid, threading.Lock())


def _next_version(pid):
    """One more than the highest version EVER started for this product (live, failed or stopped), so two builds
    can never pick the same number."""
    vs = [int(r["version"].lstrip("v")) for r in store.rows("SELECT version FROM versions WHERE product_id=?", pid)
          if r["version"].lstrip("v").isdigit()]
    return max(vs + [0]) + 1


def _build(order_id):
    """Builds for one product wait in line: a change that arrives mid-build is built right after, with every change
    so far. Different products still build side by side."""
    o = store.get_order(order_id)
    lock = _lock(o["product_id"])
    if not lock.acquire(blocking=False):
        store.set_order(order_id, state="queued", stage="queued", note="waiting for the build in progress to finish")
        store.event("order.queued", o["product_id"], order_id=order_id)
        lock.acquire()
    try:
        _build_one(order_id)
    finally:
        lock.release()


def _build_one(order_id):
    from . import change
    o = store.get_order(order_id)
    pid = o["product_id"]
    is_change = o["kind"] == "change"
    try:
        if is_change:
            p = store.get_product(pid)
            if not p:
                raise RuntimeError("the product's first build failed before it was registered; nothing to change")
            old = p["live_version"]
            n = _next_version(pid)
            change.log(pid, order_id, "received", text=(o.get("request_text") or "")[:300], live=old)
            store.set_order(order_id, state="building", stage="analyse", note="reading the change order")
            got = change.understand(o)
            change.log(pid, order_id, "understood", summary=got.get("summary"), rules=len(got["rules"]),
                       approval_limit=got.get("approval_limit"), how=got["how"], unclear=got.get("unclear"))
        else:
            store.add_product(pid, o["run_id"], o["client_name"], store.unj(o["world"]))
            n, old = _next_version(pid), None
        version = f"v{n}"
        if not is_change:
            _discover(o)
        app_dir, env, notes = _app_for(pid)
        store.set_order(order_id, state="building", stage="implement", note=notes)
        store.set_order(order_id, state="deploying", stage="deploy", note=f"starting {version} beside the live one")
        deploy.start(pid, version, app_dir, extra_env=env)
        if is_change:
            change.log(pid, order_id, "healthy", version=version, beside=old)
        deploy.switch(pid, version)  # refuses unless the new version is healthy right now
        if is_change:
            change.log(pid, order_id, "switched", frm=old, to=version)
        release = {"product_id": pid, "version": version, "repo_url": None, "commit_sha": None, "notes": notes}
        store.set_order(order_id, state="live", stage="live", note=f"{version} is live", release=release)
        store.event("order.live", pid, order_id=order_id, version=version)
        if is_change:
            out = tell_world(o, ("report_change_live", "change_live", "report_change"), release)
            change.log(pid, order_id, "reported_live" if out is not None else "report_not_sent", version=version)
            if old and old != version:
                threading.Thread(target=_drain, args=(pid, order_id, old), daemon=True).start()
        else:
            tell_world(o, ("mark_build_complete", "build_complete", "mark_complete"), release)
    except Exception as e:
        store.set_order(order_id, state="failed", stage="error", note=str(e))
        store.event("order.failed", pid, order_id=order_id, error=traceback.format_exc())
        if is_change:  # v1 is still live: deploy.switch never moved the pointer to a broken version
            change.log(pid, order_id, "failed", error=str(e)[:300], still_live=store.get_product(pid)["live_version"])


def _drain(pid, order_id, old, max_s=120):
    """After the switch, the old version finishes what it already took (deliveries in flight, webhooks being
    handed over), then stops. New work already goes to the new version."""
    from . import change
    t0 = time.time()
    while time.time() - t0 < max_s:
        busy = store.row("SELECT COUNT(*) AS n FROM deliveries WHERE product_id=? AND state='in_flight'", pid)["n"]
        busy += store.row("SELECT COUNT(*) AS n FROM webhooks WHERE product_id=? AND state='received'", pid)["n"] \
            if store.row("SELECT name FROM sqlite_master WHERE name='webhooks'") else 0
        if not busy:
            break
        time.sleep(1)
    deploy.stop(pid, old, "stopped")
    change.log(pid, order_id, "old_stopped", version=old, drained_s=round(time.time() - t0, 1))


def tell_world(o, names, release, tries=3):
    """Tell the client's world, with the harness's factory_token, that a build / a change is live.
    The tool's exact name and fields are only known from the world's tool list, so each field is filled by its name.
    Never fails the order: the outcome (or the reason it could not be done) is an event in the record."""
    from .world import World
    pid, kind = o["product_id"], names[0]
    world = store.unj(o["world"]) or store.unj(store.get_product(pid)["world"]) or {}
    if not str(world.get("mcp_url", "")).startswith("http"):
        store.event(f"{kind}.skipped", pid, order_id=o["order_id"], why="no real world address")
        return None
    try:
        w = World(world, o["order_id"])
        name = w.find(*names)
        if not name:
            store.event(f"{kind}.no_tool", pid, order_id=o["order_id"], tools=list(w.tools()))
            return None
        known = {"order_id": o["order_id"], "product_id": pid, "run_id": o["run_id"], "version": release["version"],
                 "release": release["version"], "notes": release["notes"], "summary": release["notes"],
                 "repo_url": release.get("repo_url"), "commit_sha": release.get("commit_sha"),
                 "virtual_now": o.get("virtual_now"), "live_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        schema = w.tools()[name].get("inputSchema", {})
        args = {}
        for prop, ps in schema.get("properties", {}).items():
            pl = prop.lower()
            ref = (ps.get("$ref") or "").split("/")[-1]
            sub = schema.get("$defs", {}).get(ref) if ref else (ps if ps.get("type") == "object" else None)
            if sub and sub.get("properties"):
                # Day 3, real run: mark_build_complete's "release" is an OBJECT {product_id, version, notes, ...};
                # we sent "v1" and got "check release". Fill an object field from its own field names, no nulls.
                args[prop] = {k: known[k] for k in sub["properties"] if known.get(k) is not None}
                continue
            value = known.get(pl) if pl in known else next((v for k, v in known.items() if k in pl or pl in k), None)
            if value is not None:
                args[prop] = value
        last = None
        for attempt in range(1, tries + 1):
            try:
                out = w.call(name, args, purpose=kind)
                store.event(f"{kind}.done", pid, order_id=o["order_id"], tool=name, args=args, out=out)
                return out
            except Exception as err:
                last = str(err)
                time.sleep(2 * attempt)
        store.event(f"{kind}.failed", pid, order_id=o["order_id"], tool=name, args=args, error=last)
    except Exception as err:
        store.event(f"{kind}.failed", pid, order_id=o["order_id"], error=str(err))
    return None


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
    from . import change
    extra = change.app_env(product_id)
    env.update(extra)
    note = "refund app (interim, hand-written)" + ("" if mold.exists() else ", NO mold: every refund waits for a person")
    if extra.get("CHANGE_RULES"):
        note += f", {len(json.loads(extra['CHANGE_RULES']))} change rule(s)"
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
