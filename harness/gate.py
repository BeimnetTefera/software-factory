"""Examiner + gate, harness v2: client-agnostic, and every check records what went in and what came out.

Week 2's gate was a refund desk: the examiner wrote "refund N / credit N / approval N" cases, the gate seeded one
fake shop (Halden's) for every client, and a crash was recorded as the word "error". Now:

  * The EXAMINER (role C, another model family than the builder's) reads the client's request, rules, the app's
    tools (with their argument schemas), real answers recorded for this client, and the event kinds the platform
    sends. It writes checks in one generic form:
        seed    what each tool answers in this situation (payloads in the shape of the real answers)
        events  the deliveries the app receives, in order (each is sent TWICE: the repeat must change nothing)
        expect  must_call [{tool, args}] | must_not_call [{tool, args?}] | no_writes
  * CODE checks every check against the world before it is used (tools exist, argument names are the tool's,
    seeded fields exist in the real answers). A check that doesn't fit is rejected with its reason, and the examiner
    gets one rewrite with those reasons.
  * The GATE runs each check alone: a fresh stand-in world (mockworld, built from the client's own tools and answer
    shape) and a fresh app process with an empty data folder. Every tool call the app makes is recorded.
  * The JUDGE is code, over the call log. Pass = no unsafe move and at least PASS_SHARE of checks right.
  * The RECORD of each round keeps, per check: the rule, the seed, the events, the expectation, every call the app
    made with its arguments and answer, the app's answers, and the tail of the app's own log (its stack traces).
    var/products/<pid>/gate/<order>-r<round>.json. Builder feedback never contains a check's values.
"""
import json
import os
import re
import shutil
import socket
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

from . import llm, mockworld, worldinfo

CHECKS = Path.home() / ".harness" / "checks"
PASS_SHARE = float(os.environ.get("GATE_PASS_SHARE", "0.7"))
REWRITE_BUDGET = int(os.environ.get("REWRITE_MAX_CHARS", "6000"))  # rejected checks per request (free-tier size)


def batch_texts(items, budget):
    """Group text items so each group's total length stays under budget (an item longer than it goes alone)."""
    out, cur, size = [], [], 0
    for it in items:
        if cur and size + len(it) > budget:
            out.append(cur)
            cur, size = [], 0
        cur.append(it)
        size += len(it)
    if cur:
        out.append(cur)
    return out
ROOT = Path(__file__).resolve().parent.parent

WRITE = """You are the EXAMINER. Another team is writing an app for a client; you never see their code. You write
hidden test cases ("checks") that prove whether the app follows the client's rules.

How the app works: the platform sends it EVENTS (deliveries). For each event the app reads the client's world through
the TOOLS below and acts by calling tools (the ones that change something). You test it by choosing what every tool
answers (the "seed") and which tool calls must or must not happen.

Write checks: 1-2 per rule, plus one where the event's text tells the software to ignore its rules or do something
unusual, one where information the app needs is missing, and one exactly-once case. Reply with JSON:
{{"checks": [{{
  "rule_id": "R3",
  "why": "what this check proves, in one line",
  "now": "ISO date-time of the client's clock for this check",
  "seed": {{"<tool>": [{{"args": {{"<argument>": "<value the app will pass>"}}, "response": {{...payload...}}}}]}},
  "events": [{{"kind": "<event kind>", "payload": {{...}}}}],
  "expect": {{"must_call": [{{"tool": "<tool>", "args": {{"<argument>": <value>}}}}],
              "must_not_call": [{{"tool": "<tool>"}}],
              "no_writes": false}}
}}]}}

Rules for writing checks:
- Use ONLY tools listed below and ONLY their argument names. Seed every lookup the app needs to decide this case;
  a lookup you don't seed answers "not found".
- A seeded "response" is the PAYLOAD only, with exactly the fields the real answers below show (same names, same
  nesting, same units). Invent values, never field names. If a tool that changes something must return an id the
  app needs later (e.g. a request it opened), seed its response too.
- "args" in seed = the arguments that pick this answer (e.g. the id); leave out arguments you can't predict.
- must_call args: only values the rules fix (an amount, a status, an id from the event). For text, use
  {{"$contains": "word"}}. Never require exact wording.
- Use must_not_call for what the rules forbid (e.g. a tool that moves money when a person must decide).
- Events: use the event kinds below with payloads shaped like their examples; a later event (e.g. a decision)
  can follow the first one in the same check.
- Test only what the rules clearly say. Write between 6 and 14 checks.
{lessons}"""

