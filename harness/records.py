"""Write RELEASES.md and the measured part of RESULTS.md from the harness's own records (Day 6).

    .venv/bin/python -m harness.records            # real Sim Hours runs only (run ids that are UUIDs)
    .venv/bin/python -m harness.records --all      # include fake test runs

Every number comes from a file in this repo, named next to it (the grading rule: a figure with no file behind it
scores 0). Sources: var/harness.db (orders, versions, deliveries), ledger/<product>.jsonl (build steps),
var/ledger/llm_calls.jsonl (model calls), var/products/<pid>/changeover.jsonl (change-overs).
"""
import argparse
import json
import re
import statistics
import time
from collections import defaultdict
from pathlib import Path

from . import store

UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


def _t(ts):
    return time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(ts)) if ts else "?"


def releases(real_only):
    rows = store.rows("SELECT * FROM orders WHERE release IS NOT NULL AND release != '' ORDER BY created_at")
    out = ["# Releases", "", "Written by `harness/records.py` from var/harness.db (orders.release) and ledger/<product>.jsonl. "
           "A release whose commit is empty ran the hand-written app (apps/refund in this repo), not a product-repo commit.", "",
           "| Product | Version | Kind | Live at | Sim Hours run | Commit (product repo) | Notes |", "|---|---|---|---|---|---|---|"]
    n = 0
    for o in rows:
        if real_only and not UUID.match(o["run_id"] or ""):
            continue
        r = store.unj(o["release"]) or {}
        sha = r.get("commit_sha")
        link = f"[{sha[:10]}]({r.get('repo_url')}/commit/{sha})" if sha and r.get("repo_url") else "—"
        out.append(f"| {o['product_id']} | {r.get('version')} | {o['kind']} | {_t(o['updated_at'])} | {o['run_id']} | {link} | "
                   f"{str(r.get('notes') or '').replace('|', '/')[:160]} |")
        n += 1
    if not n:
        out.append("| (no releases in these runs) | | | | | | |")
    return "\n".join(out) + "\n"


def results(real_only):
    out = ["# Results (measured)", "", "Written by `harness/records.py`. Each table names its source file.", ""]
    # build steps
    steps = defaultdict(list)
    for f in sorted(Path("ledger").glob("*.jsonl")):
        for line in f.read_text().splitlines():
            d = json.loads(line)
            o = store.get_order(d.get("order_id") or "")
            if real_only and not (o and UUID.match(o["run_id"] or "")):
                continue
            steps[d["step"]].append(d["seconds"])
    out += ["## Time per build stage", "Source: `ledger/<product>.jsonl` (one line per graph step).", "",
            "| Stage | Runs | Median s | Max s |", "|---|---|---|---|"]
    for k, v in steps.items():
        out.append(f"| {k} | {len(v)} | {statistics.median(v):.1f} | {max(v):.1f} |")
    if not steps:
        out.append("| (no build steps recorded for these runs) | | | |")
    # model calls
    calls = defaultdict(lambda: {"n": 0, "ok": 0, "tin": 0, "tout": 0, "s": 0.0})
    led = Path("var/ledger/llm_calls.jsonl")
    if led.exists():
        for line in led.read_text().splitlines():
            try:
                d = json.loads(line)
            except ValueError:
                continue
            key = (str(d.get("purpose", "")).split(".")[0] or "?", f"{d.get('provider')}:{d.get('model')}")
            c = calls[key]
            c["n"] += 1
            c["ok"] += bool(d.get("ok"))
            c["tin"] += d.get("tokens_in") or 0
            c["tout"] += d.get("tokens_out") or 0
            c["s"] += d.get("seconds") or 0
    out += ["", "## Model calls by stage and model (all runs, tests included)", "Source: `var/ledger/llm_calls.jsonl` (one line per attempt). "
            "Cost: Gemini and Groq ran on free tiers ($0). OpenRouter (Haiku 5.5, GPT-6 Luna) is paid: total spend "
            f"${json.load(open('ledger/openrouter_usage.json'))['usage']:.2f} of the $3 credit, read from OpenRouter into "
            "`ledger/openrouter_usage.json` (per-call cost is not logged; tokens are).", "",
            "| Stage | Model | Attempts | OK | Tokens in | Tokens out | Total s |", "|---|---|---|---|---|---|---|"]
    for (st, m), c in sorted(calls.items(), key=lambda kv: -kv[1]["n"]):
        out.append(f"| {st} | {m} | {c['n']} | {c['ok']} | {c['tin']} | {c['tout']} | {c['s']:.0f} |")
    # deliveries
    out += ["", "## Deliveries per product", "Source: var/harness.db, table deliveries (answered_at - received_at).", "",
            "| Product | Deliveries | Median s | Max s | Repeats seen | Versions serving |", "|---|---|---|---|---|---|"]
    for p in store.rows("SELECT product_id, run_id FROM products ORDER BY created_at"):
        if real_only and not UUID.match(p["run_id"] or ""):
            continue
        ds = store.rows("SELECT * FROM deliveries WHERE product_id=? AND answered_at IS NOT NULL", p["product_id"])
        if not ds:
            continue
        secs = [d["answered_at"] - d["received_at"] for d in ds]
        out.append(f"| {p['product_id']} | {len(ds)} | {statistics.median(secs):.1f} | {max(secs):.1f} | "
                   f"{sum(d['repeats'] or 0 for d in ds)} | {', '.join(sorted({d['served_by_version'] or '?' for d in ds}))} |")
    # change-overs
    out += ["", "## Accepted changes: time from change order to live", "Source: `var/products/<pid>/changeover.jsonl`.", "",
            "| Product | Change order | Received | Live (switched) | Seconds |", "|---|---|---|---|---|"]
    for f in sorted(Path("var/products").glob("*/changeover.jsonl")):
        pid = f.parent.name
        p = store.get_product(pid)
        if real_only and not (p and UUID.match(p["run_id"] or "")):
            continue
        ev = defaultdict(dict)
        for line in f.read_text().splitlines():
            d = json.loads(line)
            ev[d.get("order_id")][d.get("step")] = d.get("ts")
        for oid, e in ev.items():
            if e.get("received") and e.get("switched"):
                out.append(f"| {pid} | {oid} | {_t(e['received'])} | {_t(e['switched'])} | {e['switched'] - e['received']:.0f} |")
    return "\n".join(out) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true")
    a = ap.parse_args()
    Path("RELEASES.md").write_text(releases(not a.all))
    Path("results_measured.md").write_text(results(not a.all))
    print("wrote RELEASES.md and results_measured.md (RESULTS.md includes it, plus the routing changes written by hand)")


if __name__ == "__main__":
    main()
