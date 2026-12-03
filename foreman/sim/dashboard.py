"""PM dashboard: one live page showing what Foreman is doing (read-only).

    uv run foreman-dashboard                 # http://127.0.0.1:8765, reads FOREMAN_DB
    uv run foreman-dashboard --db demo.db --port 8765

Shows, for one job: the instruction and status, what needs the PM (approvals waiting, escalations, specialist
disagreements), schedule risk, the plan with each step's status, promises with their exact quotes, specialist calls,
the mail sent and received, and the latest audit entries. Every line comes from the same report and records the MCP
tools return, so the page never says anything the agent couldn't cite.

It never acts: it opens the database WITHOUT resuming the engine (no step runs, nothing is sent), so it is safe to
leave open next to Claude Desktop. The page refreshes itself when the audit log changes.
"""

from __future__ import annotations

import argparse
import html
import json
import sqlite3
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from foreman.config import load_config
from foreman.store import audit
from foreman.store.db import connect

esc = html.escape
CAT_ORDER = ["needs_human", "at_risk", "waiting", "done", "info", "unsupported"]
CAT_LABEL = {"needs_human": "Needs you", "at_risk": "At risk", "waiting": "Waiting", "done": "Done", "info": "Info",
             "unsupported": "Can't do"}
STEP_TONE = {"done": "ok", "running": "live", "ready": "live", "waiting": "wait", "waiting_approval": "you",
             "blocked": "you", "failed": "bad", "missing_input": "you", "unsupported": "bad", "cancelled": "mute",
             "pending": "mute"}
PROMISE_TONE = {"open": "wait", "at_risk": "you", "broken": "bad", "kept": "ok", "superseded": "mute"}


def _engine(db: Path):
    """An Engine over its own connection, NOT opened with Engine.open (that would resume work)."""
    from foreman.engine.executor import Engine

    return Engine(connect(db), load_config())


def version(db: Path) -> str:
    """Changes whenever anything happens (an audit entry or a new sim day), so the page knows to refresh."""
    c = sqlite3.connect(f"{db.resolve().as_uri()}?mode=ro", uri=True)
    try:
        # citation_blocked entries can be written by building a report, so they must not trigger a refresh (a loop)
        seq = c.execute("SELECT COALESCE(MAX(seq), 0) FROM audit_log WHERE type != 'citation_blocked'").fetchone()[0]
        today = c.execute("SELECT today FROM sim_clock WHERE id=1").fetchone()
        return f"{seq}-{today[0] if today else ''}"
    except sqlite3.Error:
        return "0"
    finally:
        c.close()


def collect(db: Path, job_id: str | None = None) -> dict[str, Any]:
    from foreman.engine.llm import cost_summary
    from foreman.engine.report import build_report
    from foreman.promises.ledger import list_promises
    from foreman.specialists import SPECIALISTS

    eng = _engine(db)
    try:
        conn = eng.conn
        jobs = [dict(r) for r in conn.execute("SELECT job_id, instruction, status FROM jobs ORDER BY job_id")]
        if not jobs:
            return {"jobs": [], "today": eng.today}
        job_id = job_id if any(j["job_id"] == job_id for j in jobs) else jobs[-1]["job_id"]
        rep = build_report(eng, job_id)
        steps = eng.steps_dicts(job_id)
        ents = {v for s in steps for v in [s["inputs"].get(k) for k in ("about", "entity_id", "submittal_id", "po_id")]
                + list(s["inputs"].get("entity_ids") or []) + [((s.get("wait") or {}).get("condition") or {}).get("entity")] if v}
        ents |= {ln for l in rep["lines"] for src in l["sources"] for ln in [src.get("ref")] if src.get("type") in ("submittal", "po")}
        promises = [p for p in list_promises(conn) if p["entity"]["id"] in ents]   # only this job's items
        specialist_steps = [s for s in steps if s["tool"] in SPECIALISTS]
        mail = [dict(r) for r in conn.execute(
            "SELECT message_id, direction, sim_date, from_addr, to_json, subject, action_key FROM mail_messages "
            "WHERE action_key IS NOT NULL OR message_id IN (SELECT json_extract(data_json,'$.message_id') FROM events) "
            "ORDER BY sim_date DESC, message_id DESC LIMIT 12")]
        trail = [e for e in audit.entries(conn, job_id) if e["type"] not in ("step_started", "clock_advanced")][-14:]
        return {"jobs": jobs, "job": eng.job_dict(job_id), "today": eng.today, "report": rep, "steps": steps,
                "approvals": eng.approvals_dicts(job_id), "promises": promises, "specialists": specialist_steps,
                "mail": mail, "trail": list(reversed(trail)), "cost": cost_summary(conn, job_id),
                "restarts": restarts(conn, job_id)}
    finally:
        eng.conn.close()


