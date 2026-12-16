# Design

Diagrams are drawn on the explainer page (the terminal can't show them):
https://claude.ai/artifact/UBs9kenXJYzBwa7wEeXubj

## Current version: v0 (draft — not yet approved)

```
Sim Hours ──► Front door (one MCP server)
                 ├─ submit_order ──► Builder half ──builds & starts──► App v1, App v2 …
                 └─ deliver ───────► Traffic half ──sends to live────► App vN
App versions ──► World MCP (Sim Hours): people, help desk, payments, team chat
```

## Components
| Component | Responsibility (one line) |
|---|---|
| Front door | One MCP server Sim Hours calls: orders and live requests |
| Builder half | Ask people → mold → agents write code → hidden checks → release |
| Traffic half | Send each request to the live version; same request twice = same answer |
| App version | A separate small program per release; acts on the client's world |

## Version history

### v0 — 14 Dec 2026: first shape (from the brief, discussed, not approved)
- **What:** one harness program with a builder half and a traffic half; each app version runs as its own program; a policy change = new version beside the old one, then a switch (blue-green).
- **Why this shape:** the brief says the server that took the order also receives the traffic; and editing a running app mid-shift is like repairing a moving car with passengers in it.
- **Trade-offs:** two versions running at once must not both act on the same refund — how they share in-progress work is still open (see LEARNING.md unresolved questions).

---

## v1 — Tue 15 Dec 2026 (built, tested on fake Sim Hours)

Pictures: [docs/architecture.html](docs/architecture.html) · https://claude.ai/artifact/NvjSz32XLcH4UDhDbR5C7Y

**What changed from v0:** the front door, the traffic half and blue-green now exist as code
(`harness/frontdoor.py`, `traffic.py`, `deploy.py`, `store.py`, `orders.py`). The builder is a stand-in
that deploys `apps/fake`.

**Evidence:** `sim/fake_simhours.py`, 14/14 checks pass in 4 runs in a row (duplicates, two copies at the
same instant, 14 requests during a v1→v2 switch with none lost).

**Traffic half status:** core done. Missing: deferred answer test (slow app), `report_change_live`,
restart recovery, rollback on crash, stopping the drained version, and confirming field names against the real contract
check (the only item that needs Sim Hours).

**Builder design (next, not built):** discovery agent (model A) asks the client's people → mold (answered / our default / open)
→ builder (model A) writes the app in its own product repo ‖ wall ‖ examiner (model B, other family) writes hidden checks from
the mold → gate (plain code: run checks, mutation, health) → fail: feedback names the rule only, max N rounds → pass:
blue-green deploy. Ledger records every step.

**Trade-offs:** two model families cost more setup but give an independent second reading of the spec
(same-model judging shares misreadings and favours its own output). Free APIs locally; `llm.py` switches to
`SIMHOURS_MODEL_*` in the sandbox.

## v2 — Builder: three roles on LangGraph (Day 2, decided, not built)

**What changed from v1:** the examiner becomes three roles: **test writer** (model B, from the mold, every check
tagged with its rule id) → **test run** inside the gate (plain code) → **feedback writer** (examiner side of the wall)
that tells the builder *rule + symptom*, never test values, followed by a plain-code **leak filter**. The stage loop runs as a
**LangGraph** graph with a SQLite checkpointer (one thread per order). **No Pi:** the builder node is our own small
coding loop (the model returns files as JSON, our code writes them only inside the product repo and commits).
Guardrails at every handoff: schema-checked JSON out of every model, untrusted text marked as data, a filesystem wall
(not a prompt wall) around the checks.

**Why:** user's decisions. Separate test-writing from explaining failures (feedback precise but no leaks);
LangGraph so a stopped run resumes from the last finished step instead of starting over.

**Trade-off:** LangGraph is a new dependency to learn before Wednesday. A checkpoint is saved *after* a node, so a
node that crashes halfway runs again from its start: nodes must be safe to repeat (idempotent: same git commit, same app
start, ledger keyed by run + node + round). The traffic half stays outside the graph (own SQLite, no LangGraph).
Picture: https://claude.ai/artifact/NvjSz32XLcH4UDhDbR5C7Y (section 4)

## v3 — Builder: LangGraph + Pi (Day 3, decided by user, not built)

**What changed from v2:** the builder node is **Pi** (a coding agent), driven by the LangGraph stage loop, instead of
our own small coding loop with four file tools. Reverses Day 2's "No Pi". LangGraph stays the orchestrator
(checkpoint per node, one thread per order); Pi does the coding inside one node.

**Why (user):** Pi is a real coding agent; the builder may need bash for building (install packages, run the app).

**Open problem: keep Pi away from the hidden checks and the harness code.** Turning off Pi's bash closes the easy path
but is not enough on its own (a read tool can still be given any path, and code Pi writes runs later). Candidate
layers, to test Thursday:
1. **Separate Linux user** (strongest, simple): Pi runs as user `builder` that can read/write only the product folder;
   checks and harness owned by another user with mode 700. Bash can stay on: `cat ../checks/*` → "Permission denied".
   Works in Saturday's container if the image creates the user.
2. **Checks exist only during the gate**: written to a temp dir after Pi has exited, deleted after; the app is tested
   black-box over HTTP, so builder code never has the check files in its process.
3. **bwrap** (installed here) to mount only the product folder into Pi's view. May be blocked inside Sim Hours'
   container (unprivileged namespaces): try it, don't depend on it.
4. Pi's own tool list / hooks (bash off, path guard): only as an extra layer; confirm what Pi actually offers.
Plus: Pi gets only the model key and the product folder in its environment (deploy.py already strips harness keys).

**Not yet checked:** Pi is not installed (no Node.js inside WSL); how Pi is pointed at Groq / Sim Hours' model service.
`harness/tools.py` (our wall, 12/12) stays useful as the reference test for whatever Pi's wall becomes.
