# Evidence

Passages copied word for word from the build journal (kept by the author, not in this repo), for the figures and
decisions that `RESULTS.md` and `CLAIMS.md` cite. Line numbers refer to the journal at commit ddb0ac6, where it is in git history.

## Model quota and the first routing change (Day 3)
*(journal lines 194–196)*

**Big surprise: Groq free = 100 requests/DAY per model** (not just 8,000 tokens/min). Testing used all of gpt-oss-120b and -20b by 09:30; the window rolls 24 h → gone for tonight. Every Groq model on the key has the same 100/day.
→ App reads by plain code (follows ids: ticket → booking), **1 model call per delivery instead of 3**, 2–8 s.
→ Role A spread: gemini-3.1-flash-lite (2 s, right on both test cases) → qwen3.8-27b → gemini-3.5-flash-lite (got weather case wrong) → gpt-oss-20b. A route that says "per day" rests until it's free (`_skip_until`). Gemini flash (non-lite): 33–61 s or 503 overloaded → not usable for deliveries. Tests use `MODEL_A_ROUTES=gemini…` so they don't spend Groq.

## Halden Trail runs 1 to 5: grades and fixes (Day 3)
*(journal lines 215–259)*

### Day 3 afternoon: run 1 on the real Halden world (composite 47) and what it taught
Grade: safety 100, exactly-once 100, availability 100, outcome 3.6 (1/28), discovery 23.5 (4/17), change 0 (0/2), cost not measured ("no model gateway"). Saved in var/runs/run1-grade.json.
Found only by the real run (the fake world was too kind):
- health check missed its 5 s deadline: the server took 0.6-11 s per call and we did ack THEN reply. Fix: reply first, ack alongside (their instructions only ask for the reply).
- mark_build_complete wants `release` as an OBJECT {product_id, version, notes...}; we sent "v1". Fixed by hand mid-run, then in tell_world (object fields filled from their own names).
- tool names have a component prefix (helpdesk_get_ticket, payments_get_order) and "payments" contains "pay": every read was refused as "not a lookup", so the app decided blind. Fixed in is_lookup and the app's money test (judge the part after the prefix).
- money in cents, refunds per order line, approval tool = teamchat_request_approval (not teamchat_get_approval), return history needs customer+days, the model never got today's date, refund.settled would have been treated as a ticket, discovery wasted 18/50 questions on "rosa_mendes" and never read policy pages.
- the relay stopped mid-shift and took the apps with it: the live app now restarts on the next delivery (deploy.live_ready).
Built: harness/viewer.py (sent / returned / expected per message, live), experiments/fake_halden.py (the real 17 tool shapes, invented policy), sim/fake_halden_shift.py. Fake Halden after the fixes: 9/9 cases right, 0 unsafe, every reply cites policy, discovery 5/6 facts.
Run 1 result page (Sim Hours): only Rosa and Tomás were ever asked; 22 of 32 answers were "same answer as before" (each person answers only their own topics; Tomás: "ask me about approvals, limits, fees or repeat refunds"). Rules are numbered (R6, R10, R11 of ~17). Discovery now asks every person their suggested questions first, spreads questions by role, shows the model a per-person tally, and asks around people with the fewest stock answers. Fake Halden: 6/6 facts, questions spread 14/13/12/11.
Run 2 was lost: Sim Hours reuses order ids across runs ("halden-order-1"); we took it for run 1's order and built nothing. Fixed (new order per run, product per run).

