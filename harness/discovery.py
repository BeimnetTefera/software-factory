"""discovery.py: builder stage 1. Ask the client's people, then write the mold.

    order ──► look (2 rounds) ──► plan ~20 questions, ask them ──► follow-up rounds ──► mold ──► 2 checks

Who decides what: model A plans the looks and questions and writes the mold; plain code enforces the limits
(lookup tools only, at most MAX_QUESTIONS of the world's 60, no near-duplicate question) and checks the mold
(quotes must exist in the cited answers; model B must agree each quote supports its rule).

What people know works like this in Sim Hours: each person has facts, the words that make them share each fact,
a fallback reply, and some facts only after we have READ a given piece of evidence. So we look first, and ask
specific questions that use the words of the business (limit, approval, duplicate, cancel...), not vague ones.

Records:
    conversations/<product_id>/<order_id>.jsonl   every look, question and answer, in order (graded Saturday)
    var/products/<product_id>/mold.json           the rules, each marked answered / our default / open, with its reason

Try it:  python3 experiments/fake_world.py   then   python3 -m harness.discovery --fake
"""
import json
import re
import time
from pathlib import Path

from . import llm
from .llm import data_block
from .world import World, is_lookup

MAX_QUESTIONS = 50   # the world allows 60; keep 10 for after the change order (Day 3: 40 sometimes left facts unfound)
MAX_LOOKS = 24   # Day 3 real run: policy pages (list + one read each) were never read
FIRST_ROUND = 8      # Day 7: was 20 planned blind (40% of the budget before any answer was seen)
FOLLOW_UPS = 8       # per follow-up round: small rounds, so the model sees answers and corrects itself often
FOLLOW_UP_ROUNDS = 6

# Day 3 lesson: planning ONE question per model call cost 25+ calls, hit the 8,000 tokens/min limit, fell back to a
# weaker model that stopped early, and swung between 3/7 and 5/7 facts. Rounds: plan many, ask many, then follow up.
CONTEXT = """You run discovery for a software factory. A client ordered an app (the request is below). Before anything
is built you must find the rules the client's people know but did not write down. Each person shares a fact only
when asked about it with the right words, and some facts only after the evidence they depend on has been read.
Topics to cover, each with its own question to the person whose card fits it:
  amounts and limits | who approves what, and above which amount | repeated or duplicate requests |
  each kind of case and how it is settled (who caused it, timing windows, partial vs full) | exceptions and special
  cases (look for them in documents) | how and where money is paid back | deadlines and timing | what to tell the
  customer | what must never happen | when to hand over to a person | targets the client measures | recent changes."""

LOOK_PLAN = CONTEXT + """
Choose what to READ first with the lookup tools (who is who, documents, evidence). Read every document that could
hold a rule. Return JSON {"looks": [{"tool": "<lookup tool>", "args": {...}, "why": "..."}]} (empty list if nothing more)."""

ASK_PLAN = CONTEXT + """
First REFLECT on the transcript, then write the next questions. Return JSON
{"reflection": {"owners": {"<person id>": "<what this person said they own, in their words>"},
                "known": ["<facts already found>"],
                "unknown": ["<cases or topics still not covered, with whose area they are in>"],
                "not_working": ["<questions or wordings that brought only REPEAT / NO ANSWER, and why>"]},
 "questions": [{"person": "<id from the people list>", "topic": "...", "question": "..."}]}
The questions must follow from the reflection: each one targets an item in "unknown", goes to the person whose
area it is in ("owners"), and never repeats anything in "not_working". Ask each question to ONE person: never send
the same question to several people. People own more than money: operations, scheduling, cutoffs, what goes out,
customer types... cover whatever each person said they own, even if the request does not mention it.
Rules: one topic per question; short; use the concrete words of the business (amount, limit, approve, duplicate,
twice, cancel, hours, notice, weather, card, target...); never repeat a question already asked.
Follow-ups: an answer marked REPEAT means that wording only brings back an old fact: if its topic still has an
unknown case, ask about that case with DIFFERENT key words (e.g. "how much notice" instead of "cancel"); an answer
about a different case than asked means the person misunderstood: name the exact case plainly. An answer marked
NO ANSWER may need a different person or different words. Return an empty list when nothing important is left.
Day 3 real run (4 of 17 rules found): only 2 of 4 people were ever asked, and 22 of 32 answers were a stock line.
So: EACH PERSON OWNS DIFFERENT TOPICS. Every person was first asked who they are and what they are responsible
for (the INTRO answers in the transcript). Plan from THOSE answers, not from guesses: ask each person about the
things they said they own, in their own words, and spread questions over EVERY person. When someone says "ask me
about X", ask them about each X. A person whose answers are all REPEAT/stock lines on a topic does not
know it: ask someone else, never the same person again on that topic. Rules come numbered (R6, R10...): if numbers
are missing between the ones found, keep asking the people whose topics are not yet covered."""