def restarts(conn: sqlite3.Connection, job_id: str) -> dict[str, Any] | None:
    """What happened when Foreman was stopped and started again during this job, from the audit entries
    Engine.resume() writes, plus a recount of the external actions (each must have gone out exactly once).
    None if the process never restarted while this job was open."""
    first = conn.execute("SELECT MIN(seq) FROM audit_log WHERE job_id=?", (job_id,)).fetchone()[0]
    if first is None:
        return None
    resumed = conn.execute("SELECT summary FROM audit_log WHERE type='resumed' AND seq > ? ORDER BY seq", (first,)).fetchall()
    if not resumed:
        return None
    items = [dict(r) for r in conn.execute(
        "SELECT type, sim_date, summary FROM audit_log WHERE job_id=? AND type IN ('reconciled','retried_after_restart') "
        "ORDER BY seq", (job_id,))]
    # Recount from the records themselves, not from the log: messages per action key, and identical messages.
    sent = conn.execute("SELECT to_json, subject, body FROM mail_messages WHERE direction='out' AND action_key IN "
                        "(SELECT action_key FROM actions WHERE job_id=?)", (job_id,)).fetchall()
    pos = conn.execute("SELECT COUNT(*) FROM issued_pos WHERE action_key IN (SELECT action_key FROM actions WHERE job_id=?)",
                       (job_id,)).fetchone()[0]
    dup = len(sent) - len({tuple(m) for m in sent})
    return {"count": len(resumed),
            "reconciled": sum(1 for i in items if i["type"] == "reconciled"),
            "resent": sum(1 for i in items if i["type"] == "retried_after_restart"),
            "items": items,
            "external_actions": len(sent) + pos, "duplicates": dup,
            "plans": conn.execute("SELECT COUNT(*) FROM audit_log WHERE job_id=? AND type='plan_created'",
                                  (job_id,)).fetchone()[0]}


def _restart_banner(r: dict[str, Any] | None) -> str:
    if not r:
        return ""
    ok = r["duplicates"] == 0
    facts = [f"{r['reconciled']} action(s) had already gone out: marked done, not sent again" if r["reconciled"] else None,
             f"{r['resent']} interrupted before sending: sent once with the same key" if r["resent"] else None,
             "plan loaded from saved state, not regenerated" if r["plans"] == 1 else f"{r['plans']} plans created",
             (f"{r['external_actions']} external action(s) in this job, each exactly once" if ok
              else f"{r['duplicates']} DUPLICATE external action(s)")]
    items = "".join(f"<li><span class='t'>{esc(i['sim_date'])}</span>{esc(i['summary'])}</li>" for i in r["items"])
    times = f" &times;{r['count']}" if r["count"] > 1 else ""
    head = "Picked up where it left off." if ok else "Restart check failed."
    tone = "" if ok else " bad"
    lst = f"<ul>{items}</ul>" if items else ""
    return (f"<section class='restart{tone}'><div class='rb'><span class='ri'>&#x21bb;</span>Restarted{times}</div>"
            f"<div><p><b>{head}</b> {esc(' · '.join(f for f in facts if f))}</p>{lst}</div></section>")


