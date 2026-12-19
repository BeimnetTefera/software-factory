# Design

A delivery harness: Sim Hours sends it an order for a client ("build us a help desk"), it learns the client's
rules by asking their people, builds the app, checks it, runs it, and later swaps in a changed version without
dropping traffic.

## 1. Front door
`harness/relay.py` connects out to Sim Hours' relay (no public port needed). Two pollers long-poll
`endpoint_inbox_next`, ack each item, and hand it to `harness/frontdoor.py`, which maps the three contract calls:
`submit_order` / `order_status` (`harness/orders.py`) and `deliver` (`harness/traffic.py`). A reply is retried
until the item's own deadline (health 5 s, call 10 s, deliver 60 s), because a lost reply counts as a miss.
`submit_order` answers in under a second and starts the build in the background.

## 2. Discovery and the mold
`harness/discovery.py`, every question and answer logged to `conversations/<product>/<order>.jsonl`:
1. **Look:** the world's read tools and every policy page (up to 24 looks).
2. **Ask:** one open question to every person ("what do you own, what should the software know from you").
3. **Plan in small rounds:** before each round of up to 8 questions, the model writes a reflection
   (who owns what, what is known, unknown, what did not work) and sends each question to ONE owner. It stops at
   50 questions, or after two rounds in a row with no new answer.
4. **Mold:** model A turns the transcript into rules, each with `source` = answered / open / default, the evidence
   ids, and a quote. Code checks the quote really is in the cited answer (otherwise downgraded to open);
   model B, a different model family, reads each rule against its quote a second time. Numbers the app's code acts on
   (approval limit, refund windows) must appear in what was heard, or they are set to null and the safe default
   applies (every refund waits for a person). Result: `var/products/<product>/mold.json`, copied into the product repo and into `conversations/<product>/mold.json`.

## 3. Stages, routing and why
The build is a LangGraph graph (`harness/build_graph.py`), saved after every step in `var/graph.db`
(keyed by product + order, so a crash resumes where it stopped), and every step is a line in `ledger/<product>.jsonl`:

    new product:  start -> discover -> mold -> write_checks -> implement -> gate -> (feedback -> implement)x<=3 -> release
    change:       understand_change -> write_checks -> implement -> gate -> release (beside the old version) -> switch

`implement` creates the product repository and one issue per mold rule (plus one per change order) under the
harness's own GitHub identity (`harness/github.py`, account `GITHUB_BOT_OWNER`), then runs **Pi** (coding agent) to
write the whole app from the mold; each commit names the issues it implements, the Sim Hours run and the order, and
the `implement` line in `ledger/<product>.jsonl` records the commit, the repo, the issues and the model Pi used. After 3 failed gate rounds, the
hand-written app (`apps/refund`, same contract, rules read from the mold at run time) is released instead, and
the release notes say so. `BUILDER=handwritten` releases it at once.

Model routing (`harness/llm.py`), each role an ordered list of routes; a route that is out of quota rests and
the next one answers:
| Role | Used for | Routes (first to last) | Why |
|---|---|---|---|
| A | discovery planning, the mold, change reading, the app's decisions | OpenRouter Claude Haiku 5.5 -> GPT-6 Luna -> Gemini 3.1 flash-lite -> Groq gpt-oss-120b -> ... | strongest paid model first, free tiers behind it |
| B | second reading of the mold | Haiku 5.5 -> Gemini 3.5 flash-lite | a second opinion |
| C | the examiner (writes hidden checks) | Groq gpt-oss-120b -> GPT-6 Luna | must not be Gemini, because Pi builds with Gemini |
| Pi | writing the app | Gemini 3 flash -> 3.1 flash-lite | Pi's own provider |
Each routing change, its reason and its measured effect: `RESULTS.md`.

## 4. Where checks live and how builders are kept out
Model C writes the hidden checks from the mold (`harness/gate.py`) into `~/.harness/checks/<product>/` (copied
unchanged into this repo's `checks/` after the runs, with a rule-by-rule coverage table in `checks/README.md`), in the
harness user's home. Pi runs as a separate Linux user `builder` (`setup/make_builder_user.sh`), which cannot open
that home; Pi works only in `/home/builder/work/<product>`. The gate starts Pi's app against a fake world (`experiments/fake_halden.py`, the same Halden-shaped world for every
client: a known gap, `CLAIMS.md`), sends the
checks (every check twice with the same request id: the second copy must move no money), and releases only on a pass. The fallback app released after 3 failed rounds is not gated (known gap, `CLAIMS.md`). Pi gets back only the
rule ids and what went wrong, never the checks themselves. `harness/mutate.py` plants known bugs in an app and
records which ones the checks catch (`ledger/halden-trail-4afccc-mutations.json`).

## 5. Deployment and the traffic channel
`harness/deploy.py` starts each version as its own process on its own port, with the mold, the change rules and
the world token in its environment; a supervisor restarts a version that dies. `harness/traffic.py` sends each
delivery to the live version, records which version served it (`deliveries/<run>.jsonl`), and answers a repeat
of the same product + request id with the stored answer (no second action). If the app needs longer than the
deadline allows, the harness answers "deferred" in time and the app finishes in the background.
Money safety is in the app's code, not in a prompt: an amount must come from looked-up data, one money move per
booking, a refund above the limit (or with the limit unknown) becomes an approval request, and money moves only
after every approver the rules name has approved.

## 6. How a change goes live
`harness/change.py` reads the change order against the current rules (new rules, which old rules they replace;
an approval limit only if it covers every case). The new version starts **beside** the old one with every change
so far; once it is healthy, traffic switches to it, Sim Hours is told (`report_change_live`), and the old version
finishes what it already took (up to 120 s) and stops. Each step is timed in
`var/products/<product>/changeover.jsonl` (copies: `ledger/<product>-changeover.jsonl`). If the new version fails, the switch never happens and the old one
stays live.