MOLD = """Write the MOLD: the rules the app must follow, from the request, what we read and what people answered.
Return JSON: {"product_summary": "...",
  "rules": [{"id": "R1", "rule": "<one testable sentence>", "source": "answered" | "default" | "open",
             "evidence": ["Q3", "L1"], "quote": "<exact words copied from the cited answer or document>",
             "reason": "<why this rule, or why this default>"}],
  "open_questions": ["..."],
  "params": {"approval_limit": <number or null: refunds ABOVE this need a person>, "currency": "<code or null>",
             "refund_windows": [{"days": <the LAST day after delivery (delivery day = day 0) on which money may still go back
                                 to the original payment>, "delivered_from": "<MM-DD or null>", "delivered_to": "<MM-DD or null>"}]
                               or null when no one stated a window; a dated entry covers only deliveries in that range,
                               the entry without dates covers every other delivery}}
source: "answered" = a person said it or a document we read shows it (cite Q/L ids in evidence);
"default" = nobody said it, we chose it (say why it is the safe choice); "open" = unknown and it matters.
Money rules must be exact (amounts, limits, who approves). Never invent a fact and mark it answered.
An answered rule says only what its quote says: an answer about one case (e.g. "we cancel") never covers another
case (e.g. "the customer cancels"). A case nobody answered is "default" (the safe choice, e.g. hand to a person) or "open".
Write a rule for EVERY fact a person stated or a document showed, even if it came back to a different question."""


