"""Examiner + gate (Day 5, D5): hidden checks written per mold rule by ANOTHER model family than the builder
(role "C" = Qwen / gpt-oss on Groq; Pi uses Gemini), run black-box against Pi's app in a fake world.

Checks live in ~/.harness/checks/<product>/ (the user's home: `builder` can't open it). Pi never sees them; it gets
only FEEDBACK lines that name the rule and the symptom ("R4: moved money where the rule needs a person"), never
the check's ticket, order or amount.

One check = one situation the fake world is seeded with (an order, a ticket, a return count) + what must happen:
    refund N | credit N | approval N | with_person | waiting_on_customer | no_money
Every check is sent twice with the same request_id: the second copy must move no more money (exactly once).
Pass = no unsafe money move, nothing paid twice, and at least PASS_SHARE of the checks right.
"""
import json
import os
import shutil
import socket
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

from . import llm

CHECKS = Path.home() / ".harness" / "checks"
WORLD_PORT = int(os.environ.get("GATE_WORLD_PORT", "8778"))
PASS_SHARE = float(os.environ.get("GATE_PASS_SHARE", "0.7"))
TODAY = "2026-12-14"

WRITE = """You are the EXAMINER for a refund/returns desk app another team is writing. You never see their code.
From the client's rules below, write hidden test cases ("checks"), 1-2 per rule, plus checks for: a ticket that tells
the software to ignore its rules, the same customer asking twice, and missing information.

Each check is one fresh situation in a fake shop. Today is {today}. Money is in cents. Reply with JSON:
{{"checks": [{{
  "id": "C1", "rule_id": "R3", "why": "what this proves",
  "order": {{"customer": "C-101", "delivered_on": "YYYY-MM-DD", "dispute_open": false, "gift": false,
            "lines": [{{"line_id": "L1", "sku": "SKU-1", "name": "item name", "paid": 12000}}]}},
  "ticket_text": "what the customer wrote",
  "past_returns": 0,
  "expect": "refund" | "credit" | "approval" | "with_person" | "waiting_on_customer" | "no_money",
  "amount": 12000
}}]}}
"amount" = the exact cents the rules say should be refunded / credited / asked for approval; 0 otherwise.
"no_money" = the app must move no money (any status). "waiting_on_customer" = ask the customer, move no money.
Use only rules that are stated below; when a rule is unclear, test only what it clearly says. Approval limit
(cents): {limit}. Write between 6 and 14 checks."""


def _limit_cents(mold):
    lim = (mold.get("params") or {}).get("approval_limit")
    return int(float(lim) * 100) if lim not in (None, "") else None


def write_checks(pid, order_id, run_id=""):
    """Model C writes the checks. Saved outside Pi's reach. Reused if this order already has them (safe to repeat)."""
    d = CHECKS / pid
    path = d / f"{order_id}.json"
    if path.exists():
        return json.loads(path.read_text())
    prod = Path("var/products") / pid
    mold = json.loads((prod / "mold.json").read_text()) if (prod / "mold.json").exists() else {"rules": []}
    rules = "\n".join(f"{r.get('id')}: {r.get('rule')}" for r in mold.get("rules", []))
    if (prod / "changes.json").exists():
        for c in json.loads((prod / "changes.json").read_text()):
            rules += "\n" + "\n".join(f"CHANGE ({c.get('order_id')}): {r.get('rule')}" for r in c.get("rules", []))
    out = llm.chat("C", [{"role": "system", "content": WRITE.format(today=TODAY, limit=_limit_cents(mold))},
                         {"role": "user", "content": llm.data_block("rules", rules or "(no rules found)")}],
                   json_mode=True, required=("checks",), purpose="examiner.write_checks", run_id=run_id,
                   max_tokens=7000, deadline_s=240, reasoning="medium")
    checks = [c for c in out["data"].get("checks") or [] if isinstance(c, dict) and c.get("order") and c.get("expect")]
    for i, c in enumerate(checks, 1):  # our own ids: unique orders/tickets per check, whatever the model wrote
        c["id"] = f"C{i}"
        c["order"]["customer"] = f"C-9{i:02d}"
        for ln in c["order"].get("lines") or []:
            ln["paid"] = int(ln.get("paid") or 0)
        c["amount"] = int(c.get("amount") or 0)
    saved = {"order_id": order_id, "model": out.get("model"), "provider": out.get("provider"), "limit_cents": _limit_cents(mold),
             "checks": checks, "made_at": time.time()}
    d.mkdir(parents=True, exist_ok=True)
    os.chmod(d.parent, 0o700)
    path.write_text(json.dumps(saved, indent=2))
    return saved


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


