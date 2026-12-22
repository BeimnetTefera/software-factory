"""The investigator (harness v2): when checks fail, decide WHO was wrong before anyone is told to fix anything.

Week 2 sent every failure to the builder as "R4: did not refund". But a failed check can be any of four mistakes:

    builder   the app does not do what the rule says (wrong logic, wrong answer shape, crash)
    check     the examiner's test is wrong: it expects what the rule doesn't say, or seeds an impossible situation
    mold      the rule itself is wrong, unclear or contradicts another rule: only the client's people can settle it
    world     the stand-in world answered in a way the real one wouldn't (our bug)

The investigator reads, per failed check: the rule with the quote it came from, the check, what the judge found,
every tool call the app made with its answer, the app's answers, the tail of the app's log, and the app's code.
It is a different model family from the builder (role I, defaulting to the examiner's routes), so it does not share
the builder's misreadings. Its verdicts are routed:

    builder -> a note for the builder: the cause and the fix, with no value from the check (code removes any)
    check   -> the examiner rewrites that check with the investigator's reason, code validates it again
    mold    -> one question to the person the rule came from; the answer updates the rule (old version kept)
    world   -> logged for us; the check is set aside (counted and disclosed, never silently passed)

Guard against excusing the builder: a check can be set aside (mold/world) only with confidence >= 0.7, and at most
a third of the checks per order. Everything else must be fixed and run again. Every verdict is a lesson candidate.
"""
import json
import os
import re
import time
from pathlib import Path

from . import gate as G, llm, worldinfo

ROOT = Path(__file__).resolve().parent.parent
MAX_SET_ASIDE_SHARE = 1 / 3
MIN_CONFIDENCE = 0.7

ASK = """You are the INVESTIGATOR for a software delivery harness. An app was built from a client's rules and tested
by hidden checks in a stand-in copy of the client's world. Some checks failed. For EACH failed check, decide who was
wrong, from the evidence only:
- "builder": the app does not do what the rule says (wrong logic, read an answer in the wrong shape, crashed,
  called a tool with wrong arguments, acted twice).
- "check": the check is wrong: it expects something the rule does not say, its expected values don't follow from the
  rule and the seeded data, or its seeded situation is impossible or missing data the app needs.
- "mold": the rule itself is unclear, incomplete or contradicts another rule, so a correct app could go either way.
- "world": the stand-in world answered in a way a real world would not (e.g. refused a valid call). NOT for a lookup
  that found nothing because the check never put that record in its "seed": that is "check" (the check must seed
  every record its events point at).
Look at the app's calls, answers, log and code before blaming the check: a crash or a wrong argument is the builder's.

Reply with JSON {{"verdicts": [{{
  "check_id": "C3",
  "blame": "builder" | "check" | "mold" | "world",
  "confidence": 0.0-1.0,
  "evidence": "the facts that decide it (quote the call, the log line, the code or the rule)",
  "fix": "what must change, and where",
  "builder_note": "for the builder only if blame is builder: the cause and the fix in general terms, WITHOUT any
                   value, id, amount or text from the check",
  "question": "only if blame is mold: one plain question to the client's person that would settle the rule",
  "lesson": "one sentence a future build (or examiner, or discovery) should follow so this never happens again",
  "lesson_for": "builder" | "examiner" | "discovery",
  "lesson_scope": "any" if the lesson holds for every client (write it with no business names), "client" if it
                  only makes sense for this client's business
}}]}}"""


def _code(app_dir, limit=24000):
    out = []
    for p in sorted(Path(app_dir).glob("app/*.py")):
        if p.name == "world_client.py":
            continue
        out.append(f"# ---- {p.name}\n{p.read_text(errors='replace')}")
    return "\n".join(out)[:limit]


def _rule(mold, rid):
    for r in mold.get("rules", []):
        if r.get("id") == rid:
            return {k: r.get(k) for k in ("id", "rule", "source", "quote", "reason")}
    return {"id": rid, "rule": "(not in the mold)"}


def _trim_calls(calls, n=25):
    return [{k: (json.dumps(v)[:600] if k == "answer" else v) for k, v in c.items()} for c in calls[:n]]