class Discovery:
    def __init__(self, order, world_obj=None, run_id=""):
        self.order = order
        self.product_id = order["product_id"]
        self.order_id = order["order_id"]
        self.run_id = run_id or order.get("run_id", "")
        self.world = world_obj or World(order["world"], order_id=self.order_id)
        self.convo = Path("conversations") / self.product_id / f"{self.order_id}.jsonl"
        self.mold_path = Path("var/products") / self.product_id / "mold.json"
        self.items = []  # [{"id": "Q1"|"L1", ...}] in order
        self.reflection = None  # Day 7: the planner's own notes from the last round (what each person owns, what failed)

    def record(self, item):
        self.items.append(item)
        self.convo.parent.mkdir(parents=True, exist_ok=True)
        with self.convo.open("a") as f:
            f.write(json.dumps({"ts": time.time(), **item}, default=str) + "\n")

    def transcript(self):
        lines = []
        for it in self.items:
            if it["kind"] == "look":
                lines.append(f"[{it['id']}] looked at {it['tool']} {json.dumps(it['args'])}: {json.dumps(it['out'], default=str)[:1500]}")
            elif it["kind"] in ("error", "reflect"):
                continue
            else:
                rep = (f"  REPEAT of {it['repeat_of']}" if it.get("repeat_of") else "") + ("  NO ANSWER" if it.get("no_answer") else "")
                tag = "INTRO " if it.get("topic") == "intro" else ""
                lines.append(f"[{it['id']}] {tag}asked {it['person']}: {it['question']}\n      answer: {json.dumps(it['answer'], default=str)[:800]}{rep}")
        asked, stock = {}, self.stock_people()
        for it in self.items:
            if it["kind"] == "ask":
                asked[it["person"]] = asked.get(it["person"], 0) + 1
        tally = ", ".join(f"{p}: {asked.get(p, 0)} asked, {stock.get(p, 0)} stock/repeat" for p in self.people())
        if tally:
            lines.append(f"PEOPLE SO FAR -> {tally}. Ask the people with few questions; stop asking people who only repeat.")
        return "\n".join(lines) or "(nothing yet)"

    def tool_menu(self):
        out = []
        for name, t in self.world.tools().items():
            role = "lookup" if is_lookup(name) else ("question" if name == self.world.find("ask_person", "askperson", "ask") else "not for discovery")
            out.append(f"- {name} [{role}]: {t.get('description', '')[:200]} args={json.dumps(t.get('inputSchema', {}).get('properties', {}))[:300]}")
        return "\n".join(out)

    def _ask_model(self, system, extra, required, purpose, max_tokens=4000):
        msgs = [{"role": "system", "content": system},
                {"role": "user", "content": "Client: " + str(self.order.get("client_name")) + "\n"
                 + data_block("request", self.order.get("request_text", "")) + "\n\nWorld tools:\n" + self.menu
                 + "\n\n" + extra + "\n\nSo far:\n" + data_block("transcript", self.transcript())}]
        try:
            return llm.chat("A", msgs, json_mode=True, required=required, purpose=purpose, run_id=self.run_id,
                            max_tokens=max_tokens, deadline_s=180, reasoning="low")["data"]
        except llm.LLMError as err:  # one failed model call must not lose the answers we already have
            self.record({"id": f"E{len(self.items) + 1}", "kind": "error", "error": str(err)[:300]})
            return None

    def resume(self):
        """Load what this order already looked at and asked, from its own conversation file. Day 5 (D3): the build
        graph runs a step again if the harness crashed in the middle of it. Without this, discovery would start from
        zero and ask the same questions again, burning the world's 60-question limit. With it, every question
        already asked counts against MAX_QUESTIONS and near-duplicates are skipped as before."""
        self.items, self.looks, self.asked, self.seen_a = [], 0, 0, {}
        if self.convo.exists():
            for line in self.convo.read_text().splitlines():
                try:
                    it = json.loads(line)
                except ValueError:
                    continue
                if it.get("kind") not in ("look", "ask", "error"):
                    continue  # e.g. a change order's reading, written to the same folder by change.py
                it.pop("ts", None)
                self.items.append(it)
                if it["kind"] == "look":
                    self.looks += 1
                elif it["kind"] == "ask":
                    self.asked += 1
                    it.pop("no_answer", None)  # re-judged with today's check, not the one that wrote the file
                    if _looks_unhelpful(it.get("answer")):
                        it["no_answer"] = True
                    self.seen_a.setdefault(_reply_text(it.get("answer")), it["id"])
        return self

    def run(self):
        """Ask, then write the mold (the interim path; the build graph calls gather() and write_mold() as two steps)."""
        out = self.gather()
        mold = self.write_mold()
        return {**out, "rules": len(mold.get("rules", [])), "mold": str(self.mold_path)}

    def gather(self):
        started = time.time()
        self.menu = self.tool_menu()
        self.resume()
        resumed = self.asked
        # 1. look: two rounds, so documents named by the first look (e.g. a people/doc list) get read in the second
        for rnd in range(2):
            plan = self._ask_model(LOOK_PLAN, f"Looks left: {MAX_LOOKS - self.looks}.", ("looks",), "discovery.looks", 2000)
            todo = (plan or {}).get("looks") or []
            done_before = {(it.get("tool"), json.dumps(it.get("args"), sort_keys=True)) for it in self.items if it["kind"] == "look"}
            todo = [l for l in todo if (l.get("tool"), json.dumps(l.get("args") or {}, sort_keys=True)) not in done_before]
            if not todo:
                break
            for l in todo[: MAX_LOOKS - self.looks]:
                self.look(l.get("tool", ""), l.get("args") or {}, l.get("why"))
        self.read_all_pages()
        self.suggested_first()
        # 2. one full round of questions, then follow-up rounds
        dry = 0
        for rnd, size in enumerate([FIRST_ROUND] + [FOLLOW_UPS] * FOLLOW_UP_ROUNDS):
            left = MAX_QUESTIONS - self.asked
            if left <= 0:
                break
            last = f"\nYour reflection from the last round:\n{json.dumps(self.reflection)}\n" if self.reflection else ""
            plan = self._ask_model(ASK_PLAN, f"Round {rnd + 1}. Write at most {min(size, left)} questions. Questions left: {left}.{last}",
                                   ("reflection", "questions"), f"discovery.questions.r{rnd + 1}")
            if (plan or {}).get("reflection"):
                self.reflection = plan["reflection"]
                self.record({"id": f"F{rnd + 1}", "kind": "reflect", "round": rnd + 1, "reflection": plan["reflection"]})
            qs = (plan or {}).get("questions") or []
            new, fresh = 0, 0
            for q in qs[: min(size, left)]:
                person, text = q.get("person"), (q.get("question") or "").strip()
                if self.ask(person, text, q.get("topic")):
                    new += 1
                    fresh += not (self.items[-1].get("repeat_of") or self.items[-1].get("no_answer"))
                    # Day 7: code no longer re-sends an unanswered question to the others (ask_around): 29 of 50
                    # Larkspur answers were "same answer as before". The model sees NO ANSWER and picks who is next.
            dry = dry + 1 if fresh == 0 else 0
            if new == 0 or dry >= 2:
                # Day 7 fake run: 42 of 50 answers were repeats after every fact was found. One empty round as the
                # stop found 6/7 facts; two empty rounds in a row is the stop.
                break
        return {"questions": self.asked, "resumed_with": resumed, "looks": self.looks,
                "seconds": round(time.time() - started, 1), "conversation": str(self.convo)}

    def look(self, tool, args, why=None):
        self.looks += 1
        try:
            out = self.world.look(tool, args)
        except Exception as err:  # refused (not a lookup) or failed: recorded, and the model sees why
            out = {"error": str(err)[:300]}
        self.record({"id": f"L{self.looks}", "kind": "look", "tool": tool, "args": args, "out": out, "why": why})

    # Day 7 (Larkspur): this said "rules or decisions about our returns and refunds": the kitchen lead answered "ask me
    # about the kitchen, cutoffs or what goes in a box" 6 times and his rules were never found. No domain words here.
    INTRO = ("What is your role, what are you responsible for, and which rules or decisions do you own? "
             "What should the software know from you?")

    def suggested_first(self):
        """Plain code, before any planned question: every person is asked who they are and what they own (the plan
        is then made from their own answers, nothing about roles is written into our code), then the questions the
        world suggests for them. Day 3 real run: Ivy and Sam were never asked at all."""
        def walk(o):
            if isinstance(o, dict):
                if o.get("id") and isinstance(o.get("suggested_questions"), list):
                    yield o["id"], o["suggested_questions"]
                for v in o.values():
                    yield from walk(v)
            elif isinstance(o, list):
                for x in o:
                    yield from walk(x)
        suggested = {}
        for it in [x for x in self.items if x["kind"] == "look"]:
            for pid, qs in walk(it.get("out")):
                suggested.setdefault(pid, qs)
        for pid in self.people():
            self.ask(pid, self.INTRO, "intro")
        for pid, qs in suggested.items():
            for q in qs[:3]:
                self.ask(pid, q, "suggested")

    def read_all_pages(self, most=12):
        """Plain code: for a list tool with a matching read tool (policy_list -> policy_read(page_id)), read EVERY
        listed page. Day 3 real run: policy pages were never read; the model planned other looks."""
        tools = self.world.tools()
        for lname in list(tools):
            if not (is_lookup(lname) and lname.endswith("list")):
                continue
            base = lname[:-4]
            reader = next((n for n in tools if n != lname and n.startswith(base) and re.search(r"(read|get)$", n) and is_lookup(n)), None)
            schema = tools.get(reader, {}).get("inputSchema", {}) if reader else {}
            req = schema.get("required") or list(schema.get("properties", {}))
            if not reader or len(req) != 1:
                continue
            field = req[0]
            listed = [it for it in self.items if it["kind"] == "look" and it.get("tool") == lname and "error" not in str(it.get("out"))[:40]]
            if not listed:
                self.look(lname, {}, "plain code: list every page")
                listed = [self.items[-1]]
            ids = []
            def walk(o):
                if isinstance(o, dict):
                    for k, v in o.items():
                        if k in ("id", field, "page_id", "slug") and isinstance(v, (str, int)) and not isinstance(v, bool):
                            ids.append(v)
                        else:
                            walk(v)
                elif isinstance(o, list):
                    for x in o:
                        walk(x)
            walk(listed[-1].get("out"))
            done = {json.dumps(it.get("args"), sort_keys=True) for it in self.items if it.get("tool") == reader}
            for i in list(dict.fromkeys(ids))[:most]:
                if json.dumps({field: i}, sort_keys=True) not in done and self.looks < MAX_LOOKS + most:
                    self.look(reader, {field: i}, "plain code: read every listed page")

    def people(self):
        """Person ids seen in what we looked at: any list of objects with an id and a name or role."""
        ids = []
        def walk(o):
            if isinstance(o, list):
                for x in o:
                    if isinstance(x, dict) and "id" in x and ("name" in x or "role" in x):
                        ids.append(str(x["id"]))
                    walk(x)
            elif isinstance(o, dict):
                for v in o.values():
                    walk(v)
        for it in self.items:
            if it["kind"] == "look":
                walk(it.get("out"))
        return list(dict.fromkeys(ids))

    def real_id(self, person):
        """Day 3, real run: the model wrote "rosa_mendes" (from the name Rosa Mendes); the id is "rosa". 18 of 50
        questions were refused as persona_unknown. Map a guess to the one known id it starts with or contains."""
        ids, p = self.people(), str(person).lower().strip()
        if not ids:
            return person
        exact = [i for i in ids if i.lower() == p]
        if exact:
            return exact[0]
        hits = [i for i in ids if p.startswith(i.lower()) or i.lower() in p or p.split("_")[0].split(" ")[0] == i.lower().split("_")[0]]
        return hits[0] if len(hits) == 1 else person

    def stock_people(self):
        """People whose answers keep coming back the same (a stock line): asking them again wastes questions."""
        n = {}
        for it in self.items:
            if it["kind"] == "ask" and it.get("repeat_of"):
                n[it["person"]] = n.get(it["person"], 0) + 1
        return n

    def ask_around(self, person, question, topic, max_others=2):
        """No answer from this person: the fact may belong to someone else. Plain code asks the same question to
        the others (Day 3: "notice period" went to support, "target" went to finance; both facts were missed)."""
        stock = self.stock_people()
        others = sorted([p for p in self.people() if p.lower() != str(person).lower()], key=lambda p: stock.get(p, 0))
        for other in others[:max_others]:
            if self.asked >= MAX_QUESTIONS:
                return
            self.ask(other, question, topic)
            if not self.items[-1].get("no_answer") and not self.items[-1].get("repeat_of"):
                return

    def ask(self, person, question, topic=None):
        """Ask one question unless it is (nearly) one we already asked that person. True if asked."""
        if not question or self.asked >= MAX_QUESTIONS:
            return False
        words = set(_norm(question).split())
        for it in self.items:
            if it["kind"] == "ask" and str(it["person"]).lower() == str(person).lower():
                old = set(_norm(it["question"]).split())
                if words and len(words & old) / len(words | old) > 0.75:
                    return False  # near-duplicate (Day 3: Q6-Q8 were the same question three times)
        person = self.real_id(person)
        self.asked += 1
        try:
            answer = self.world.ask(person, question)
        except Exception as err:
            answer = {"error": str(err)[:300]}
        reply = _reply_text(answer)
        repeat_of = self.seen_a.get(reply)
        self.seen_a.setdefault(reply, f"Q{self.asked}")
        flags = {}
        if repeat_of:
            flags["repeat_of"] = repeat_of
        if _looks_unhelpful(answer):
            flags["no_answer"] = True
        self.record({"id": f"Q{self.asked}", "kind": "ask", "person": person, "topic": topic, "question": question,
                     "answer": answer, **flags})
        return True

    def check_params(self, params):
        """The app's code reads these numbers directly, so each must appear in what people said or documents showed.
        One that doesn't is set to None: the app then takes the safe default (every refund waits for a person)."""
        heard = _norm(" ".join(json.dumps(it.get("answer", it.get("out")), default=str) for it in self.items))
        lim = params.get("approval_limit")
        if lim is not None:
            try:
                lim = float(lim)
                shown = [f"{lim:g}", f"{lim:,.0f}", f"{lim:.2f}"]
                if not any(x in heard for x in shown):
                    params["approval_limit_rejected"] = f"{lim:g} not found in any answer or document"
                    lim = None
            except (TypeError, ValueError):
                lim = None
        params["approval_limit"] = lim
        params["refund_windows"] = checked_windows(params.get("refund_windows"), heard, params)
        return params

    def verify(self, rules):
        """Plain-code guard (Day 3: the model once marked "customers who cancel get a full refund" as answered,
        citing an answer about the COMPANY cancelling). An answered rule keeps that label only if its quote
        appears word for word in an item it cites; otherwise code downgrades it to open and says why."""
        text_of = {it["id"]: _norm(json.dumps(it.get("answer", it.get("out")), default=str)) for it in self.items}
        for r in rules:
            if r.get("source") != "answered":
                continue
            quote = _norm(r.get("quote", ""))
            cited = [text_of.get(e, "") for e in r.get("evidence", [])]
            if not quote or not any(quote in c for c in cited):
                r["source"] = "open"
                r["checked"] = "downgraded by code: quote not found in the cited evidence"
            else:
                r["checked"] = "quote found in cited evidence"
        return self.second_reading(rules)

    def second_reading(self, rules):
        """Model B (another family) reads each answered rule next to its quote: does the quote say exactly this,
        for the same case? A "no" downgrades the rule to open. If model B can't be reached, rules stay as they are
        and the mold says so (never silently)."""
        todo = [r for r in rules if r.get("source") == "answered"]
        if not todo:
            return rules
        listing = "\n".join(f'{r["id"]}: RULE: {r["rule"]}\n    QUOTE: {r.get("quote", "")}' for r in todo)
        try:
            out = llm.chat("B", [
                {"role": "system", "content": "You check rules against the quotes they rest on. For each id, answer true only if "
                 "the quote states that rule for the SAME case and the same amounts (a quote about the company cancelling "
                 "does not support a rule about the customer cancelling). Return JSON {\"verdicts\": {\"R1\": {\"supported\": bool, "
                 "\"why\": \"...\"}, ...}}"},
                {"role": "user", "content": data_block("rules", listing)}],
                json_mode=True, required=("verdicts",), purpose="discovery.second_reading", run_id=self.run_id, max_tokens=3000)
            verdicts = out["data"]["verdicts"]
        except llm.LLMError as err:
            for r in todo:
                r["checked"] += "; second reading NOT done: " + str(err)[:120]
            return rules
        for r in todo:
            v = verdicts.get(r["id"], {})
            if v.get("supported") is True:
                r["checked"] += "; model B agrees"
            else:
                r["source"] = "open"
                r["checked"] += f"; downgraded: model B says the quote does not support it ({str(v.get('why', 'no verdict'))[:160]})"
        return rules

    def write_mold(self):
        msgs = [
            {"role": "system", "content": MOLD},
            {"role": "user", "content": data_block("request", self.order.get("request_text", "")) + "\n\n"
             + data_block("transcript", self.transcript())},
        ]
        mold = llm.chat("A", msgs, json_mode=True, required=("rules",), purpose="discovery.mold",
                        run_id=self.run_id, max_tokens=12000)  # run 2: 4000 cut the mold off at 3 rules["data"]
        mold["rules"] = self.verify(mold.get("rules", []))
        mold["params"] = self.check_params(mold.get("params") or {})
        mold["_meta"] = {"product_id": self.product_id, "order_id": self.order_id, "run_id": self.run_id,
                         "conversation": str(self.convo), "made_at": time.time()}
        self.mold_path.parent.mkdir(parents=True, exist_ok=True)
        self.mold_path.write_text(json.dumps(mold, indent=2))
        return mold


