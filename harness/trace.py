"""trace.py: follow any one delivery end to end, read a change-over, export a run's delivery record.

    python3 -m harness.trace r-5                    # one delivery's story (latest product that has it)
    python3 -m harness.trace r-5 --product <pid>    # ... in a given product
    python3 -m harness.trace --changeover [<pid>]   # the timed change-over log (latest product if none given)
    python3 -m harness.trace --export <run_id>      # deliveries/<run_id>.jsonl: id, version, status, seconds
    python3 -m harness.trace --list [<pid>]         # every delivery of a product, one line each

It only reads what is already recorded, from four places:
    the deliveries table (store)       when it came in, which version served it, what we answered, how long
    var/products/<pid>/data/trace.jsonl what the app did: reads, the decision, guards, world calls
    var/ledger/llm_calls.jsonl          each model call made for it (model, tokens, seconds; no prompt text)
    var/products/<pid>/changeover.jsonl the change-over steps, timed
"""
import argparse
import json
import sys
import time
from pathlib import Path

from . import store

LEDGER = Path("var/ledger/llm_calls.jsonl")


def _t(ts):
    return time.strftime("%H:%M:%S", time.gmtime(ts)) if ts else "--:--:--"


def _short(obj, n=150):
    s = obj if isinstance(obj, str) else json.dumps(obj, default=str)
    return s if len(s) <= n else s[:n - 3] + "..."


def _latest_product(request_id=None):
    if request_id:
        r = store.row("SELECT product_id FROM deliveries WHERE request_id=? ORDER BY received_at DESC", request_id)
        if r:
            return r["product_id"]
    r = store.row("SELECT product_id FROM products ORDER BY created_at DESC")
    return r["product_id"] if r else None


def story(request_id, pid=None):
    pid = pid or _latest_product(request_id)
    head, ev = [f"== delivery {request_id} in {pid} =="], []   # ev: (time, line), sorted at the end
    d = store.row("SELECT * FROM deliveries WHERE product_id=? AND request_id=?", pid, request_id)
    if d:
        ev.append((d["received_at"], f"IN             kind {d['kind']}, payload {_short(store.unj(d['payload']), 90)}"))
        head.append(f"served by {d['served_by_version']}; copies received after the first: {d['repeats']}")
    wid = request_id[3:] if request_id.startswith("wh-") else None
    wh = store.row("SELECT * FROM webhooks WHERE webhook_id=?", wid) if wid and store.row(
        "SELECT name FROM sqlite_master WHERE name='webhooks'") else None
    if wh:
        ev.append((wh["received_at"], f"WEBHOOK IN     {wh['type']}, {_short(store.unj(wh['event']), 90)}"))
        head.append(f"webhook: {wh['copies']} cop{'y' if wh['copies'] == 1 else 'ies'} received, handed to the app once "
                    f"({wh['state']}, {wh['tries']} tr{'y' if wh['tries'] == 1 else 'ies'}), served by {wh['served_by_version']}")
    if not d and not wh:
        head.append("(not found in this product's deliveries or webhooks)")
    tr = Path("var/products") / pid / "data" / "trace.jsonl"
    rows = [json.loads(l) for l in tr.open()] if tr.exists() else []
    for r in (x for x in rows if x.get("request_id") == request_id):
        w, line = r["what"], ""
        if w == "in":
            continue
        if w == "reads":
            line = "; ".join(f"{x.get('tool')}({_short(x.get('args'), 40)})" + (" REFUSED" if x.get("refused") else "") for x in r.get("reads", [])) or "nothing to read"
        elif w == "decision":
            dd = r.get("decision") or {}
            line = f"{dd.get('decision')} by {', '.join(dd.get('rule_ids') or []) or 'no rule'}: {_short(dd.get('reason', ''), 110)}"
        elif w.startswith("world."):
            line = f"{r.get('tool')} {_short(r.get('args'), 70)} -> {_short(r.get('out', r.get('error')), 60)}"
        elif w.startswith("guard.") or w.startswith("approval."):
            line = f"{r.get('tool', '')} {r.get('why', '')}".strip() or _short(r.get('payload'))
        elif w == "out":
            line = r.get("summary", "")
        else:
            line = _short({k: v for k, v in r.items() if k not in ("ts", "version", "request_id", "what")})
        ev.append((r["ts"], f"{w.upper()[:14]:14s} [{r.get('version')}] {line}"))
    if LEDGER.exists():
        for c in (json.loads(l) for l in LEDGER.open() if f'"{pid}/{request_id}"' in l):
            ev.append((c["ts"], f"MODEL          {c['provider']}/{c['model']} {c.get('purpose')} "
                       f"{'ok' if c.get('ok') else 'refused: ' + _short(c.get('error', ''), 50)} {c.get('seconds')} s"
                       + (f", tokens {c.get('tokens_in')}->{c.get('tokens_out')}" if c.get("ok") else "")))
    if d and d["answered_at"]:
        ans = store.unj(d["answer"]) or {}
        ev.append((d["answered_at"], f"ANSWER         {ans.get('status')}: {_short(ans.get('summary', ''), 120)}"
                   f"  ({d['answered_at'] - d['received_at']:.1f} s after it came in)"))
    ev.sort(key=lambda x: x[0] or 0)
    return "\n".join(head + [f"{_t(ts)}  {line}" for ts, line in ev])