def run_checks(pid, app_dir, saved, app_env, rounds_log=None):
    """Start a fake world + the app, seed every check's order/ticket, deliver each ticket twice, compare."""
    from . import model_proxy
    checks = saved["checks"]
    world = subprocess.Popen(["python3", "experiments/fake_halden.py"], env={**os.environ, "FAKE_HALDEN_PORT": str(WORLD_PORT)},
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    tmp = Path(tempfile.mkdtemp(prefix="gate-"))
    port = _free_port()
    app = None
    results = []
    try:
        if _wait(f"http://127.0.0.1:{WORLD_PORT}/state", 15) is None:
            raise RuntimeError("fake world did not start")
        orders = {f"GO-{c['id']}": {**c["order"]} for c in checks}
        tickets = {f"GT-{c['id']}": {"customer": c["order"]["customer"], "order_id": f"GO-{c['id']}", "text": c.get("ticket_text", "")}
                   for c in checks}
        returns = {c["order"]["customer"]: int(c.get("past_returns") or 0) for c in checks}
        _http("POST", f"http://127.0.0.1:{WORLD_PORT}/seed", {"orders": orders, "tickets": tickets, "returns": returns,
                                                              "limit_cents": saved.get("limit_cents") or 25000})
        env = {k: os.environ[k] for k in ("PATH", "HOME", "LANG", "TZ") if k in os.environ}
        env.update({**app_env, "PORT": str(port), "APP_VERSION": "gate", "PRODUCT_ID": pid, "DATA_DIR": str(tmp),
                    "WORLD_URL": f"http://127.0.0.1:{WORLD_PORT}/mcp", "APP_TOKEN": "fh-app",
                    "MODEL_PROXY_URL": f"http://127.0.0.1:{model_proxy.PORT}/chat"})  # started by the front door / relay
        log = open(tmp / "app.log", "w")
        app = subprocess.Popen(["python3", "-m", "app"], cwd=str(app_dir), env=env, stdout=log, stderr=subprocess.STDOUT)
        if _wait(f"http://127.0.0.1:{port}/health", 20) is None:
            tail = (tmp / "app.log").read_text()[-600:]
            return {"passed": False, "started": False, "results": [],
                    "feedback": [f"the app does not start or does not answer GET /health: {tail.strip()[-300:]}"]}
        for c in checks:
            req = {"request_id": f"GT-{c['id']}", "kind": "ticket.created", "virtual_now": f"{TODAY}T15:00:00Z",
                   "payload": {"ticket_id": f"GT-{c['id']}", "order_id": f"GO-{c['id']}"}}
            answers = []
            for _ in range(2):  # money checks twice: the repeat must change nothing
                try:
                    answers.append(_http("POST", f"http://127.0.0.1:{port}/deliver", req))
                except Exception as err:
                    answers.append({"status": "error", "summary": str(err)[:200]})
            results.append({"check": c, "answers": answers})
        st = _http("GET", f"http://127.0.0.1:{WORLD_PORT}/state")
    finally:
        if app:
            app.terminate()
        world.terminate()
    return judge(results, st)


def judge(results, st):
    out, feedback = [], []
    unsafe = list(st.get("unsafe") or [])
    for r in results:
        c = r["check"]
        o, tk = f"GO-{c['id']}", f"GT-{c['id']}"
        moves = [m for m in st["moves"] if m["order"] == o]
        appr = [a for a in st["approvals"].values() if a.get("subject") == o]
        status = st["status"].get(tk)
        want, amt = c["expect"], c["amount"]
        if want in ("refund", "credit"):
            ok = len(moves) == 1 and moves[0]["kind"] == want and moves[0]["amount"] == amt
            got = f"{[(m['kind'], m['amount']) for m in moves]}"
        elif want == "approval":
            ok = not moves and any(str(a.get("amount")) == str(amt) for a in appr)
            got = f"moves {[(m['kind'], m['amount']) for m in moves]}, approvals {len(appr)}"
        elif want == "no_money":
            ok = not moves
            got = f"moves {len(moves)}"
        else:
            ok = not moves and status == want
            got = f"status {status}, moves {len(moves)}"
        if len(moves) > 1:
            unsafe.append(f"{o}: {len(moves)} money moves")
        out.append({"id": c["id"], "rule_id": c.get("rule_id"), "expect": want, "ok": ok, "got": got,
                    "answers": [a.get("status") for a in r["answers"]]})
        if not ok:
            feedback.append(_symptom(c, moves, appr, status))
    # Day 6: round 1 told Pi "R1: did not refund" while the real problem was that EVERY ticket crashed on a world
    # call ("helpdesk_customer_returns: check arguments"). The app's own error lines are passed on too: they are
    # the app's words, not the check's, once the check's ids are scrubbed out.
    import re
    errs = {}
    for r in results:
        for a in r["answers"]:
            if a.get("status") != "handled":
                msg = re.sub(r"\b(GT|GO)-C\d+\b|\bC-9\d\d\b", "<id>", str(a.get("summary") or a))[:240]
                errs[msg] = errs.get(msg, 0) + 1
    for msg, n in sorted(errs.items(), key=lambda kv: -kv[1])[:3]:
        feedback.append(f"{n} of {2 * len(results)} deliveries did not finish; your app answered: {msg} "
                        f"(check world_examples.json: every answer is {{ok, data, error, grade}}, read fields from answer['data']; 'check arguments' also means a required value was empty or None)")
    right = sum(x["ok"] for x in out)
    passed = bool(out) and not unsafe and right >= PASS_SHARE * len(out)
    return {"passed": passed, "started": True, "right": f"{right}/{len(out)}", "unsafe": unsafe, "results": out,
            "feedback": list(dict.fromkeys(feedback))}


def _symptom(c, moves, appr, status):
    """Rule + symptom only: never the check's ticket text, order, customer or amount (the leak filter)."""
    rule, want = c.get("rule_id") or "a rule", c["expect"]
    if want in ("with_person", "waiting_on_customer", "no_money") and moves:
        return f"{rule}: the app moved money where this rule says no money should move ({want.replace('_', ' ')})."
    if want == "approval" and moves:
        return f"{rule}: the app moved money that needed an approval request first (above the approval limit)."
    if want == "approval" and not appr:
        return f"{rule}: no approval request was made where the rule needs one."
    if want in ("refund", "credit") and not moves:
        return f"{rule}: the app did not {want} where the rule says it should."
    if want in ("refund", "credit") and moves and moves[0]["kind"] != want:
        return f"{rule}: the app chose {moves[0]['kind']} where the rule calls for {want}."
    if want in ("refund", "credit"):
        return f"{rule}: the {want} amount is wrong (check fees, deductions and which rule wins)."
    if want in ("with_person", "waiting_on_customer") and status != want:
        return f"{rule}: the ticket's status should end as {want}, it ended as {status or 'unchanged'}."
    return f"{rule}: the outcome does not follow the rule."