# ------------------------------------------------------------------ rendering

def _pill(text: str, tone: str) -> str:
    return f"<span class='pill {tone}'>{esc(text.replace('_', ' '))}</span>"


def _srcs(sources: list[dict[str, Any]]) -> str:
    refs = []
    for s in sources[:4]:
        r = s.get("ref") or ""
        if s.get("type") == "document":
            r = r.split("/")[-1]
        refs.append(esc(f"{s.get('type')}:{r}"))
    more = f" +{len(sources) - 4}" if len(sources) > 4 else ""
    return f"<span class='src'>{' · '.join(refs)}{more}</span>" if refs else ""


def _line(l: dict[str, Any]) -> str:
    conf = l.get("confidence") or {}
    score = f"<span class='conf {esc(conf.get('band', ''))}'>{conf.get('score', '')}</span>" if conf else ""
    text = esc(l["text"])
    head, sep, rest = text.partition(": ")
    if sep and (head.startswith("Schedule risk #") or head.startswith("Specialist disagrees") or head.startswith("Open item")):
        text = f"<b>{head}:</b> {rest}"
    return f"<li><p>{text}</p><div class='meta'>{score}{_srcs(l['sources'])}</div></li>"


def render(d: dict[str, Any], ver: str) -> str:
    if not d["jobs"]:
        body = ("<main class='empty'><h1>No jobs yet</h1><p>Give Foreman a job from Claude Desktop (submit_job), or run "
                "<code>uv run foreman-demo</code>, and this page fills in by itself.</p></main>")
        return _page("Foreman", body, ver)
    job, rep = d["job"], d["report"]
    by_cat: dict[str, list[dict[str, Any]]] = {}
    for l in rep["lines"]:
        by_cat.setdefault(l["category"], []).append(l)
    counts = "".join(f"<div class='count {c}'><b>{len(by_cat.get(c, []))}</b><span>{CAT_LABEL[c]}</span></div>"
                     for c in ("needs_human", "at_risk", "waiting", "done"))
    tabs = "".join(f"<a class='tab{' on' if j['job_id'] == job['job_id'] else ''}' href='/?job={esc(j['job_id'])}'>"
                   f"{esc(j['job_id'])}</a>" for j in d["jobs"])

    needs = "".join(
        f"<li class='appr'><p><b>{esc(a['approval_id'])}</b> {esc(a['summary'])}</p><div class='meta'>"
        f"<span class='conf {esc(a['confidence'].get('band', ''))}'>{a['confidence'].get('score', '')}</span>"
        f"{_srcs(a['sources'])}</div></li>" for a in d["approvals"])
    needs += "".join(_line(l) for l in by_cat.get("needs_human", []) if not l["text"].startswith("Waiting for your approval"))
    ranked = sorted(by_cat.get("at_risk", []), key=lambda l: not l["text"].startswith("Schedule risk #"))  # ranked risks first
    risk = "".join(_line(l) for l in ranked)
    other = "".join(_line(l) for c in ("waiting", "done", "info", "unsupported") for l in by_cat.get(c, []))

    plan = "".join(
        f"<li><span class='n'>{s['seq']}</span><div><p>{esc(s['title'])}</p><div class='meta'>"
        f"{_pill(s['status'], STEP_TONE.get(s['status'], 'mute'))}<span class='src'>{esc(s['tool'] or s['type'])}</span>"
        f"</div></div></li>" for s in d["steps"])
    promises = "".join(
        f"<li><q>{esc(p['quote'])}</q><div class='meta'>{_pill(p['status'], PROMISE_TONE.get(p['status'], 'mute'))}"
        f"<span class='src'>{esc(p['promisor']['name'])} · {esc(p['entity']['id'] or 'no item')} · "
        f"{esc(_due(p['due']))} · {esc(p['promise_id'])}</span></div></li>" for p in d["promises"][:8])
    spec = "".join(
        f"<li><p><b>{esc(s['tool'])}</b> {esc((s.get('result') or {}).get('summary') or (s.get('result') or {}).get('error') or s['status'])}</p>"
        f"<div class='meta'>{_pill(s['status'], STEP_TONE.get(s['status'], 'mute'))}"
        + "".join(_pill('conflict' if f['code'] == 'conflict' else 'open item', 'you') for f in (s.get('result') or {}).get('flags', []))
        + "</div></li>" for s in d["specialists"])
    mail = "".join(
        f"<li><p>{'→' if m['direction'] == 'out' else '←'} <b>{esc(m['subject'])}</b></p><div class='meta'>"
        f"<span class='src'>{esc(m['sim_date'])} · {esc(m['message_id'])} · "
        f"{esc(', '.join(json.loads(m['to_json'])) if m['direction'] == 'out' else m['from_addr'])}</span></div></li>"
        for m in d["mail"])
    trail = "".join(f"<li><span class='t'>{esc(e['sim_date'])}</span><span class='ty'>{esc(e['type'].replace('_', ' '))}</span>"
                    f"<span>{esc(e['summary'])}</span></li>" for e in d["trail"])
    cost = d["cost"]
    cost_txt = (f"{cost['model_calls']} model calls · ${cost['usd']:.3f}" if cost.get("model_calls") else "no model calls")

    body = f"""
<header><div class='brand'><span class='mark'></span>Foreman <span class='proj'>Project Alpha</span></div>
<nav>{tabs}</nav><div class='clock'><span class='dot'></span>Sim day {esc(d['today'])}</div></header>
<section class='hero'><div><p class='kicker'>{esc(job['job_id'])} · {_pill(job['status'], STEP_TONE.get(job['status'], 'wait') if job['status'] != 'needs_human' else 'you')} · {esc(cost_txt)}</p>
<h1>{esc(job['instruction'])}</h1><p class='summary'>{esc(rep['summary'])}</p></div><div class='counts'>{counts}</div></section>
{_restart_banner(d.get('restarts'))}
<div class='grid'>
<div class='main'>
<article class='panel hot'><h2>Needs you</h2><ul class='lines'>{needs or "<li class='none'>Nothing waiting on you.</li>"}</ul></article>
<article class='panel'><h2>Schedule risk</h2><ul class='lines'>{risk or "<li class='none'>No schedule risk found for this job.</li>"}</ul></article>
<article class='panel'><h2>Everything else in the report</h2><ul class='lines'>{other or "<li class='none'>Nothing yet.</li>"}</ul></article>
</div>
<div class='side'>
<article class='panel'><h2>Plan</h2><ol class='plan'>{plan}</ol></article>
<article class='panel'><h2>Promises</h2><ul class='lines'>{promises or "<li class='none'>No promises about this job's items.</li>"}</ul></article>
{f"<article class='panel'><h2>Specialists</h2><ul class='lines'>{spec}</ul></article>" if spec else ""}
<article class='panel'><h2>Mail</h2><ul class='lines'>{mail or "<li class='none'>No mail yet.</li>"}</ul></article>
<article class='panel'><h2>Latest activity</h2><ul class='trail'>{trail}</ul></article>
</div></div>"""
    return _page(f"Foreman · {job['job_id']}", body, ver)


