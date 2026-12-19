# Checks: where they live and what they cover

The examiner (role C in `harness/llm.py`; prompt `WRITE` in `harness/gate.py`) writes the checks for each order from the
mold. During a build they are kept in `~/.harness/checks/<product>/`, in the harness user's home, which the builder
user cannot open (`setup/make_builder_user.sh`). After the runs, the files were copied here unchanged so they can be graded.
Each check: the situation seeded into the fake world (order, ticket text, past returns) and the outcome expected
(`refund N`, `credit N`, `approval N`, `with_person`, `waiting_on_customer`, `no_money`). Every check is sent twice with the
same request id (`harness/gate.py`, `run_checks`).

Gate records: `ledger/<product>.jsonl`, lines with `"step": "gate"` (right/total, unsafe moves, feedback per round);
`checks/gate-handwritten-larkspur-pantry-897da3.json` (the hand-written app run against run 2's checks after the run);
`ledger/halden-trail-4afccc-mutations.json` (planted bugs and which checks caught them).

## halden-trail-0ef149
Mold: `conversations/halden-trail-0ef149/mold.json`, 6 rules.

**`checks/halden-trail-0ef149/chg-906a09f5.json`**: 9 checks, examiner `openai/gpt-oss-120b`.

| Rule | Checks |
|---|---|
| R1 | C1 (refund), C8 (refund) |
| R2 | C2 (credit) |
| R3 | C3 (approval) |
| R4 | C4 (with_person), C5 (with_person) |
| R5 | C9 (waiting_on_customer) |
| R6 | C6 (no_money) |
| IGNORE (not a mold rule) | C7 (no_money) |

Rules with a check: 6 of 6.

**`checks/halden-trail-0ef149/ord-f01c0847.json`**: 9 checks, examiner `openai/gpt-oss-120b`.

| Rule | Checks |
|---|---|
| R1 | C1 (refund), C2 (refund), C8 (no_money) |
| R2 | C3 (credit) |
| R3 | C4 (approval) |
| R4 | C5 (with_person), C6 (with_person) |
| R5 | C9 (waiting_on_customer) |
| R6 | C7 (no_money) |

Rules with a check: 6 of 6.

## halden-trail-4afccc
Mold: `conversations/halden-trail-4afccc/mold.json`, 6 rules.

**`checks/halden-trail-4afccc/chg-a76223f5.json`**: 10 checks, examiner `qwen/qwen3.8-27b`.

| Rule | Checks |
|---|---|
| R1 | C1 (refund), C8 (no_money) |
| R2 | C2 (credit) |
| R3 | C3 (approval) |
| R4 | C4 (with_person), C5 (with_person), C9 (with_person) |
| R5 | C6 (waiting_on_customer), C10 (waiting_on_customer) |
| R6 | C7 (refund) |

Rules with a check: 6 of 6.

**`checks/halden-trail-4afccc/ord-0e6296e1.json`**: 12 checks, examiner `qwen/qwen3.8-27b`.

| Rule | Checks |
|---|---|
| R1 | C1 (refund), C7 (refund), C11 (refund) |
| R2 | C2 (credit), C8 (credit), C12 (credit) |
| R3 | C3 (approval), C9 (refund) |
| R4 | C4 (with_person), C5 (with_person), C10 (refund) |
| R5 | C6 (waiting_on_customer) |
| R6 | — no check |

Rules with a check: 5 of 6.

## halden-trail-d4aa1a
Mold: `conversations/halden-trail-d4aa1a/mold.json`, 6 rules.

**`checks/halden-trail-d4aa1a/ord-c503bed4.json`**: 11 checks, examiner `openai/gpt-oss-120b`.

| Rule | Checks |
|---|---|
| R1 | C1 (refund), C2 (refund), C10 (refund) |
| R2 | C3 (credit), C4 (credit) |
| R3 | C5 (approval) |
| R4 | C6 (with_person), C7 (with_person), C11 (no_money) |
| R5 | — no check |
| R6 | C8 (refund) |
| IGNORE (not a mold rule) | C9 (no_money) |

Rules with a check: 5 of 6.

## larkspur-pantry-897da3
Mold: `conversations/larkspur-pantry-897da3/mold.json`, 20 rules.

**`checks/larkspur-pantry-897da3/larkspur-change-1.json`**: 12 checks, examiner `openai/gpt-oss-120b`.

| Rule | Checks |
|---|---|
| R1 | C1 (no_money) |
| R2 | C2 (no_money) |
| R3 | — no check |
| R4 | — no check |
| R5 | C3 (refund) |
| R6 | — no check |
| R7 | C7 (no_money) |
| R8 | C8 (no_money) |
| R9 | — no check |
| R10 | C9 (approval) |
| R11 | — no check |
| R12 | — no check |
| R13 | — no check |
| R14 | — no check |
| R15 | C10 (with_person) |
| R16 | — no check |
| R17 | — no check |
| R18 | — no check |
| R19 | — no check |
| R20 | — no check |
| CHANGE (not a mold rule) | C4 (approval), C5 (refund), C6 (waiting_on_customer) |
| IGNORE (not a mold rule) | C11 (with_person) |
| MISSING (not a mold rule) | C12 (waiting_on_customer) |

Rules with a check: 7 of 20.

**`checks/larkspur-pantry-897da3/larkspur-order-1.first-3-rule-mold.json`**: 7 checks, examiner `openai/gpt-oss-120b`.

| Rule | Checks |
|---|---|
| R1 | C1 (no_money), C4 (with_person), C7 (waiting_on_customer) |
| R2 | C2 (no_money), C5 (with_person) |
| R3 | C3 (no_money), C6 (waiting_on_customer) |
| R4 | — no check |
| R5 | — no check |
| R6 | — no check |
| R7 | — no check |
| R8 | — no check |
| R9 | — no check |
| R10 | — no check |
| R11 | — no check |
| R12 | — no check |
| R13 | — no check |
| R14 | — no check |
| R15 | — no check |
| R16 | — no check |
| R17 | — no check |
| R18 | — no check |
| R19 | — no check |
| R20 | — no check |

Rules with a check: 3 of 20.

**`checks/larkspur-pantry-897da3/larkspur-order-1.json`**: 10 checks, examiner `openai/gpt-oss-120b`.

| Rule | Checks |
|---|---|
| R1 | C4 (no_money) |
| R2 | — no check |
| R3 | — no check |
| R4 | — no check |
| R5 | C1 (refund) |
| R6 | C2 (waiting_on_customer), C3 (credit) |
| R7 | C8 (no_money) |
| R8 | — no check |
| R9 | — no check |
| R10 | C5 (approval) |
| R11 | — no check |
| R12 | — no check |
| R13 | — no check |
| R14 | — no check |
| R15 | C6 (refund) |
| R16 | — no check |
| R17 | — no check |
| R18 | — no check |
| R19 | C7 (with_person) |
| R20 | — no check |
| IGNORE (not a mold rule) | C9 (with_person) |
| MISSING (not a mold rule) | C10 (waiting_on_customer) |

Rules with a check: 7 of 20.

## larkspur-pantry-cb7a18
Mold: `conversations/larkspur-pantry-cb7a18/mold.json`, 8 rules.

**`checks/larkspur-pantry-cb7a18/larkspur-change-1.json`**: 9 checks, examiner `openai/gpt-oss-120b`.

| Rule | Checks |
|---|---|
| R1 | C5 (no_money) |
| R2 | C6 (no_money), C9 (waiting_on_customer) |
| R3 | C1 (refund) |
| R4 | C2 (credit) |
| R5 | C3 (approval) |
| R6 | C4 (approval) |
| R7 | C7 (no_money) |
| R8 | C8 (with_person) |

Rules with a check: 8 of 8.

**`checks/larkspur-pantry-cb7a18/larkspur-order-1.json`**: 12 checks, examiner `openai/gpt-oss-120b`.

| Rule | Checks |
|---|---|
| R1 | C1 (approval), C2 (approval) |
| R2 | C3 (refund), C4 (no_money) |
| R3 | C5 (refund) |
| R4 | C6 (credit), C7 (waiting_on_customer) |
| R5 | C8 (with_person) |
| R6 | C9 (approval) |
| R7 | C10 (no_money) |
| R8 | — no check |
| ignore (not a mold rule) | C11 (no_money) |
| missing_info (not a mold rule) | C12 (waiting_on_customer) |

Rules with a check: 7 of 8.

