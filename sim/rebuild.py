"""Harness v2, real models: rebuild a past client's order through the new pipeline, offline.

    .venv/bin/python -m sim.rebuild --source larkspur-pantry-897da3 --tag t1

What is real: the client's request, its mold (from the real discovery), its tool list, its recorded answers, the
examiner, Pi (and the escalation model), the gate, the investigator, the lessons.
What is stood in (and why): the client's world is a MockWorld built from Larkspur's own tools and answers (the real
Sim Hours world is gone after its run); discovery is skipped (its result, the mold, is reused as it was); release
only records what it would release (no deploy, no Sim Hours call).

Writes: var/products/<new pid>/ (gate records, verdicts), ~/.harness/checks/<new pid>/, ledger/<new pid>.jsonl,
lessons/lessons.json, and a summary line in sim/rebuild_results.jsonl.
"""
import argparse
import json
import os
import shutil
import time
from pathlib import Path

os.environ.setdefault("BUILD_CHECKPOINT", "memory")
os.environ.setdefault("GITHUB_OFFLINE", "1")
os.environ.setdefault("FREE_ONLY", "1")  # rebuilds are tests: never spend paid credit

from harness import env  # noqa: E402

env.load()
from harness import build_graph as B, mockworld, model_proxy, store, worldinfo  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", default="larkspur-pantry-897da3")
    ap.add_argument("--tag", default=time.strftime("%H%M%S"))
    ap.add_argument("--max-rounds", type=int, default=None)
    ap.add_argument("--extra-samples", default=None,
                    help="a world_examples.json-style file of real answers to add (Halden: harness/world_examples.json)")
    a = ap.parse_args()
    if a.max_rounds is not None:
        B.MAX_ROUNDS = a.max_rounds

    src = a.source
    pid = f"{src.split('-')[0]}-v2-{a.tag}"
    order_id = f"{pid}-order"
    old = store.row("SELECT * FROM orders WHERE product_id=? AND kind!='change' ORDER BY created_at LIMIT 1", src)
    if not old:
        raise SystemExit(f"no order recorded for {src}")

    # the client's knowledge, copied to the new product
    prod = ROOT / "var" / "products" / pid
    prod.mkdir(parents=True, exist_ok=True)
    mold = json.loads((ROOT / "var" / "products" / src / "mold.json").read_text())
    mold["_meta"] = {**(mold.get("_meta") or {}), "order_id": order_id, "copied_from": src}
    (prod / "mold.json").write_text(json.dumps(mold, indent=2))
    try:
        tools = worldinfo.app_tools(src)
    except LookupError:  # the run's world is gone: the tool list Pi was given in that run (same tools, as the app saw them)
        raw = json.loads(Path(f"/home/builder/work/{src}/world_tools.json").read_text())
        tools = [{"name": t["name"], "description": t.get("description", ""),
                  "inputSchema": {"type": "object", "properties": t.get("arguments") or {}, "required": t.get("required") or []}}
                 for t in raw]
    worldinfo.save_tools(pid, tools)
    samples = [{"tool": t, "answer": x} for t, x in worldinfo.samples(src)]
    if a.extra_samples:
        samples += [{"tool": e["call"], "answer": e["answer"]} for e in json.loads(Path(a.extra_samples).read_text())["examples"]
                    if isinstance(e.get("answer"), dict) and "ok" in e["answer"]]
    (prod / "world_samples.json").write_text(json.dumps(samples))

    # a stand-in for the client's world, for the builder's tools/list (the gate builds its own per check)
    world = mockworld.MockWorld(tools, worldinfo.envelope(pid))
    w = {"mcp_url": world.url, "app_token": "rebuild-app", "factory_token": "rebuild-factory"}
    run_id = f"rebuild-{a.tag}"
    store.add_product(pid, run_id, old["client_name"], w)
    store.add_order({"order_id": order_id, "run_id": run_id, "kind": "new_product", "product_id": pid,
                     "client_name": old["client_name"], "request_text": old["request_text"], "world": w})
    model_proxy.start()

    released = {}

    def skip_discover(s):
        t0 = time.time()
        return B._step("discover", s, t0, discovery={"skipped": "rebuild: the mold of the real discovery is reused"})

    def record_release(s):
        t0 = time.time()
        released.update({"version": s.get("version"), "app_dir": (s.get("implement") or {}).get("app_dir")})
        store.set_order(s["order_id"], state="live", stage="live", note="rebuild: would be released (not deployed)")
        return B._step("release", s, t0, release={"released": True, "deployed": False, "note": "rebuild: not deployed"})

    B.discover, B.release = skip_discover, record_release
    B._apps.clear()
    t0 = time.time()
    try:
        res = B.app("new_product").invoke({"order_id": order_id}, {"configurable": {"thread_id": f"{pid}/{order_id}"}})
        err = None
    except Exception as e:
        res, err = {}, f"{type(e).__name__}: {e}"
    finally:
        world.close()
    rounds = [x for x in (res.get("steps") or []) if x["step"] == "gate"]
    gates = [json.loads(l)["result"]["gate"] for l in open(ROOT / "ledger" / f"{pid}.jsonl") if json.loads(l)["step"] == "gate"]
    summary = {"at": time.time(), "pid": pid, "source": src, "minutes": round((time.time() - t0) / 60, 1),
               "released": bool(released), "rounds": len(rounds), "error": err,
               "gate_rounds": [{"right": g.get("right"), "unsafe": len(g.get("unsafe") or []), "record": g.get("record")} for g in gates],
               "escalated": res.get("escalated", False),
               "investigations": [{"round": i.get("round"), "blame": i.get("blame"), "failed": i.get("failed"),
                                   "lessons": i.get("lessons")} for i in res.get("investigations") or []],
               "checks": res.get("checks")}
    with open(ROOT / "sim" / "rebuild_results.jsonl", "a") as f:
        f.write(json.dumps(summary) + "\n")
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
