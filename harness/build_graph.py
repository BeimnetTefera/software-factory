"""The build graphs (Day 5 decisions D2 + D3). LangGraph runs the BUILD, never the customer tickets.

    new order:    start -> discover -> mold -+-> write_checks -+-> gate -> release
                                             +-> implement ----+
    change order: start -> understand_change -+-> write_checks -+-> gate -> release
                                              +-> implement ----+
                  gate fails -> feedback -> implement -> gate (at most MAX_ROUNDS; the checks are not rewritten)

Parallel branches (20 Dec): the examiner (write_checks) and the builder (implement) both read only the mold and
never see each other's work, so LangGraph runs them in the same step, at the same time. The gate starts once
both have finished. `steps` has a reducer (operator.add) because both branches add their own line in that step.

A checkpoint is saved after every step, in var/graph.db, one thread per order id. If the harness dies, the next
start resumes each unfinished order at the step that was running (resume_all), so finished steps are not paid
for again: discovery's questions (60 per order in the world), model calls (Groq: 100 a day), the change's reading.

The save happens AFTER a step. A step that crashes halfway runs again from its own start, so every step checks
what it already did before doing it (discovery reloads its asked questions, the mold is reused if this order
wrote it, a healthy version is not started twice, Sim Hours is told once).

Not built yet (stand-ins, marked "stand_in" in the state so nobody mistakes them for the real thing):
    write_checks, gate, feedback  -> D5 (examiner)
    implement                     -> D4 + D6 (Pi writes the code); today it picks the hand-written refund app
    repo, issues, ledger, budget  -> D7, D8
Secrets (app_token, keys) are never put in the state: the checkpoint file is plain data on disk.
"""
import json
import operator
import os
import sqlite3
import subprocess
import threading
import time
from pathlib import Path
from typing import Annotated, Optional, TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph

from . import deploy, store, worldinfo

DB = Path("var/graph.db")
MAX_ROUNDS = int(os.environ.get("BUILD_MAX_ROUNDS", "3"))  # Day 6: 2 on the paid key (one shift of 6 Pi rounds cost ~$1)
# v2: after MAX_ROUNDS rounds on Pi's usual model, ESCALATE_ROUNDS more on a stronger model (same workspace, the mold,
# Pi's own code and the investigator's diagnosis; never the hidden checks). If those fail too, the order FAILS:
# nothing unchecked is released (Week 2 released the hand-written app ungated and recorded "passed").
ESCALATE_ROUNDS = int(os.environ.get("BUILD_ESCALATE_ROUNDS", "2"))
GATE_MIN_CHECKS = int(os.environ.get("GATE_MIN_CHECKS", "5"))
ESCALATE_MODEL = os.environ.get("PI_ESCALATE_MODEL") or (
    # FREE_ONLY=1: the free key's strongest model (gemini-3-flash, 20 requests/day) instead of paid Gemini Pro
    "google/gemini-3-flash-preview" if os.environ.get("FREE_ONLY") == "1" else "openrouter/google/gemini-3.1-pro-preview")


class Build(TypedDict, total=False):
    order_id: str
    product_id: str
    kind: str                # "new_product" | "change"
    version: str             # chosen once, in start
    old: Optional[str]       # the live version when a change began
    discovery: dict
    mold: dict
    change: dict
    checks: dict
    implement: dict          # app_dir + notes, never the app's env (it holds the app_token)
    gate: dict
    round: int
    feedback: list
    investigations: list     # v2: per failed round, the investigator's verdicts and what was done with them
    escalated: bool
    release: dict
    steps: Annotated[list, operator.add]  # [{"step", "round", "seconds", "at"}]: each step adds its own line (D8);
                                          # a reducer, because write_checks and implement run in the same step


KILL = Path("var/KILL")
_ledger_lock = threading.Lock()  # write_checks and implement append to the same ledger file at the same time
MAX_MINUTES = float(os.environ.get("BUILD_MAX_MINUTES", "75"))


