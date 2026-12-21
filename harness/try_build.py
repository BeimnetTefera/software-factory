"""The whole build pipeline on any idea you type, small enough to watch step by step (Day 6).

    .venv/bin/python -m harness.try_build "a tic tac toe game"
    .venv/bin/python -m harness.try_build --paid "a tic tac toe game"

The same stages the harness runs for a real product, minus the shop world:
  1. QUESTIONS  model A (gpt-oss) asks you 3-5 questions about the idea; Enter keeps the suggested answer
  2. MOLD       model A turns idea + answers into rules R1.. and an interface (file, functions)  -> mold.json
  3. TESTS      model C (Qwen, another model family than Pi) writes hidden tests, one or more per rule.
                They are kept outside Pi's folder (~/.harness/checks/try/...): Pi never sees them.
  4. BUILD      Pi (Gemini) builds from BRIEF.md + mold.json, as user `builder`
  5. GATE       the hidden tests run against Pi's code (as builder, 60 s limit). Failures go back to Pi as
                rule + error message only (not the test code), up to 3 rounds.
  6. GITHUB     if you say yes: a private repo for it under the bot account, with Pi's commits
Every model call and every Pi run is traced in Langfuse; the folder paths are printed at the end.
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import llm, pi_builder as P

HIDDEN = Path.home() / ".harness" / "checks" / "try"
ROUNDS = 3
EXAMINER_REASONING = "medium"  # Day 6: "high" spent all 7,000 tokens thinking (free Groq ~8,000 tokens/min) and wrote nothing

RUNNER = r'''

# ---- runner added by the gate: runs every test_* function, prints one JSON line ----
if __name__ == "__main__":
    import json as _j, traceback as _t
    _res = []
    for _n, _f in sorted(globals().items()):
        if _n.startswith("test_") and callable(_f):
            try:
                _f()
                _res.append({"test": _n, "ok": True})
            except Exception as _e:
                _res.append({"test": _n, "ok": False, "error": f"{type(_e).__name__}: {str(_e)[:300]}",
                             "where": _t.format_exc().strip().splitlines()[-3][:200]})
    print("GATE_RESULT " + _j.dumps(_res))
'''


def ask_model(role, system, user, required, purpose, reasoning=None):
    r = llm.chat(role, [{"role": "system", "content": system}, {"role": "user", "content": user}],
                 json_mode=True, required=required, purpose=purpose, run_id="try_build",
                 max_tokens=12000 if reasoning else 4000, timeout=180, reasoning=reasoning)
    return r["data"]


def step(n, title):
    print(f"\n\033[1m[{n}] {title}\033[0m", flush=True)


def questions(idea):
    step(1, "QUESTIONS (model A asks you about the idea)")
    d = ask_model("A", "You are the discovery step of a software builder. Before anything is built, ask the person who "
                  "wants it 3 to 5 short questions whose answers change what gets built (rules, behaviour, edge cases, "
                  "how it is used). For each give a sensible suggested answer. JSON: "
                  '{"questions": [{"q": "...", "suggested": "..."}]}', f"The idea: {idea}", ["questions"], "try_build.questions")
    answers = []
    for i, q in enumerate(d["questions"][:5], 1):
        print(f"  Q{i}. {q['q']}\n      (Enter = {q.get('suggested')})")
        try:
            a = input("      > ").strip()
        except EOFError:
            a = ""
        answers.append({"q": q["q"], "a": a or q.get("suggested"), "default_used": not a})
    return answers


def mold(idea, answers):
    step(2, "MOLD (model A writes the rules and the interface)")
    d = ask_model("A", "You write the MOLD: the exact spec a coding agent builds from and a tester tests against. "
                  "Pure Python 3 standard library, one file. Keep all logic in plain functions that can be imported and "
                  "called without starting anything interactive; the interactive part (if any) runs only under "
                  "if __name__ == '__main__'. Every rule must be testable by calling the functions. JSON: "
                  '{"name": "short-kebab-name", "goal": "one sentence", "file": "app.py", "run": "python3 app.py", '
                  '"rules": [{"id": "R1", "text": "..."}], '
                  '"functions": [{"name": "...", "signature": "def f(x: list) -> str", "does": "...", "examples": ["f([1]) == \'a\'"]}]}',
                  f"Idea: {idea}\nThe person's answers:\n" + "\n".join(f"- {x['q']} -> {x['a']}" for x in answers),
                  ["name", "rules", "functions", "file"], "try_build.mold")
    d["name"] = re.sub(r"[^a-z0-9-]", "-", str(d["name"]).lower())[:40].strip("-") or "app"
    d["idea"], d["answers"] = idea, answers
    for r in d["rules"]:
        print(f"  {r['id']}: {r['text']}")
    for f in d["functions"]:
        print(f"  fn {f['signature']}  -- {f.get('does', '')}")
    return d


def tests(m):
    step(3, "HIDDEN TESTS (model C, another model family, writes them; Pi never sees them)")
    # Day 6: plain text, not JSON mode: gpt-oss fails Groq's JSON check when a whole Python file is inside a string
    r = llm.chat("C", [{"role": "system", "content":
                        "You are the examiner. Write hidden tests for the spec below, as ONE Python file using only the "
                        f"standard library. It starts with: from {m['file'][:-3]} import * . Write plain functions named "
                        "test_<ruleid>_<what>() that use assert with a helpful message; at least one per rule, 8-16 in all, "
                        "including edge cases. Call only the functions in the spec, with exactly their signatures. No input(), "
                        "no printing, no test framework. BEFORE writing each expected value, work it out step by step "
                        "(e.g. check every row, column and diagonal of a board) so no expected value is wrong; a wrong test "
                        "punishes correct code. Do not test behaviour the spec does not define. "
                        "Answer with only the file, in one ```python block."},
                       {"role": "user", "content": json.dumps({k: m[k] for k in ("goal", "file", "rules", "functions")}, indent=1)}],
                 purpose="try_build.tests", run_id="try_build", max_tokens=7500, timeout=180, reasoning=EXAMINER_REASONING)
    blk = re.search(r"```(?:python)?\n(.*?)```", r["text"], flags=re.S)
    code = blk.group(1) if blk else r["text"]
    print(f"  examiner: {r['provider']} {r['model']}, {r['seconds']} s")
    names = re.findall(r"^def (test_\w+)\(", code, flags=re.M)
    print(f"  {len(names)} tests: " + ", ".join(names))
    return code, names


def brief(m, ws):
    lines = [f"# Build: {m['goal']}", "", f"Write `{m['file']}` (Python 3, standard library only). Run with `{m['run']}`.",
             "Keep logic in importable functions; anything interactive only under `if __name__ == '__main__':`.",
             "Importing the file must not start the game/program or wait for input.", "", "## Rules"]
    lines += [f"- **{r['id']}** {r['text']}" for r in m["rules"]]
    lines += ["", "## Functions (exact names and signatures; a hidden tester calls them)"]
    for f in m["functions"]:
        lines.append(f"- `{f['signature']}`: {f.get('does', '')}" + (f"  e.g. {'; '.join(f.get('examples') or [])}" if f.get("examples") else ""))
    lines += ["", "If FEEDBACK.md exists, it lists what the hidden tests found wrong last round: fix those first.",
              "Check your work by running it. When done, say in one line what you built."]
    (ws / "BRIEF.md").write_text("\n".join(lines) + "\n")
    (ws / "mold.json").write_text(json.dumps(m, indent=2))


def gate(ws, test_code, test_file):
    """Run the hidden tests as builder. The test file is in Pi's folder only while it runs."""
    tmp = ws / "_gate_hidden_tests.py"
    shutil.copy(test_file, tmp)
    try:
        out = P._as_builder(f"cd {ws} && timeout 60 python3 {tmp.name}", 90)
    finally:
        tmp.unlink(missing_ok=True)
    m = re.search(r"^GATE_RESULT (.*)$", out.stdout, flags=re.M)
    if not m:
        why = "timed out (importing the file probably started the program or waited for input)" if out.returncode == 124 \
            else (out.stderr.strip().splitlines() or ["no output"])[-1][:300]
        return [], why
    return json.loads(m.group(1)), None


