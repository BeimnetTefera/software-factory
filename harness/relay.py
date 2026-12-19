"""The relay worker: our front door when Sim Hours can't call us (Relay transport, chosen Day 2).

Instead of waiting for calls, we fetch them, in a loop:
    endpoint_inbox_next (wait up to 20 s)  -> one item, or nothing
    endpoint_inbox_ack (message_id)        -> claim it, so no other poller takes it
    handle it by its kind:  call    -> the same handle_rpc() the HTTPS front door uses
                            health  -> describe
                            webhook -> an event for the app (approval.decided, refund.settled)
                            probe   -> "alive"
    endpoint_reply (message_id, output | error)
An item we don't ack comes back after 30 s with the same message_id. At most 4 polls may wait at once.
Nothing is signed over the relay: the relay key itself is the proof (it's in .env, never in code or logs).

The exact shape of each item isn't documented to us yet, so every item and our reply are written to
var/logs/relay.jsonl (tokens and secrets masked). The first health check tells us the real shape.

Run:  python3 -m harness.relay            (POLLERS=2 by default)
"""
import json
import os
import re
import sys
import threading
import time
from pathlib import Path

from . import env, frontdoor
from .mcp_client import Client, MCPError

CONFIG = json.loads(Path("config/simhours_relay.json").read_text())
LOG = Path("var/logs/relay.jsonl")
SECRETISH = re.compile(r"token|secret|key|authorization|password", re.I)
_log_lock = threading.Lock()
_answered = {}  # message_id -> the reply we sent: "the same message_id may come again: answer it once"
_answered_lock = threading.Lock()


def mask(obj):
    """Copy of obj with every token/secret value replaced: the world's tokens arrive inside submit_order."""
    if isinstance(obj, dict):
        return {k: ("***" if SECRETISH.search(k) and isinstance(v, str) else mask(v)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [mask(v) for v in obj]
    return obj


def log(what, data):
    with _log_lock:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with LOG.open("a") as f:
            f.write(json.dumps({"ts": time.time(), "what": what, "data": mask(data)}) + "\n")


# ---------------------------------------------------------------- one item
def _body(item):
    """The item's content. Field name unknown until first contact: try the likely ones."""
    for k in ("message", "request", "input", "payload", "body", "data", "call", "event"):
        if k in item:
            v = item[k]
            if isinstance(v, str):
                try:
                    return json.loads(v)
                except json.JSONDecodeError:
                    return v
            return v
    return item


def handle(item):
    """Return (output, error) for one inbox item."""
    kind = item.get("kind")
    body = _body(item)
    if kind == "health":
        return frontdoor.describe({}), None
    if kind == "probe":
        return {"ok": True, "contract_version": "1"}, None
    if kind == "webhook":
        from . import webhooks
        log("webhook", body)
        return webhooks.receive(item), None  # deduped on its own id, handed to the live app once
    if kind == "call":
        if isinstance(body, dict) and "method" in body:  # a whole JSON-RPC message
            msg = {"jsonrpc": "2.0", "id": body.get("id", 1), **body}
        else:  # a tool name + arguments
            if not isinstance(body, dict):
                return None, "call item without a tool name"
            name = body.get("tool") or body.get("name")
            args = body.get("arguments") or body.get("args") or body.get("input") or {}
            if name == "deliver" and item.get("deadline_ms"):  # this item's own deadline (epoch ms), not a fixed 60 s
                args = {**args, "_deadline_ms": item["deadline_ms"]}
            msg = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}}
        answer = frontdoor.handle_rpc(msg)
        if answer is None:
            return {}, None
        if "error" in answer:
            return None, answer["error"].get("message", "error")
        res = answer["result"]
        return res.get("structuredContent", res), None  # the tool's own output object
    return None, f"unknown item kind {kind!r}"


# ---------------------------------------------------------------- the loop
TRY_TIMEOUT_S = float(os.environ.get("RELAY_TRY_TIMEOUT_S", "6"))


def insist(client, tool, args, stop, deadline_ms=None):
    """The reply must get through: a handled item without a reply is a missed delivery.
    Day 7 (19 Dec): one endpoint_reply hung 67 s on a lossy network, then the connection dropped
    ("Remote end closed connection") -- not an MCPError, so it was never retried and deliver was lost.
    Now: short tries (6 s each, never past the deadline), retry on ANY network error, until the item's deadline."""
    end = deadline_ms / 1000 if deadline_ms else time.time() + 60
    i = 0
    while not stop.is_set():
        i += 1
        left = end - time.time()
        try:
            # at most half the time left: a hung try still leaves room for a second one (5 s health: 2.5 s + 2.5 s)
            client.call(tool, args, timeout=max(1.5, min(TRY_TIMEOUT_S, left / 2)))
            return True
        except MCPError as e:
            log("error", {"tool": tool, "try": i, "error": str(e)})
            if "refused (401" in str(e) or "refused (403" in str(e):
                return False
            if re.search(r"already|unknown message|not found", str(e), re.I):
                return True  # an earlier try did arrive (its answer was lost on the way back): done
        except Exception as e:  # timeouts, dropped connections, DNS, TLS handshakes
            log("error", {"tool": tool, "try": i, "error": repr(e)})
        if time.time() + 0.5 >= end:
            return False  # past the deadline: Sim Hours no longer waits for it
        stop.wait(min(0.5 * i, 2))
    return False


_workers = threading.BoundedSemaphore(int(os.environ.get("RELAY_WORKERS", "16")))