def _budget(name, s):
    """D8: the kill switch (a file var/KILL stops every build at its next step; the live version keeps serving)
    and a time budget per order."""
    if KILL.exists():
        raise RuntimeError(f"kill switch (var/KILL) is on: stopped before {name}")
    first = (s.get("steps") or [{}])[0].get("at")
    if first and time.time() - first > MAX_MINUTES * 60:
        raise RuntimeError(f"build budget of {MAX_MINUTES:g} min used up before {name}")


def _step(name, s, t0, **out):
    """Every step returns its own result plus one line in `steps`, so the saved state shows what ran when.
    The same line goes to ledger/<product>.jsonl (D8: every stage run for every product, graded Saturday)."""
    line = {"step": name, "round": s.get("round", 0), "seconds": round(time.time() - t0, 2), "at": time.time()}
    store.event(f"build.{name}", s.get("product_id"), order_id=s.get("order_id"), **{k: v for k, v in line.items() if k != "step"})
    pid = out.get("product_id") or s.get("product_id")
    if pid:
        Path("ledger").mkdir(exist_ok=True)
        detail = {k: v for k, v in out.items() if k not in ("steps",)}
        with _ledger_lock, open(Path("ledger") / f"{pid}.jsonl", "a") as f:
            f.write(json.dumps({"order_id": s.get("order_id"), "version": out.get("version") or s.get("version"), **line,
                                "result": detail}, default=str) + "\n")
    return {**out, "steps": [line]}  # the reducer appends it to the saved list


def _client(s):
    """Who the lessons belong to: the client's name (the same business across runs and orders)."""
    return (_order(s) or {}).get("client_name") or s.get("product_id")


def _order(s):
    return store.get_order(s["order_id"])


def _told(kind, order_id, product_id):
    """True if Sim Hours was already told (mark_build_complete / report_change_live) for this order.
    Larkspur run 2: keyed by order id alone, run 1's "told" (same order id "larkspur-order-1") counted, so run 2's
    v1 went live and Sim Hours was never told: no tickets for 40 minutes. The product id is new every run."""
    return bool(store.row("SELECT 1 FROM events WHERE kind=? AND product_id=? AND json_extract(data, '$.order_id')=?",
                          f"{kind}.done", product_id, order_id))


# ------------------------------------------------------------------ steps
def start(s):
    """Pick the version number once. Safe to repeat: no version row exists until release starts the app."""
    from .orders import _next_version
    t0 = time.time()
    if s.get("version"):
        return {}
    o = _order(s)
    pid = o["product_id"]
    if o["kind"] == "change":
        p = store.get_product(pid)
        if not p:
            raise RuntimeError("the product's first build failed before it was registered; nothing to change")
        old = p["live_version"]
    else:
        store.add_product(pid, o["run_id"], o["client_name"], store.unj(o["world"]))  # INSERT OR IGNORE
        old = None
    return _step("start", s, t0, product_id=pid, kind=o["kind"], version=f"v{_next_version(pid)}", old=old, round=0)


def discover(s):
    """Ask the client's people. Resumes from conversations/<pid>/<order>.jsonl, so a rerun never re-asks."""
    from .discovery import Discovery
    t0 = time.time()
    o = _order(s)
    world = store.unj(o["world"]) or {}
    if not str(world.get("mcp_url", "")).startswith("http"):
        return _step("discover", s, t0, discovery={"skipped": "no real world address"})
    store.set_order(s["order_id"], state="building", stage="analyse", note="asking the client's people")
    try:
        out = Discovery({**o, "world": world}).gather()
    except Exception as err:  # as before: a failed discovery never blocks the build (the app falls back to safe defaults)
        store.event("discovery.failed", s["product_id"], order_id=s["order_id"], error=str(err)[:500])
        out = {"failed": str(err)[:300]}
    return _step("discover", s, t0, discovery=out)


