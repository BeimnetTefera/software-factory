"""viewer.py: a local page to watch the harness talk to Sim Hours, live.

    python3 -m harness.viewer            # then open http://localhost:8095

For every message it shows three panels: what Sim Hours SENT, what we RETURNED, and what was EXPECTED.
    - relay items (health, describe, submit_order, order_status, deliver, webhooks): expected = the contract's
      answer fields (our reading of Factory contract v1), plus the item's own deadline
    - our calls into the client's world (ask_person, mark_build_complete, payments_refund...): expected = the tool's
      real inputSchema as Sim Hours published it; on an error, Sim Hours' own error message
    - each delivery links to its full story (python3 -m harness.trace): reads, model calls, guards, money moves
It only READS files the harness already writes; it never calls Sim Hours. Listens on 127.0.0.1 only.
"""
import glob
import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

RELAY = Path("var/logs/relay.jsonl")
WORLD = Path("var/logs/world.jsonl")
LEDGER = Path("var/ledger/llm_calls.jsonl")
PORT = 8095

# What a good answer to each relay item contains (our reading of Factory contract v1; Sim Hours' contract check is
# the judge). "one_of" lists allowed values.
EXPECT = {
    "describe": {"fields": ["contract_version", "name", "version", "repo_url", "harnesses", "models"]},
    "submit_order": {"fields": ["accepted", "product_id", "message"]},
    "order_status": {"fields": ["state", "stage", "note"], "one_of": {"state": ["queued", "building", "deploying", "live", "failed"]},
                     "when_live": ["release"]},
    "deliver": {"fields": ["request_id", "status", "served_by_version", "summary"],
                "one_of": {"status": ["handled", "deferred", "rejected"]}},
    "webhook": {"fields": ["received", "webhook_id"]},
    "probe": {"fields": []},
}


def _read(path, since=0, limit=4000):
    if not path.exists():
        return []
    out = []
    with path.open() as f:
        for line in f:
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get("ts", 0) > since:
                out.append(r)
    return out[-limit:]


def _check(name, item, reply):
    """Compare our answer with what is expected. Returns a list of problems (empty = looks right)."""
    probs = []
    if reply is None:
        return ["no reply sent"]
    if "error" in reply:
        probs.append(f"we answered with an error: {str(reply['error'])[:160]}")
    out = reply.get("output") or {}
    exp = EXPECT.get(name) or EXPECT.get(item.get("kind"), {})
    for f in exp.get("fields", []):
        if isinstance(out, dict) and f not in out:
            probs.append(f"missing field '{f}'")
    for f, allowed in exp.get("one_of", {}).items():
        if isinstance(out, dict) and f in out and out[f] not in allowed:
            probs.append(f"'{f}' is '{out[f]}', expected one of {allowed}")
    if name == "order_status" and isinstance(out, dict) and out.get("state") == "live" and not out.get("release"):
        probs.append("live but no release")
    if name == "deliver" and isinstance(out, dict) and out.get("status") == "deferred":
        probs.append("delivery deferred: the app could not handle it")
    return probs


