"""Deployment: run each app version as its own process, check it is healthy, keep the live pointer.

An app version is a folder with a Python package `app` that, started with `python3 -m app`,
serves GET /health and POST /deliver on $PORT. (This is "the socket" from chapter 5.)

Blue-green: a new version starts *beside* the live one; switch() moves the pointer only after
the new one answers /health. The old one keeps running so requests already inside it finish.
"""
import threading
import json
import os
import socket
import subprocess
import time
import urllib.request
from pathlib import Path

from . import store

BASE_PORT = 9100
_procs = {}  # (product_id, version) -> Popen


def _free_port():
    taken = {r["port"] for r in store.rows("SELECT port FROM versions WHERE state IN ('starting','healthy','live')")}
    port = BASE_PORT
    while True:
        if port not in taken:
            with socket.socket() as s:
                try:
                    s.bind(("127.0.0.1", port))
                    return port
                except OSError:
                    pass
        port += 1


def health(port, timeout=2.0):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=timeout) as r:
            return json.loads(r.read()).get("ok") is True
    except Exception:
        return False


def start(product_id, version, app_dir, extra_env=None, wait_s=20):
    """Start one version and wait until it is healthy. Raises if it never becomes healthy."""
    port = _free_port()
    data_dir = Path("var/products") / product_id / "data"  # shared by all versions of this product
    data_dir.mkdir(parents=True, exist_ok=True)
    # Apps are code a model wrote: they get only what they need, never the harness's keys
    # (model keys, relay key, GitHub token). Anything else must be passed on purpose in extra_env.
    basics = {k: os.environ[k] for k in ("PATH", "HOME", "LANG", "TZ") if k in os.environ}
    env = {**basics, "PORT": str(port), "APP_VERSION": version, "PRODUCT_ID": product_id,
           "DATA_DIR": str(data_dir.resolve()), **(extra_env or {})}
    log = open(Path("var/logs") / f"{product_id}-{version}.log", "ab")
    proc = subprocess.Popen(["python3", "-m", "app"], cwd=app_dir, env=env, stdout=log, stderr=subprocess.STDOUT)
    _procs[(product_id, version)] = proc
    store.execute("INSERT OR REPLACE INTO versions VALUES (?,?,?,?,?,?)",
                  product_id, version, port, proc.pid, "starting", time.time())
    end = time.time() + wait_s
    while time.time() < end:
        if proc.poll() is not None:
            break
        if health(port):
            store.execute("UPDATE versions SET state='healthy' WHERE product_id=? AND version=?", product_id, version)
            store.event("version.healthy", product_id, version=version, port=port)
            return port
        time.sleep(0.2)
    stop(product_id, version, "failed")
    raise RuntimeError(f"{product_id} {version} never became healthy (see var/logs/{product_id}-{version}.log)")


def switch(product_id, version):
    """Move the live pointer to `version`, but only if it is healthy right now."""
    v = store.row("SELECT * FROM versions WHERE product_id=? AND version=?", product_id, version)
    if not v or not health(v["port"]):
        raise RuntimeError(f"refusing to switch {product_id} to unhealthy {version}")
    old = store.get_product(product_id)["live_version"]
    store.execute("UPDATE products SET live_version=?, previous_version=? WHERE product_id=?", version, old, product_id)
    store.execute("UPDATE versions SET state='live' WHERE product_id=? AND version=?", product_id, version)
    if old and old != version:
        store.execute("UPDATE versions SET state='draining' WHERE product_id=? AND version=?", product_id, old)
    store.event("traffic.switch", product_id, frm=old, to=version)


def live(product_id):
    """The live version's row (with its port), or None."""
    p = store.get_product(product_id)
    if not p or not p["live_version"]:
        return None
    return store.row("SELECT * FROM versions WHERE product_id=? AND version=?", product_id, p["live_version"])


def stop(product_id, version, state="stopped"):
    proc = _procs.pop((product_id, version), None)
    if proc and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(5)
        except subprocess.TimeoutExpired:
            proc.kill()
    store.execute("UPDATE versions SET state=? WHERE product_id=? AND version=?", state, product_id, version)


def stop_all():
    for (pid, ver) in list(_procs):
        stop(pid, ver)


_restart_lock = threading.Lock()


def live_ready(product_id):
    """The live version, started again if its process is gone. Day 3, real run: the relay stopped and took its apps
    with it; after a restart the live pointer named a port nobody answered. Same version, same app, same env, same
    data dir (the money record is kept), so nothing a customer saw changes."""
    v = live(product_id)
    if not v or health(v["port"]):
        return v
    with _restart_lock:
        v = live(product_id)
        if not v or health(v["port"]):
            return v
        from .orders import _app_for
        app_dir, env, _ = _app_for(product_id)
        store.event("version.restart", product_id, version=v["version"], old_port=v["port"])
        start(product_id, v["version"], app_dir, extra_env=env)
        store.execute("UPDATE versions SET state='live' WHERE product_id=? AND version=?", product_id, v["version"])
        return live(product_id)
