"""What the harness knows about a client's world, from that client's own records (harness v2).

    app_tools(pid)        the tools the APP's token sees (saved once per product: var/products/<pid>/world_tools.json)
    samples(pid)          real answers recorded for this client: discovery's looks + the live app's reads
    envelope(pid)         how this client's world wraps an answer (mockworld.learn_envelope over the samples)
    examples(pid)         per tool, up to 2 real payloads (unwrapped), for the examiner and for Pi
    event_kinds()         the delivery kinds this platform has sent so far, each with one real payload

Nothing here names a business. Week 2 copied Halden's world_examples.json to every client's builder: Larkspur's
Pi was told Halden's answer shape and its apps crashed on Larkspur's.
"""
import glob
import json
from pathlib import Path

from . import mockworld, store

ROOT = Path(__file__).resolve().parent.parent


def write_atomic(path, text):
    """Readers see the old file or the new one, never half of it. Larkspur rebuild t4: the builder rewrote
    world_tools.json while the examiner (running in parallel) read it, got an empty file and wrote no checks."""
    import os
    import tempfile
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    with os.fdopen(fd, "w") as f:
        f.write(text)
    os.chmod(tmp, 0o664)
    os.replace(tmp, path)


def read_json(path, tries=20):
    """Read a JSON file another step may be replacing. On the Windows drive (/mnt/c) a rename is not atomic: for a
    moment the file is missing (sim/test_atomic.py). Retry briefly instead of failing the step."""
    import time
    for i in range(tries):
        try:
            return json.loads(Path(path).read_text())
        except (FileNotFoundError, ValueError):
            if i == tries - 1:
                raise
            time.sleep(0.05)


def _prod(pid):
    return ROOT / "var" / "products" / pid


def app_tools(pid, refresh=False):
    path = _prod(pid) / "world_tools.json"
    if path.exists() and not refresh:
        return read_json(path)
    from .mcp_client import Client
    p = store.get_product(pid) or {}
    w = store.unj(p.get("world")) or {}
    if not (w.get("mcp_url") and w.get("app_token")):
        raise LookupError(f"{pid}: no saved tool list and no world to ask")
    try:
        tools = Client(w["mcp_url"], w["app_token"], name=f"worldinfo-{pid}").tools()
    except Exception as err:  # the world is gone or down: same answer as "nothing saved"
        raise LookupError(f"{pid}: no saved tool list and the world did not answer ({str(err)[:200]})")
    write_atomic(path, json.dumps(tools, indent=2))
    return tools


def save_tools(pid, tools):
    path = _prod(pid) / "world_tools.json"
    try:
        if path.exists() and read_json(path) == tools:
            return  # unchanged: don't rewrite a file another step may be reading
    except (FileNotFoundError, ValueError):
        pass  # could not compare: just write it
    write_atomic(path, json.dumps(tools, indent=2))


def samples(pid):
    """[(tool, answer)] of real answers recorded for this client."""
    out = []
    for f in sorted(glob.glob(str(ROOT / "conversations" / pid / "*.jsonl"))):
        for line in open(f):
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if d.get("kind") == "look" and d.get("tool") and isinstance(d.get("out"), dict):
                out.append((d["tool"], d["out"]))
    for f in [*glob.glob(str(ROOT / "ledger" / "runs" / f"{pid}-app-trace.jsonl")), *glob.glob(str(_prod(pid) / "samples.jsonl"))]:
        for line in open(f):
            try:
                d = json.loads(line)
            except ValueError:
                continue
            for r in d.get("reads") or []:
                if r.get("tool") and isinstance(r.get("out"), dict):
                    out.append((r["tool"], r["out"]))
            if d.get("tool") and isinstance(d.get("answer"), dict):
                out.append((d["tool"], d["answer"]))
    extra = _prod(pid) / "world_samples.json"  # e.g. a test world's recorded answers
    if extra.exists():
        out += [(s["tool"], s["answer"]) for s in json.loads(extra.read_text())]
    return out


def envelope(pid):
    """Learned only from answers of the APP's tools: discovery's own tools (view, ask_person) may be wrapped
    differently (Larkspur: view answers {ok, data:{run, scenario}}, app tools {ok, data:{status, response, tool}})."""
    try:
        names = {t["name"] for t in app_tools(pid)}
    except LookupError:
        names = None
    s = samples(pid)
    own = [(t, a) for t, a in s if names is None or t in names]
    return mockworld.learn_envelope(own or s)


def examples(pid, tool_names=None, per_tool=2, max_chars=1500):
    env = envelope(pid)
    ex = {}
    for tool, ans in samples(pid):
        if tool_names is not None and tool not in tool_names:
            continue
        if not isinstance(ans, dict) or ans.get("ok") is False or ans.get("error"):
            continue
        lst = ex.setdefault(tool, [])
        payload = mockworld.unwrap(env, ans)
        if len(lst) < per_tool and payload not in lst and len(json.dumps(payload)) <= max_chars:
            lst.append(payload)
    return ex


def event_kinds():
    """{kind: one real payload} from every delivery this harness has received (all clients: the platform's events)."""
    kinds = {}
    for f in glob.glob(str(ROOT / "ledger" / "runs" / "*-app-trace.jsonl")):
        for line in open(f):
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if d.get("what") == "in" and d.get("kind") and d["kind"] not in kinds:
                kinds[d["kind"]] = d.get("payload") or {}
    for f in glob.glob(str(ROOT / "deliveries" / "*.jsonl")):
        for line in open(f):
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if d.get("kind") and d["kind"] not in kinds:
                kinds[d["kind"]] = d.get("payload") or {}
    return kinds


def field_paths(examples, max_per_tool=14):
    """For each tool, how to read every field of what c.data() returns, as Python, from real answers:
    {"helpdesk_get_ticket": ['r["ticket"]["order_id"]', 'r["text"]', ...]}. Larkspur t7: free models read
    ticket["order_id"] from the top level (it is under "ticket") and crashed on every event."""
    out = {}
    for tool, answers in (examples or {}).items():
        seen = []

        def walk(x, path, depth):
            if len(seen) >= max_per_tool or depth > 4:
                return
            if isinstance(x, dict):
                for k, v in x.items():
                    walk(v, path + f'["{k}"]', depth + 1)
            elif isinstance(x, list):
                if path and f"{path}  (a list)" not in seen:
                    seen.append(f"{path}  (a list)")
                if x:
                    walk(x[0], path + "[0]", depth + 1)
            elif path and path not in seen:
                seen.append(path)
        for a in answers if isinstance(answers, list) else [answers]:
            walk(a, "", 0)
        if seen:
            out[tool] = ["r" + p for p in seen]
    return out


def field_paths_text(examples):
    lines = []
    for tool, paths in field_paths(examples).items():
        lines.append(f"- `r = c.data(\"{tool}\", ...)` -> " + ", ".join(f"`{p}`" for p in paths))
    return "\n".join(lines)
