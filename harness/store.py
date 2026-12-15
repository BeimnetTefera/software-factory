"""Memory: the one module that talks to the database (var/harness.db, SQLite).

Nothing else in the harness touches the database directly, so changing the database
later means changing this file only.

Tables
  orders      one row per submit_order (new product or change), with its state
  products    one row per product, with which version is live
  versions    one row per running app version (port, process, health state)
  deliveries  the order book: one row per request_id, with the first answer we gave
  events      a timeline of what the harness did (for the interview: "what happened when...")
"""
import json
import sqlite3
import threading
import time
from pathlib import Path

DB = Path("var/harness.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS orders (
  order_id TEXT PRIMARY KEY, run_id TEXT, kind TEXT, product_id TEXT, client_name TEXT,
  request_text TEXT, world TEXT, virtual_now TEXT, state TEXT, stage TEXT, note TEXT,
  release TEXT, created_at REAL, updated_at REAL
);
CREATE TABLE IF NOT EXISTS products (
  product_id TEXT PRIMARY KEY, run_id TEXT, client_name TEXT, live_version TEXT,
  previous_version TEXT, world TEXT, deadline_s REAL DEFAULT 60, created_at REAL
);
CREATE TABLE IF NOT EXISTS versions (
  product_id TEXT, version TEXT, port INTEGER, pid INTEGER, state TEXT, started_at REAL,
  PRIMARY KEY (product_id, version)
);
CREATE TABLE IF NOT EXISTS deliveries (
  product_id TEXT, request_id TEXT, kind TEXT, virtual_now TEXT, payload TEXT,
  state TEXT, answer TEXT, served_by_version TEXT, received_at REAL, answered_at REAL,
  repeats INTEGER DEFAULT 0, PRIMARY KEY (product_id, request_id)
);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, kind TEXT, product_id TEXT, data TEXT
);
"""

# One connection shared by all threads, guarded by a lock: simple and safe for one process.
_lock = threading.RLock()
_conn = None


def _db():
    global _conn
    if _conn is None:
        DB.parent.mkdir(parents=True, exist_ok=True)
        _conn = sqlite3.connect(DB, check_same_thread=False, isolation_level=None, timeout=30)
        _conn.row_factory = sqlite3.Row
        _conn.executescript(SCHEMA)
    return _conn


def execute(sql, *args):
    with _lock:
        return _db().execute(sql, args)


def row(sql, *args):
    with _lock:
        r = _db().execute(sql, args).fetchone()
        return dict(r) if r else None


def rows(sql, *args):
    with _lock:
        return [dict(r) for r in _db().execute(sql, args).fetchall()]


def j(v):
    return None if v is None else json.dumps(v, default=str)


def unj(v):
    return None if v is None else json.loads(v)


def event(what, product_id=None, **data):
    execute("INSERT INTO events (ts, kind, product_id, data) VALUES (?,?,?,?)", time.time(), what, product_id, j(data))


# ---------------------------------------------------------------- orders
def add_order(o):
    """Insert an order. Returns False if this order_id was already there (same order twice = one order)."""
    cur = execute("""INSERT OR IGNORE INTO orders (order_id, run_id, kind, product_id, client_name, request_text,
                     world, virtual_now, state, stage, note, created_at, updated_at)
                     VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                  o["order_id"], o.get("run_id"), o.get("kind"), o.get("product_id"), o.get("client_name"),
                  o.get("request_text"), j(o.get("world")), o.get("virtual_now"), "queued", "queued", "",
                  time.time(), time.time())
    return cur.rowcount == 1


def get_order(order_id):
    return row("SELECT * FROM orders WHERE order_id=?", order_id)


def set_order(order_id, **fields):
    if "release" in fields:
        fields["release"] = j(fields["release"])
    fields["updated_at"] = time.time()
    cols = ", ".join(f"{k}=?" for k in fields)
    execute(f"UPDATE orders SET {cols} WHERE order_id=?", *fields.values(), order_id)


# ---------------------------------------------------------------- products
def add_product(product_id, run_id, client_name, world, deadline_s=60):
    execute("""INSERT OR IGNORE INTO products (product_id, run_id, client_name, world, deadline_s, created_at)
               VALUES (?,?,?,?,?,?)""", product_id, run_id, client_name, j(world), deadline_s, time.time())


def get_product(product_id):
    return row("SELECT * FROM products WHERE product_id=?", product_id)