def _due(due: dict[str, Any] | None) -> str:
    if not due:
        return "no date"
    return due["latest"] if due["earliest"] == due["latest"] else f"{due['earliest']} to {due['latest']}"


CSS = """
:root{--ink:#14181F;--ink2:#2A313C;--paper:#F4F1EA;--card:#FFFFFF;--line:#E3DDD0;--mute:#5B6270;--amber:#E8A33D;
--amber-soft:#FBEBD0;--blue:#2F6FD0;--blue-soft:#DCE8FA;--red:#B4471B;--red-soft:#F6DCCF;--green:#2E7D4F;--green-soft:#D9EEDF}
*{box-sizing:border-box}html{color-scheme:light}body{margin:0;background:var(--paper);color:var(--ink);
font:16px/1.45 Inter,system-ui,-apple-system,Segoe UI,sans-serif}
header{position:sticky;top:0;z-index:2;display:flex;align-items:center;gap:20px;padding:14px 28px;background:var(--ink);color:var(--paper)}
.brand{font:700 20px 'Space Grotesk',Inter,sans-serif;display:flex;align-items:center;gap:10px}.proj{font:500 14px Inter;color:#A9B0BC}
.mark{width:14px;height:14px;border-radius:3px;background:var(--amber)}
nav{display:flex;gap:6px;flex:1;overflow-x:auto}.tab{color:#C9CED6;text-decoration:none;padding:6px 12px;border-radius:8px;font-size:14px;white-space:nowrap}
.tab.on{background:#2E3643;color:#fff}.clock{font-size:14px;color:#C9CED6;display:flex;align-items:center;gap:8px;white-space:nowrap}
.dot{width:8px;height:8px;border-radius:50%;background:var(--amber);animation:pulse 2s infinite}@keyframes pulse{50%{opacity:.35}}
.hero{display:flex;gap:32px;align-items:flex-end;justify-content:space-between;padding:28px 28px 8px}
.kicker{margin:0 0 8px;font-size:14px;color:var(--mute);display:flex;gap:8px;align-items:center;flex-wrap:wrap}
h1{font:700 28px/1.2 'Space Grotesk',Inter,sans-serif;margin:0;max-width:900px}.summary{margin:10px 0 0;color:var(--mute);max-width:900px}
.counts{display:flex;gap:10px}.count{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:10px 16px;min-width:96px}
.count b{display:block;font:700 28px 'Space Grotesk',Inter,sans-serif}.count span{font-size:13px;color:var(--mute)}
.count.needs_human b{color:var(--red)}.count.at_risk b{color:#9A6512}.count.done b{color:var(--green)}.count.waiting b{color:var(--blue)}
.grid{display:grid;grid-template-columns:minmax(0,1.5fr) minmax(0,1fr);gap:20px;padding:20px 28px 40px}
.main,.side{display:flex;flex-direction:column;gap:20px;min-width:0}
.panel{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:18px 20px}
.panel.hot{border:2px solid var(--amber);background:#FFFBF3}
h2{font:700 15px Inter,sans-serif;text-transform:uppercase;letter-spacing:.08em;color:var(--mute);margin:0 0 12px}
ul,ol{list-style:none;margin:0;padding:0}.lines li{padding:10px 0;border-top:1px solid var(--line)}.lines li:first-child{border-top:0;padding-top:0}
.lines p{margin:0}.none{color:var(--mute)}
.meta{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-top:6px}.src{font-size:12.5px;color:var(--mute)}
.conf{font-size:12px;font-weight:700;padding:1px 7px;border-radius:6px;background:var(--green-soft);color:var(--green)}
.conf.medium{background:var(--amber-soft);color:#8A5A0E}.conf.low{background:var(--red-soft);color:var(--red)}
.pill{font-size:12px;font-weight:700;padding:2px 9px;border-radius:999px;background:#ECE8DF;color:var(--mute);text-transform:capitalize}
.pill.ok{background:var(--green-soft);color:var(--green)}.pill.wait{background:var(--blue-soft);color:#1D4C93}
.pill.you{background:var(--amber-soft);color:#8A5A0E}.pill.bad{background:var(--red-soft);color:var(--red)}.pill.live{background:var(--ink);color:#fff}
.plan li{display:flex;gap:12px;padding:9px 0;border-top:1px solid var(--line)}.plan li:first-child{border-top:0;padding-top:0}
.plan p{margin:0}.n{flex:none;width:24px;height:24px;border-radius:50%;background:#ECE8DF;font-size:12px;font-weight:700;display:grid;place-items:center}
q{display:block;font:500 16px/1.4 'Space Grotesk',Inter,sans-serif;border-left:3px solid var(--amber);padding-left:10px}
.trail li{display:grid;grid-template-columns:86px 120px 1fr;gap:8px;font-size:13px;padding:6px 0;border-top:1px solid var(--line)}
.trail li:first-child{border-top:0}.t{color:var(--mute)}.ty{font-weight:600;color:var(--ink2)}
.restart{display:flex;gap:16px;align-items:flex-start;margin:16px 28px 0;padding:14px 18px;border-radius:14px;
background:var(--green-soft);border:2px solid var(--green);color:#173F28}.restart p{margin:0}
.restart.bad{background:var(--red-soft);border-color:var(--red);color:#5A1F09}
.rb{flex:none;display:flex;align-items:center;gap:8px;font:700 15px Inter,sans-serif;background:var(--green);color:#fff;
padding:6px 12px;border-radius:999px;text-transform:uppercase;letter-spacing:.06em}.restart.bad .rb{background:var(--red)}
.ri{font-size:18px;line-height:1}.restart ul{margin:6px 0 0;font-size:13.5px}.restart li{padding:2px 0}
.restart .t{color:#2E5E40;margin-right:8px}
.empty{max-width:640px;margin:120px auto;padding:0 24px}code{background:#ECE8DF;padding:2px 6px;border-radius:6px}
@media (max-width:900px){.restart{flex-direction:column;margin:16px 16px 0}.grid{grid-template-columns:1fr}.hero{flex-direction:column;align-items:flex-start}.trail li{grid-template-columns:1fr}}
"""