def investigate(pid, app_dir, record_path, run_id="", max_checks=8):
    """Verdicts for the failed checks of one gate round (its record file). Saved next to the record."""
    rec = json.loads((ROOT / record_path).read_text())
    judged = {r["id"]: r for r in rec["judged"]["results"]}
    failed = [r for r in rec["results"] if not judged[r["check"]["id"]]["ok"]][:max_checks]
    if not failed:
        return {"verdicts": [], "note": "nothing failed"}
    _, mold = G._rules_text(pid)
    cases = []
    for r in failed:
        c = r["check"]
        cases.append({"check": {k: c.get(k) for k in ("id", "rule_id", "why", "now", "seed", "events", "expect")},
                      "rule": _rule(mold, c.get("rule_id")),
                      "judge_found": judged[c["id"]]["problems"],
                      "app_calls": _trim_calls(r.get("calls") or []),
                      "app_answers": [a.get("answer") for a in r.get("answers") or []],
                      "app_log_tail": (r.get("app_log_tail") or "")[-1500:]})
    rules, _ = G._rules_text(pid)
    # v2 free tier: Groq's free models refuse a request over ~8,000 tokens (HTTP 413; Larkspur t8 failed every round).
    # The app's code and the cases are cut to a budget, and the failed checks go in batches that fit it.
    budget = int(os.environ.get("INVESTIGATE_MAX_CHARS", "20000"))
    head = llm.data_block("rules", rules[:6000]) + "\n\n" + llm.data_block("app_code", _code(app_dir, limit=8000)) + "\n\n"
    room = max(budget - len(head), 3000)
    batches, cur = [], []
    for case in cases:
        text = json.dumps(case, default=str)
        if len(text) > room:  # one case alone is too big: keep its essentials
            case = {**case, "app_calls": case["app_calls"][:6], "app_log_tail": case["app_log_tail"][-500:],
                    "app_answers": case["app_answers"][:2]}
        if cur and len(json.dumps(cur + [case], default=str)) > room:
            batches.append(cur)
            cur = []
        cur.append(case)
    if cur:
        batches.append(cur)
    verdicts_all, models, errors = [], set(), []
    for batch in batches:
        msg = head + "FAILED CHECKS with the evidence:\n" + json.dumps(batch, default=str)[:room]
        try:
            out = llm.chat("I", [{"role": "system", "content": ASK}, {"role": "user", "content": msg}], json_mode=True,
                           required=("verdicts",), purpose="investigator", run_id=run_id, max_tokens=3000,
                           deadline_s=300, reasoning="low")
        except Exception as err:  # one batch failing must not lose the others' verdicts
            errors.append(str(err)[:200])
            continue
        models.add(out.get("model"))
        verdicts_all += [v for v in out["data"].get("verdicts") or [] if isinstance(v, dict) and v.get("check_id")]
    if not verdicts_all:
        raise RuntimeError(f"investigator: no batch answered ({'; '.join(errors)[:300]})")
    out = {"data": {"verdicts": verdicts_all}, "model": ",".join(sorted(m for m in models if m))}
    verdicts = [v for v in out["data"].get("verdicts") or [] if isinstance(v, dict) and v.get("check_id")]
    by_id = {r["check"]["id"]: r["check"] for r in failed}
    for v in verdicts:
        v["blame"] = v.get("blame") if v.get("blame") in ("builder", "check", "mold", "world") else "builder"
        try:
            v["confidence"] = float(v.get("confidence") or 0)
        except (TypeError, ValueError):
            v["confidence"] = 0.0
        c = by_id.get(v["check_id"])
        if c and v.get("builder_note"):
            v["builder_note"] = scrub(v["builder_note"], c)
    result = {"verdicts": verdicts, "model": out.get("model"), "at": time.time(), "record": record_path,
              "batches": len(batches), "batch_errors": errors}
    Path(ROOT / record_path).with_suffix(".verdicts.json").write_text(json.dumps(result, indent=1))
    return result


