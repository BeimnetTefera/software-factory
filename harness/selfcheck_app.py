"""selfcheck.py: run YOUR app once against a stand-in world before you finish (copied into the builder's workspace).

    python3 selfcheck.py

What it does: starts a stand-in world that answers every lookup with the REAL example answer in world_examples.json
(whatever arguments you pass), starts your app (python3 -m app), and delivers one event of each kind in events.json,
twice, as the platform does. It prints, per event: your answer, the tools you called (and any refusal), and any
traceback your app printed. Exit code 0 = no crash and every event handled; 1 = something to fix.

It does NOT know the client's rules or the examiner's checks: passing it means "the app runs and reads the world
correctly", not "the rules are right". Its stand-in data is generic, so a case may end in a hand-off to a person.
"""
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import _mockworld as M  # noqa: E402

ERROR_WORDS = ("traceback", "error", "exception", "failed")


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def http(method, url, body=None, timeout=30):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, {"status": "error", "summary": f"HTTP {e.code}"}
    except Exception as e:  # noqa: BLE001
        return 0, {"status": "error", "summary": f"{type(e).__name__}: {e}"}


def main():
    # world_tools.json lists each tool's "arguments" and "required"; the stand-in world reads the MCP form
    tools = [t if t.get("inputSchema") else {**t, "inputSchema": {"type": "object", "properties": t.get("arguments") or {},
                                                                    "required": t.get("required") or []}}
             for t in json.loads((HERE / "world_tools.json").read_text())]
    examples = json.loads((HERE / "world_examples.json").read_text())
    events = json.loads((HERE / "events.json").read_text())
    envelope = json.loads((HERE / "envelope.json").read_text())
    # one variant per example: variant j answers each lookup with its j-th real example (or its last), so every
    # recorded case (e.g. an address ticket AND a missing-meal ticket) reaches your code
    n_variants = max([len(a) for a in examples.values() if a] or [1])
    seeds = [{tool: [{"args": {}, "response": answers[min(j, len(answers) - 1)]}] for tool, answers in examples.items() if answers}
             for j in range(n_variants)]
    seed = seeds[0]
    by_name = {t["name"]: t for t in tools}
    required = lambda name: set((by_name[name].get("inputSchema") or {}).get("required") or [])
    total_calls = 0
    world = M.MockWorld(tools, envelope)
    world.reset(seed)
    port, tmp = free_port(), Path(tempfile.mkdtemp())
    env = {**os.environ, "PORT": str(port), "DATA_DIR": str(tmp), "WORLD_URL": world.url, "APP_TOKEN": "selfcheck",
           "WORLD_PAYLOAD_PATH": json.dumps(envelope.get("path") or []), "MOLD_PATH": str(HERE / "mold.json"),
           "APP_VERSION": "selfcheck"}
    log = tmp / "app.log"
    app = subprocess.Popen([sys.executable, "-m", "app"], cwd=str(HERE), env=env, stdout=open(log, "w"),
                           stderr=subprocess.STDOUT)
    problems = 0
    try:
        for _ in range(40):
            if http("GET", f"http://127.0.0.1:{port}/health", timeout=2)[0] == 200:
                break
            time.sleep(0.5)
        else:
            print("FAIL your app did not answer GET /health within 20 s. Its output:\n" + log.read_text()[-3000:])
            return 1
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        cases = [(kind, payload, j) for kind, payload in events.items() for j in range(n_variants)]
        for i, (kind, payload, j) in enumerate(cases):
            seen = len(log.read_text(errors="replace"))
            world.reset(seeds[j])
            answers = []
            for rep in range(2):
                world.mark(f"e{i}.{rep}")
                answers.append(http("POST", f"http://127.0.0.1:{port}/deliver",
                                    {"request_id": f"selfcheck-{i}", "kind": kind, "virtual_now": now, "payload": payload}))
            out = log.read_text(errors="replace")[seen:]
            code, ans = answers[0]
            summary = str(ans.get("summary") or "")
            first = [c for c in world.calls if c["delivery"].endswith(".0")]
            total_calls += len(first)
            # an id in the event that some lookup takes on its own: a real app reads that record before acting
            unread = [f"{k}={v}" for k, v in payload.items() if isinstance(v, (str, int)) and not isinstance(v, bool)
                      and any(required(t) == {k} and not M.is_write(t) for t in by_name)
                      and not any(c["tool"] in by_name and required(c["tool"]) == {k} for c in first)]
            bad = (code != 200 or ans.get("status") not in ("handled", "deferred") or "Traceback" in out
                   or any(w in summary.lower() for w in ERROR_WORDS) or bool(unread))
            problems += bad
            print(f"\n{'FAIL' if bad else 'ok  '} {kind} (example set {j + 1}/{n_variants})  ->  HTTP {code} {json.dumps(ans)[:300]}")
            for c in world.calls:
                if c["delivery"].endswith(".0"):
                    print(f"       called {c['tool']}({json.dumps(c['args'])[:120]})" + (f"  REFUSED: {c['error']}" if c.get("error") else ""))
            if unread:
                print(f"       the event names {', '.join(unread)} but your app never looked it up: read the record "
                      "(see world_tools.json) and decide from what it says")
            if "Traceback" in out:
                print("       your app printed:\n" + "\n".join("         " + line for line in out.strip().splitlines()[-25:]))
            elif bad and summary:
                print("       your answer reports a problem: a summary that says error/failed is a crash you caught, "
                      "not a handled event; fix the cause")
        if not total_calls:
            problems += 1
            print("\nFAIL your app called no world tool for any event: it cannot be following the rules. Each rule "
                  "needs the app to read the records (tickets, orders, ...) and then act through the tools.")
    finally:
        app.terminate()
        world.close()
    print(f"\n{'ALL EVENTS RAN' if not problems else f'{problems} case(s) to fix'} "
          "(this does not check the rules; it checks that your app runs and reads the world right)")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
