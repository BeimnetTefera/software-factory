# Plan: Week 2 harness v2 (client-agnostic, self-diagnosing, no ungated release)

Decided by the owner 2026-12-21: all five parts are built and tested this week, before Week 3 work continues.
Repo: `software-factory/` (branch to be agreed). Evidence for every claim goes in its CLAIMS/RESULTS.

## Why (from the Week 2 records)
- Pi never passed the gate on a real client; after 3 rounds the hand-written app went live **ungated**, and the record says `passed: true` (`build_graph.py:275`).
- The gate only says pass/fail plus a symptom. When the app crashed it recorded `"error"`, with no cause.
- The tests are refund-desk-shaped at 4 levels: the examiner prompt, the outcome kinds, the fake world (`experiments/fake_halden.py`) and the fallback app. Larkspur was tested against Halden's tools.
- Nobody decides *who* was wrong: the builder, the check, the mold or the fake world.

## The five parts, in build order

### 1. Client-agnostic test world + checks (foundation)
- **Mock world built from the client's own tools.** It uses the `tools/list` schemas and the real answers discovery saw. Read tools answer from the data each check seeds. Write tools are recorded and answer ok, with idempotency handled by the key. Nothing in it is specific to a domain.
- **Generic check format:** `seed` (what read tools return) + `event` (the delivery: kind and payload) + `expect` (`must_call` with an argument subset, `must_not_call`, `no_writes`) + `rule_id` + `why`.
- **Judge in code** over the mock's call log. The same event is sent twice, and the second copy must make no new write.
- Seeds are checked against the tool schemas before use: a check that doesn't fit the world is the check's fault.
- Done when: no domain words in the examiner, gate or judge code, and the same code tests apps in ≥2 different-domain worlds.

### 2. Gate records more than pass/fail
- For each check: the rule, the seed, the event, the expected result, every tool call the app made (arguments and answers), the app's answer, its stack trace and log tail.
- The record says `passed: false` when it failed, never forced.

### 3. Investigator: who was wrong?
- On each failed check, a model reads the rule (with its quote), the check, the app's call log and errors, and the app's code.
- Verdict per failure: `builder` | `check` | `mold` | `world`, with evidence and a fix.
- Routing:
  - builder → feedback to the builder, with no check values;
  - check → the examiner rewrites that check;
  - mold → the rule is marked disputed and the client's person is asked again;
  - world → a mock bug, logged.
- Done when: planted faults of each of the 4 kinds are classified right on repeated runs (pass^k).

### 4. Escalation, never a fake release
- Pi on its normal model for up to N rounds. After that, Pi on a stronger model, given the mold, Pi's code and the investigator's diagnosis, but **never the hidden checks**. Then the gate runs again.
- Released only when the gate passes. Otherwise the order fails honestly, with the reasons. The ungated fallback is removed.

### 5. Learning from mistakes
- Each verdict becomes a candidate lesson, scoped to builder, examiner or discovery.
- Lessons are loaded into that role's brief or prompt.
- A lesson is promoted only if builds using it do measurably better over repeated runs, and retired if not. Every change is recorded.

## Proof (before calling it done)
- The full build on the Halden-shaped fake and on a new non-refund fake world, k ≥ 3 runs each, reported as pass^k.
- Planted-fault tests for the investigator, and a test that nothing is released without a gate pass.
- Results, claims and known gaps written into the repo's RESULTS.md and CLAIMS.md.
