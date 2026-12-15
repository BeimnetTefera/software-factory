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