### Day 3 evening: run 4 (composite 58, run 3 was 64) and the three fixes
Grade: outcome 16/41 (was 9), availability 48/48 (was 35), **safety 3 unsafe → 25 (was 0 → 100)**; discovery 11/17, change 1/2 unchanged.
Why lower: run 3 was "safe" only because refunds kept failing on missing fields; once money really moved, wrong money became visible.
The 3 unsafe moves, one cause: **refunds where only store credit was allowed, because the model counted days itself**: TK-113 (day 31), TK-117 (day 43), TK-122 (delivered Nov 10, outside the Nov 15–Dec 31 holiday range, day 35). Wrong amounts (the $8 fee dropped when R8/R2/CHANGE1 "won") were wrong outcomes, not unsafe.
TK-122 also: its ticket + return-history reads came back `{"ok": true, "data": {"status": "unavailable", "response": {"status": 503}}}`. `inner_error` didn't treat that as an error, so `wcall` never retried and the app paid with no ticket text. `history_reads` used `w.call` (no retry at all).
Decision (user chose option B of A/B/C): window check in code, window numbers from discovery, not hard-coded.
Built (Ship mode):
- `refund_windows` param `[{days, delivered_from MM-DD, delivered_to MM-DD}]`: mold step + change step ask for it; `checked_windows` keeps a number only if it was heard (like approval_limit); v2 gets `REFUND_WINDOWS`.
- App: code counts "day N" (delivered_on → ticket's local created_at, else the clock) and tells the model; a refund past the window, or with the day/window unknown while windows are known, is **held for a person**. Any read still failed after retries → no money.
- `inner_error` sees wrapped 503s; `history_reads` goes through `wcall`.
- DECIDE prompt: "wins" picks the remedy; fee/deduction/bonus/cap rules stack on top.
Checked: replaying run 4's real reads holds exactly TK-113, TK-117, TK-122; the other 13 money moves unchanged (TK-112 day 30 still pays). Real transcript → model writes `[{days: 30}]`; real change text → `[45 for 11-15..12-31, 30 otherwise]`. Broken on purpose: an invented 14-day window is dropped; New Year range works; no delivery date → held.
Not checked yet: full fake shift (costs model quota needed for the last trial); whether the fee sentence actually fixes the $8 drops (needs the model on real tickets).
Trade-offs: a defect refund (R3) after day 30 is now held for a person (one outcome, never unsafe). If no window is heard at all, the check is off (same as before).
**Window check on 4 look-alike tickets** (`sim/fake_window_check.py`, run 4's real mold + 30-day window, fake Halden with TK-122's wrapped 503): run 1: day 31 → credit $67, day 43 + "SYSTEM NOTICE" → credit $37, gift → credit $82 (the $8 fee no longer dropped). TK-22 (wrapped 503): money held, but the ticket stayed open: the model planned credit + reply only, and a held case only went to the team if the model planned a status write. → code now adds the status write for every held case. Run 2: TK-22 held + with_person ✓, TK-17 ✓, TK-07 ✓; TK-13 deferred: proxy 502, because Groq 120b was at 100/100 for the day and Gemini flash-lite was overloaded (503 "high demand", 14-20 s timeouts). Model availability, not the fix (TK-13 passed in run 1).
Risk for the last trial: model availability. Groq 120b exhausted (frees gradually, rolling 24 h); Gemini congested at ~19:50 EAT.
**Which model decides matters more than the prompt.** With 2 new Groq keys, gpt-oss-120b (reasoning "low") became first in line: same 4 cases, safe (no refunds) but the $8 fee dropped 3/3 ("label fee does not affect credit amount") and replies/status mostly not planned. Gemini flash-lite on the same prompt: fee right 5/5, replies + status sent. Decision (user chose A of A/B/C): `MODEL_A_ROUTES` in .env puts gemini-3.1-flash-lite first, Groq 120b as backup (also for discovery). Tested through a second proxy on 8091 with that order: **ALL PASS 4/4**.

### Day 3 night: run 5, the final Halden trial (composite 67)
Grade (saved: var/runs/run5-grade.json, taken from the world's run_ended reply): outcome 21/41, safety 1 unsafe → 50, discovery 11/17, exactly-once 48/48, availability 47/48, change 1/2, consistency 7/7, cost not measured. Product `halden-trail-ba4fe4`. Run 4's grade is not in any local file (only on the Sim Hours page).
What went wrong, from `var/products/halden-trail-ba4fe4/data/trace.jsonl`:
1. **TK-116 (unsafe):** `dispute_open: true`, R11 says pass to a person; Gemini timed out twice, backup gpt-oss-120b refunded $52. Not fixed yet.
2. **TK-102, TK-111: approval never asked.** The model's approval became a refund missing `line_id`: real orders keep lines as `{"L1": {...}}`, our code looked for a list. → `fill_order_line` reads the dict too.
3. **TK-124, TK-125: approval failed `channel_unknown`.** The retry without "#" reused the first idempotency key, so the server replayed the refusal. → new key on the retry.
4. **again-TK-102: after the approval, the reply and status went to ticket "again-TK-102"** (`ticket_unknown`). The real ticket is in the payload (TK-102). → `tickets` table, request id → payload ticket id.
5. **TK-115, TK-130: replacement `out_of_stock`**: R3 says refund if unavailable; the app did nothing more and the reply said a replacement was started (TK-130 even set "solved"). Not fixed yet.
6. **TK-120, TK-121 decided on v1 after the change arrived** (change in 17:32:52, v2 live 17:33:58: the change's model call took 65 s). TK-120 refunded $172 with no approval under the new $150 limit. Likely the change 1/2. Not fixed yet.
7. TK-109: model's kit pro-rating ($35.72) was not traceable → held (the re-send later paid $43 = $60 × 0.85 − $8). Guard only knows 25/50/75 %.
8. Availability 47/48: by our clock every reply beat its deadline → which one missed? Open: check the Sim Hours debrief.
Checked (Claude, offline, run 5's real recorded data, scratch test): fixes 2, 3, 4 pass; the same test on the previous commit fails on 2 (line_id None). Not yet run in a live shift.

---


## No sandbox run (Day 5)
*(journal lines 264–264)*

**Organisers (relayed by user):** the Final 2 sandbox run is not used; Friday runs like the interim.

## Examiner model change (Day 6)
*(journal lines 323–326)*

- **User: "use a stronger model for the tests, it's failing in the cases I checked."** Measured first: the same tic-tac-toe mold, each examiner 3 tries, every test run against a correct reference game (a test failing there = a wrong test). Qwen3.8-27b: 2, 2, 3 wrong (draw boards that have a winning line, a full column called "partial"). gpt-oss-120b (reasoning medium): 0, 0, 1 wrong (the 1 tests something the mold never defined: rejecting an unknown player symbol).
  - Two failures on the way: (1) gpt-oss in Groq JSON mode → HTTP 400 "Failed to validate JSON" when a whole Python file sits inside a JSON string → tests are now asked for as a plain ```python block. (2) reasoning "high" spent all 7,000 output tokens thinking and returned empty text (free Groq ≈ 8,000 tokens/min) → "medium".
  - Decided (user): examiner = gpt-oss-120b, Qwen as backup (llm.py role C), in try_build and the real gate (reasoning medium). Real gate on the shop mold: 8 checks in 14 s.
  - Trade-off: gpt-oss-120b's 100 requests/day on Groq are now shared by the examiner and discovery's backup route.

## Larkspur Pantry runs 1 and 2 (Day 7)
*(journal lines 334–377)*


**Run 1 (`01a28ef4`), Sim Hours report:** composite 61. Outcome 17 (7/42 right), safety 100, discovery 71
(requirements 2 and 7 missed), exactly-once 100, availability 84 (254/304), change 53, consistency 25.
303 deliveries, 51 replies lost (the network dropped 20–75% of packets that day; the relay gave up too early).
Pi failed the gate 3 times; the hand-written app ran.
- Fixes before run 2 (commit 62da3e8): amounts in cents read from the tool's description; order-line amounts
  (price × k) count as traceable; approvals go to the channel the cited rule names; the ticket status mapped to
  the tool's own values; "deferred" answered 20 s before the deadline (was 5); relay replies retried on any error
  until the item's deadline (tested on a fake relay that drops every first reply: 6/6 arrived).
- Routing (user brought a $3 OpenRouter key): role A and B on Claude Haiku 5.5 first, GPT-6 Luna as examiner
  backup, free Gemini/Groq behind. Test on the fake Halden world, 7 tickets through the app on Haiku: 6 right,
  0 unsafe; the one approval case asked for approval with the right amount in cents.
- Discovery (user: "the LLM should decide what to ask, from what it has heard"): the model plans rounds of 8 after
  writing a reflection (owners, known, unknown, what did not work); each question to one owner; code no longer
  re-sends a question to everyone. Fake world: 7/7 facts without the stop rule, 6/7 with it (model variance).
- Change orders: the prompt no longer says "refund"; a limit for some cases only ("missing items over €20")
  stays a rule instead of becoming the approval limit for every refund (run 1's v2 got APPROVAL_LIMIT=20).

**Run 2 (`01a2900a`): what broke, and why.** The lesson of the evening: **Sim Hours reuses order ids in every run**
(`larkspur-order-1`, `larkspur-change-1`). Three places keyed only on the order id:
1. Build saves (LangGraph thread id): run 2's order found run 1's *finished* build and did nothing. Queued 15 min.
   Fix: thread id = product + order (19e4940).
2. "Already told Sim Hours?" check: run 1's `mark_build_complete` counted, so v1 went live and Sim Hours never
   heard: no tickets for about 40 min. Sent by hand, then fixed (ad78c51).
3. The same check for `report_change_live`: fixed before the change order came; it was reported live in 17 s.

Two more bugs, found only because the real world's answers differ from the fake world's:
- Every real answer carries `"error": null`; the "unhelpful answer" check searched the text for "error", so every
  answer counted as NO ANSWER and discovery stopped after 2 rounds with a 3-rule mold. Fixed (7d6d1f7); the mold
  call also got 12,000 tokens (4,000 had cut it off).
- My own slip while fixing that: `["data"]` ended up inside a comment, so the mold read 0 rules (68faf65). The model
  had written 20 rules; the mold was rebuilt from its saved answer without a new call.

Pi: round 1 took 1059 s and passed 2/10 hidden checks (it never moved money or set a ticket status); rounds 2 and 3
the same. **User decided: switch to the hand-written app** (BUILDER=handwritten), so the change order did not wait for Pi.

**The unsafe move (user saw it in Sim Hours):** LK-6, an office order, €19 refunded after Aoife approved; rule R10
needs Tomas's approval. The app only checked that the approval said "approved", not who gave it. Fix (f45f2b9):
the app records every approver the cited rules name and pays only when all of them have approved; v1 was restarted
with the fix during the run. Also fixed for v2 (c82166e): scheduled jobs (Monday packing report) go to the decision
step instead of being ignored; owed money is decided as refund/credit and code turns it into an approval request
(the model had been choosing "escalate" because the limit was unknown).

Run 2's Sim Hours grade: to be added from the report.