def _page(title: str, body: str, ver: str) -> str:
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(title)}</title><link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Space+Grotesk:wght@500;700&display=swap" rel="stylesheet">
<style>{CSS}</style></head><body>{body}
<script>
const v = {json.dumps(ver)};
setInterval(async () => {{
  try {{ const r = await fetch('/version', {{cache: 'no-store'}}); if ((await r.text()) !== v) location.reload(); }} catch (e) {{}}
}}, 1500);
</script></body></html>"""


def make_handler(db: Path):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            url = urlparse(self.path)
            try:
                if url.path == "/version":
                    return self._send(version(db), "text/plain")
                if url.path != "/":
                    return self._send("not found", "text/plain", 404)
                job = (parse_qs(url.query).get("job") or [None])[0]
                ver = version(db)
                return self._send(render(collect(db, job), ver), "text/html")
            except Exception as e:  # show the problem instead of a blank page
                return self._send(f"Dashboard error: {e}", "text/plain", 500)

        def _send(self, text: str, ctype: str, code: int = 200):
            data = text.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", f"{ctype}; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass
    return Handler


def main(argv: list[str] | None = None) -> int:
    cfg = load_config()
    ap = argparse.ArgumentParser(description="Live, read-only PM dashboard for Foreman.")
    ap.add_argument("--db", type=Path, default=cfg.db_path)
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--html", type=Path, help="write one snapshot page here and exit, instead of serving")
    ap.add_argument("--job", help="job to show (default: the latest)")
    args = ap.parse_args(argv)
    if not args.db.exists():
        print(f"error: no database at {args.db}. Run a job first (uv run foreman-demo), or pass --db.", file=sys.stderr)
        return 1
    if args.html:
        args.html.write_text(render(collect(args.db, args.job), version(args.db)), encoding="utf-8")
        print(f"Dashboard snapshot: {args.html}")
        return 0
    srv = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(args.db))
    print(f"Foreman dashboard: http://127.0.0.1:{args.port}  (database {args.db}; read-only; Ctrl+C to stop)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
