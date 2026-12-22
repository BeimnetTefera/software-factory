"""The builder's selfcheck.py: a crashing app (or one hiding a crash as 'handled') exits 1 and names it; a working
app exits 0. It is filled only from public example answers. No models.

    python3 -m sim.test_selfcheck
"""
import json
import subprocess
import tempfile
from pathlib import Path

from harness import pi_builder as P, worldinfo

ok = True


def check(name, cond, detail=""):
    global ok
    ok &= bool(cond)
    print(("PASS " if cond else "FAIL ") + name + (f"   ({detail})" if detail and not cond else ""))


APP = '''import json, os
from http.server import BaseHTTPRequestHandler, HTTPServer
from app.world_client import Client
c = Client(os.environ["WORLD_URL"], os.environ["APP_TOKEN"])
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(b'{"ok": true}')
    def do_POST(self):
        ev = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        t = c.data("helpdesk_get_ticket", {"ticket_id": ev["payload"]["ticket_id"]})
        MODE
        self.send_response(200); self.end_headers(); self.wfile.write(json.dumps({"status": "handled", "summary": summary}).encode())
HTTPServer(("127.0.0.1", int(os.environ["PORT"])), H).serve_forever()
'''
MODES = {"good": 'summary = "read order " + t["ticket"]["order_id"]',
         "crash": 'summary = "read order " + t["order_id"]',
         "hidden": 'try:\n            summary = t["order_id"]\n        except Exception as e:\n            summary = f"Unexpected error: {e}"'}
examples = {"helpdesk_get_ticket": [{"ticket": {"order_id": "O-1", "kind": "message"}, "text": "hi"}]}
tools = [{"name": "helpdesk_get_ticket", "inputSchema": {"properties": {"ticket_id": {}}, "required": ["ticket_id"]}}]
worldinfo.envelope = lambda pid: {"path": ["data", "payload"], "template": {"ok": True, "data": {"payload": "__payload__"}, "error": None}}
res = {}
for mode, line in MODES.items():
    d = Path(tempfile.mkdtemp())
    (d / "app").mkdir()
    (d / "app" / "__init__.py").write_text("")
    (d / "app" / "__main__.py").write_text(APP.replace("MODE", line))
    (d / "app" / "world_client.py").write_text(Path("harness/mcp_client.py").read_text())
    (d / "world_tools.json").write_text(json.dumps(tools))
    (d / "world_examples.json").write_text(json.dumps(examples))
    (d / "events.json").write_text(json.dumps({"ticket.created": {"ticket_id": "T-1"}}))
    (d / "mold.json").write_text("{}")
    for name, text in P.selfcheck_files("x").items():
        (d / name).write_text(text)
    res[mode] = subprocess.run(["python3", "selfcheck.py"], cwd=d, capture_output=True, text=True, timeout=120)
check("a working app: exit 0", res["good"].returncode == 0, res["good"].stdout[-600:] + res["good"].stderr[-600:])
check("a crashing app: exit 1 with its traceback", res["crash"].returncode == 1 and "KeyError" in res["crash"].stdout, res["crash"].stdout[-600:])
check("a crash hidden as 'handled': exit 1, called out", res["hidden"].returncode == 1 and "crash you caught" in res["hidden"].stdout, res["hidden"].stdout[-600:])
print("\nALL PASS" if ok else "\nSOME FAILED")
raise SystemExit(0 if ok else 1)