def _literals(obj, out=None):
    """Every value in a check that could identify it: strings of 3+ chars and numbers of 2+ digits."""
    out = set() if out is None else out
    if isinstance(obj, dict):
        for v in obj.values():
            _literals(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _literals(v, out)
    elif isinstance(obj, bool) or obj is None:
        pass
    elif isinstance(obj, (int, float)):
        if abs(obj) >= 10:
            out.add(str(obj).rstrip("0").rstrip(".") if isinstance(obj, float) else str(obj))
    elif isinstance(obj, str) and len(obj.strip()) >= 3:
        out.add(obj.strip())
    return out


TOOLISH = re.compile(r"^[a-z]+(_[a-z]+)+$")


def scrub(note, check):
    """Remove from a builder note every literal that appears in the check's seed, events or expectation (tool names
    and rule ids are kept: they are not the check's secrets)."""
    lits = _literals({k: check.get(k) for k in ("seed", "events", "expect", "now")})
    for lit in sorted(lits, key=len, reverse=True):
        if TOOLISH.match(lit) or re.fullmatch(r"R\d+", lit) or len(lit) > 200:
            continue
        # whole words only: "Tent" (an item in a check) once turned "consistently" into "consis<value>ly"
        note = re.sub(r"(?<![A-Za-z0-9_])" + re.escape(lit) + r"(?![A-Za-z0-9_])", "<value>", note, flags=re.I)
    return note


def route(verdicts, n_checks):
    """Split verdicts into what each part of the harness must do. Set-asides are capped."""
    out = {"builder": [], "check": [], "mold": [], "world": [], "set_aside": [], "not_set_aside": []}
    cap = int(MAX_SET_ASIDE_SHARE * n_checks)
    for v in verdicts:
        b = v["blame"]
        if b in ("mold", "world"):
            if v["confidence"] >= MIN_CONFIDENCE and len(out["set_aside"]) < cap:
                out["set_aside"].append(v["check_id"])
                out[b].append(v)
            else:  # not sure enough, or too many excuses: the builder must make it pass
                out["not_set_aside"].append(v["check_id"])
                out["builder"].append({**v, "blame": "builder", "builder_note": v.get("builder_note") or v.get("fix") or ""})
        else:
            out[b].append(v)
    return out


def builder_lines(routed):
    return [str(v.get("builder_note") or v.get("fix")).strip() for v in routed["builder"]
            if (v.get("builder_note") or v.get("fix"))]


REWRITE_ONE = """The investigator found that some of your checks are wrong. Rewrite ONLY these checks so they test what the
rule really says, fixing what the investigator names. Same JSON form: {{"checks": [...]}}, keep each check's rule_id.

{items}"""


def fix_checks(pid, order_id, verdicts, run_id=""):
    """The examiner rewrites the checks the investigator blamed. The new versions are validated against the world;
    the old ones are kept in the file under "replaced"."""
    path = G.CHECKS / pid / f"{order_id}.json"
    saved = json.loads(path.read_text())
    by_id = {c["id"]: c for c in saved["checks"]}
    wanted = [v for v in verdicts if v["check_id"] in by_id]
    if not wanted:
        return {"rewritten": 0}
    tools = worldinfo.app_tools(pid)
    ex = worldinfo.examples(pid, {t["name"] for t in tools})
    _, _, _, _, text = G.examiner_input(pid, {})
    rules_text = G._rules_text(pid)[0]
    # v2 free tier: small batches (Groq's free request limit is 8,000 tokens), pairing kept per batch
    texts = {v["check_id"]: f"- {json.dumps(by_id[v['check_id']])[:2000]}\n  investigator: {str(v.get('evidence'))[:500]} "
                            f"FIX: {str(v.get('fix'))[:400]}" for v in wanted}
    done, returned, rejected, errors = 0, 0, [], []
    saved.setdefault("replaced", [])
    for batch in G.batch_texts([texts[v["check_id"]] for v in wanted], G.REWRITE_BUDGET):
        ids = [cid for cid, t in texts.items() if t in batch]
        try:
            out = llm.chat("C", [{"role": "system", "content": G.WRITE.format(lessons="")}, {"role": "user", "content": text},
                                 {"role": "user", "content": REWRITE_ONE.format(items="\n".join(batch))}],
                           json_mode=True, required=("checks",), purpose="examiner.fix_checks", run_id=run_id,
                           max_tokens=4000, deadline_s=240, reasoning="low")
        except Exception as err:
            errors.append(str(err)[:200])
            continue
        new = G._normalise(out["data"].get("checks") or [])
        returned += len(new)
        for cid, c in zip(ids, new):
            why = G.validate(c, tools, ex)
            if why:
                rejected.append({"check_id": cid, "why": why})
                continue
            c = G.ground(c, rules_text)
            saved["replaced"].append({**by_id[cid], "_replaced_at": time.time()})
            c["id"] = cid
            c["_rewritten_after"] = "investigator"
            idx = next(i for i, x in enumerate(saved["checks"]) if x["id"] == cid)
            saved["checks"][idx] = c
            done += 1
    worldinfo.write_atomic(path, json.dumps(saved, indent=2))
    return {"rewritten": done, "asked": len(wanted), "returned": returned, "rejected": rejected, "errors": errors}


def set_aside(pid, order_id, ids, reason):
    """Move checks out of the pass/fail count, with the reason (disclosed in the release notes)."""
    path = G.CHECKS / pid / f"{order_id}.json"
    saved = json.loads(path.read_text())
    keep = [c for c in saved["checks"] if c["id"] not in ids]
    aside = [c for c in saved["checks"] if c["id"] in ids]
    saved["checks"] = keep
    saved.setdefault("set_aside", []).extend({**c, "_reason": reason} for c in aside)
    worldinfo.write_atomic(path, json.dumps(saved, indent=2))
    return len(aside)


def ask_about_rules(pid, order, verdicts, run_id=""):
    """Mold verdicts: ask the person the rule came from, then rewrite that rule from the answer (old rule kept)."""
    from .discovery import Discovery
    mold_path = ROOT / "var" / "products" / pid / "mold.json"
    mold = json.loads(mold_path.read_text())
    try:
        disc = Discovery(order).resume()
    except Exception as err:
        return {"asked": 0, "error": f"no world to ask: {str(err)[:200]}"}
    people = {it["id"]: it.get("person") for it in disc.items if it.get("kind") == "ask"}
    changed = []
    for v in verdicts:
        rule = next((r for r in mold.get("rules", []) if r.get("id") == v.get("rule_id") or r.get("id") ==
                     _rule_of(pid, order["order_id"], v["check_id"])), None)
        if not rule or not v.get("question"):
            continue
        who = next((people[e] for e in rule.get("evidence") or [] if e in people), None) or (disc.people() or [None])[0]
        if not who:
            continue
        q = f"Earlier we noted: \"{rule.get('quote') or rule.get('rule')}\". {v['question']}"
        if not disc.ask(who, q, topic="rule-dispute"):
            continue
        item = disc.items[-1]
        new = llm.chat("A", [{"role": "system", "content": "Rewrite ONE business rule so it matches the person's answer. "
                                                           "Reply JSON {\"rule\": \"...\", \"quote\": \"exact words from the answer\"}."},
                             {"role": "user", "content": llm.data_block("old_rule", rule.get("rule")) + "\n" +
                              llm.data_block("question", q) + "\n" + llm.data_block("answer", json.dumps(item.get("answer"))[:2000])}],
                       json_mode=True, required=("rule",), purpose="investigator.rule_update", run_id=run_id, max_tokens=800)
        quote = str(new["data"].get("quote") or "")
        if quote and quote.lower() not in json.dumps(item.get("answer")).lower():
            continue  # same rule as discovery: a rule change must quote what was said
        rule.setdefault("history", []).append({k: rule.get(k) for k in ("rule", "quote", "evidence")})
        rule.update({"rule": new["data"]["rule"], "quote": quote, "evidence": (rule.get("evidence") or []) + [item["id"]],
                     "source": "answered", "checked": "updated after the investigator's question"})
        changed.append(rule["id"])
    if changed:
        worldinfo.write_atomic(mold_path, json.dumps(mold, indent=2))
    return {"asked": len(changed), "rules_changed": changed}


def _rule_of(pid, order_id, check_id):
    try:
        saved = json.loads((G.CHECKS / pid / f"{order_id}.json").read_text())
        return next((c.get("rule_id") for c in saved["checks"] + saved.get("set_aside", []) if c["id"] == check_id), None)
    except (OSError, ValueError):
        return None
