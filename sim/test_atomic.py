"""Harness v2: the examiner reads world_tools.json while the builder (in parallel) saves it. Rebuild t4 read an
empty file and wrote no checks. 300 saves against 300 reads must give 0 failed reads.

    python3 -m sim.test_atomic
"""
import json
import threading

from harness import worldinfo as W

PID = "atomic-test"
tools_a = [{"name": f"t{i}", "description": "x" * 200, "inputSchema": {}} for i in range(200)]
tools_b = tools_a[:150]
W.save_tools(PID, tools_a)
raw_misses = []
bad, stop = [], threading.Event()


def writer():
    try:
        for i in range(300):
            W.save_tools(PID, tools_a if i % 2 else tools_b)
    except Exception as e:
        bad.append(f"writer: {e!r}")
    finally:
        stop.set()  # the readers must always stop (a dead writer hung the test once)


def reader():
    while not stop.is_set():
        try:
            W.read_json(W._prod(PID) / "world_tools.json")
        except Exception as e:  # ANY failed read counts (the first version only counted JSON errors and missed these)
            bad.append(repr(e))


def raw_reader():  # the same read with no retry: shows the problem is real on this file system
    while not stop.is_set():
        try:
            json.loads((W._prod(PID) / "world_tools.json").read_text())
        except Exception as e:
            raw_misses.append(type(e).__name__)


threads = [threading.Thread(target=raw_reader), threading.Thread(target=writer), threading.Thread(target=reader), threading.Thread(target=reader)]
[t.start() for t in threads]
[t.join() for t in threads]
print(f"info: a plain read with no retry failed {len(raw_misses)} times ({sorted(set(raw_misses))})")
print(("PASS" if not bad else "FAIL") + f" 300 saves during reads: {len(bad)} failed reads")
print("\nALL PASS" if not bad else "\nSOME FAILED")
raise SystemExit(0 if not bad else 1)
