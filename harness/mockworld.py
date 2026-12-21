"""A stand-in for ANY client's world, built from that client's own tools and recorded answers (harness v2).

Week 2's gate tested every client against one fake shop (experiments/fake_halden.py): Larkspur's apps were checked
against Halden's tools and Halden's answer shape. Here nothing is about any one business:

    tools      the client's own tools/list (names, descriptions, inputSchema), as the app's token sees them
    envelope   how the client's world wraps every answer, learned from real answers discovery recorded
               (Halden: {ok, data:{...}, error, grade}; Larkspur: {ok, data:{status, replayed, response:{...}, tool}, ...})
    seed       per check: what each tool answers, written by the examiner in the payload shape of the real answers

Every call the app makes is recorded (tool, arguments, answer, which delivery it belonged to). The gate's judge works
only from that log, so it can test any business: "this tool must / must not be called, with these arguments".

A tool is a WRITE when it is not a lookup (world.is_lookup). A write that repeats an idempotency key the world
already saw answers the first result again and is marked a replay (no second effect), like the real worlds do.
"""
import copy
import json
import re
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .world import is_lookup

PAYLOAD = "__payload__"
TOOL = "__tool__"
KNOWN_PAYLOAD_KEYS = ("response", "data", "result", "payload", "body")
IDEM = re.compile(r"idempot|dedup|request_key", re.I)


# ------------------------------------------------------------------ the envelope
def _paths(obj, prefix=(), depth=0):
    """Every path to a dict inside obj (the root included), up to depth 3."""
    if isinstance(obj, dict):
        yield prefix
        if depth < 3:
            for k, v in obj.items():
                yield from _paths(v, prefix + (k,), depth + 1)


def _get(obj, path):
    for k in path:
        obj = obj[k]
    return obj


def _siblings_fit(samples, path):
    """Along `path`, every other key holds a scalar that is the same in every sample, or the tool's own name."""
    for i in range(len(path)):
        level = path[:i]
        keys = set.intersection(*(set(_get(a, level)) for _, a in samples))
        for k in keys - {path[i]}:
            vals = [_get(a, level)[k] for _, a in samples]
            if any(isinstance(v, (dict, list)) for v in vals):
                return False
            if len({json.dumps(v) for v in vals}) > 1 and not all(v == t for (t, _), v in zip(samples, vals)):
                return False
    return True