def _git(ws, *args):
    return subprocess.run(["git", "-c", "safe.directory=*", "-c", "user.name=AntonBot-beimnet", "-c",
                           "user.email=AntonBot-beimnet@users.noreply.github.com", "-C", str(ws), *args],
                          capture_output=True, text=True)


def _commit(ws, msg):
    _git(ws, "add", "-A")
    _git(ws, "commit", "-qm", msg)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("idea", nargs="+")
    ap.add_argument("--paid", action="store_true", help="Pi uses GEMINI_PAID_API_KEY (gemini-3-flash)")
    a = ap.parse_args()
    idea = " ".join(a.idea)
    t0 = time.time()

    answers = questions(idea)
    m = mold(idea, answers)
    code, names = tests(m)

    stamp = time.strftime("%Y%m%d-%H%M%S")
    ws = P.WORK / f"try-{m['name']}-{stamp}"
    hid = HIDDEN / f"{m['name']}-{stamp}"
    hid.mkdir(parents=True, exist_ok=True)
    hid.chmod(0o700)
    test_file = hid / "test_hidden.py"
    test_file.write_text(code + RUNNER)
    (hid / "mold.json").write_text(json.dumps(m, indent=2))
    if P._as_builder(f"mkdir -p {ws}", 30).returncode:
        sys.exit(f"cannot make {ws} as builder")
    _git(ws, "init", "-q", "-b", "main")
    P._as_builder(f"printf '__pycache__/\\nFEEDBACK.md\\n' > {ws}/.gitignore", 30)
    brief(m, ws)
    print(f"\n  mold:  {ws}/mold.json  (+ BRIEF.md, what Pi reads)\n  tests: {test_file}  (hidden from Pi)")

    model = P.default_models(a.paid)[0]
    passed, results, traces = False, [], []
    for rnd in range(ROUNDS):
        step(4, f"BUILD round {rnd + 1}/{ROUNDS}: Pi ({model}, {'paid' if a.paid else 'free'} key)")
        r = P.pi_task(ws, "Read BRIEF.md and mold.json (and FEEDBACK.md if it exists), then build exactly that.",
                      model, 600, f"try_build.pi {m['name']} round {rnd + 1}", paid=a.paid,
                      metadata={"idea": idea, "round": rnd + 1})
        traces.append(r["trace_url"])
        print(f"  Pi: {r['text'][-300:] or '(no answer)'}\n  {r['turns']} turns, {r['seconds']} s, ${r['cost']}"
              + (f"  ERROR: {str(r['error'])[-200:]}" if r["error"] else ""))
        _commit(ws, f"round {rnd + 1}: {m['goal'][:60]} (built by Pi, {model})")

        step(5, "GATE (hidden tests run against Pi's code)")
        results, crash = gate(ws, code, test_file)
        if crash:
            print(f"  could not run the tests: {crash}")
            fb = [f"The hidden tests could not run: {crash}"]
        else:
            for x in results:
                print(f"  {'PASS' if x['ok'] else 'FAIL'}  {x['test']}" + ("" if x["ok"] else f"   {x['error'][:120]}"))
            ok = sum(x["ok"] for x in results)
            print(f"  -> {ok}/{len(results)} passed")
            passed = results and ok == len(results)
            fb = [f"- {x['test'].split('_')[1] if '_' in x['test'] else ''} {x['test']}: {x['error']}" for x in results if not x["ok"]]
        if passed:
            break
        fbtext = "# What the hidden tests found wrong (fix these)\n\n" + "\n".join(fb) + "\n"
        P._as_builder(f"cat > {ws}/FEEDBACK.md <<'EOF'\n{fbtext}EOF", 30)

    step(6, "RESULT")
    print(f"  {'PASSED the gate' if passed else 'did NOT pass the gate'} after {rnd + 1} round(s), {time.time() - t0:.0f} s total")
    print(f"  code:  {ws}/{m['file']}   play it: cd {ws} && python3 {m['file']}")
    print(f"  mold:  {ws}/mold.json\n  tests: {test_file}")
    for i, t in enumerate(traces, 1):
        print(f"  trace round {i}: {t or 'Langfuse off'}")
    (hid / "result.json").write_text(json.dumps({"passed": passed, "rounds": rnd + 1, "results": results, "traces": traces}, indent=2))
    try:
        yes = input("\n  Push it to GitHub as a private repo under the bot account? [y/N] ").strip().lower() == "y"
    except EOFError:
        yes = False
    if yes:
        from . import github
        name = f"try-{m['name']}"
        repo = github.ensure_repo(name, m["goal"][:200], private=True)
        sha = github.push(ws, name)
        print(f"  pushed: {repo['html_url']}  ({sha[:10]})")


if __name__ == "__main__":
    main()