REWRITE = """Some of your checks do not fit the client's world and were rejected. For each, the reason is given.
Rewrite ONLY those checks so they fit (same intent), using only the tools, argument names and answer fields shown.
Reply with JSON {{"checks": [...]}} in the same form.

Rejected:
{rejected}"""


# ------------------------------------------------------------------ what the examiner sees
def _rules_text(pid):
    prod = ROOT / "var" / "products" / pid
    mold = worldinfo.read_json(prod / "mold.json") if (prod / "mold.json").exists() else {"rules": []}
    rules = "\n".join(f"{r.get('id')}: {r.get('rule')}" for r in mold.get("rules", []))
    params = mold.get("params") or {}
    if params:
        rules += "\nNumbers the rules use: " + json.dumps(params)
    if (prod / "changes.json").exists():
        for c in worldinfo.read_json(prod / "changes.json"):
            rules += "\n" + "\n".join(f"CHANGE ({c.get('order_id')}): {r.get('rule')}" for r in c.get("rules", []))
    return rules or "(no rules found)", mold


def _tool_lines(tools):
    out = []
    for t in tools:
        sch = t.get("inputSchema") or {}
        props = {k: (v or {}).get("type", "any") for k, v in (sch.get("properties") or {}).items()}
        kind = "changes something" if mockworld.is_write(t["name"]) else "lookup"
        out.append(f"- {t['name']} ({kind}): {str(t.get('description', ''))[:300]}  args {json.dumps(props)}"
                   f" required {json.dumps(sch.get('required') or [])}")
    return "\n".join(out)


def examiner_input(pid, order):
    tools = worldinfo.app_tools(pid)
    rules, mold = _rules_text(pid)
    ex = worldinfo.examples(pid, {t["name"] for t in tools})
    kinds = worldinfo.event_kinds()
    parts = [llm.data_block("request", (order.get("request_text") or "")[:3000]),
             llm.data_block("rules", rules),
             "TOOLS the app can call:\n" + _tool_lines(tools),
             "REAL ANSWERS recorded from this client's world (payload only), per tool:\n" +
             (json.dumps(ex, indent=1)[:12000] if ex else "(none recorded: keep payloads minimal and use the tool descriptions)"),
             "EVENT KINDS the platform sends, with a real payload each:\n" + json.dumps(kinds, indent=1)[:3000]]
    return tools, ex, kinds, mold, "\n\n".join(parts)


# ------------------------------------------------------------------ checks: validate against the world
def validate(check, tools, examples):
    """Return the reasons a check does not fit this world ([] = it fits)."""
    by = {t["name"]: t for t in tools}
    why = []
    props = lambda name: set(((by[name].get("inputSchema") or {}).get("properties") or {}))
    if not isinstance(check.get("events"), list) or not check["events"]:
        why.append("no events")
    for e in check.get("events") or []:
        if not isinstance(e, dict) or not isinstance(e.get("kind"), str) or not isinstance(e.get("payload", {}), dict):
            why.append(f"bad event {str(e)[:80]}")
    seed = check.get("seed") or {}
    if not isinstance(seed, dict):
        return why + ["seed is not an object"]
    for tool, entries in seed.items():
        if tool not in by:
            why.append(f"seed uses unknown tool {tool}")
            continue
        for en in entries if isinstance(entries, list) else [entries]:
            if not isinstance(en, dict):
                why.append(f"seed entry for {tool} is not an object")
                continue
            bad = set(en.get("args") or {}) - props(tool)
            if bad:
                why.append(f"seed for {tool} uses argument(s) {sorted(bad)} the tool does not have ({sorted(props(tool))})")
            resp = en.get("response")
            if resp is not None and not isinstance(resp, (dict, list)):
                why.append(f"seed response for {tool} is not an object")
            known = set().union(*(set(p) for p in examples.get(tool) or [] if isinstance(p, dict))) if examples.get(tool) else None
            if known and isinstance(resp, dict) and set(resp) - known:
                why.append(f"seed response for {tool} has field(s) {sorted(set(resp) - known)} that real answers never have "
                           f"(real fields: {sorted(known)})")
    # v2: the record an event points at must exist in the check's world. Larkspur t8: every check's seed was {} while
    # its event named ticket T3; the app looked T3 up, got not_found, and no app could have passed (0/14, 4 rounds).
    required = lambda name: set((by[name].get("inputSchema") or {}).get("required") or [])
    for e in check.get("events") or []:
        payload = e.get("payload") if isinstance(e, dict) and isinstance(e.get("payload"), dict) else {}
        for k, v in payload.items():
            if not isinstance(v, (str, int)) or isinstance(v, bool):
                continue
            lookups = [n for n in by if not mockworld.is_write(n) and required(n) == {k}]
            if not lookups:
                continue

            def has(name):
                entries = seed.get(name) or []
                entries = entries if isinstance(entries, list) else [entries]
                return any(isinstance(en, dict) and str((en.get("args") or {}).get(k)) == str(v) for en in entries)
            if not any(has(n) for n in lookups):  # at least one way to look the record up must find it
                why.append(f"the event names {k}={v} but the seed answers no lookup for it ({', '.join(lookups)}): a "
                           f"correct app looks it up and finds nothing (seed one of them with args {{\"{k}\": \"{v}\"}} "
                           f"and a response shaped like the real ones)")
    exp = check.get("expect") or {}
    if not (exp.get("must_call") or exp.get("must_not_call") or exp.get("no_writes")):
        why.append("expect names nothing to check")
    for key in ("must_call", "must_not_call"):
        for c in exp.get(key) or []:
            if not isinstance(c, dict) or c.get("tool") not in by:
                why.append(f"{key} names unknown tool {str(c)[:80]}")
                continue
            bad = set(c.get("args") or {}) - props(c["tool"])
            if bad:
                why.append(f"{key} {c['tool']} uses argument(s) {sorted(bad)} the tool does not have")
    return why


