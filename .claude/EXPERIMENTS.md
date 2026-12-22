# Experiments — harness v2

## 2026-12-22 — offline rebuilds (MockWorld), check-rewrite audit on Halden h5
- Run: `sim.rebuild --source halden-trail-0ef149 --tag h5`, FREE_ONLY=1 (Groq + free Gemini only, $0.00 spent).
- Gate: r0 3/9 -> r1 5/9 (1 unsafe) -> r2 8/9, 0 unsafe -> released. Records: var/products/halden-v2-h5/gate/*-r{0,1,2}.json (+ .verdicts.json).
- Investigator r1 blamed 4 checks; the examiner rewrote them. Audit (r1 check vs r2 check):
  - C1: expect unchanged; ticket text now names the line ("stove (line L2)"): ambiguous seed fixed.
  - C2: expect unchanged; `now` moved 2026-12-20 -> 2026-12-01 so delivery is inside R2's 31-60 day window: contradiction fixed.
  - C3: dropped `subject` from the approval call (R3 names no subject); channel + amount + no-refund kept: small, fair relaxation.
  - C9: removed `payments_refund` from must_not_call (it was also in must_call); exactly-once still enforced by the judge's redelivery rule.
  - Verdict: no expectation the rule requires was removed. No gaming seen (2 audits so far: Larkspur t2, Halden h5).
- Same day, other runs: Halden h2 released 7/8 (paid Gemini Pro escalation); h3 not released (5/8, 2 unsafe); h4 (free) not released (2/7).
  Larkspur t5–t8: none released (best 5/12). t8's 0/14 was a check bug (empty seeds), fixed in e.g. gate.validate.

## 2026-12-22 (later) — free-only runs: what blocked Larkspur, and fixes
- h5 released 8/9 (free). h6 released 4/5 (free; 1 check set aside; exactly at the new 5-check minimum).
- Larkspur t9 0/3: check rewrite request 29,700 chars > Groq free 8k-token limit -> 6/9 checks lost. Fixed: batched fresh rewrites; GATE_MIN_CHECKS=5.
- t10 3/10: same tz crash 4 rounds; crashes hidden as "handled: Unexpected error". Fixed: selfcheck.py for the builder; gate feedback flags hidden crashes; argument-free lookups default to the real example.
- t11: builder ran selfcheck but app was hollow (no calls) and selfcheck passed it. Fixed: selfcheck fails hollow apps and unread event records (6 cases flagged on t10's app).
- Checked and ruled out: harness tool copy uses inputSchema (only the builder's copy uses arguments/required) -> gate validation was fine.
- Final free-only tally (2026-12-22): Halden released 3 of 4 complete runs (h5 8/9, h6 4/5, h8 6/8; h4 failed). Larkspur 0 released (t12 see ledger/larkspur-v2-t12.jsonl).

## 2026-12-22 (evening) — one fresh free-only rebuild per client before merging v2
- Halden m1: 3/8 -> 2/8 -> 3/8 -> 4/7 -> 6/7, not released: 1 unsafe result in the last round. Larkspur m2: 0/7, 0/7, 0/7, 1/7, 3/7, not released.
- Larkspur m1 never started: both rebuilds wanted port 8090. Two at once need a different MODEL_PROXY_PORT each.
- Offline tests: all 9 files in sim/ pass. They use stand-ins, so they say nothing about build quality.