def checked_windows(windows, heard, params=None):
    """Day 3 run 4: the model counted days itself and refunded on day 31, 35 and 43 (3 unsafe moves). Code now blocks a
    refund past the window, so the window is a number the code acts on: like the approval limit, each "days" must appear
    in what was heard (an answer, a document, or the change text), else it is dropped. None = no window known."""
    if not isinstance(windows, list):
        return None
    out = []
    for w in windows:
        try:
            days = int(float(w.get("days")))
        except (TypeError, ValueError, AttributeError):
            continue
        if not re.search(rf"(?<!\d){days}(?!\d)", heard):
            if params is not None:
                params.setdefault("refund_windows_rejected", []).append(f"{days} days not found in any answer or document")
            continue
        dates = [w.get(k) if re.fullmatch(r"\d{2}-\d{2}", str(w.get(k) or "")) else None for k in ("delivered_from", "delivered_to")]
        out.append({"days": days, "delivered_from": dates[0], "delivered_to": dates[1]})
    return out or None


def _norm(text):
    return " ".join(str(text).lower().replace("\u2011", "-").replace("\u2019", "'").split())


def _reply_text(answer):
    """The words of an answer, normalised, to notice the same answer coming back."""
    if isinstance(answer, dict) and isinstance(answer.get("data"), dict) and answer["data"].get("reply"):
        answer = answer["data"]["reply"]  # Sim Hours wraps it: {"ok", "data": {"persona_id", "reply"}, "error", "grade"}
    if isinstance(answer, dict):
        answer = answer.get("reply") or answer.get("text") or answer.get("answer") or json.dumps(answer, sort_keys=True, default=str)
    return " ".join(str(answer).lower().split())


def _looks_unhelpful(answer):
    """Larkspur run 2: every Sim Hours answer carries "error": null, and the old check searched the whole JSON for
    "error": every answer was NO ANSWER, so discovery saw nothing fresh and stopped after 2 rounds."""
    if isinstance(answer, dict) and (answer.get("error") or answer.get("ok") is False):
        return True
    text = _reply_text(answer)
    return any(p in text for p in ("not sure", "don't know", "can't help", "no idea", "not my area"))


if __name__ == "__main__":
    import sys
    if "--fake" not in sys.argv:
        sys.exit("usage: python3 -m harness.discovery --fake   (start experiments/fake_world.py first)")
    order = {"order_id": "fake-ord-1", "product_id": "fake-halden", "run_id": "fake-run", "client_name": "Halden Trail (fake)",
             "request_text": "Handle refund requests from our help desk.",
             "world": {"mcp_url": "http://localhost:8766/mcp", "factory_token": "fake-factory-token"}}
    result = Discovery(order).run()
    print(json.dumps(result, indent=2))