def changeover(pid=None):
    pid = pid or _latest_product()
    p = Path("var/products") / pid / "changeover.jsonl"
    if not p.exists():
        return f"no change-over recorded for {pid}"
    rows = [json.loads(l) for l in p.open()]
    out, start = [f"== change-overs in {pid} =="], {}
    for r in rows:
        start.setdefault(r["order_id"], r["ts"])
        extra = {k: v for k, v in r.items() if k not in ("ts", "at", "step", "order_id")}
        out.append(f"{r['at']}  +{r['ts'] - start[r['order_id']]:5.1f} s  {r['order_id']}  {r['step']:14s} {_short(extra, 110)}")
    return "\n".join(out)


def listing(pid=None):
    pid = pid or _latest_product()
    out = [f"== deliveries in {pid} =="]
    for d in store.rows("SELECT * FROM deliveries WHERE product_id=? ORDER BY received_at", pid):
        a = store.unj(d["answer"]) or {}
        secs = (d["answered_at"] - d["received_at"]) if d["answered_at"] else 0
        out.append(f"{_t(d['received_at'])}  {d['request_id']:14s} {d['served_by_version'] or '-':4s} {a.get('status', d['state']):9s} {secs:5.1f} s  {_short(a.get('summary', ''), 80)}")
    return "\n".join(out)


def export(run_id):
    """deliveries/<run_id>.jsonl: the record the brief asks for, one line per delivery of every product of the run."""
    Path("deliveries").mkdir(exist_ok=True)
    pids = [r["product_id"] for r in store.rows("SELECT product_id FROM products WHERE run_id=?", run_id)]
    n = 0
    with open(f"deliveries/{run_id}.jsonl", "w") as f:
        for pid in pids:
            for d in store.rows("SELECT * FROM deliveries WHERE product_id=? ORDER BY received_at", pid):
                a = store.unj(d["answer"]) or {}
                f.write(json.dumps({"run_id": run_id, "product_id": pid, "request_id": d["request_id"], "kind": d["kind"],
                                    "served_by_version": d["served_by_version"], "status": a.get("status", d["state"]),
                                    "received_at": d["received_at"], "answered_at": d["answered_at"],
                                    "seconds": round(d["answered_at"] - d["received_at"], 2) if d["answered_at"] else None,
                                    "repeats": d["repeats"], "summary": a.get("summary")}) + "\n")
                n += 1
    return f"wrote deliveries/{run_id}.jsonl: {n} deliveries from {len(pids)} product(s)"


def main():
    ap = argparse.ArgumentParser(description="Follow a delivery, read a change-over, export a run's deliveries.")
    ap.add_argument("request_id", nargs="?")
    ap.add_argument("--product")
    ap.add_argument("--changeover", nargs="?", const="", metavar="PRODUCT")
    ap.add_argument("--export", metavar="RUN_ID")
    ap.add_argument("--list", nargs="?", const="", metavar="PRODUCT")
    a = ap.parse_args()
    if a.export:
        print(export(a.export))
    elif a.changeover is not None:
        print(changeover(a.changeover or a.product))
    elif a.list is not None:
        print(listing(a.list or a.product))
    elif a.request_id:
        print(story(a.request_id, a.product))
    else:
        ap.print_help()
        sys.exit(1)


if __name__ == "__main__":
    main()