def _ack(client, mid):
    try:
        client.call("endpoint_inbox_ack", {"message_id": mid}, timeout=20)
    except Exception as e:  # a missed ack only means the item may be offered again; _answered repeats the reply
        log("error", {"error": f"ack for {mid}: {e}"})


def _work(client, n, item, stop):
    mid, started, error = item["message_id"], time.time(), None
    try:
        with _answered_lock:
            earlier = _answered.get(mid)
        if earlier:  # seen before: don't do the work again, repeat the same answer
            reply = earlier
        else:
            try:
                output, error = handle(item)
            except Exception as e:  # one bad item must not stop the worker
                output, error = None, f"harness error: {e}"
            reply = {"message_id": mid, **({"error": error} if error else {"output": output})}
            with _answered_lock:
                _answered[mid] = reply
        log("out", reply)
        sent = insist(client, "endpoint_reply", reply, stop, item.get("deadline_ms"))
        if not sent:
            log("error", {"poller": n, "error": f"reply for {mid} LOST after retries"})
        result = ("error" if "error" in reply else "ok") if sent else "LOST (reply never reached Sim Hours)"
        print(f"[poller {n}] {item.get('kind')} {mid} -> {result} ({time.time() - started:.2f} s)")
    except Exception as e:
        log("error", {"poller": n, "error": f"worker for {mid}: {e}"})
    finally:
        _workers.release()


def poller(client, n, stop):
    wait_s = CONFIG["poll"]["wait_s"]
    backoff = 1
    while not stop.is_set():
        try:
            got = client.call("endpoint_inbox_next", {"wait_s": wait_s}, timeout=wait_s + 20)
            item = got.get("item", got) if isinstance(got, dict) else None
            if not item or not isinstance(item, dict) or "message_id" not in item:
                backoff = 1
                continue  # nothing waiting: poll again
            mid = item["message_id"]
            log("in", item)
            # Day 3, real server: each call took 0.6-11 s (their server, busy). A health check (5 s deadline) waited a
            # whole call for the ack, then a second one for the reply: 9.3 s, endpoint_timeout. The relay's own
            # instructions only ask for endpoint_reply before the deadline; the ack now goes alongside, never in front.
            threading.Thread(target=_ack, args=(client, mid), daemon=True).start()
            # Day 3 dry run: a poller that works the item itself is stuck for the whole delivery (13 s), and a quick
            # order_status waited behind it past its 10 s deadline. Now: claim, hand to a worker, poll again at once.
            _workers.acquire()
            threading.Thread(target=_work, args=(client, n, item, stop), daemon=True).start()
            backoff = 1
        except MCPError as e:
            log("error", {"poller": n, "error": str(e)})
            print(f"[poller {n}] {e} (retry in {backoff} s)", file=sys.stderr)
            if "refused (401" in str(e) or "refused (403" in str(e):
                stop.set()  # a wrong key won't fix itself: stop everyone
                return
            stop.wait(backoff)
            backoff = min(backoff * 2, 30)
        except Exception as e:
            log("error", {"poller": n, "error": repr(e)})
            print(f"[poller {n}] {e!r} (retry in {backoff} s)", file=sys.stderr)
            stop.wait(backoff)
            backoff = min(backoff * 2, 30)


def main():
    sys.stdout.reconfigure(line_buffering=True)  # show each line at once, even when piped to a log
    env.load()
    key = os.environ.get("SIMHOURS_RELAY_KEY")
    if not key:
        sys.exit("SIMHOURS_RELAY_KEY is empty: put the relay key in .env")
    client = Client(os.environ.get("RELAY_URL", CONFIG["url"]), key)  # RELAY_URL: only for the fake relay test
    tries = int(os.environ.get("RELAY_CONNECT_TRIES", "30"))  # Day 6: Sim Hours stalled every handshake for minutes
    for attempt in range(1, tries + 1):  # Day 3: a network hiccup timed out the first connect and the relay quit
        try:
            info = client.connect()
            tools = client.list_tools()
            break
        except MCPError as e:
            if "refused (401" in str(e) or "refused (403" in str(e):
                sys.exit(f"could not connect to the relay: {e}")
            err = e
        except Exception as e:  # timeouts, DNS, connection reset
            err = e
        wait = min(5 * attempt, 30)
        print(f"connect try {attempt}/{tries} failed ({err}); trying again in {wait} s", file=sys.stderr)
        time.sleep(wait)
    else:
        sys.exit(f"could not connect to the relay after {tries} tries: {err}")
    print(f"connected to {info.get('serverInfo', {}).get('name', '?')} "
          f"(protocol {info.get('protocolVersion')}, session {'yes' if client.session else 'none'}); tools: {', '.join(tools)}")
    log("connected", {"server": info, "tools": tools})
    pollers = min(int(os.environ.get("POLLERS", "2")), CONFIG["poll"]["max_parallel_polls"])
    stop = threading.Event()
    threads = [threading.Thread(target=poller, args=(client, i, stop), daemon=True) for i in range(pollers)]
    for t in threads:
        t.start()
    print(f"{pollers} pollers waiting for Sim Hours. Ctrl+C to stop.")
    try:
        while any(t.is_alive() for t in threads):
            time.sleep(0.5)
    except KeyboardInterrupt:
        stop.set()
    print("relay worker stopped")


if __name__ == "__main__":
    from . import model_proxy, webhooks
    print(f"model proxy for apps on 127.0.0.1:{model_proxy.start()}")
    webhooks.resume()
    from . import build_graph
    print(f"build graphs resumed: {build_graph.resume_all()}")
    main()
