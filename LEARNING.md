# Learning Journal — The Verified Delivery Harness

## COMMON

**Project goal:** a factory that turns a client's request into a checked, running app and keeps it right under live traffic (full version in PROJECT.md)
**Current design version:** v0 draft (see DESIGN.md)

**Main assumptions** (mark ✅ confirmed / ❌ wrong / ❓ untested)
- ✅ The traffic manager lives in the same harness program as the builder, behind one front door (the brief says so)
- ❓ Updating a running app in place is riskier than running a new version beside it and switching
- ❓ Two versions can share one database for in-progress work, so nothing has to be moved during a switch
- ❓ During a switch, new tickets could be queued and given to the new version (user's idea)
- ❓ (User's architecture) Builder builds from the document; a *different model* writes tests from the client's plan; the builder never sees the tests; a verifier reports only what's missed (not the test cases); loop until all pass
- ❌→ changed: (User's architecture) A human approves the built app before it is deployed — Sim Hours has no real client to look at an app, and on a change order the clock runs; user chose option A instead (see Day 1 decision)

**Important discoveries**
- Day 1: there are two MCP servers — Sim Hours' world (theirs) and our front door (ours)
- Day 1: the interim lets *anything* sit behind the front door (even a model answering from the brief); Wednesday grades the path + understanding, Friday grades building
- Day 1: but the final code submission needs a Halden Trail product repo **made by the harness**, and the harness must also run in a container with Sim Hours' model service — so Wednesday's choice affects Saturday

**Unresolved questions**
- A refund was started on v1 (waiting for approval) and the switch happens: who finishes it, and how do we make sure it is paid only once?
- Which policy applies to a refund decided before the change but approved after it? (The brief only says tickets *opened* after the change follow it — a question to ask the client's people.)
- Shared database vs. moving/queuing work during a switch — which is safer, and how do we test it?
- What do the real Sim Hours requests look like (exact fields)?
- Where will the harness run with a public https address?
- (User) Should a discovery agent flag what it's unsure about and keep a "bank" of questions/decisions, so the *client* decides (e.g. pending refund at a policy change: old or new policy) instead of us hard-coding?
- (User) Do we need an intent classifier, and do the two routes use different harnesses?
- (Day 2) A copied message replayed *within* 5 minutes still passes the signature check — the time window narrows replays but doesn't stop them; we rely on request_id memory in the traffic half (not built yet). Test it once traffic exists.
- (User, Day 2) Guardrail for prompt injection in customer messages: try a classifier model (Llama-based, via the Groq API) as an extra layer in the **app** — later, once the app reads customer text

**Learning debt** (things built but not yet understood — mostly from Ship mode)
- (Day 2) How "two copies at once" is made safe: `INSERT OR IGNORE` lets only one copy create the order-book row; the other waits for its answer. Matters: it's the core of "never pay twice".
- (Day 2) Why the app runs as a separate process on its own port, and what `/health` proves before the switch. Matters: blue-green questions in the interview.
- (Day 2) "deferred": answering *before* Sim Hours' deadline while the app keeps working. Matters: timeouts are graded.
- Option A (approve the checks, not each release) — chosen "without much understanding" (user's words); revisit with the chapter-6 video and a quiz question

**Word bank**
| Term | Plain-English meaning |
|---|---|
| Harness | Everything around the AI models that turns a request into a released, running, checked product |
| MCP server | A standard "menu of tools" another program can call over the web |
| Front door | Our MCP server that Sim Hours calls (orders + live requests) |
| HMAC signature | A tamper seal on each request proving it came from Sim Hours and is fresh |
| Idempotency | Doing the same request twice has the same effect as once (pressing a lift button five times calls one lift) |
| Blue-green release | Run the new version beside the old one; switch traffic once the new one is healthy |
| Mold | The versioned description the app is built from: rules, services, decisions, defaults |
| Holdout (hidden checks) | Tests kept where the code-writing agents can't read them — not yet |
| Coding harness | A tool that lets an AI model write code (e.g. Claude Code); our delivery harness can route each stage to one |
| Intent classifier | Code (often a model call) that reads a message and says what the person wants |
| Default (in the mold) | A decision we made ourselves because nobody answered; must be marked as ours, with a reason |
| Tunnel | A connection your laptop opens *outward* to a public service, so calls from the internet can come back in through it |
| SQLite | A whole database stored in one file; no separate database server |
| Specification gaming | Passing the letter of a test without doing what it was meant to check (e.g. hard-coding one test's answer) |
| Virtual time | The scenario's clock; all date rules use it, not the computer's clock — not yet |

---

## DAY 1 — Mon 14 Dec 2026

**Objective:** understand the brief before building anything
**Concepts met:** MCP server (❓), blue-green release (✅ explained back), idempotency (❓), two MCP servers (❓)
**What I assumed / predicted:**
- The harness and the traffic manager might be separate things we build
- On a policy change we might either update the old app or build a new version — unsure which
- Prediction for experiment 1 (`describe`): "the door checks the signature and secret; if correct the call passes, if not it won't allow it"
**What we implemented or experimented with:**
- Nothing yet at first. (Claude started coding too early; we deleted it on purpose to understand first.)
- Decided: front door in **Python standard library only** (option A, user's choice) so every raw message is visible; git set up (no commits yet)
- Experiment 1: `harness/frontdoor.py` (~100 lines) answers the MCP handshake (`initialize`), the menu (`tools/list`) and `describe`; logs every raw message to `var/logs/frontdoor.jsonl`. Called it with curl.
- Made an explainer page with the three diagrams: https://claude.ai/artifact/UBs9kenXJYzBwa7wEeXubj
**What actually happened:**
- `describe` returned `contract_version "1"`, name, version, repo_url, empty harnesses/models — inside a JSON-RPC envelope with the same `id` we sent
- The answer appears twice: as text (`content`) and as data (`structuredContent`) — MCP clients may read either
- A call is three messages, not one: handshake → menu → tool call
- Prediction vs. reality: user predicted the proof check (right idea, but **not built yet** — this version lets *anyone* in, curl had no secret); missed that `describe` is answered at the door and what it contains
**Failures and debugging:** Mermaid diagrams don't show in the terminal → diagrams now go on a web page
**What I learned:**
- Updating in place is like repairing a moving car with passengers in it: changes to a working system can break it while it's serving. Switching is also not free — work started on the old version (e.g. a refund) has to be handled.
**Decision changed:**
- Approval: **option A** — the person approves the mold + checks once; the gate releases automatically when checks pass (change orders don't wait for a person)
- Language: **Python** (user's main language). Database: **SQLite** (user asked about later migrations — answered: all DB code in one module, sandbox has no DB server). Tunnel for the public https address (new to the user)
**Why it changed:** Sim Hours has no live client to review an app; "change live early" is scored; the brief says people approve the checks, agents write the code
**Next experiment:** add the secret + HMAC signature check, then break it on purpose (wrong secret, old timestamp, changed body)
**Standup (2–3 sentences):** —

---

## DAY 2 — Tue 15 Dec 2026

**Objective:** add the two proofs (secret + signature) to the front door and break them on purpose — user runs the attacks themself
**Concepts met:** HMAC signature (❓), replay attack (❓), fail closed (❓)
**What I assumed / predicted:**
- (User) without an https address nobody outside can call us — partly right: the server listens on all interfaces, so anyone on the same Wi-Fi can already call it, and with a tunnel anyone with the URL can
**What we implemented or experimented with:**
- Front door checks `Authorization: Bearer <secret>` and `X-SimHours-Signature` (HMAC-SHA256 of "t.body", max age 300 s); refuses with 401 + reason; no secret configured → refuse everything
- `experiments/call.py`: makes a correct call, or breaks it (`--secret wrong`, `--age 600`, `--tamper`, `--no-auth`, `--sig-secret wrong`)
**What actually happened:**
- First correct call was **refused: "missing signature"**
- After the fix, the user ran all six calls themself (no predictions written down):
  correct → 200 · wrong secret → 401 "wrong or missing secret" · 10-min-old signature → 401 "signature too old (600 s)" · body changed after signing → 401 "signature does not match the body" · no proofs → 401 "wrong or missing secret" · right secret, wrong signing key → 401 "signature does not match the body"
- The door stops at the first failed proof (wrong secret never reaches the signature check)
- Honest limit: the signature is made with the *same* secret as the bearer header, so if the secret leaks, an attacker can sign too. What the signature adds is: this exact body, made recently (tamper + replay detection). Our log masks the secret so log readers can't steal it.
**Failures and debugging:**
- Cause: Python's urllib rewrote the header `X-SimHours-Signature` as `X-Simhours-Signature`; our code looked it up with exact capitals. HTTP header names are case-insensitive → fixed by lower-casing all header names. Would have failed the real contract check if Sim Hours' client capitalises differently.
- Side lesson: `pkill -f <pattern>` killed its own shell because the pattern was in its own command line
**What I learned:** —
**Decision changed:** none
**Why it changed:** —
- Why the signature matters (user, in their words): it doesn't protect a leaked secret; it protects against copied, old or changed messages. Effects explained: copied approval → double refund; old change order → wrong policy; changed amount → wrong payment.
- Tunnel: downloaded `cloudflared` 2026.12.0 into `bin/` (gitignored); quick tunnel gave a public https address. Through the internet: no proofs → 401, correct call → 200.
- Debugging: the new tunnel name first failed to resolve on this machine ("Name or service not known") although the tunnel was registered — WSL's DNS had cached the early "not found"; Cloudflare's public DNS already knew it; resolved itself within ~1 minute.
- Note: a quick-tunnel address **changes every time cloudflared restarts** → Sim Hours registration must be updated then.
- Front door restarted with no test secret: it now reads `var/secrets/registration_secret` and refuses everything until that file exists (fail closed).
- **Blocker:** Sim Hours website not reachable (Day 2) — can't register or run the contract check yet; user will ask the organisers. Tunnel stopped while not needed (address will change on restart).
- Order book (user, in their words): a repeated request_id gets the same answer as the first time — not an error, because Sim Hours may resend only because our first reply got lost.
- **Mode switched to Ship** (user: "let's build, test when they give access, we don't have time").
- **Built (Ship mode):** `store.py` (SQLite memory: orders, products, versions, deliveries = order book, events), `deploy.py` (start version as its own process, health check, switch the live pointer), `traffic.py` (the 4 steps; atomic "first copy wins" via INSERT OR IGNORE; answers "deferred" before the deadline if the app is slow), `orders.py` (submit_order/order_status; stand-in builder that deploys the fake app; change order = v2 beside v1, then switch), `apps/fake` (answers "handled", counts every call), `sim/fake_simhours.py` (plays a shift, 14 checks).
- Bug found by the fake shift: `event(kind, ..., kind=...)` name clash → renamed to `what`.
- Result: 14/14 checks pass, 4 runs in a row (incl. two copies of r-18 at the same instant → cooked once; 14 requests during the v1→v2 switch, none lost, none went back to v1).
- Not yet tested: a slow app (deferred answer), an app that crashes, restarting the harness mid-shift, the real Sim Hours field names.
- (User) "same model working and judging is not right, but no concrete reason". Reasons given *(Claude's explanation, not yet checked back)*: same misreading in code and check ($150 "up to"), same blind spots for attacks, self-preference of AI judges, gaming visible tests. Limit: different model ≠ proof → mutation + mold.
- (User) Use free APIs everywhere for now.
- Architecture page (built + builder design): https://claude.ai/artifact/NvjSz32XLcH4UDhDbR5C7Y · DESIGN.md v1
**Next experiment:** `llm.py` + one working free-API call, then the builder writes a refund app from a hand-written mold
**Standup (2–3 sentences):** —
