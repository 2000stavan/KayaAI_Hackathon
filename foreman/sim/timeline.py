"""Timeline view (P7.5, F-18): "what Foreman knew on day N", day by day, from the audit log.

    uv run foreman-timeline --job JOB-0001                       # terminal, whole run
    uv run foreman-timeline --job JOB-0001 --until 2027-01-14    # what it knew on 14 Jan
    uv run foreman-timeline --job JOB-0001 --html timeline.html  # one self-contained HTML page

Read-only: it never changes the database.
"""

from __future__ import annotations

import argparse
import html
import json
import sqlite3
import sys
from collections import OrderedDict
from pathlib import Path
from typing import Any

from foreman.config import load_config
from foreman.store import audit

HIDE = {"step_started", "clock_advanced"}   # noise for a PM; still in the full audit trail
ICONS = {"approval_requested": "needs you", "approval_decided": "decision", "action_confirmed": "done",
         "action_intended": "sending", "plan_revised": "plan changed", "plan_created": "plan",
         "promise_extracted": "promise", "promise_status_changed": "promise", "promise_rejected": "rejected",
         "impact_computed": "schedule", "event_received": "event", "step_blocked": "blocked", "retry": "retry",
         "resumed": "restart", "reconciled": "restart", "retried_after_restart": "restart",
         "citation_blocked": "blocked", "model_called": "model", "specialist_called": "specialist", "duplicate_event_ignored": "duplicate"}


def collect(conn: sqlite3.Connection, job_id: str, until: str | None = None) -> dict[str, Any]:
    days: "OrderedDict[str, list[dict[str, Any]]]" = OrderedDict()
    for e in audit.entries(conn, job_id, until_sim_date=until):
        if e["type"] in HIDE:
            continue
        days.setdefault(e["sim_date"], []).append(e)
    last = until or (next(reversed(days)) if days else None)
    promises = []
    for r in conn.execute("SELECT json FROM promises ORDER BY promise_id"):
        p = json.loads(r[0])
        hist = [h for h in p["status_history"] if not last or h["sim_date"] <= last]
        if hist:
            promises.append({"promise_id": p["promise_id"], "who": p["promisor"]["name"], "entity": p["entity"]["id"],
                             "quote": p["quote"], "status": hist[-1]["status"]})
    job = conn.execute("SELECT instruction, status FROM jobs WHERE job_id=?", (job_id,)).fetchone()
    return {"job_id": job_id, "instruction": job[0] if job else "", "as_of": last, "days": days, "promises": promises}


def render_text(t: dict[str, Any]) -> str:
    out = [f"Timeline for {t['job_id']}: {t['instruction']}", f"(what Foreman knew up to {t['as_of']})", ""]
    for day, entries in t["days"].items():
        out.append(f"== {day} ==")
        for e in entries:
            out.append(f"  [{ICONS.get(e['type'], e['type'])}] {e['summary']}")
        out.append("")
    out.append(f"Promises as of {t['as_of']}:")
    for p in t["promises"]:
        out.append(f"  {p['promise_id']} {p['status']:<10} {p['who']} ({p['entity']}): \"{p['quote']}\"")
    return "\n".join(out)


def render_html(t: dict[str, Any]) -> str:
    esc = html.escape
    days = "".join(
        f"<section><h2>{esc(day)}</h2><ul>" + "".join(
            f"<li class='{esc(e['type'])}'><span class='tag'>{esc(ICONS.get(e['type'], e['type']))}</span>{esc(e['summary'])}</li>"
            for e in entries) + "</ul></section>"
        for day, entries in t["days"].items())
    proms = "".join(f"<tr><td>{esc(p['promise_id'])}</td><td class='st {esc(p['status'])}'>{esc(p['status'])}</td>"
                    f"<td>{esc(p['who'])}</td><td>{esc(p['entity'] or '')}</td><td>&ldquo;{esc(p['quote'])}&rdquo;</td></tr>"
                    for p in t["promises"])
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Foreman timeline</title>
<style>
:root{{--bg:#fafaf9;--fg:#1c1917;--muted:#78716c;--line:#e7e5e4;--card:#fff;--warn:#b45309;--bad:#b91c1c;--ok:#15803d}}
@media (prefers-color-scheme: dark){{:root{{--bg:#1c1917;--fg:#f5f5f4;--muted:#a8a29e;--line:#44403c;--card:#292524;--warn:#f59e0b;--bad:#f87171;--ok:#4ade80}}}}
body{{background:var(--bg);color:var(--fg);font:15px/1.5 system-ui,sans-serif;margin:0;padding:24px 16px;max-width:900px;margin:auto}}
h1{{font-size:20px;margin:0 0 4px}} .sub{{color:var(--muted);margin-bottom:24px}}
section{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px 16px;margin-bottom:14px}}
h2{{font-size:15px;margin:0 0 8px}} ul{{list-style:none;margin:0;padding:0}} li{{padding:4px 0;border-top:1px solid var(--line)}}
li:first-child{{border-top:0}} .tag{{display:inline-block;min-width:92px;color:var(--muted);font-size:12px;text-transform:uppercase}}
.approval_requested,.step_blocked{{color:var(--warn)}} .citation_blocked,.promise_rejected{{color:var(--bad)}}
table{{width:100%;border-collapse:collapse;background:var(--card)}} td{{border-top:1px solid var(--line);padding:6px;vertical-align:top}}
.st.broken{{color:var(--bad)}} .st.at_risk{{color:var(--warn)}} .st.kept{{color:var(--ok)}}
</style></head><body>
<h1>{esc(t['job_id'])}: {esc(t['instruction'])}</h1>
<div class="sub">What Foreman knew up to {esc(str(t['as_of']))}. Generated from the audit log; read-only.</div>
{days}<h2>Promises as of {esc(str(t['as_of']))}</h2><table>{proms}</table></body></html>"""


def main(argv: list[str] | None = None) -> int:
    cfg = load_config()
    ap = argparse.ArgumentParser(description="Show what Foreman knew, day by day.")
    ap.add_argument("--db", type=Path, default=cfg.db_path)
    ap.add_argument("--job", required=True)
    ap.add_argument("--until", help="YYYY-MM-DD: show only what was known up to this simulated date")
    ap.add_argument("--html", type=Path, help="write a self-contained HTML page here")
    args = ap.parse_args(argv)
    if not Path(args.db).exists():
        print(f"error: no database at {args.db}", file=sys.stderr)
        return 1
    conn = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    if not conn.execute("SELECT 1 FROM jobs WHERE job_id=?", (args.job,)).fetchone():
        known = ", ".join(r[0] for r in conn.execute("SELECT job_id FROM jobs ORDER BY job_id")) or "none"
        print(f"error: no job {args.job} in {args.db} (jobs: {known})", file=sys.stderr)
        return 1
    t = collect(conn, args.job, args.until)
    if not t["days"]:
        print(f"No audit entries for {args.job} in {args.db}", file=sys.stderr)
        return 1
    if args.html:
        args.html.write_text(render_html(t), encoding="utf-8")
        print(f"Wrote {args.html}")
    else:
        print(render_text(t))
    return 0


if __name__ == "__main__":
    sys.exit(main())
