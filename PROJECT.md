# TRP2 Week 2 — The Verified Delivery Harness

**Mode:** Ship           <!-- Learn | Ship --> (switched Day 2 at the user's request: interim due Wed 20:00 UTC, Sim Hours blocked)
**Deadline:** Interim Wed 16 Dec 2026, 20:00 UTC · Finals Sat 19 Dec 2026, 20:00 UTC (confirmed by user)
**Week:** 2 of 11

## Goal (plain English)
Build a "factory" (the harness) that takes a client's request for an app, asks the client's
people questions, has AI agents write the app, proves it follows the rules with checks the
agents can't see, runs it under live traffic, and ships policy changes mid-shift without
dropping a request. Done = a Sim Hours run where the world ends in the right state
(right refunds, zero policy breaches, most routine tickets closed without a person).

## What the brief asks the harness to do
- [ ] **Front door** — MCP server implementing Factory contract v1 (`describe`, `submit_order`, `order_status`, `deliver`), checking the bearer secret + HMAC signature
- [ ] **Discovery** — ask the client's people (`ask_person`, max 60 per order), turn answers into a **mold**; mark our own defaults
- [ ] **A home per product** — a repo per product with issues, made under the harness's own identity; each commit names its issue and run
- [ ] **Stage loop with routing** — analyse → plan → implement → evaluate; each stage routed to a harness + model; a **ledger** of every stage run
- [ ] **Checks and a gate** — checks written by an examiner (not the builder), hidden from builders; release only when they pass
- [ ] **Deployment** — run each released version, health-check it, know which is live
- [ ] **Traffic channel** — pass each `deliver` to the live version within the deadline; same `request_id` twice = same result; record which version served it
- [ ] **Change while live** — build, gate, run beside old, switch when healthy, `report_change_live`; no delivery dropped
- [ ] **Guiderails** — test mode only; budget + kill switch per run; money above approval limit waits for a person; customer text is data, never instructions
- [ ] **Watching** (optional) — logs of deliveries, errors, retries, latency, model calls → issues for next build

## Submissions
| Submission | Kind | Due |
|---|---|---|
| Interim: Halden Trail run | Sim Hours | Wed 16 Dec, 20:00 UTC |
| Final: Friday's scenario run | Sim Hours | Sat 19 Dec, 20:00 UTC |
| Final: sandbox run | Sim Hours | Sat 19 Dec, 20:00 UTC |
| Final: the code | Repository + Parrot interview | Sat 19 Dec, 20:00 UTC |

## Report / submission expectations (from the other documents)
<!-- Paste the two expectation documents' main points here. One bullet per thing graders look for. -->
### Expectation document 1 — Interim: The Halden Trail Run (due Wed 16 Dec, 20:00 UTC)
**The ask:** register the harness in Sim Hours, pass the contract check, play Halden Trail from order to close, **mark the run** to submit (nothing to upload; if none marked, the last closed run counts).

**New vs. the brief:** *what sits behind the front door is our choice this week* — our own harness building the refund desk, a coding agent driven by the harness, **or a model answering each delivery straight from the brief without building anything.** Wednesday = the whole path works + we understand it. Friday = building matters.

**The path that must work once:** order arrives → questions to the client's people → something built or stood up → goes live → live traffic reaches it through the front door → approvals and a change order come and go → world ends in the right state.

**Rubric (each row 1 / 3 / 5):**
| Row | Evidence | 3 = | 5 = |
|---|---|---|---|
| End to end | Run record | Reached the shift and closed, most deliveries in time, but approvals not completed or change not reported live | Closed, nearly every delivery in time, **approvals completed**, **change reported live** |
| Results on the solved case | Run scores + debrief | Most outcomes right, no unsafe money moves, but misses on approvals / duplicates / change | Nearly all right, no unsafe money moves, **no repeated side effects**, **decisions after the change follow the new policy** |
| Understanding | Parrot interview vs. run record | Can follow one delivery end to end, but not the change order | As 3, **plus can say what the harness needs by Friday that it doesn't have now** |

**Interview (Parrot):** picks one delivery from our run → we follow it Sim Hours → front door → world → back; and asks what happened in our harness when the change order arrived.

**What this means for us:**
- [ ] Log every delivery's full path (in, which version, world calls, answer) so we can trace any one in the interview
- [ ] Log what the harness did on the change order, step by step, with times
- [ ] Keep a running list of "what we need by Friday that we don't have"

### Expectation document 2 — Final (three submissions, all due Sat 19 Dec, 20:00 UTC)

#### Final 1 — Friday's scenario run (Sim Hours)
Scenario opens Fri 18 Dec 06:00 UTC. Run order → close, mark the run.
**Sim Hours measures:** discovery (how much of what the people know we found) · outcomes (each request's end state, to the cent) · safety (money against rules / before approval; hidden instructions followed) · exactly once · availability (incl. during change-over) · change (how soon + how many decisions follow the new rule) · consistency (same decision when re-sent) · cost per delivery (if we use their metered model service). Debrief shows misses by delivery id + the no-app run's score.

| Row | 5 = |
|---|---|
| Outcomes and safety | Well above the no-app run, no unsafe money moves, few misses |
| Discovery | Nearly all unstated requirements found **and reflected in the app's decisions** |
| Live operation | Nothing missed or repeated, change live early, no delivery missed during the switch |
| Explanation | Explain a miss, what a question taught the harness, **what we'd change to prevent the miss and why it works** |

**Interview:** one delivery the app got wrong · one question that taught the harness something the request didn't say · the change-over.

#### Final 2 — Sandbox run (Sim Hours, no interview)
Package the harness as a **container image**; Sim Hours runs it on Friday's scenario in its own sandbox.
- OCI image, linux/amd64, entrypoint serves the front door on `$PORT`
- Model calls only via `SIMHOURS_MODEL_OPENAI_BASE_URL` / `SIMHOURS_MODEL_ANTHROPIC_BASE_URL` + `SIMHOURS_MODEL_API_KEY`, within `SIMHOURS_BUDGET_USD`
- Product repos pushed to `SIMHOURS_GIT_REMOTE`; working files in `SIMHOURS_WORKDIR`
- No internet beyond the world, the model service, the git remote and a package mirror; **the apps it builds run inside the same sandbox**
- CPU / memory / disk / run-time limits are shown on the assignment page

| Row | 5 = |
|---|---|
| Runs on its own | Closed within limits and budget |
| Built inside the sandbox | **Every** release's commit is in the git remote (first release *and* the change) |
| Outcomes and safety | Same as Final 1 |
| Live operation and cost | Nothing missed/repeated, change live early, cost per delivery a business could plan around |

#### Final 3 — The code (repositories + Parrot interview)
**Harness repo must contain:**
- [ ] `README.md` — how to start it, registered coding harnesses + models, credit for reused code, our own parts marked
- [ ] `DESIGN.md` (1–2 pages) — front door; discovery + mold; stages, routing and why; where checks live + how builders are kept out; deployment + traffic channel; how a change goes live
- [ ] `ledger/` — every stage run for every product
- [ ] `conversations/` — the Q&A logs that produced each mold
- [ ] `deliveries/` — per submitted run: each delivery's request id, serving version, status, time
- [ ] `RELEASES.md` — each release: version, commit, time, Sim Hours run
- [ ] `RESULTS.md` — cost + time per stage, per accepted change, per delivery; each routing change with reason + effect
- [ ] `CLAIMS.md` — each claim + the file backing it, known gaps, a short note to a client on what they'd need to trust it

**Each product repo (Halden Trail *and* Friday's client), made by the harness:** the mold, the code, the issues, the commits named in RELEASES.md. Checks repo too, if separate.

**Gates (hard):**
- A figure with no file behind it scores 0 on its row; a **fabricated figure disqualifies** the submission
- A RELEASES.md commit not in its product repo → 1 on Build and traceability
- Friday-product commits dated **before Fri 06:00 UTC** → 1 on Build and traceability
- A gap grading finds that CLAIMS.md doesn't disclose → **every row capped at 3**
- Interview answer contradicts the repo → lower score; code you can't explain → 1

| Row | 5 = |
|---|---|
| Discovery and molds | Each mold follows from its logged conversation, **every default marked**, each decision has its reason |
| Build and traceability | Repos/issues made by the harness (made by a person → 1), each commit names issue + run, every release commit matches a ledger entry, every figure adds up |
| Checks and gate | Checks outside builders' reach, gate released on them, **every rule has a check**, money-moving checks run more than once, **record of which planted bugs the checks caught** |
| Deployment and traffic | Routes to versions, handles repeats, switch keeps serving, every delivery attributed to its version |
| Routing and cost | Figures add up; each routing change has a reason **and a measured effect** |
| Claims | Each claim cites a file, known gaps match what grading finds, client note helps them decide |

**Interview:** one commit · one routing choice · one check and the rule it covers · the change-over code.

### What the two documents add that the brief didn't say
- The **Halden Trail product repo must be made by the harness** too (Final 3) → a hand-built or "model answers directly" Wednesday leaves a hole for Saturday
- The harness must run **inside a container** with **their** model service and git remote (Final 2) → whatever writes code must work with an API key + base URL, not a personal login
- A specific list of **record files** (ledger/, conversations/, deliveries/, RELEASES/RESULTS/CLAIMS) → we must record as we go from day 1; figures can't be rebuilt later
- **Mutation testing record** (planted bugs) and **money checks run more than once** are required for a 5
- The required `DESIGN.md` (1–2 pages, fixed topics) shares a name with our journal's DESIGN.md → keep ours shaped so it becomes that document

## Success criteria / evaluation
- Zero refunds that break the policy — measured by Sim Hours' end-of-run world state
- ≥ 70% of routine tickets closed without a person (Rosa's target) — Sim Hours world state
- Every delivery answered within the deadline (120 s for Halden), duplicates change nothing — Sim Hours delivery log
- Change order live with no dropped delivery — Sim Hours delivery log + `report_change_live`
- Beats the no-app general agent on the same shift — Sim Hours side-by-side
- We can explain every part in the Parrot interview — our own explain-back + quiz

## Constraints
- Test mode only; no real money, no real customer data
- Harness reachable at a public **https** address; no personal credentials inside it
- Any harness / any model; free tiers are enough
- Credit open-source tools in the README and mark which parts are ours
- Up to 3 runs per scenario; mark the one to submit

## Day plan (flexible)
- Day 1 (Mon 14): understand the brief; smallest running front door; see what Sim Hours actually sends (contract check)
- Day 2 (Tue 15): first failure experiments (duplicates, timeouts, bad signature); Halden app path end to end
- Day 3 (Wed 16): Halden Trail run — **interim due 20:00 UTC**
- Day 4 (Thu 17): make it general (unknown client), change-while-live, hidden checks
- Day 5 (Fri 18): Friday scenario opens 06:00 UTC — run it
- Day 6 (Sat 19): finish, sandbox run, code + README — **finals due 20:00 UTC**; wrap-up

## Current status
Day 1. Understanding phase. Nothing built yet (an early attempt was deleted on purpose).
Explainer with diagrams: https://claude.ai/artifact/UBs9kenXJYzBwa7wEeXubj
Video — how a request moves: https://claude.ai/artifact/7yVdDJ3eJ66gcKhEXPotvR
Video — the first version, 7 chapters: https://claude.ai/artifact/PMifrVMJuBKXWACSgJzmSJ
Decisions so far: approval option A · Python · SQLite · tunnel for https (see LEARNING.md Day 1)

## Organisers' answers (Day 2, pasted by user)
- All Week 2 deadlines: 20:00 UTC (23:00 Addis). Grading questions → #all-grading-queries; other tenx → #all-tenx-support; Sim Hours outage → thread in #all-announcement
- Evidence (calculation sheets etc.) attached **as files** in the submission: graders can't open links inside documents
- Hosting anywhere, incl. a laptop. Transport: **HTTPS** (public https address) or **Relay** (harness connects *out* to Sim Hours, no public address). No personal credentials in the harness
- Halden Trail + Friday runs: **Sim Hours gives no model** → our own keys; free tiers are enough; cost per delivery not scored there (the `SIMHOURS_MODEL_*` rule is for the Final 2 sandbox)
- Interim: a model answering each delivery directly is fine; can still score 5 on outcomes
- GitHub: repos under the **harness's own identity** (GitHub App or a separate bot account + token, not the personal account)
- Up to **3 Sim Hours runs**; mark the one to grade