def mold(s):
    """Answers -> mold.json. Reused if this order already wrote it (a rerun costs no model call)."""
    from .discovery import Discovery
    t0 = time.time()
    path = Path("var/products") / s["product_id"] / "mold.json"
    if path.exists():
        m = json.loads(path.read_text())
        if (m.get("_meta") or {}).get("order_id") == s["order_id"]:
            return _step("mold", s, t0, mold={"path": str(path), "rules": len(m.get("rules", [])), "reused": True})
    d = s.get("discovery") or {}
    if d.get("skipped") or d.get("failed"):
        return _step("mold", s, t0, mold={"skipped": "no discovery"})
    o = _order(s)
    store.set_order(s["order_id"], state="building", stage="analyse", note="writing the mold")
    try:
        disc = Discovery({**o, "world": store.unj(o["world"]) or {}}).resume()
        m = disc.write_mold()
        return _step("mold", s, t0, mold={"path": str(path), "rules": len(m.get("rules", []))})
    except Exception as err:
        store.event("mold.failed", s["product_id"], order_id=s["order_id"], error=str(err)[:500])
        return _step("mold", s, t0, mold={"failed": str(err)[:300]})


def understand_change(s):
    """Change text -> rules (mold v2 = mold v1 + changes.json). Reused if this order's reading is already saved."""
    from . import change
    t0 = time.time()
    got = next((c for c in change.changes(s["product_id"]) if c["order_id"] == s["order_id"]), None)
    o = _order(s)
    if got is None:
        change.log(s["product_id"], s["order_id"], "received", text=(o.get("request_text") or "")[:300], live=s.get("old"))
        store.set_order(s["order_id"], state="building", stage="analyse", note="reading the change order")
        got = change.understand(o)
        change.log(s["product_id"], s["order_id"], "understood", summary=got.get("summary"), rules=len(got["rules"]),
                   approval_limit=got.get("approval_limit"), how=got["how"], unclear=got.get("unclear"))
        reused = False
    else:
        reused = True
    return _step("understand_change", s, t0, change={"rules": len(got["rules"]), "approval_limit": got.get("approval_limit"),
                                                     "how": got.get("how"), "reused": reused})


def write_checks(s):
    """D5: model C (another family than Pi's Gemini) writes hidden checks per rule; saved where Pi can't read."""
    from . import gate as G
    t0 = time.time()
    _budget("write_checks", s)
    if not _real_world(s):
        return _step("write_checks", s, t0, checks={"stand_in": True, "note": "no real world: no checks"})
    store.set_order(s["order_id"], state="building", stage="evaluate", note="the examiner is writing hidden checks")
    try:
        from . import lessons as L
        les = L.load_for("examiner", f"{s['product_id']}/{s['order_id']}", _client(s))
        for attempt in range(3):  # v2: one failed model reply must not end the order with zero checks (rebuild t4)
            try:
                saved = G.write_checks(s["product_id"], s["order_id"], _order(s).get("run_id", ""), order=_order(s),
                                       lessons=L.as_text(les))
                break
            except Exception:
                if attempt == 2:
                    raise
                time.sleep(5 * (attempt + 1))
        return _step("write_checks", s, t0, checks={"count": len(saved["checks"]), "model": saved.get("model"),
                                                    "rejected": len(saved.get("rejected") or []), "rewrite": saved.get("rewrite"),
                                                    "lessons": [l["id"] for l in les],
                                                    "rules": sorted({str(c.get("rule_id")) for c in saved["checks"]})})
    except Exception as err:
        return _step("write_checks", s, t0, checks={"failed": str(err)[:300], "count": 0})


def _real_world(s):
    w = store.unj(_order(s)["world"]) or store.unj((store.get_product(s["product_id"]) or {}).get("world")) or {}
    return w if str(w.get("mcp_url", "")).startswith("http") and w.get("app_token") else None


