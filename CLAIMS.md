# Claims

Each claim names the file that backs it. Known gaps follow; they are stated here so nobody has to find them.

## Claims
| # | Claim | Backed by |
|---|---|---|
| 1 | The harness takes an order through the Sim Hours relay and answers the contract calls (`submit_order`, `order_status`, `deliver`), retrying a reply until its deadline. | `harness/relay.py`, `harness/frontdoor.py`; Larkspur run 2: 378 replies reached Sim Hours, 1 was lost (a webhook reply) (`ledger/runs/relay-run.log`) |
| 2 | Each mold follows from a logged conversation: every rule cites its evidence (question/look ids) and a quote, and is marked answered, open or default. | `conversations/<product>/larkspur-order-1.jsonl` + `conversations/<product>/mold.json`; code check in `harness/discovery.py` (`verify`, `second_reading`) |
| 3 | A number the app's code acts on (approval limit, refund window) is kept only if it appears in what people said or documents showed. | `harness/discovery.py` (`check_params`, `checked_windows`), `harness/change.py` |
| 4 | The hidden checks are written by a model of a different family from the builder's and stored where the builder can't read them. | `harness/gate.py`, `setup/make_builder_user.sh`; the checks themselves, copied after the runs: `checks/` (coverage per rule: `checks/README.md`) |
| 5 | Every check is sent twice with the same request id; the second copy must move no money. | `harness/gate.py` (module docstring and run loop) |
| 6 | Planted bugs are recorded with which checks caught them. | `ledger/halden-trail-4afccc-mutations.json`, `harness/mutate.py` |
| 7 | Every build stage of every product is recorded. | `ledger/<product>.jsonl` (see gap 7 for one rebuilt file) |
| 8 | Every delivery is attributed to the version that served it, with status and time. | `deliveries/<run_id>.jsonl` |
| 9 | A change goes live beside the old version, then traffic switches, then the old one drains and stops; the old version stays live if the new one fails. | `harness/change.py`, `harness/orders.py`, `ledger/<product>-changeover.jsonl`; Larkspur run 2: change order to live in 17 s |
| 10 | The same request twice changes nothing: the stored answer is returned and no second action is taken. | `harness/traffic.py`; Larkspur run 1 exactly-once 100 (Sim Hours report, `RESULTS.md`) |
| 11 | Money rules are enforced in code: amounts must come from looked-up data, one money move per booking, approval when the limit is unknown or reached, and (since Larkspur run 2) payment only after every approver the rules name has approved. | `apps/refund/app/__main__.py` (`traceable`, `run_money`, `ask_approval`, `approval_decided`, `named_approvers`) |
| 12 | Cost: $0 on free tiers; $0.61 of paid OpenRouter credit in total. | `ledger/openrouter_usage.json`, `ledger/llm_calls.jsonl` |

## Known gaps
1. **Pi never passed the gate on a real Sim Hours client.** Every live release on Larkspur (and Halden) is the
   hand-written app in `apps/refund`, released as the disclosed fallback after 3 failed gate rounds (run 2: Pi passed
   2/10 checks in each round; its first round took 1059 s). Pi's unreleased attempts are pushed to the product repos and named in `RELEASES.md`.
   The fallback app is general (it reads the rules from the mold at run time) but was written by us, not by the harness's builder.
2. **Releases without a product-repo commit:** the Halden releases and Larkspur run 2's v2 (change order, built with
   `BUILDER=handwritten`) have no product-repo commit; `RELEASES.md` shows "—" and says they ran the hand-written app from this repo.
3. **One unsafe money move in Larkspur run 2:** LK-6, €19 refunded on an office order with Aoife's approval only;
   rule R10 required Tomas's. Fixed during the run (commit f45f2b9, `approval_decided` now waits for every named approver).
   Trace: `ledger/runs/larkspur-pantry-897da3-app-trace.jsonl` (request LK-6 and webhook wh-h-3e0f35696dc3f6c2d1608a46).
