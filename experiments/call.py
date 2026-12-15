"""Call the front door like Sim Hours does, or break the call on purpose.

    python3 experiments/call.py                    # a correct describe call
    python3 experiments/call.py --secret wrong     # 1. wrong secret
    python3 experiments/call.py --age 600          # 2. signature made 10 minutes ago (a replay)
    python3 experiments/call.py --tamper           # 3. body changed after signing
    python3 experiments/call.py --no-auth          # 4. no proofs at all
    python3 experiments/call.py --sig-secret wrong # 5. right bearer secret, signature made with a wrong key

The secret defaults to $SIMHOURS_SECRET, else "test-secret".
"""
import argparse
import hashlib
import hmac
import json
import os
import time
import urllib.error
import urllib.request

p = argparse.ArgumentParser()
p.add_argument("tool", nargs="?", default="describe")
p.add_argument("--url", default="http://localhost:8080/mcp")
p.add_argument("--secret", default=os.environ.get("SIMHOURS_SECRET", "test-secret"), help="secret in the Authorization header")
p.add_argument("--sig-secret", default=None, help="key used for the signature (default: same as --secret)")
p.add_argument("--age", type=int, default=0, help="pretend the signature was made this many seconds ago")
p.add_argument("--tamper", action="store_true", help="change the body after signing it")
p.add_argument("--no-auth", action="store_true", help="send no proofs at all")
a = p.parse_args()

body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                   "params": {"name": a.tool, "arguments": {}}}).encode()
t = int(time.time()) - a.age
key = (a.sig_secret or a.secret).encode()
sig = hmac.new(key, f"{t}.".encode() + body, hashlib.sha256).hexdigest()
if a.tamper:
    body = body.replace(b'"id": 1', b'"id": 2')  # a tiny change after signing

req = urllib.request.Request(a.url, data=body, method="POST")
req.add_header("Content-Type", "application/json")
if not a.no_auth:
    req.add_header("Authorization", f"Bearer {a.secret}")
    req.add_header("X-SimHours-Signature", f"t={t},v1={sig}")

try:
    with urllib.request.urlopen(req, timeout=10) as r:
        print("HTTP", r.status)
        print(json.dumps(json.loads(r.read()), indent=2))
except urllib.error.HTTPError as e:
    print("HTTP", e.code)
    print(e.read().decode())
except urllib.error.URLError as e:
    print("could not connect:", e.reason, "(is the front door running?)")