def _app_env(pid, ws):
    """What a Pi-written app gets (deploy.start adds PORT, DATA_DIR, ...). No PYTHONPATH: it can't import the harness."""
    from . import change, model_proxy
    p = store.get_product(pid)
    w = store.unj(p["world"]) or {}
    from . import worldinfo
    return {"WORLD_PAYLOAD_PATH": json.dumps(worldinfo.envelope(pid)["path"]),
            "WORLD_URL": w.get("mcp_url", ""), "APP_TOKEN": w.get("app_token", ""), "MOLD_PATH": str(Path(ws) / "mold.json"),
            "MODEL_PROXY_URL": f"http://127.0.0.1:{model_proxy.PORT}/chat", **change.app_env(pid)}


def implement(s):
    """D4 + D6: Pi writes the whole app from the mold, as user `builder`, in /home/builder/work/<product>.
    The harness opens one issue per rule on the bot's GitHub repo and commits Pi's work naming them."""
    from . import github, pi_builder
    from .mcp_client import Client
    t0 = time.time()
    _budget("implement", s)
    pid, o = s["product_id"], _order(s)
    w = _real_world(s)
    if not w:
        # no real world (local tests without a world): the hand-written app stands in, and says so
        from .orders import _app_for
        app_dir, _env, notes = _app_for(pid)
        return _step("implement", s, t0, implement={"stand_in": True, "app_dir": str(app_dir), "notes": notes})
    if os.environ.get("BUILDER") == "handwritten":
        # v2: the hand-written app is a builder like any other: it goes through the gate (Week 2: it skipped it)
        from .orders import _app_for
        app_dir, _env, notes = _app_for(pid)
        return _step("implement", s, t0, implement={"stand_in": False, "handwritten": True, "app_dir": str(app_dir),
                                                    "notes": notes, "model": "hand-written"})
    store.set_order(s["order_id"], state="building", stage="implement", note=f"Pi is writing the app (round {s.get('round', 0)})")
    from . import lessons as L, worldinfo
    raw = Client(w["mcp_url"], w["app_token"], name=f"builder-{pid}").tools()
    worldinfo.save_tools(pid, raw)  # the gate's stand-in world is built from exactly these
    tools = [{"name": t["name"], "description": t.get("description", "")[:400],
              "arguments": t.get("inputSchema", {}).get("properties", {}), "required": t.get("inputSchema", {}).get("required", [])}
             for t in raw]
    les = L.load_for("builder", f"{pid}/{s['order_id']}", _client(s))
    escalate = s.get("round", 0) >= MAX_ROUNDS
    ws = pi_builder.prepare(pid, o, tools, feedback=(s.get("feedback") or [])[-1:] and s["feedback"][-1].get("lines"),
                            lessons=L.as_text(les))
    repo = github.ensure_repo(pid, f"{o.get('client_name')}: app built by the delivery harness (run {o.get('run_id')})")
    prod = Path("var/products") / pid
    mold = json.loads((prod / "mold.json").read_text()) if (prod / "mold.json").exists() else {"rules": []}
    issues = [github.ensure_issue(pid, f"{r.get('id')}: {str(r.get('rule'))[:180]}",
                                  f"From the mold (source: {r.get('source')}). {r.get('checked') or ''}")
              for r in mold.get("rules", []) if r.get("id")]
    if s["kind"] == "change":
        ch = next((c for c in json.loads((prod / "changes.json").read_text()) if c["order_id"] == s["order_id"]), {})
        issues.append(github.ensure_issue(pid, f"Change {s['order_id']}: {str(ch.get('summary') or ch.get('text'))[:160]}",
                                          str(ch.get("text") or "")))
    log = Path("var/logs") / f"{pid}-pi.log"
    try:
        model, secs, trace = pi_builder.run_pi(pid, log, {"order": s["order_id"], "version": s["version"], "round": s.get("round", 0)},
                                               models=[ESCALATE_MODEL] + (["google/gemini-3.1-flash-lite-preview"] if os.environ.get("FREE_ONLY") == "1" else []) if escalate else None)
        problem = pi_builder.smoke(pid)
    except pi_builder.ProviderDown as err:
        # v2: the provider failed, not the builder: no round is used up and no gate verdict is faked. The step stops;
        # the checkpoint keeps the build, and the next start (resume_all) picks it up at this step.
        store.event("build.provider_down", pid, order_id=s["order_id"], error=str(err)[:300])
        raise RuntimeError(f"builder model unavailable, build paused at implement (resumable): {str(err)[:200]}")
    except pi_builder.BuildError as err:  # Day 6: Pi out of quota is a failed ROUND (-> feedback / fallback), not a failed order
        model, secs, trace, problem = None, None, None, f"Pi could not finish: {str(err)[:300]}"
        if not (ws / "app" / "__main__.py").exists():
            return _step("implement", s, t0, implement={"stand_in": False, "app_dir": str(ws), "model": None, "commit": None,
                                                        "repo": repo.get("html_url"), "issues": issues, "smoke": problem})
    refs = " ".join(f"#{n}" for n in issues)
    sha = pi_builder.commit(pid, f"{s['version']} round {s.get('round', 0)}: app written by Pi ({model}) from the mold\n\n"
                                 f"Implements {refs}\nRun {o.get('run_id')}, order {s['order_id']}.")
    return _step("implement", s, t0, implement={"stand_in": False, "app_dir": str(ws), "model": model, "pi_seconds": secs,
                                                "commit": sha, "repo": repo.get("html_url"), "issues": issues, "smoke": problem,
                                                "trace": trace, "lessons": [l["id"] for l in les]},
                 escalated=bool(escalate) or s.get("escalated", False))


