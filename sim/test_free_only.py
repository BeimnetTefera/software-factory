"""FREE_ONLY=1 means no paid route anywhere: every role's route list has no OpenRouter entry, Pi refuses an
openrouter/ model, and escalation goes to the free Gemini key. No model is called.

    python3 -m sim.test_free_only
"""
import os
os.environ["FREE_ONLY"] = "1"
from harness import env
env.load()
os.environ["FREE_ONLY"] = "1"
from harness import llm, pi_builder, build_graph

ok = True


def check(name, cond, detail=""):
    global ok
    ok &= bool(cond)
    print(("PASS " if cond else "FAIL ") + name + (f"   ({detail})" if detail and not cond else ""))


for role in ("A", "B", "C", "I"):
    routes = llm._routes(role)
    check(f"role {role}: {len(routes)} routes, none paid", routes and not any(r[0] == "openrouter" for r in routes),
          [(r[0], r[3]) for r in routes])
check("Pi default models are free-key models", all(not m.startswith("openrouter/") for m in pi_builder.default_models(paid=True)))
check("escalation model is on the free key", not build_graph.ESCALATE_MODEL.startswith("openrouter/"), build_graph.ESCALATE_MODEL)
try:
    pi_builder.pi_task("/nonexistent", "x", "openrouter/google/gemini-3.1-pro-preview", 1, "t")
    check("Pi refuses a paid model", False)
except pi_builder.BuildError:
    check("Pi refuses a paid model", True)
print("\nALL PASS" if ok else "\nSOME FAILED")
raise SystemExit(0 if ok else 1)
