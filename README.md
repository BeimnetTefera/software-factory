# Week 2: a verified delivery harness (10 Academy, Sim Hours)

The harness takes an order from Sim Hours, learns the client's rules by asking their people, has a coding agent
build the app, checks it with hidden tests, runs it, and swaps in a changed version without dropping traffic.
How it works: `DESIGN.md`. What it achieved, and what each figure rests on: `RESULTS.md`, `CLAIMS.md`, `RELEASES.md`.

## How to start it
Linux (tested on WSL2 Ubuntu), Python 3.12, Node for Pi.
```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
sudo bash setup/make_builder_user.sh        # once: the separate Linux user Pi runs as (keeps it away from the checks)
cp .env.example .env && $EDITOR .env           # keys below
.venv/bin/python -u -m harness.relay        # connects to Sim Hours' relay and serves; Ctrl+C stops
```
Settings read from `.env` (names only; values are never committed): `SIMHOURS_RELAY_KEY`, `SIMHOURS_SECRET` (relay),
`OPENROUTER_API_KEY`, `GEMINI_API_KEY`, `GROQ_API_KEY` (+ `_2`.. extra keys), `MODEL_A_ROUTES`,
`MODEL_B_OPENROUTER`, `MODEL_C_OPENROUTER`, `GITHUB_BOT_TOKEN` + `GITHUB_BOT_OWNER` (product repos), `LANGFUSE_*` (optional tracing).
Optional: `BUILDER=handwritten` (release the hand-written app without Pi), `BUILD_MAX_ROUNDS` (default 3).

Useful while it runs:
```bash
.venv/bin/python -m harness.trace --list <product>       # every delivery: version, status, seconds
.venv/bin/python -m harness.trace <request_id>           # one delivery end to end
.venv/bin/python -m harness.trace --changeover <product> # the timed change-over
.venv/bin/python -m harness.trace --export <run_id>      # writes deliveries/<run_id>.jsonl
.venv/bin/python -m harness.records                      # rewrites RELEASES.md and results_measured.md
```

## Registered coding harness and models
| What | Tool / model | Where set |
|---|---|---|
| Coding harness (writes each product's app) | **Pi** coding agent (`pi` CLI), models Gemini 3 flash preview, Gemini 3.1 flash-lite | `harness/pi_builder.py` |
| Role A: discovery, mold, change reading, the app's decisions | OpenRouter Claude Haiku 5.5, GPT-6 Luna; Gemini 3.1 / 3.5 flash-lite; Groq gpt-oss-120b / 20b | `MODEL_A_ROUTES` |
| Role B: second reading of the mold | OpenRouter Claude Haiku 5.5, Gemini 3.5 flash-lite | `MODEL_B_*` |
| Role C: the examiner (hidden checks) | Groq gpt-oss-120b, OpenRouter GPT-6 Luna (never Gemini: Pi is Gemini) | `harness/llm.py` |

## Credit for reused code
- **LangGraph** and **langgraph-checkpoint-sqlite** (the build graph and its saves), **Langfuse** SDK (optional tracing).
- **Pi** coding agent: runs as a separate program; we only call its CLI.
- The harness code was written with **Claude Code** (an AI coding assistant) as pair programmer, under the
  author's decisions. The passages behind cited figures and decisions are in `docs/evidence.md`.
- No other third-party code is copied into the repo. The Python standard library does the rest (HTTP, SQLite, MCP client).

## Our own parts
Everything under `harness/` (relay, front door, discovery, mold checks, build graph, gate, mutation tests, deploy,
traffic, change-over, records), `apps/refund/` (the hand-written fallback app), `sim/` and `experiments/` (fake Sim
Hours worlds and relays for testing), `setup/`.

## Record files (graded)
| Folder / file | Contents |
|---|---|
| `ledger/<product>.jsonl` | every build stage run, per product |
| `ledger/llm_calls.jsonl` | every model call: stage, model, tokens, seconds (no prompt text) |
| `ledger/openrouter_usage.json` | paid model spend, read from OpenRouter |
| `ledger/halden-trail-4afccc-mutations.json` | planted bugs and which checks caught them |
| `conversations/<product>/` | the questions and answers that produced each mold, and each change order's reading |
| `deliveries/<run_id>.jsonl` | per Sim Hours run: request id, serving version, status, time |
| `checks/` | the examiner's hidden checks per product and order, the rules each covers (`checks/README.md`), and a gate record |
| `ledger/runs/` | the relay log of the Larkspur runs and each run's app trace (what the app read, decided and did) |
| `ledger/<product>-changeover.jsonl` | the timed change-over steps |
| `RELEASES.md`, `RESULTS.md`, `CLAIMS.md` | releases; cost, time and routing; claims and known gaps |