def gate(s):
    """Run the hidden checks against the built app in the client's own stand-in world (harness v2: never forced to
    pass; a stand-in app with no world is the only thing released without checks, and it says so)."""
    from . import gate as G
    t0 = time.time()
    _budget("gate", s)
    imp = s.get("implement") or {}
    if imp.get("stand_in"):
        return _step("gate", s, t0, gate={"stand_in": True, "passed": True, "note": "no real world: stand-in app, no checks run"})
    store.set_order(s["order_id"], state="building", stage="evaluate", note=f"gate: running hidden checks (round {s.get('round', 0)})")
    saved_path = G.CHECKS / s["product_id"] / f"{s['order_id']}.json"
    if imp.get("smoke"):
        res = {"passed": False, "results": [], "feedback": [f"the code does not run: {imp['smoke']}"]}
    elif not saved_path.exists() or not worldinfo.read_json(saved_path).get("checks"):
        res = {"passed": False, "results": [], "feedback": [], "note": "the examiner wrote no usable checks: nothing can be released"}
    else:
        res = G.run_checks(s["product_id"], imp["app_dir"], worldinfo.read_json(saved_path),
                           _app_env(s["product_id"], imp["app_dir"]), round_no=s.get("round", 0), order_id=s["order_id"])
        # v2: too few checks prove too little (Larkspur t9 was judged on 3 after 6 were lost). The app is still judged,
        # so the builder gets feedback, but a pass on thin evidence is not a release.
        n = len(res.get("results") or [])
        if res.get("passed") and n < GATE_MIN_CHECKS:
            res["passed"] = False
            res["note"] = f"passed {res.get('right')} but only {n} checks (minimum {GATE_MIN_CHECKS}): not enough to release"
    res["round"] = s.get("round", 0)
    return _step("gate", s, t0, gate=res)


def after_gate(s):
    g = s.get("gate") or {}
    if g.get("passed"):
        return "release"
    if not g.get("record"):  # nothing ran (no checks, or the code does not parse): no evidence to investigate
        return "feedback" if g.get("feedback") and _rounds_left(s) else "give_up"
    return "investigate"


def _rounds_left(s):
    return s.get("round", 0) + 1 < MAX_ROUNDS + ESCALATE_ROUNDS


