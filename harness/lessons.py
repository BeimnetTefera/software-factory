"""Lessons (harness v2): the harness learns from the investigator's verdicts, across clients, and keeps only what works.

Every verdict carries one lesson for one role (builder, examiner, discovery). A lesson is:

    candidate   new: loaded into that role's brief/prompt for the next builds (at most MAX_LOADED per role)
    proven      the mistake it was written for did not come back in PROVE_AFTER later builds that used it
    retired     the same mistake came back RETIRE_AFTER times while the lesson was loaded: it doesn't work

"The same mistake came back" = a new verdict whose lesson says nearly the same thing (word overlap), during a build
that had this lesson loaded. Nothing is deleted: lessons/lessons.json keeps every lesson with its history, so each
change of status traces to the builds that caused it. Long instruction lists are followed less well, so loading is
capped and retired lessons are never loaded.
"""
import json
import re
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PATH = ROOT / "lessons" / "lessons.json"
MAX_LOADED = {"builder": 8, "examiner": 5, "discovery": 5}
PROVE_AFTER = 3
RETIRE_AFTER = 3
SIMILAR = 0.5
class _Lock:
    """One writer at a time, across threads AND processes (two builds may run at once)."""
    _t = threading.Lock()

    def __enter__(self):
        import fcntl
        self._t.acquire()
        PATH.parent.mkdir(parents=True, exist_ok=True)
        self.f = open(PATH.with_suffix(".lock"), "w")
        fcntl.flock(self.f, fcntl.LOCK_EX)

    def __exit__(self, *a):
        import fcntl
        fcntl.flock(self.f, fcntl.LOCK_UN)
        self.f.close()
        self._t.release()


_lock = _Lock()


def _load():
    from .worldinfo import read_json
    return read_json(PATH) if PATH.exists() else {"lessons": []}


def _save(db):
    from .worldinfo import write_atomic
    write_atomic(PATH, json.dumps(db, indent=1))


def _words(text):
    return {w for w in re.findall(r"[a-z0-9_]+", str(text).lower()) if len(w) > 2}


def _sim(a, b):
    wa, wb = _words(a), _words(b)
    return len(wa & wb) / len(wa | wb) if wa and wb else 0.0


def load_for(role, build, client=None):
    """The lessons for one role, and mark them as used by `build` ("pid/order"). Client-scoped lessons load only
    for the same client (Halden's builder was given Larkspur's "office-order" lessons: noise in its brief)."""
    with _lock:
        db = _load()
        live = [l for l in db["lessons"] if l["for"] == role and l["status"] in ("proven", "candidate")
                and (l.get("scope", "client") == "any" or not client or l.get("client") == client)]
        live.sort(key=lambda l: (l["status"] != "proven", -l.get("seen", 1), l["created"]))
        chosen = live[:MAX_LOADED.get(role, 5)]
        for l in chosen:
            if build not in l["used_in"]:
                l["used_in"].append(build)
        _save(db)
    return chosen


def as_text(lessons):
    return "\n".join(f"- {l['text']}" for l in lessons)


def learn(verdicts, build, client=None):
    """Add each verdict's lesson. A lesson nearly equal to one loaded in this build means that lesson FAILED to
    prevent the mistake (recurred); equal to one not loaded means the mistake is common (seen += 1)."""
    out = {"added": [], "recurred": [], "seen_again": []}
    with _lock:
        db = _load()
        for v in verdicts:
            text, role = str(v.get("lesson") or "").strip(), v.get("lesson_for")
            if not text or role not in MAX_LOADED:
                continue
            scope = "any" if v.get("lesson_scope") == "any" else "client"
            pool = [l for l in db["lessons"] if l["for"] == role and (l.get("scope", "client") == "any" or l.get("client") == client)]
            match = max(pool, key=lambda l: _sim(l["text"], text), default=None)
            if match and _sim(match["text"], text) >= SIMILAR:
                if build in match["used_in"]:
                    match.setdefault("recurred_in", []).append(build)
                    out["recurred"].append(match["id"])
                    if len(match["recurred_in"]) >= RETIRE_AFTER and match["status"] != "retired":
                        _status(match, "retired", f"the mistake came back {len(match['recurred_in'])} times while loaded")
                else:
                    match["seen"] = match.get("seen", 1) + 1
                    out["seen_again"].append(match["id"])
                continue
            lid = f"L{len(db['lessons']) + 1}"
            db["lessons"].append({"id": lid, "for": role, "text": text, "status": "candidate", "created": time.time(),
                                  "scope": scope, "client": client,
                                  "from": {"build": build, "check": v.get("check_id"), "blame": v.get("blame"),
                                           "evidence": str(v.get("evidence") or "")[:400]},
                                  "seen": 1, "used_in": [], "recurred_in": [], "history": []})
            out["added"].append(lid)
        _save(db)
    return out


def settle(build):
    """After a build finishes: every candidate loaded in it whose mistake did not come back moves toward proven."""
    with _lock:
        db = _load()
        for l in db["lessons"]:
            if l["status"] != "candidate" or build not in l["used_in"]:
                continue
            clean = [b for b in l["used_in"] if b not in l.get("recurred_in", [])]
            if len(clean) >= PROVE_AFTER:
                _status(l, "proven", f"no recurrence in {len(clean)} builds that loaded it")
        _save(db)


def _status(lesson, new, why):
    lesson["history"].append({"from": lesson["status"], "to": new, "why": why, "at": time.time()})
    lesson["status"] = new