def learn_envelope(samples):
    """samples: [(tool, answer)] of successful answers. Returns {"template", "path", "how"}: the template is one
    answer with the payload replaced by PAYLOAD and the tool-name fields by TOOL."""
    good = [(t, a) for t, a in samples if isinstance(a, dict) and a.get("ok") is not False and not a.get("error")]
    if good:  # keep the usual wrapper only (a recorded exception or an odd answer must not hide the shape)
        from collections import Counter
        usual = Counter(tuple(sorted(a)) for _, a in good).most_common(1)[0][0]
        good = [(t, a) for t, a in good if tuple(sorted(a)) == usual]
    if len(good) >= 10:  # drop outliers: an answer whose wrapper differs from 90%+ of the others (Larkspur: 4 of 631
        from collections import Counter  # said ok:true outside and status:"error" inside)
        def scalars(a, pre=(), depth=0):
            for k, v in a.items():
                if isinstance(v, dict) and depth < 1:
                    yield from scalars(v, pre + (k,), depth + 1)
                elif not isinstance(v, (dict, list)):
                    yield pre + (k,), json.dumps(v)
        flat = [(t, a, dict(scalars(a))) for t, a in good]
        keep = []
        for t, a, f in flat:
            odd = False
            for path, val in f.items():
                vals = Counter(g.get(path) for _, _, g in flat)
                top, n = vals.most_common(1)[0]
                if val != top and n >= 0.9 * len(flat) and val != json.dumps(t):
                    odd = True
                    break
            if not odd:
                keep.append((t, a))
        good = keep or good
    if not good:
        return {"template": PAYLOAD, "path": [], "how": "no recorded answers: the payload is the whole answer"}
    tools = {t for t, _ in good}
    if len(tools) >= 2:
        common = None
        for _, a in good:
            ps = set(_paths(a))
            common = ps if common is None else common & ps
        cands = [p for p in common if _siblings_fit(good, p)
                 and len({json.dumps(_get(a, p), sort_keys=True) for _, a in good}) > 1]
        # the payload sits at the deepest path where the answers still differ and the wrapper around it does not
        cands = [p for p in cands if not any(len(q) > len(p) and q[:len(p)] == p for q in cands)] or cands
        path = max(cands, key=len) if cands else ()
        how = f"compared answers of {len(tools)} tools"
    else:
        a = good[0][1]
        path = ()
        while isinstance(a, dict):
            k = next((k for k in KNOWN_PAYLOAD_KEYS if isinstance(a.get(k), dict)), None)
            if not k:
                break
            path, a = path + (k,), a[k]
        how = "one tool recorded: followed the usual payload keys"
    t, ans = good[0]
    tpl = copy.deepcopy(ans)
    if path:
        parent = _get(tpl, path[:-1])
        parent[path[-1]] = PAYLOAD
    else:
        tpl = PAYLOAD

    def mark(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if v == t:
                    o[k] = TOOL
                else:
                    mark(v)
    mark(tpl)
    return {"template": tpl, "path": list(path), "how": how}


def wrap(env, tool, payload, replayed=False):
    def fill(o):
        if o == PAYLOAD:
            return payload
        if o == TOOL:
            return tool
        if isinstance(o, dict):
            return {k: (replayed if replayed and "replay" in k.lower() and isinstance(v, bool) else fill(v)) for k, v in o.items()}
        return o
    return fill(copy.deepcopy(env["template"]))


def unwrap(env, answer):
    """The payload inside a real answer (to show the examiner the shape it must seed)."""
    try:
        return _get(answer, env["path"]) if env["path"] else answer
    except (KeyError, TypeError):
        return answer


def error_answer(env, code, message):
    tpl = env["template"]
    if isinstance(tpl, dict) and ("ok" in tpl or "error" in tpl):
        body = {k: v for k, v in tpl.items()}
        if "ok" in body:
            body["ok"] = False
        body["error"] = {"code": code, "message": message}
        for k in ("data", "result", "response"):
            if k in body:
                body[k] = None
        return body
    return {"error": {"code": code, "message": message}}


# ------------------------------------------------------------------ matching
def same(want, got):
    """Does an actual value satisfy an expected one? Numbers equal, strings equal ignoring case, dicts by subset.
    {"$contains": "x"} = a string containing x; {"$any": true} = present with any value."""
    if isinstance(want, dict) and "$any" in want:
        return got is not None
    if isinstance(want, dict) and "$contains" in want:
        return isinstance(got, str) and str(want["$contains"]).lower() in got.lower()
    if isinstance(want, dict):
        return isinstance(got, dict) and all(same(v, got.get(k)) for k, v in want.items())
    if isinstance(want, bool) or isinstance(got, bool):
        return want == got
    if isinstance(want, (int, float)) and isinstance(got, (int, float, str)):
        try:
            return abs(float(want) - float(got)) < 1e-6
        except ValueError:
            return False
    if isinstance(want, str) and isinstance(got, (str, int, float)):
        return want.strip().lower() == str(got).strip().lower()
    if isinstance(want, list):
        return isinstance(got, list) and len(want) == len(got) and all(same(a, b) for a, b in zip(want, got))
    return want == got


# ------------------------------------------------------------------ the world
def is_write(tool):
    return not is_lookup(tool)


class MockWorld:
    """One world per gate run; reset() before every check."""

    def __init__(self, tools, envelope, port=0):
        self.tools = {t["name"]: t for t in tools}
        self.env = envelope
        self.lock = threading.Lock()
        self.reset({})
        world = self

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                msg = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                m, mid = msg.get("method"), msg.get("id")
                if m == "notifications/initialized" or mid is None:
                    return self._send(202, b"")
                if m == "initialize":
                    return self._send(200, {"jsonrpc": "2.0", "id": mid, "result": {"protocolVersion": "2025-06-18",
                                      "capabilities": {"tools": {}}, "serverInfo": {"name": "mock-world", "version": "2"}}},
                                      sid=uuid.uuid4().hex)
                if m == "tools/list":
                    return self._send(200, {"jsonrpc": "2.0", "id": mid, "result": {"tools": list(world.tools.values())}})
                if m == "tools/call":
                    p = msg.get("params") or {}
                    out, is_err = world.call(p.get("name"), p.get("arguments") or {})
                    res = {"content": [{"type": "text", "text": json.dumps(out)}]}
                    if is_err:
                        res["isError"] = True
                    else:
                        res["structuredContent"] = out
                    return self._send(200, {"jsonrpc": "2.0", "id": mid, "result": res})
                return self._send(200, {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": str(m)}})

            def _send(self, code, body, sid=None):
                raw = body if isinstance(body, bytes) else json.dumps(body, default=str).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                if sid:
                    self.send_header("Mcp-Session-Id", sid)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, *a):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", port), H)
        self.port = self.server.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}/mcp"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def reset(self, seed):
        with self.lock:
            self.seed = copy.deepcopy(seed or {})
            self.calls = []
            self.keys = {}
            self.delivery = None

    def mark(self, delivery):
        """Which delivery the next calls belong to (set by the gate before each POST /deliver)."""
        with self.lock:
            self.delivery = delivery

    def _seeded(self, tool, args):
        for entry in self.seed.get(tool) or []:
            want = entry.get("args") or {}
            if all(same(v, args.get(k)) for k, v in want.items()):
                return entry
        return None

    def call(self, tool, args):
        with self.lock:
            rec = {"tool": tool, "args": args, "delivery": self.delivery, "write": is_write(tool), "replay": False}
            self.calls.append(rec)
            if tool not in self.tools:
                rec["error"] = "unknown_tool"
                return error_answer(self.env, "unknown_tool", f"no tool named {tool}"), True
            schema = self.tools[tool].get("inputSchema") or {}
            missing = [k for k in schema.get("required") or [] if args.get(k) in (None, "")]
            if missing:
                rec["error"] = "invalid_args"
                return error_answer(self.env, "invalid_args", f"check arguments: missing {', '.join(missing)}"), True
            key = next((str(v) for k, v in args.items() if IDEM.search(k) and v not in (None, "")), None)
            if rec["write"] and key and (tool, key) in self.keys:
                rec["replay"] = True
                rec["answer"] = self.keys[(tool, key)]
                return wrap(self.env, tool, self.keys[(tool, key)], replayed=True), False
            entry = self._seeded(tool, args)
            if entry is None and not rec["write"]:
                rec["error"] = "not_found"
                return error_answer(self.env, "not_found", f"{tool}: nothing found for these arguments"), True
            if entry is not None and entry.get("error"):
                rec["error"] = str(entry["error"])
                return error_answer(self.env, str(entry["error"]), str(entry.get("message") or entry["error"])), True
            payload = copy.deepcopy((entry or {}).get("response")) if entry else {"status": "ok"}
            if rec["write"] and key:
                self.keys[(tool, key)] = payload
            rec["answer"] = payload
            return wrap(self.env, tool, payload), False
