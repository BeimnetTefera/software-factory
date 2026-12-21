"""Try Pi on any task, behind the same wall the builder uses, and see the trace in Langfuse.

    .venv/bin/python -m harness.try_pi "Write fizzbuzz.py and run it"            # free Gemini key
    .venv/bin/python -m harness.try_pi --paid "Write fizzbuzz.py and run it"     # GEMINI_PAID_API_KEY
    .venv/bin/python -m harness.try_pi --model google/gemini-3.1-flash-lite-preview "..."
    .venv/bin/python -m harness.try_pi                                          # interactive: one task per line

Each task runs as user `builder` in a fresh folder /home/builder/work/try-<time>, with read/write/edit/bash.
Prints Pi's answer, the files it made, turns, tokens, cost (when the provider reports it) and the Langfuse link.
"""
import argparse
import sys
import time
from pathlib import Path

from . import pi_builder, tracing


FALLBACK = "google/gemini-3.1-flash-lite-preview"


def _short(err):
    """Gemini's errors are JSON inside JSON: show only the human sentence."""
    import re
    m = re.search(r'\\?"message\\?":\s*\\?"([^"\\]{10,300})', str(err))
    return m.group(1) if m else str(err)[-300:]


def run(task, model, paid):
    ws = pi_builder.WORK / f"try-{time.strftime('%Y%m%d-%H%M%S')}"
    out = pi_builder._as_builder(f"mkdir -p {ws}", 30)
    if out.returncode:
        sys.exit(f"cannot make {ws} as builder: {out.stderr.strip()}")
    print(f"\n-> Pi ({model}, {'PAID' if paid else 'free'} key) in {ws} ...", flush=True)
    r = pi_builder.pi_task(ws, task, model, 600, "pi.try", paid=paid, metadata={"task": task[:200]})
    err = str(r["error"] or "")
    if "429" in err and model != FALLBACK:
        # Day 6: the free gemini-3-flash allows 20 requests a DAY; once used up, every task failed with a wall of JSON
        why = "used up for today (free tier: 20 requests/day)" if "PerDay" in err else "busy (requests per minute)"
        print(f"   {model} is {why} -> trying {FALLBACK}")
        return run(task, FALLBACK, paid)
    print("\n" + (r["text"] or "(no answer)"))
    files = sorted(p.relative_to(ws) for p in Path(ws).rglob("*") if p.is_file() and "__pycache__" not in p.parts)
    print(f"\nfiles: {', '.join(map(str, files)) or '(none)'}")
    print(f"turns {r['turns']} | tokens in {r['tokens']['input']} out {r['tokens']['output']} | cost ${r['cost']} | {r['seconds']} s"
          + (f" | ERROR: {_short(r['error'])}" if r["error"] else ""))
    print(f"trace: {r['trace_url'] or 'not sent (no LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY in .env)'}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("task", nargs="*")
    ap.add_argument("--model", default=None, help="default: flash-lite on the free key, gemini-3-flash with --paid")
    ap.add_argument("--paid", action="store_true", help="use GEMINI_PAID_API_KEY instead of the free key")
    a = ap.parse_args()
    print(f"Langfuse: {'on' if tracing.client() else 'off (add LANGFUSE_* to .env)'}")
    a.model = a.model or pi_builder.default_models(a.paid)[0]
    if a.task:
        return run(" ".join(a.task), a.model, a.paid)
    print("One task per line; empty line or Ctrl+D to stop.")
    for line in sys.stdin:
        if not line.strip():
            break
        run(line.strip(), a.model, a.paid)


if __name__ == "__main__":
    main()
