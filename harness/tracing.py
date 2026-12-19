"""Langfuse traces (Day 6, D9 changed by the user: they want to SEE what Pi and the models did).

Off unless .env has LANGFUSE_PUBLIC_KEY + LANGFUSE_SECRET_KEY (+ LANGFUSE_HOST). Tracing never breaks the work:
every call here swallows its own errors. The graded record stays in files (ledger/, var/ledger/llm_calls.jsonl);
Langfuse is the viewer: graders can't open its links.

    pi_run(...)   one Pi run -> a trace: every model turn as a generation (model, tokens, cost) and every tool Pi
                  ran (read / write / edit / bash) as a tool span with its input and result
    llm_call(...) one llm.chat attempt -> a generation (discovery, examiner, the app's model calls)
"""
import os
import threading
from datetime import datetime, timezone

_client, _lock, _off = None, threading.Lock(), False


def client():
    global _client, _off
    if _off:
        return None
    with _lock:
        if _client is None:
            from . import env
            env.load()
            if not (os.environ.get("LANGFUSE_PUBLIC_KEY") and os.environ.get("LANGFUSE_SECRET_KEY")):
                _off = True
                return None
            try:
                from langfuse import Langfuse
                _client = Langfuse(public_key=os.environ["LANGFUSE_PUBLIC_KEY"], secret_key=os.environ["LANGFUSE_SECRET_KEY"],
                                   host=os.environ.get("LANGFUSE_HOST", "https://cloud.langfuse.com"), environment="harness")
            except Exception:
                _off = True
                return None
        return _client


def _ts(ms):
    try:
        return datetime.fromtimestamp(ms / 1000, tz=timezone.utc)
    except Exception:
        return None


def _text(message):
    out = []
    for c in (message or {}).get("content") or []:
        if isinstance(c, dict) and c.get("type") == "text":
            out.append(c.get("text", ""))
        elif isinstance(c, dict) and c.get("type") == "toolCall":
            out.append(f"[tool call] {c.get('name')} {str(c.get('arguments'))[:300]}")
    return "\n".join(out)


def pi_run(name, prompt, events, metadata=None):
    """Send one Pi run (its --mode json events) as a trace. Returns the trace URL, or None."""
    lf = client()
    if not lf:
        return None
    try:
        root = lf.start_observation(name=name, as_type="agent", input=prompt, metadata=metadata or {})
        tools = {}
        final = ""
        for ev in events:
            t = ev.get("type")
            if t == "turn_end":
                m = ev.get("message") or {}
                u = m.get("usage") or {}
                cost = (u.get("cost") or {}).get("total") if isinstance(u.get("cost"), dict) else None
                g = root.start_observation(name=f"{m.get('provider', '')}/{m.get('model', '')}", as_type="generation",
                                           model=m.get("model"), output=_text(m),
                                           usage_details={k: v for k, v in {"input": u.get("input"), "output": u.get("output")}.items() if isinstance(v, int)},
                                           cost_details={"total": cost} if isinstance(cost, (int, float)) else None,
                                           metadata={"stop": m.get("stopReason"), "error": m.get("errorMessage")},
                                           level="ERROR" if m.get("errorMessage") else None)
                g.end()
                final = _text(m) or final
            elif t == "tool_execution_start":
                tools[ev.get("toolCallId")] = root.start_observation(name=ev.get("toolName", "tool"), as_type="tool", input=ev.get("args"))
            elif t == "tool_execution_end":
                sp = tools.pop(ev.get("toolCallId"), None)
                if sp:
                    res = ev.get("result")
                    sp.update(output=str(res)[:4000], level="ERROR" if ev.get("isError") else None)
                    sp.end()
        for sp in tools.values():
            sp.end()
        root.update(output=final[:4000])
        root.end()
        lf.flush()
        return lf.get_trace_url(trace_id=root.trace_id)
    except Exception:
        return None


def llm_call(purpose, run_id, messages, provider, model, text, tokens_in, tokens_out, seconds, error=None):
    """One model call made through llm.chat, as a generation in its own trace (named by purpose)."""
    lf = client()
    if not lf:
        return
    try:
        g = lf.start_observation(name=purpose or "llm.chat", as_type="generation", model=model,
                                 input=[{"role": m.get("role"), "content": str(m.get("content"))[:3000]} for m in messages][-4:],
                                 output=(text or "")[:4000], metadata={"provider": provider, "run": run_id, "seconds": seconds},
                                 usage_details={k: v for k, v in {"input": tokens_in, "output": tokens_out}.items() if isinstance(v, int)},
                                 level="ERROR" if error else None, status_message=(error or None) and str(error)[:300])
        g.end()
    except Exception:
        pass
