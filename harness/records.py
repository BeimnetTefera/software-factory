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
            if "step" not in d or d.get("seconds") is None:
                continue  # ledger/ also holds llm_calls.jsonl and the change-over logs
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


def _price(provider, model, tin, tout):
    """Billed $ for one call: OpenRouter at its list price (ledger/openrouter_prices.json); Gemini and Groq ran on free keys."""
    if provider != "openrouter":
        return 0.0
    pr = json.load(open("ledger/openrouter_prices.json"))["pricing_usd_per_token"].get(model) or {}
    return tin * float(pr.get("prompt", 0)) + tout * float(pr.get("completion", 0))


def _pi_rounds(pid):
    """Pi's own record of each round (ledger/runs/<pid>-pi.log): model, exit code, seconds, tokens, list-price cost."""
    p = Path("ledger/runs") / f"{pid}-pi.log"
    out = []
    for m in re.finditer(r"=== \S+ (\S+) \((\w+) key\) exit (\d+) ([\d.]+) s, \d+ turns, tokens \{'input': (\d+), 'output': (\d+)\}, cost ([\d.]+)",
                         p.read_text() if p.exists() else ""):
        out.append({"model": m[1], "key": m[2], "exit": int(m[3]), "seconds": float(m[4]), "tin": int(m[5]), "tout": int(m[6]), "cost": float(m[7])})
    return out


def stage_table(pid):
    """One row per build stage (ledger/<pid>.jsonl), with the models it called (ledger/llm_calls.jsonl, matched by time),
    its outcome and billed cost; Pi's rounds from Pi's own log; a last row for serving (app calls tagged <pid>/<request>)."""
    steps = [json.loads(l) for l in open(Path("ledger") / f"{pid}.jsonl")]
    calls = [json.loads(l) for l in open("var/ledger/llm_calls.jsonl" if Path("var/ledger/llm_calls.jsonl").exists() else "ledger/llm_calls.jsonl")]
    pis = _pi_rounds(pid)
    rows, total_c, total_m = [], 0.0, 0.0
    for i, st in enumerate(steps, 1):
        if st["step"] in ("start", "feedback"):
            continue
        end = st.get("at") or 0
        win = [c for c in calls if end - st["seconds"] - 2 <= float(c["ts"]) <= end + 2 and not str(c.get("purpose", "")).startswith("app")
               and not str(c.get("run", "")).startswith(tuple(f"{x}/" for x in ("larkspur", "halden")))]
        models = sorted({f"{c['provider']}:{c['model']}" for c in win if c.get("ok") in (True, "True")})
        cost = sum(_price(c["provider"], c["model"], int(c.get("tokens_in") or 0), int(c.get("tokens_out") or 0)) for c in win)
        res = st.get("result") or {}
        harness = "direct"
        if st["step"] == "implement":
            imp = res.get("implement") or {}
            if imp.get("stand_in"):
                harness, models = "hand-written app", []
            else:
                harness, models = "pi", [imp.get("model") or "?"]
        g = res.get("gate") or {}
        outcome = ("passed" if g.get("passed") and not g.get("fallback") and not g.get("stand_in") else
                   "fallback released" if g.get("fallback") else "no checks (stand-in)" if g.get("stand_in") else
                   f"failed {g.get('right')}" if g else "done")
        if st["step"] == "discover":
            outcome = f"{(res.get('discovery') or {}).get('questions')} questions"
        if st["step"] == "mold":
            outcome = f"{(res.get('mold') or {}).get('rules')} rules" + (" (reused)" if (res.get('mold') or {}).get("reused") else "")
        if st["step"] == "write_checks":
            outcome = f"{(res.get('checks') or {}).get('count')} checks"
        if not res:  # run 1's ledger was rebuilt from events: no stage details were kept
            outcome = "not recorded (rebuilt line)"
            if st["step"] == "implement":
                models = [f"{pis[0]['model']} (Pi log)"] if pis else ["see Pi log"]
        mins = st["seconds"] / 60
        total_c += cost
        total_m += mins
        rows.append(f"| {i} | {st['order_id']} | {st['step']} r{st['round']} | {harness} | {', '.join(models) or '—'} | {outcome} | ${cost:.4f} | {mins:.1f} |")
    serve = [c for c in calls if str(c.get("run", "")).startswith(pid + "/")]
    sc = sum(_price(c["provider"], c["model"], int(c.get("tokens_in") or 0), int(c.get("tokens_out") or 0)) for c in serve)
    sm = sorted({f"{c['provider']}:{c['model']}" for c in serve if c.get("ok") in (True, "True")})
    rows.append(f"| — | all deliveries | serve (app decisions, {len(serve)} calls) | app | {', '.join(sm)} | see deliveries/ | ${sc:.4f} | — |")
    total_c += sc
    pi_list = sum(r["cost"] for r in pis)
    head = [f"### {pid}", "",
            f"Sources: `ledger/{pid}.jsonl` (stages, seconds, outcome), `ledger/llm_calls.jsonl` (models and tokens, matched to a stage by time),",
            "`ledger/openrouter_prices.json` (OpenRouter list prices; Gemini and Groq keys were free, $0 billed),",
            f"`ledger/runs/{pid}-pi.log` (Pi's rounds). Pi ran on a free Gemini key: billed $0; at list price its rounds cost ${pi_list:.4f} in total "
            f"({len(pis)} rounds: " + ", ".join(f"{r['seconds']:.0f} s exit {r['exit']} ${r['cost']:.4f}" for r in pis) + ").", "",
            "| # | Order | Stage | Harness | Model | Outcome | Cost (billed) | Minutes |", "|---|---|---|---|---|---|---|---|"]
    return "\n".join(head + rows + [f"| | **All** | | | | | **${total_c:.4f}** | **{total_m:.1f}** |", ""])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true")
    a = ap.parse_args()
    Path("RELEASES.md").write_text(releases(not a.all))
    tables = "\n".join(stage_table(p) for p in ("larkspur-pantry-cb7a18", "larkspur-pantry-897da3") if (Path("ledger") / f"{p}.jsonl").exists())
    Path("results_measured.md").write_text(results(not a.all) + "\n## Each build stage, Larkspur runs\n\n" + tables)
    print("wrote RELEASES.md and results_measured.md (RESULTS.md includes it, plus the routing changes written by hand)")


if __name__ == "__main__":
    main()