def feed(since=0):
    """Every exchange, newest last: relay items paired with our replies, and our calls into the world."""
    rows, items, schemas = [], {}, {}
    for r in _read(RELAY, since - 600 if since else 0):
        d = r.get("data") or {}
        mid = d.get("message_id")
        if r["what"] == "in" and mid:
            items.setdefault(mid, {"in": d, "in_ts": r["ts"], "out": None, "out_ts": None})
        elif r["what"] == "out" and mid and mid in items:
            items[mid]["out"], items[mid]["out_ts"] = d, r["ts"]
        elif r["what"] in ("error", "connected"):
            rows.append({"ts": r["ts"], "src": "relay", "name": r["what"], "ok": r["what"] == "connected",
                         "title": r["what"] if r["what"] == "connected" else str(d.get("error", d))[:140],
                         "sent": None, "returned": d, "expected": None, "problems": [] if r["what"] == "connected" else [str(d.get("error", d))[:200]]})
    for mid, x in items.items():
        it, rep = x["in"], x["out"]
        name = it.get("tool") or it.get("kind")
        args = it.get("args") or {}
        late = rep is not None and x["out_ts"] * 1000 > (it.get("deadline_ms") or 1e18)
        probs = _check(name, it, rep)
        if late:
            probs.insert(0, f"LATE: replied {x['out_ts'] - it['deadline_ms'] / 1000:.1f} s after the deadline")
        secs = round(x["out_ts"] - x["in_ts"], 2) if rep else None
        budget = round(it["deadline_ms"] / 1000 - x["in_ts"], 1) if it.get("deadline_ms") else None
        p = args.get("payload") if isinstance(args.get("payload"), dict) else {}
        label = {"deliver": f"{args.get('request_id', '')} {json.dumps(p)[:60]}",
                 "submit_order": f"{args.get('kind', '')} {args.get('order_id', '')}",
                 "order_status": args.get("order_id", "")}.get(name, "")
        out = (rep or {}).get("output") or {}
        rows.append({"ts": x["in_ts"], "src": "relay", "name": name, "kind": it.get("kind"), "mid": mid,
                     "ok": not probs, "title": f"{name} {label}".strip(),
                     "brief": (out.get("summary") or out.get("note") or out.get("message") or "")[:140] if isinstance(out, dict) else "",
                     "secs": secs, "budget": budget, "sent": it, "returned": rep,
                     "expected": {"answer_fields (contract v1, our reading)": EXPECT.get(name) or EXPECT.get(it.get("kind")),
                                  "deadline": it.get("deadline"), "seconds_allowed": budget},
                     "problems": probs, "request_id": args.get("request_id"), "product_id": args.get("product_id")})
    for r in _read(WORLD, since):
        if r["what"] == "tools":
            for t in r.get("tools") or []:
                schemas[t["name"]] = {"description": t.get("description"), "inputSchema": t.get("inputSchema")}
            continue
        if r["what"] not in ("call", "call_error"):
            continue
        err = r.get("error")
        msg = None
        if err:
            try:
                msg = json.loads(err.split(": ", 1)[1].rstrip("')"))["error"]
            except Exception:
                msg = err[:300]
        rows.append({"ts": r["ts"], "src": "world", "name": r.get("tool"), "ok": not err,
                     "title": f"{r.get('tool')} ({r.get('purpose', '')})",
                     "brief": (str(msg)[:140] if err else json.dumps(r.get("args"))[:140]),
                     "secs": r.get("seconds"), "sent": {"tool": r.get("tool"), "args": r.get("args")},
                     "returned": r.get("out") if not err else {"error": msg},
                     "expected": schemas.get(r.get("tool")) or "(tool list not logged yet)",
                     "problems": [f"Sim Hours refused it: {msg}"] if err else []})
    rows.sort(key=lambda x: x["ts"])
    return [r for r in rows if r["ts"] > since]


def grades():
    out = []
    for f in sorted(glob.glob("var/runs/*grade*.json")):
        try:
            out.append({"file": Path(f).name, **json.loads(Path(f).read_text())})
        except ValueError:
            pass
    return out