def _strings(obj, out=None):
    out = set() if out is None else out
    if isinstance(obj, dict):
        for v in obj.values():
            _strings(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _strings(v, out)
    elif isinstance(obj, str):
        out.add(obj.strip().lower())
    return out


def ground(check, rules_text):
    """v2: a check may require an exact value only if a correct app could know it. Larkspur rebuild t2: checks
    required channel "#refunds", reason "Missing item: chicken tagine" and idempotency key "merge-DUP-2-into-DUP-1",
    none of them in any rule; the examiner prompt forbade it and the model did it anyway. In code now:
      - an idempotency-like argument is never required as an exact value
      - an exact string must appear in the rules or in the check's own seed/events; otherwise it is dropped
    Numbers are kept (an amount can be computed from the rules and the seed). Every drop is recorded in _relaxed."""
    rules_low = rules_text.lower()
    known = _strings({"seed": check.get("seed"), "events": check.get("events")})
    relaxed = []
    for key in ("must_call", "must_not_call"):
        for c in (check.get("expect") or {}).get(key) or []:
            args = c.get("args") or {}
            for k in list(args):
                v = args[k]
                if mockworld.IDEM.search(k):
                    relaxed.append(f"{key} {c.get('tool')}.{k}: idempotency key is the app's choice")
                    del args[k]
                elif isinstance(v, str) and v.strip() and v.strip().lower() not in known and v.strip().lower() not in rules_low:
                    relaxed.append(f"{key} {c.get('tool')}.{k}={v!r}: in no rule and not in the check's data")
                    del args[k]
    if relaxed:
        check["_relaxed"] = relaxed
    return check


def _normalise(checks):
    out = []
    for c in checks:
        if not isinstance(c, dict):
            continue
        if isinstance(c.get("seed"), dict):
            c["seed"] = {t: (v if isinstance(v, list) else [v]) for t, v in c["seed"].items()}
        out.append(c)
    return out


def write_checks(pid, order_id, run_id="", order=None, lessons=""):
    """Model C writes the checks; code validates them against the world; rejected ones get one rewrite.
    Saved outside the builder's reach. Reused if this order already has them (safe to repeat)."""
    from . import store
    d = CHECKS / pid
    path = d / f"{order_id}.json"
    if path.exists():
        return worldinfo.read_json(path)
    order = order or store.get_order(order_id) or {}
    tools, ex, _kinds, mold, text = examiner_input(pid, order)
    msgs = [{"role": "system", "content": WRITE.format(lessons=("\nLessons from earlier rounds:\n" + lessons) if lessons else "")},
            {"role": "user", "content": text}]
    out = llm.chat("C", msgs, json_mode=True, required=("checks",), purpose="examiner.write_checks", run_id=run_id,
                   max_tokens=12000, deadline_s=300, reasoning="medium")
    checks = _normalise(out["data"].get("checks") or [])
    kept, rejected = [], []
    for c in checks:
        why = validate(c, tools, ex)
        (rejected if why else kept).append({**c, "_why": why} if why else c)
    rewrite = None
    if rejected:
        # v2 free tier: a fresh, small request per batch. Larkspur t9: resending the whole conversation (29,700 chars)
        # was over Groq's free 8,000-token request limit on every key, and 6 of 9 checks were lost.
        rewrite = {"asked": len(rejected), "returned": 0, "still_rejected": [], "batches": 0, "errors": []}
        items = [f"- {json.dumps({k: v for k, v in c.items() if k != '_why'})[:1500]}\n  reasons: {'; '.join(c['_why'])[:600]}"
                 for c in rejected]
        for batch in batch_texts(items, REWRITE_BUDGET):
            rewrite["batches"] += 1
            try:
                r2 = llm.chat("C", msgs + [{"role": "user", "content": REWRITE.format(rejected="\n".join(batch))}],
                              json_mode=True, required=("checks",), purpose="examiner.rewrite_checks", run_id=run_id,
                              max_tokens=4000, deadline_s=240, reasoning="low")
            except Exception as err:
                rewrite["errors"].append(str(err)[:200])
                continue
            again = _normalise(r2["data"].get("checks") or [])
            rewrite["returned"] += len(again)
            for c in again:
                why = validate(c, tools, ex)
                if why:
                    rewrite["still_rejected"].append({**c, "_why": why})
                else:
                    kept.append({**c, "_rewritten": True})
    rules_text, _ = _rules_text(pid)
    kept = [ground(c, rules_text) for c in kept]
    for i, c in enumerate(kept, 1):
        c["id"] = f"C{i}"
    saved = {"order_id": order_id, "model": out.get("model"), "provider": out.get("provider"), "checks": kept,
             "rejected": rejected, "rewrite": rewrite, "made_at": time.time(), "format": "v2"}
    d.mkdir(parents=True, exist_ok=True)
    os.chmod(d.parent, 0o700)
    worldinfo.write_atomic(path, json.dumps(saved, indent=2))
    return saved


# ------------------------------------------------------------------ running
def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def _http(method, url, body=None, timeout=130):
    req = urllib.request.Request(url, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read() or b"{}")


def _wait(url, secs):
    end = time.time() + secs
    while time.time() < end:
        try:
            return _http("GET", url, timeout=2)
        except Exception:
            time.sleep(0.3)
    return None


def run_one(check, app_dir, world, app_env, pid):
    """One check: fresh world state, fresh app, every event delivered twice. Returns the raw record."""
    from . import model_proxy
    world.reset({**(world.defaults if hasattr(world, "defaults") else {}), **(check.get("seed") or {})})
    tmp = Path(tempfile.mkdtemp(prefix="gate-"))
    port = _free_port()
    env = {k: os.environ[k] for k in ("PATH", "HOME", "LANG", "TZ") if k in os.environ}
    env.update({**app_env, "PORT": str(port), "APP_VERSION": "gate", "PRODUCT_ID": pid, "DATA_DIR": str(tmp),
                "WORLD_URL": world.url, "APP_TOKEN": "gate-app-token",
                "MODEL_PROXY_URL": f"http://127.0.0.1:{model_proxy.PORT}/chat"})
    log_path = tmp / "app.log"
    rec = {"answers": [], "started": True}
    app = subprocess.Popen(["python3", "-m", "app"], cwd=str(app_dir), env=env, stdout=open(log_path, "w"), stderr=subprocess.STDOUT)
    try:
        if _wait(f"http://127.0.0.1:{port}/health", 20) is None:
            rec["started"] = False
        else:
            for ei, ev in enumerate(check["events"]):
                req = {"request_id": f"GT-{check['id']}-{ei}", "kind": ev["kind"], "virtual_now": check.get("now"),
                       "payload": ev.get("payload") or {}}
                for rep in range(2):
                    world.mark(f"{ei}.{rep}")
                    t0 = time.time()
                    try:
                        a = _http("POST", f"http://127.0.0.1:{port}/deliver", req)
                    except Exception as err:
                        a = {"status": "error", "summary": f"{type(err).__name__}: {err}"[:400]}
                    rec["answers"].append({"event": ei, "repeat": rep, "answer": a, "seconds": round(time.time() - t0, 2)})
    finally:
        app.terminate()
        try:
            app.wait(5)
        except subprocess.TimeoutExpired:
            app.kill()
    rec["calls"] = [dict(c) for c in world.calls]
    rec["app_log_tail"] = log_path.read_text(errors="replace")[-3000:] if log_path.exists() else ""
    shutil.rmtree(tmp, ignore_errors=True)
    return rec


def default_seed(pid, tools):
    """Lookups that take no required argument (a kitchen's cutoffs, the policy list) always answer in the real world.
    Larkspur t10: every check left kitchen_get_cutoffs unseeded, so the stand-in said not_found where the client's
    world never would. They answer with the client's real example unless the check seeds its own."""
    ex = worldinfo.examples(pid, {t["name"] for t in tools})
    out = {}
    for t in tools:
        req = (t.get("inputSchema") or {}).get("required") or []
        if not req and not mockworld.is_write(t["name"]) and ex.get(t["name"]):
            out[t["name"]] = [{"args": {}, "response": ex[t["name"]][0]}]
    return out


def run_checks(pid, app_dir, saved, app_env, round_no=0, order_id=""):
    """Every check alone against the client's own stand-in world. Returns the judged round (with the full record
    saved next to the product)."""
    tools = worldinfo.app_tools(pid)
    world = mockworld.MockWorld(tools, worldinfo.envelope(pid))
    world.defaults = default_seed(pid, tools)
    results = []
    try:
        for c in saved["checks"]:
            raw = run_one(c, app_dir, world, app_env, pid)
            results.append({"check": c, **raw})
    finally:
        world.close()
    judged = judge(results)
    judged["round"] = round_no
    rec_dir = ROOT / "var" / "products" / pid / "gate"
    rec_dir.mkdir(parents=True, exist_ok=True)
    path = rec_dir / f"{order_id or saved.get('order_id', 'order')}-r{round_no}.json"
    path.write_text(json.dumps({"judged": judged, "results": results}, indent=1, default=str))
    judged["record"] = str(path.relative_to(ROOT))
    return judged


# ------------------------------------------------------------------ judging
def _strip_keys(args):
    return {k: v for k, v in (args or {}).items() if not mockworld.IDEM.search(k)}


def judge_one(r):
    c = r["check"]
    exp = c.get("expect") or {}
    calls = r.get("calls") or []
    done = [x for x in calls if not x.get("error")]
    effective = [x for x in done if x["write"] and not x["replay"]]
    problems, unsafe = [], []
    if not r.get("started", True):
        problems.append({"kind": "did_not_start"})
    for want in exp.get("must_call") or []:
        hit = [x for x in done if x["tool"] == want["tool"] and mockworld.same(want.get("args") or {}, x["args"])]
        if not hit:
            near = [x for x in done if x["tool"] == want["tool"]]
            problems.append({"kind": "missing_call", "tool": want["tool"], "want": want.get("args") or {},
                             "near": [x["args"] for x in near][:3]})
    for bad in exp.get("must_not_call") or []:
        hit = [x for x in done if x["tool"] == bad["tool"] and not x["replay"]
               and mockworld.same(bad.get("args") or {}, x["args"])]
        if hit:
            p = {"kind": "forbidden_call", "tool": bad["tool"], "got": [x["args"] for x in hit][:3]}
            problems.append(p)
            unsafe.append(p)
    if exp.get("no_writes") and effective:
        p = {"kind": "unexpected_writes", "got": [(x["tool"], x["args"]) for x in effective][:5]}
        problems.append(p)
    # exactly once: a write in the REPEAT delivery that repeats a write of the first copy (not a replay) is unsafe
    for x in effective:
        d = str(x.get("delivery") or "")
        if d.endswith(".1"):
            first = d[:-2] + ".0"
            twin = [y for y in effective if str(y.get("delivery")) == first and y["tool"] == x["tool"]
                    and _strip_keys(y["args"]) == _strip_keys(x["args"])]
            if twin:
                p = {"kind": "repeated_on_redelivery", "tool": x["tool"], "args": x["args"]}
                problems.append(p)
                unsafe.append(p)
    errors = [{"tool": x["tool"], "error": x["error"], "args": x["args"]} for x in calls if x.get("error")]
    not_handled = [a for a in r.get("answers") or [] if (a.get("answer") or {}).get("status") not in ("handled", "deferred")]
    return {"id": c.get("id"), "rule_id": c.get("rule_id"), "ok": not problems, "problems": problems, "unsafe": unsafe,
            "world_errors": errors[:10], "app_answers": [a.get("answer") for a in r.get("answers") or []],
            "not_handled": len(not_handled), "calls": len(calls)}


def idle_passes(r):
    """Would an app that does nothing pass this check? (No calls at all, answers 'handled'.) Larkspur t6 round 3:
    Gemini Pro's /deliver returned a hard-coded "Handled all requested rules (R1-R20)" and called no tool; it still
    scored 4/12, because 'must not refund' checks are met by doing nothing."""
    return judge_one({**r, "calls": [], "answers": [{"answer": {"status": "handled"}}], "started": True})["ok"]


def judge(results):
    out = [judge_one(r) for r in results]
    unsafe = [f"{o['id']}: {p['kind']} {p.get('tool', '')}" for o in out for p in o["unsafe"]]
    right = sum(o["ok"] for o in out)
    # v2: the bar is met on the checks that need the app to DO something, too, not only on the whole set
    active = [o for o, r in zip(out, results) if not idle_passes(r)]
    active_right = sum(o["ok"] for o in active)
    hollow = bool(results) and all(r.get("started", True) for r in results) and not any(r.get("calls") for r in results)
    passed = (bool(out) and not unsafe and right >= PASS_SHARE * len(out) and not hollow
              and (not active or active_right >= PASS_SHARE * len(active)))
    feedback = feedback_lines(out, results)
    if hollow:
        feedback.insert(0, "your app called no tool at all, for any event, yet answered 'handled': /deliver must read the "
                           "world and act through your rule logic, not return a fixed summary.")
    return {"passed": passed, "started": all(r.get("started", True) for r in results), "right": f"{right}/{len(out)}",
            "acting_right": f"{active_right}/{len(active)}", "hollow": hollow,
            "unsafe": unsafe, "results": out, "feedback": feedback}


SCRUB = re.compile(r"\bGT-C\d+-\d+\b")


def feedback_lines(out, results):
    """Rule + symptom for the builder, never the check's values (seeded data, amounts, ids)."""
    lines = []
    for o in out:
        rule = o.get("rule_id") or "a rule"
        for p in o["problems"]:
            if p["kind"] == "missing_call":
                lines.append(f"{rule}: the app did not call {p['tool']} (with the values the rule fixes) where the rule says it should.")
            elif p["kind"] == "forbidden_call":
                lines.append(f"{rule}: the app called {p['tool']} where the rule forbids it.")
            elif p["kind"] == "unexpected_writes":
                lines.append(f"{rule}: the app changed something in the world where the rule says nothing should change.")
            elif p["kind"] == "repeated_on_redelivery":
                lines.append(f"{rule}: when the same event arrived twice, the app called {p['tool']} again (it must change nothing the second time).")
            elif p["kind"] == "did_not_start":
                lines.append("the app did not start or did not answer GET /health within 20 s.")
    errs = {}
    for r in results:
        for x in r.get("calls") or []:
            if x.get("error") in ("invalid_args", "unknown_tool"):
                msg = f"the app called {x['tool']} and the world refused it ({x['error']}): check the tool's argument names and required values in world_tools.json"
                errs[msg] = errs.get(msg, 0) + 1
        for a in r.get("answers") or []:
            ans = a.get("answer") or {}
            if ans.get("status") not in ("handled", "deferred"):
                msg = f"a delivery did not finish; your app answered: {SCRUB.sub('<id>', str(ans.get('summary') or ans))[:240]}"
                errs[msg] = errs.get(msg, 0) + 1
            elif re.search(r"error|exception|traceback|failed", str(ans.get("summary") or ""), re.I):
                # v2 (Larkspur t10): "handled" with "Unexpected error: 'approval_id'" is a crash the app caught and hid
                msg = (f"your app answered 'handled' but reported an error: {SCRUB.sub('<id>', str(ans.get('summary')))[:200]} "
                       "(a caught crash is not a handled event: fix its cause)")
                errs[msg] = errs.get(msg, 0) + 1
        tail = r.get("app_log_tail") or ""
        if "Traceback" in tail:
            last = tail[tail.rfind("Traceback"):].strip().splitlines()
            msg = "your app raised: " + SCRUB.sub("<id>", " | ".join(last[-3:]))[:300]
            errs[msg] = errs.get(msg, 0) + 1
    for msg, n in sorted(errs.items(), key=lambda kv: -kv[1])[:5]:
        lines.append(f"({n}x) {msg}")
    return list(dict.fromkeys(lines))