def investigate(s):
    """v2: decide who was wrong for each failed check, and send each fix where it belongs (investigator.py)."""
    from . import investigator as I, lessons as L
    t0 = time.time()
    _budget("investigate", s)
    pid, oid = s["product_id"], s["order_id"]
    g = s.get("gate") or {}
    store.set_order(oid, state="building", stage="evaluate", note=f"investigating failed checks (round {s.get('round', 0)})")
    out = {"round": s.get("round", 0), "right": g.get("right")}
    try:
        res = I.investigate(pid, (s.get("implement") or {}).get("app_dir"), g["record"], _order(s).get("run_id", ""))
        n_checks = len(g.get("results") or [])
        routed = I.route(res["verdicts"], n_checks)
        out.update({"verdicts": res["verdicts"], "model": res.get("model"),
                    "blame": {k: [v["check_id"] for v in routed[k]] for k in ("builder", "check", "mold", "world")},
                    "not_set_aside": routed["not_set_aside"]})
        if routed["check"]:
            out["checks_fixed"] = I.fix_checks(pid, oid, routed["check"], _order(s).get("run_id", ""))
        if routed["mold"]:
            out["asked"] = I.ask_about_rules(pid, {**_order(s), "world": store.unj(_order(s)["world"]) or {}},
                                             routed["mold"], _order(s).get("run_id", ""))
            changed_rules = set((out["asked"] or {}).get("rules_changed") or [])
            settled = [v for v in routed["mold"] if (v.get("rule_id") or I._rule_of(pid, oid, v["check_id"])) in changed_rules]
            if settled:  # the rule changed: the check must follow the new rule
                out["checks_fixed_after_rule"] = I.fix_checks(pid, oid, [{**v, "fix": "the rule was updated by the client: test the new rule"} for v in settled])
            rest = [v["check_id"] for v in routed["mold"] if v not in settled]
            if rest:
                out["set_aside"] = I.set_aside(pid, oid, rest, "rule unclear and the client's person could not settle it")
        if routed["world"]:
            out["set_aside_world"] = I.set_aside(pid, oid, [v["check_id"] for v in routed["world"]], "stand-in world error (ours)")
        out["lessons"] = L.learn(res["verdicts"], f"{pid}/{oid}", _client(s))
        out["builder_lines"] = I.builder_lines(routed)
    except Exception as err:  # no investigator answer: the builder gets the judge's plain symptoms, as before
        out["failed"] = str(err)[:300]
        out["builder_lines"] = g.get("feedback") or []
    return _step("investigate", s, t0, investigations=(s.get("investigations") or []) + [out])


def after_investigate(s):
    if not _rounds_left(s):
        return "give_up"
    return "feedback"


def feedback(s):
    """The builder's feedback: the investigator's notes (cause + fix, no check values) and the judge's symptoms."""
    t0 = time.time()
    inv = (s.get("investigations") or [{}])[-1] if (s.get("investigations") or [{}])[-1].get("round") == s.get("round", 0) else {}
    lines = list(dict.fromkeys((inv.get("builder_lines") or []) + ((s.get("gate") or {}).get("feedback") or []))) or ["some checks failed"]
    fb = (s.get("feedback") or []) + [{"round": s.get("round", 0), "lines": lines}]
    return _step("feedback", s, t0, feedback=fb, round=s.get("round", 0) + 1)


def give_up(s):
    """v2: no round left. Nothing is released; the order fails with its reasons (gate records + verdicts)."""
    from . import lessons as L
    t0 = time.time()
    g = s.get("gate") or {}
    L.settle(f"{s['product_id']}/{s['order_id']}")
    note = f"not released: the gate failed after {s.get('round', 0) + 1} round(s) (last {g.get('right', '?')}, unsafe {len(g.get('unsafe') or [])})"
    store.set_order(s["order_id"], state="failed", stage="evaluate", note=note)
    return _step("give_up", s, t0, release={"released": False, "note": note})