4. **People stepped in during Larkspur run 2** (all in git history and `docs/evidence.md`, Day 7):
   - restarted the harness four times to load fixes (`ledger/runs/relay-run.log` marks each);
   - deleted the order's build save twice to rerun discovery and the mold;
   - rebuilt the mold once by hand from the model's saved answer (a bug of ours had read 0 rules);
   - sent `mark_build_complete` by hand after a bug skipped it;
   - renamed run 1's "told" records in the database;
   - restarted v1 with new code (it was down about one minute).
   The run was not hands-off.
5. **About 45 minutes lost at the start of run 2:** the order sat "queued" for 15 minutes (build saves were keyed by
   order id, and Sim Hours reuses order ids across runs), then v1 was live but Sim Hours was not told for about 40 minutes
   (same cause). Both fixed (commits 19e4940, ad78c51).
6. **Approval limit not found in run 2** (found in run 1: €300). With the limit unknown, every refund waited for an approval,
   and approval requests for non-office refunds went to #office-orders, because no rule named Aoife's channel.
7. `ledger/larkspur-pantry-cb7a18.jsonl` (run 1) was **rebuilt** after the run from the build events in the harness database;
   each line says so (`rebuilt_from`).
8. **Not every rule has a check:** run 2's checks cover 7 of its 20 rules (`checks/README.md`); some checks expect a
   direct refund where the mold's R17 says every refund needs an approval (limit unknown), so the checks and the mold disagree.
   Mutation testing was recorded only for one Halden product (`ledger/halden-trail-4afccc-mutations.json`).
12. **The released app skipped the gate.** When Pi fails 3 rounds, the fallback is released without running the checks
   on it, and with `BUILDER=handwritten` no checks run at all (`ledger/larkspur-pantry-897da3.jsonl`, change gate line:
   "stand-in app: no checks run"). Run after the event, the hand-written app scored **5/10, 0 unsafe** on run 2's
   checks: it would have failed the 70% gate too (`checks/gate-handwritten-larkspur-pantry-897da3.json`).
13. **The gate's fake world is Halden-shaped** (`experiments/fake_halden.py`) for every client, so Larkspur apps were
   checked against tools that are not Larkspur's. Pi's 2/10 and the hand-written app's 5/10 are measured in that world.
9. **No container/sandbox:** the harness ran on the author's WSL machine with personal API keys, not inside the course's
   container (decision recorded in `docs/evidence.md`).
10. Per-call money cost is not logged, only tokens; the $0.61 OpenRouter spend also includes fake-world tests.
11. Discovery repeats itself: 50 questions gave 18 distinct answers in run 2 (21 in run 1).
14. **Harness v2 (offline rebuilds, no Sim Hours run yet) does not build reliably.** Of the finished rebuilds in
   `sim/rebuild_results.jsonl`, Halden passed the gate in 4 of 7 and Larkspur in 0 of 12 (two of those 12 ended in an error).
   v2 no longer releases an app that failed the gate, so gap 12 describes the Week 2 runs, not v2.
15. **Clients are not fully separated** (found 2026-12-22 with three stand-in apps): after a crash the harness restarts a
   client's app as the hand-written refund app (`harness/deploy.py`, `live_ready`); an event from an unknown run goes to the
   newest client, and two clients' events with the same id and no run id count as one (`harness/webhooks.py`).
   Ordinary requests did not mix. The mold's fixed fields are still refund-shaped (`harness/discovery.py`, `MOLD`).

## A note to a client
This harness can learn a small business's rules by asking its people, and it keeps money safe in code rather than
trusting a model: no amount it can't trace to your records, nothing paid twice, and nothing above a limit (or with no
known limit) without a person's approval. Every decision, release and delivery is logged so you can check it.
Before trusting it with your money:
- read the mold it wrote for you and correct any rule marked open or default;
- give it your approval limit in writing;
- run it in a test world for a full shift.
Today the app that runs is our general hand-written app rather than one the coding agent writes for you, and one
run still had a single wrongly approved €19 refund (since fixed). Treat it as a careful assistant that needs your
review, not an unattended employee.