PAGE = r"""<!doctype html><html><head><meta charset="utf-8"><title>Harness viewer</title>
<style>
:root{--bg:#0e1420;--panel:#151d2c;--line:#24304a;--text:#dbe3f0;--dim:#8a97ad;--ok:#3fb68b;--bad:#e5534b;--warn:#d9a441;--acc:#6ea8fe}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:13px/1.45 system-ui,Segoe UI,sans-serif}
header{display:flex;gap:16px;align-items:center;padding:10px 16px;border-bottom:1px solid var(--line);flex-wrap:wrap}
h1{font-size:15px;margin:0}.pill{padding:2px 8px;border-radius:10px;background:var(--panel);border:1px solid var(--line);color:var(--dim)}
.pill b{color:var(--text)}button,select{background:var(--panel);color:var(--text);border:1px solid var(--line);border-radius:6px;padding:4px 10px;cursor:pointer}
button.on{border-color:var(--acc);color:var(--acc)}
main{display:grid;grid-template-columns:minmax(380px,40%) 1fr;height:calc(100vh - 50px)}
#list{overflow:auto;border-right:1px solid var(--line)}
.row{display:grid;grid-template-columns:62px 54px 1fr 54px;gap:8px;padding:6px 12px;border-bottom:1px solid var(--line);cursor:pointer;align-items:start}
.row:hover{background:#18223a}.row.sel{background:#1c2946}
.t{color:var(--dim);font-variant-numeric:tabular-nums}.src{font-size:11px;padding:1px 6px;border-radius:4px;text-align:center}
.src.relay{background:#1d3357;color:#9cc2ff}.src.world{background:#2f2650;color:#c5b3ff}
.title{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.brief{color:var(--dim);font-size:12px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.dot{display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:6px}.okc{background:var(--ok)}.badc{background:var(--bad)}
.secs{text-align:right;color:var(--dim);font-variant-numeric:tabular-nums}.secs.slow{color:var(--warn)}
#detail{overflow:auto;padding:14px 18px}
.probs{margin:0 0 12px;padding:10px 12px;border-radius:8px;border:1px solid}
.probs.bad{border-color:#6b2a2a;background:#2a1616}.probs.good{border-color:#1f5641;background:#11261e}
.cols{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px}
.box{background:var(--panel);border:1px solid var(--line);border-radius:8px;min-width:0}
.box h3{margin:0;padding:7px 10px;font-size:12px;border-bottom:1px solid var(--line);color:var(--dim);text-transform:uppercase;letter-spacing:.04em}
pre{margin:0;padding:10px;white-space:pre-wrap;word-break:break-word;font:12px/1.4 ui-monospace,Consolas,monospace;max-height:60vh;overflow:auto}
.story pre{max-height:none}.hint{color:var(--dim)}.k{color:#9cc2ff}.s{color:#b5e3a1}.n{color:#f0b37e}
#grade table{border-collapse:collapse;margin-top:6px}#grade td{padding:2px 10px 2px 0}
@media (max-width:1100px){.cols{grid-template-columns:1fr}}
</style></head><body>
<header><h1>Harness viewer</h1>
<span class="pill">items <b id="n">0</b></span><span class="pill">problems <b id="nbad">0</b></span>
<span class="pill">avg reply <b id="avg">-</b></span>
<span>show:</span><button data-f="all" class="on">all</button><button data-f="relay">Sim Hours → us</button>
<button data-f="world">us → world</button><button data-f="bad">problems only</button>
<button id="follow" class="on">follow newest</button><button id="gradeb">grades</button>
<span class="hint" id="age"></span></header>
<main><div id="list"></div><div id="detail"><p class="hint">Pick a row. Left: everything that happened, newest at the bottom.
Green dot = looks right, red = a problem (late, missing field, refused, deferred).</p></div></main>
<script>
let rows=[],since=0,filter="all",sel=null,follow=true;
const esc=s=>String(s).replace(/[&<>]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;"}[c]));
const pretty=o=>o==null?'<span class="hint">(nothing)</span>':esc(JSON.stringify(o,null,2))
 .replace(/"([^"]+)":/g,'<span class="k">"$1"</span>:').replace(/: "([^"]*)"/g,': <span class="s">"$1"</span>').replace(/: (-?\d+\.?\d*)/g,': <span class="n">$1</span>');
const hhmm=ts=>new Date(ts*1000).toISOString().slice(11,19);
function show(r){return filter=="all"||(filter=="bad"?!r.ok:r.src==filter)}
function render(){const L=document.getElementById("list"),vis=rows.filter(show);
 L.innerHTML=vis.map((r,i)=>`<div class="row ${sel===r?'sel':''}" data-i="${rows.indexOf(r)}"><span class="t">${hhmm(r.ts)}</span>
 <span class="src ${r.src}">${r.src=="relay"?"in":"out"}</span><div><div class="title"><span class="dot ${r.ok?'okc':'badc'}"></span>${esc(r.title)}</div>
 <div class="brief">${esc(r.problems&&r.problems.length?r.problems[0]:(r.brief||""))}</div></div>
 <span class="secs ${r.secs>5?'slow':''}">${r.secs!=null?r.secs+' s':''}</span></div>`).join("");
 document.getElementById("n").textContent=rows.length;document.getElementById("nbad").textContent=rows.filter(r=>!r.ok).length;
 const d=rows.filter(r=>r.src=="relay"&&r.secs!=null);document.getElementById("avg").textContent=d.length?(d.reduce((a,r)=>a+r.secs,0)/d.length).toFixed(1)+" s":"-";
 if(follow)L.scrollTop=L.scrollHeight;}
async function detail(r){sel=r;render();const D=document.getElementById("detail");
 const p=r.problems&&r.problems.length?`<div class="probs bad"><b>Problems</b><br>${r.problems.map(esc).join("<br>")}</div>`:`<div class="probs good">Looks right: every expected field is there${r.budget?`, answered in ${r.secs} s of ${r.budget} s allowed`:''}.</div>`;
 D.innerHTML=`<h2 style="margin:0 0 8px;font-size:15px">${esc(r.title)} <span class="hint">${hhmm(r.ts)}${r.mid?' · '+r.mid:''}</span></h2>${p}
 <div class="cols"><div class="box"><h3>${r.src=="relay"?"Sim Hours sent":"We sent the world"}</h3><pre>${pretty(r.sent)}</pre></div>
 <div class="box"><h3>${r.src=="relay"?"We returned":"The world answered"}</h3><pre>${pretty(r.returned)}</pre></div>
 <div class="box"><h3>Expected</h3><pre>${pretty(r.expected)}</pre></div></div><div id="story"></div>`;
 if(r.request_id){const s=await (await fetch(`/api/story?rid=${encodeURIComponent(r.request_id)}&pid=${encodeURIComponent(r.product_id||"")}`)).text();
  document.getElementById("story").innerHTML=`<div class="box story" style="margin-top:10px"><h3>Inside the app: what happened to this delivery</h3><pre>${esc(s)}</pre></div>`;}}
document.getElementById("list").onclick=e=>{const el=e.target.closest(".row");if(el){follow=false;document.getElementById("follow").classList.remove("on");detail(rows[+el.dataset.i]);}};
document.querySelectorAll("[data-f]").forEach(b=>b.onclick=()=>{filter=b.dataset.f;document.querySelectorAll("[data-f]").forEach(x=>x.classList.toggle("on",x===b));render();});
document.getElementById("follow").onclick=e=>{follow=!follow;e.target.classList.toggle("on",follow);render();};
document.getElementById("gradeb").onclick=async()=>{const g=await (await fetch("/api/grades")).json();sel=null;render();
 document.getElementById("detail").innerHTML=`<div id="grade"><h2 style="font-size:15px">Grades Sim Hours returned</h2>`+(g.length?g.map(x=>`<div class="box" style="padding:10px;margin-bottom:10px"><b>${esc(x.file)}</b> composite <b>${x.composite}</b> (${esc(x.tier||"")})
 <table>${(x.axes||[]).map(a=>`<tr><td>${esc(a.axis)}</td><td><b>${(a.score_bp/100).toFixed(1)}%</b></td><td class="hint">${esc(a.detail)}</td></tr>`).join("")}</table></div>`).join(""):'<p class="hint">none yet</p>')+`</div>`;};
async function poll(){try{const r=await (await fetch("/api/feed?since="+since)).json();
 if(r.rows.length){const seen=new Set(rows.map(x=>x.mid||x.ts+x.title));for(const x of r.rows){const k=x.mid||x.ts+x.title;
  const j=rows.findIndex(y=>(y.mid||y.ts+y.title)===k);if(j>=0)rows[j]=x;else rows.push(x);}rows.sort((a,b)=>a.ts-b.ts);render();}
 since=r.until;document.getElementById("age").textContent="updated "+new Date().toLocaleTimeString();}catch(e){document.getElementById("age").textContent="viewer offline?";}
 setTimeout(poll,2000);}
poll();
</script></body></html>"""


class H(BaseHTTPRequestHandler):
    def do_GET(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path == "/":
            return self._send(200, PAGE.encode(), "text/html; charset=utf-8")
        if u.path == "/api/feed":
            since = float(q.get("since") or 0)
            now = time.time()
            # re-send the last 3 minutes so a reply that came after its item shows up on the same row
            rows = feed(max(0, since - 180) if since else 0)
            return self._json({"rows": rows, "until": now})
        if u.path == "/api/story":
            from . import trace
            try:
                text = trace.story(q.get("rid", ""), q.get("pid") or None)
            except Exception as e:
                text = f"(no story: {e})"
            return self._send(200, text.encode(), "text/plain; charset=utf-8")
        if u.path == "/api/grades":
            return self._json(grades())
        self._send(404, b"not found", "text/plain")

    def _json(self, obj):
        self._send(200, json.dumps(obj, default=str).encode(), "application/json")

    def _send(self, code, body, ctype):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    print(f"viewer on http://localhost:{PORT}  (reads var/logs; Ctrl+C to stop)")
    ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