def release(s):
    """Start the version beside the live one, switch, tell Sim Hours. Each part checks first, so a rerun after a
    crash does not start a second copy or tell Sim Hours twice."""
    from . import change
    from .orders import _app_for, _drain, tell_world
    t0 = time.time()
    _budget("release", s)
    o, pid, version, old = _order(s), s["product_id"], s["version"], s.get("old")
    is_change = s["kind"] == "change"
    imp = s.get("implement") or {}
    repo_url = commit_sha = None
    if imp.get("stand_in"):
        app_dir, env, notes = _app_for(pid)  # env (with the app_token) is built here, never saved in the state
        if imp.get("fallback_from"):  # Day 6: Pi's attempts still go to the product repo, marked as NOT live
            from . import github, pi_builder
            try:
                ws = pi_builder.workspace(pid)
                pi_builder.commit(pid, f"{version}: Pi's last attempt, NOT released (failed the gate {MAX_ROUNDS} times); "
                                       f"{version} runs the hand-written fallback app\n\nRun {o.get('run_id')}, order {s['order_id']}.")
                commit_sha, repo_url = github.push(ws, pid), imp.get("repo")
                notes += f"; Pi's unreleased attempt pushed as {commit_sha[:10]}"
            except Exception as err:
                notes += f"; Pi's attempt not pushed ({str(err)[:120]})"
    else:
        from . import github, pi_builder
        ws = Path(imp["app_dir"])
        app_dir = Path("var/products") / pid / "releases" / version  # frozen copy: Pi may edit the workspace for v2
        if not (app_dir / "app" / "__main__.py").exists():
            app_dir.mkdir(parents=True, exist_ok=True)
            arch = subprocess.run(["git", "-c", "safe.directory=*", "-C", str(ws), "archive", imp["commit"]], capture_output=True, timeout=60)
            subprocess.run(["tar", "-x", "-C", str(app_dir)], input=arch.stdout, check=True, timeout=60)
        commit_sha = github.push(ws, pid)
        repo_url = imp.get("repo")
        env, notes = _app_env(pid, app_dir.resolve()), f"app written by Pi ({imp.get('model')}), gate {(s.get('gate') or {}).get('right', '?')}"
        app_dir = app_dir.resolve()
    store.set_order(s["order_id"], state="deploying", stage="deploy", note=f"starting {version} beside the live one")
    v = store.row("SELECT * FROM versions WHERE product_id=? AND version=?", pid, version)
    if not (v and v["state"] in ("healthy", "live") and deploy.health(v["port"])):
        deploy.start(pid, version, app_dir, extra_env=env)
    if is_change:
        change.log(pid, s["order_id"], "healthy", version=version, beside=old)
    if store.get_product(pid)["live_version"] != version:
        deploy.switch(pid, version)  # refuses unless healthy right now
        if is_change:
            change.log(pid, s["order_id"], "switched", frm=old, to=version)
    rel = {"product_id": pid, "version": version, "repo_url": repo_url, "commit_sha": commit_sha, "notes": notes}
    from . import lessons as L
    L.settle(f"{pid}/{s['order_id']}")
    store.set_order(s["order_id"], state="live", stage="live", note=f"{version} is live", release=rel)
    store.event("order.live", pid, order_id=s["order_id"], version=version)
    if is_change:
        if not _told("report_change_live", s["order_id"], pid):
            out = tell_world(o, ("report_change_live", "change_live", "report_change"), rel)
            change.log(pid, s["order_id"], "reported_live" if out is not None else "report_not_sent", version=version)
        if old and old != version:
            threading.Thread(target=_drain, args=(pid, s["order_id"], old), daemon=True).start()
    elif not _told("mark_build_complete", s["order_id"], pid):
        tell_world(o, ("mark_build_complete", "build_complete", "mark_complete"), rel)
    return _step("release", s, t0, release=rel)


