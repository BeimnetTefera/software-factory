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
