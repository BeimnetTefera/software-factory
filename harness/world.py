"""world.py: the harness's own connection to a client's world (Sim Hours' pretend company).

Every order carries `world: {mcp_url, factory_token, app_token, expires_at}` (seen in the real contract check).
    factory_token -> the HARNESS uses it: ask the client's people, report build complete / change live
    app_token     -> the APP uses it later: help desk, payments (never given to discovery)

The world's tool names and argument names are not in any document we have, so nothing here is hard-coded:
we read tools/list (names + inputSchema) at run time, log it, and map our values onto the fields it asks for.
Every call and answer goes to var/logs/world.jsonl with tokens masked: the first real run teaches us the shapes.

Safety: discovery may only call tools that LOOK (see is_lookup). Anything that could change the world
(refund, close, report...) is refused here in plain code, whatever a model asks for.
"""
import json
import re
import time
from pathlib import Path

from .mcp_client import Client

LOG = Path("var/logs/world.jsonl")
SECRETISH = re.compile(r"token|secret|key|authorization|password", re.I)
LOOKUP = re.compile(r"^(view|list|get|read|describe|search|show|fetch|find|lookup|people|brief|card|doc|evidence)", re.I)
CHANGES = re.compile(r"refund|pay|close|reply|send|create|update|delete|cancel|approve|report|mark|post|write|issue|set", re.I)


def mask(obj):
    if isinstance(obj, dict):
        return {k: ("***" if SECRETISH.search(k) else mask(v)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [mask(x) for x in obj]
    return obj


def log(what, **data):
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a") as f:
        f.write(json.dumps({"ts": time.time(), "what": what, **mask(data)}, default=str) + "\n")


READ_NOUNS = re.compile(r"(returns|history)$", re.I)


def is_lookup(name):
    """A tool discovery may call on its own: its name starts like a read and contains no changing verb.
    Day 3, real run: tools carry a component prefix (helpdesk_get_ticket, payments_get_order). The prefix is not
    the verb, and "payments" is not a payment: judge the part after it."""
    if LOOKUP.match(name):
        return not CHANGES.search(name.replace("read", ""))
    if "_" not in name:
        return False
    rest = name.split("_", 1)[1]
    if CHANGES.search(rest.replace("read", "")):
        return False
    return bool(LOOKUP.match(rest)) or bool(READ_NOUNS.search(rest))


def pick_field(schema, candidates):
    """The first property of an inputSchema whose name matches one of our candidate names."""
    props = (schema or {}).get("properties", {})
    for c in candidates:
        for p in props:
            if p.lower() == c:
                return p
    for c in candidates:  # looser: contains
        for p in props:
            if c in p.lower():
                return p
    return None


class World:
    def __init__(self, world, order_id=""):
        if not world or not world.get("mcp_url") or not world.get("factory_token"):
            raise ValueError("order has no world.mcp_url / world.factory_token")
        self.order_id = order_id
        self.client = Client(world["mcp_url"], world["factory_token"], name="harness-discovery")
        self._tools = None

    def tools(self):
        if self._tools is None:
            self._tools = {t["name"]: t for t in self.client.tools()}
            log("tools", order=self.order_id, tools=list(self._tools.values()))
        return self._tools

    def find(self, *names):
        """The real name of a tool we know only roughly (ask_person, askPerson, people_ask...)."""
        tools = self.tools()
        for n in names:
            if n in tools:
                return n
        for n in names:
            key = n.replace("_", "").lower()
            for real in tools:
                if key in real.replace("_", "").lower():
                    return real
        return None

    def call(self, name, args, purpose=""):
        t0 = time.time()
        try:
            out = self.client.call(name, args)
            log("call", order=self.order_id, purpose=purpose, tool=name, args=args, out=out, seconds=round(time.time() - t0, 2))
            return out
        except Exception as err:
            log("call_error", order=self.order_id, purpose=purpose, tool=name, args=args, error=repr(err))
            raise

    def look(self, name, args):
        """Discovery's only way to call a non-question tool: refused unless it is a lookup."""
        if not is_lookup(name):
            raise PermissionError(f"discovery may not call {name!r}: not a lookup tool")
        return self.call(name, args, purpose="look")

    def ask(self, person, question):
        """Ask one of the client's people. Field names come from the tool's own schema."""
        name = self.find("ask_person", "askperson", "ask")
        if not name:
            raise LookupError(f"no ask_person-like tool; world offers {list(self.tools())}")
        schema = self.tools()[name].get("inputSchema", {})
        pf = pick_field(schema, ["person_id", "person", "name", "who", "to", "recipient", "id"])
        qf = pick_field(schema, ["question", "text", "message", "prompt", "ask", "q", "content"])
        if not qf:
            raise LookupError(f"can't tell which field of {name} holds the question: {json.dumps(schema)[:400]}")
        args = {qf: question}
        if pf:
            args[pf] = person
        return self.call(name, args, purpose="ask_person")