# ------------------------------------------------------------------ graphs
def _graph(first):
    g = StateGraph(Build)
    for name, fn in [("start", start), (first, discover if first == "discover" else understand_change),
                     ("write_checks", write_checks), ("implement", implement), ("gate", gate),
                     ("investigate", investigate), ("feedback", feedback), ("give_up", give_up), ("release", release)]:
        g.add_node(name, fn)
    if first == "discover":
        g.add_node("mold", mold)
    g.add_edge(START, "start")
    g.add_edge("start", first)
    if first == "discover":
        g.add_edge("discover", "mold")
        fork = "mold"
    else:
        fork = first
    # Parallelization: examiner and builder both start from the mold, at the same time, blind to each other.
    g.add_edge(fork, "write_checks")
    g.add_edge(fork, "implement")
    # Both finish in the same LangGraph step, so the gate runs once, after both. In later rounds only implement
    # runs again (feedback -> implement -> gate): the hidden checks stay the same.
    g.add_edge("write_checks", "gate")
    g.add_edge("implement", "gate")
    g.add_conditional_edges("gate", after_gate, ["release", "investigate", "feedback", "give_up"])
    g.add_conditional_edges("investigate", after_investigate, ["feedback", "give_up"])
    g.add_edge("feedback", "implement")
    g.add_edge("release", END)
    g.add_edge("give_up", END)
    return g


_saver, _apps, _guard = None, {}, threading.Lock()


def saver():
    """var/graph.db (survives a crash). BUILD_CHECKPOINT=memory keeps it in memory: for quick tests only,
    because a crash then loses every save."""
    global _saver
    with _guard:
        if _saver is None:
            if os.environ.get("BUILD_CHECKPOINT") == "memory":
                _saver = InMemorySaver()
            else:
                DB.parent.mkdir(parents=True, exist_ok=True)
                _saver = SqliteSaver(sqlite3.connect(str(DB), check_same_thread=False))
        return _saver


def app(kind):
    """The compiled graph for this kind of order (built once, shared by all orders; each order is its own thread)."""
    first = "understand_change" if kind == "change" else "discover"
    with _guard:
        if first not in _apps:
            _apps[first] = None
    if _apps[first] is None:
        _apps[first] = _graph(first).compile(checkpointer=saver())
    return _apps[first]


def _thread(o):
    """Larkspur run 2: Sim Hours reuses order ids across runs ("larkspur-order-1" every time). Keyed by the order id
    alone, run 2's order found run 1's FINISHED checkpoint, returned it and built nothing (queued for 14 min).
    The product id is new for every run, so product + order is unique."""
    return f"{o['product_id']}/{o['order_id']}"


def run(order_id):
    """Run (or resume) one order's build graph. Raises if a step fails; the caller marks the order failed."""
    o = store.get_order(order_id)
    graph = app(o["kind"])
    cfg = {"configurable": {"thread_id": _thread(o)}}
    snap = graph.get_state(cfg)
    if snap.next:  # a save exists and the graph had not finished: resume at the step that was running
        store.event("build.resumed", o["product_id"], order_id=order_id, at=list(snap.next))
        result = graph.invoke(None, cfg)
    elif snap.values:  # already finished
        result = snap.values
    else:
        result = graph.invoke({"order_id": order_id}, cfg)
    if not (result.get("gate") or {}).get("passed"):
        raise RuntimeError((result.get("release") or {}).get("note") or f"gate failed after {result.get('round', 0)} round(s): not released")
    return result


RESUME_MAX_AGE_S = float(os.environ.get("RESUME_MAX_AGE_H", "6")) * 3600


def resume_all():
    """At harness start: every order whose build graph was cut off carries on where it stopped.
    Only orders WITH an unfinished checkpoint, and only recent ones. Day 5, first try: without these two filters the
    restart rebuilt three old test orders from Dec 15-16 and one of them tried mark_build_complete on a real Sim Hours
    world whose run had ended (it failed; nothing changed). An old run's order must never be resumed."""
    from .orders import _build
    n = 0
    for r in store.rows("SELECT order_id, product_id, kind, created_at FROM orders WHERE state IN ('queued','building','deploying')"):
        if time.time() - (r["created_at"] or 0) > RESUME_MAX_AGE_S:
            continue
        snap = app(r["kind"]).get_state({"configurable": {"thread_id": _thread(r)}})
        if snap.values and not snap.next:
            continue  # already finished
        # unfinished, or accepted but never reached the graph (a recent order must not sit in "queued" forever)
        store.event("build.resume_on_start", None, order_id=r["order_id"])
        threading.Thread(target=_build, args=(r["order_id"],), daemon=True).start()
        n += 1
    return n
