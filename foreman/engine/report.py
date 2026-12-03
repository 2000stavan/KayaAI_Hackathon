"""Job report (P4.6, F-14): structured facts first, model wording second, citation check last.

1. Code collects FACTS about the job: actions taken, approvals waiting, waits, escalations,
   failures, promises about the job's entities, and schedule risk from the Impact Graph. Each fact
   carries its own sources and confidence.
2. Optionally the model rewrites each fact as a sentence (by fact_id) and writes a summary. It can't
   add facts or sources: a line whose fact_id doesn't exist is dropped.
3. The citation checker removes any line whose sources fail (F-11).
Without a model, the deterministic sentences are used as they are.
"""

from __future__ import annotations

import json
from typing import Any

from foreman.engine import llm as llm_mod
from foreman.engine.agent import SYSTEM_BASE, capabilities_missing
from foreman.engine.executor import Engine
from foreman.impact.graph import build_graph, node_for_entity
from foreman.impact.slip import analyze, record
from foreman.promises.ledger import list_promises
from foreman.trust import citations, confidence

REPORT_OUT = {
    "type": "object", "additionalProperties": False, "required": ["summary", "lines"],
    "properties": {
        "summary": {"type": "string"},
        "lines": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["fact_id", "text"],
                                             "properties": {"fact_id": {"type": "string"}, "text": {"type": "string"}}}},
    },
}
REPORT_SYSTEM = SYSTEM_BASE + (
    "\n\nTask: write the project manager's report for a job. You get a list of FACTS, each with a fact_id. "
    "Rewrite each fact as one clear sentence, keeping every ID, date and number exactly as given. Do not add, "
    "merge or invent facts. Put the most urgent facts first. Also write a 2-3 sentence summary."
)
FULL = confidence.from_factors([("from_records", "direct", 1.0)])


def _entities(eng: Engine, job_id: str) -> list[str]:
    seen: list[str] = []
    for s in eng.steps_dicts(job_id):
        vals = [s["inputs"].get(k) for k in ("about", "entity_id", "submittal_id", "po_id")]
        vals += list(s["inputs"].get("entity_ids") or [])
        if s.get("wait"):
            vals.append(s["wait"]["condition"].get("entity"))
        for row in (s.get("result") or {}).get("rows", []) if s["tool"] == "read_submittal_log" else []:
            vals.append(row.get("submittal_id"))
        for v in vals:
            if v and v not in seen:
                seen.append(v)
    return seen


def facts(eng: Engine, job_id: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    conn = eng.conn

    def add(category: str, text: str, sources: list[dict[str, Any]], conf: dict[str, Any] | None = None) -> None:
        out.append({"fact_id": f"F{len(out) + 1}", "category": category, "text": text, "sources": sources,
                    "confidence": conf or FULL})

    for a in conn.execute("SELECT * FROM actions WHERE job_id=? AND status='confirmed' AND tier='T2' ORDER BY action_id", (job_id,)):
        payload = json.loads(a["payload_json"])
        if a["action_type"] == "issue_po":
            add("done", f"Issued a purchase order to {payload.get('vendor_id')} ({a['external_ref']}) after approval.",
                [{"type": "vendor", "ref": payload["vendor_id"]}] if payload.get("vendor_id") else [])
            continue
        kind = {"send_email": "an email", "notify_external": "a notification"}.get(a["action_type"], a["action_type"])
        add("done", f"Sent {kind} to {', '.join(payload.get('to', []))} "
                    f"(\"{payload.get('subject', '')}\", {a['external_ref']}) after approval.",
            [{"type": "email", "ref": a["external_ref"]}] if a["external_ref"] else [])
    for apr in eng.approvals_dicts(job_id):
        add("needs_human", f"Waiting for your approval ({apr['approval_id']}): {apr['summary']}.", apr["sources"], apr["confidence"])
    for s in eng.steps_dicts(job_id):
        st = s["status"]
        if st == "waiting" and s.get("wait"):
            c = s["wait"]["condition"]
            add("waiting", f"Waiting for {c['kind'].replace('_', ' ')} from {c.get('vendor_id')} about {c.get('entity')} "
                           f"until {s['wait']['deadline_sim_date']}, then {s['wait']['on_timeout']['action'].replace('_', ' ')} (policy D-18).",
                [{"type": "vendor", "ref": c["vendor_id"]}] if c.get("vendor_id") else [])
        elif st == "blocked":
            meta = json.loads(eng._step_row(s["step_id"])["meta_json"] or "{}")
            if meta.get("escalated"):
                c = (s.get("wait") or {}).get("condition", {})
                why = (f"no reply from {c.get('vendor_id')} about {c.get('entity')} after "
                       f"{(s.get('wait') or {}).get('on_timeout', {}).get('escalate_after_round', 2)} chases, so it was escalated "
                       "to you and no more emails will go out automatically (policy D-18)")
            elif meta.get("retry_on"):
                why = f"the tool kept failing; Foreman will retry on {meta['retry_on']}"
            elif meta.get("needs_human"):
                why = "the tool still failed after the retry on the next working day"
            else:
                why = (s.get("result") or {}).get("error") or "it can't continue without you"
            add("needs_human", f"{s['title']} is blocked and needs you: {why}.",
                s["sources"] or ([{"type": "vendor", "ref": (s.get('wait') or {}).get('condition', {}).get('vendor_id')}]
                                 if (s.get('wait') or {}).get('condition', {}).get('vendor_id') else []))
        elif st == "failed":
            add("needs_human", f"Step {s['step_id']} ({s['title']}) failed: {(s.get('result') or {}).get('error', 'unknown error')}.", [])
        elif st == "unsupported":
            add("unsupported", f"Step {s['step_id']} ({s['title']}) can't be done: tool {s['tool']} isn't available.", [])
    for cap in capabilities_missing(conn, job_id):
        add("unsupported", f"Not done, because no tool can do it: {cap.rstrip('. ')}.", [])
    goal = eng.job_dict(job_id)["goal"] or {}
    for q in goal.get("open_questions", []):
        add("needs_human", f"Open question for you: {q}", [])

    ents = _entities(eng, job_id)
    for p in list_promises(conn):
        if p["entity"]["id"] in ents and p["status"] in ("broken", "at_risk", "open"):
            due = p["due"]
            when = "no date given" if not due else (due["latest"] if due["earliest"] == due["latest"] else f"{due['earliest']} to {due['latest']}")
            cat = "at_risk" if p["status"] in ("broken", "at_risk") else "info"
            add(cat, f"{p['promisor']['name']} promised \"{p['quote']}\" ({when}); it is {p['status'].replace('_', ' ')} ({p['promise_id']}).",
                p["sources"] + [{"type": "promise", "ref": p["promise_id"]}], p["confidence"])

    # Changes to the job's records while it ran (price changes, schedule changes, incomplete documents).
    installs = {r[0] for e in ents for r in conn.execute(
        "SELECT linked_activity_id FROM submittals WHERE submittal_id=? UNION SELECT linked_activity_id FROM pos WHERE po_id=?", (e, e))}
    created = eng.job_dict(job_id)["created_sim_date"]
    for ev in conn.execute("SELECT * FROM events WHERE received_sim_date >= ? ORDER BY rowid", (created,)):
        d = json.loads(ev["data_json"])
        if ev["kind"] == "po_change" and d.get("po_id") in ents:
            add("needs_human", f"{d['po_id']} {d['field'].replace('_', ' ')} changed from {d.get('old')} to {d.get('new')} "
                               f"({ev['event_id']}, {ev['received_sim_date']}). Not accepted automatically: please review.",
                [{"type": "po", "ref": d["po_id"], "locator": {"field": d["field"]}}])
        elif ev["kind"] == "schedule_change" and d.get("activity_id") in installs:
            add("at_risk", f"Schedule change on {d['activity_id']}: duration {d.get('old')} -> {d.get('new')} working days "
                           f"({d.get('reason') or 'no reason given'}; {ev['event_id']}).",
                [{"type": "activity", "ref": d["activity_id"]}])
        elif ev["kind"] == "document_received" and d.get("entity_id") in ents and d.get("log_update"):
            add("done", f"{d['entity_id']} received ({d.get('doc_type')}, {ev['event_id']}): submittal log updated from "
                        f"{d['log_update']['before']['status']} to {d['log_update']['after']['status']} on "
                        f"{d['log_update']['after']['submitted_sim_date']}.",
                [{"type": "submittal", "ref": d["entity_id"], "locator": {"field": "status"}}])
        elif ev["kind"] == "document_received" and d.get("entity_id") in ents and d.get("missing_items"):
            add("needs_human", f"{d['entity_id']} arrived incomplete ({ev['event_id']}): missing {', '.join(d['missing_items'])}.",
                [{"type": "submittal", "ref": d["entity_id"]}] if conn.execute(
                    "SELECT 1 FROM submittals WHERE submittal_id=?", (d["entity_id"],)).fetchone() else [])

    # Schedule risk: float before each milestone target for the job's submittals and POs (no slip assumed).
    g = build_graph(conn)
    risks = []
    for e in ents:
        if node_for_entity(g, e) is None:
            continue
        res = analyze(g, e, 0, trigger={"type": "manual", "ref": e})
        if res:
            worst = min(res, key=lambda r: r["float_before_days"])
            risks.append(worst)
    if risks:
        stored = record(conn, sorted(risks, key=lambda r: r["float_before_days"]))
        for i, r in enumerate(stored, start=1):
            crit = "is on the critical path to" if r["on_critical_path"] else "feeds"
            cat = "at_risk" if r["on_critical_path"] or r["float_before_days"] <= 5 else "info"
            fl = r["float_before_days"]
            margin = (f"with {fl} working day(s) of float before the target; any further slip beyond that delays the milestone"
                      if fl >= 0 else f"and is already {-fl} working day(s) behind the target")
            add(cat, f"Schedule risk #{i}: {r['trigger']['ref']} {crit} {r['milestone']}, {margin} ({r['impact_id']}).",
                r["sources"], r["confidence"])
    return out


def build_report(eng: Engine, job_id: str, llm: llm_mod.LLM | None = None) -> dict[str, Any]:
    job = eng.job_dict(job_id)
    fs = facts(eng, job_id)
    lines = [{"text": f["text"], "category": f["category"], "sources": f["sources"], "confidence": f["confidence"],
              "_fact": f["fact_id"]} for f in fs]
    summary = None
    if llm is not None and fs:
        out = llm_mod.call(eng.conn, llm, purpose="write_report", system=REPORT_SYSTEM, schema_name="report",
                           schema=REPORT_OUT, job_id=job_id,
                           user=json.dumps({"instruction": job["instruction"],
                                            "facts": [{k: f[k] for k in ("fact_id", "category", "text")} for f in fs]}, indent=1))
        by_id = {l["_fact"]: l for l in lines}
        ordered = []
        for w in out["lines"]:
            base = by_id.pop(w["fact_id"], None)   # unknown fact_ids are dropped: the model can't add facts
            if base:
                ordered.append({**base, "text": w["text"]})
        lines = ordered + list(by_id.values())    # facts the model skipped are kept with the plain wording
        summary = out["summary"]
    lines = [{k: v for k, v in l.items() if k != "_fact"} for l in lines]
    needs_src = [l for l in lines if l["category"] not in ("unsupported", "needs_human") or l["sources"]]
    free = [l for l in lines if l not in needs_src]
    kept, flags = citations.filter_items(eng.conn, needs_src, job_id=job_id)
    kept_all = [l for l in lines if l in kept or l in free]
    for l in kept_all:
        if l["category"] == "unsupported":
            flags.append({"code": "unsupported", "message": l["text"], "related": [job_id]})
    counts = {c: sum(1 for l in kept_all if l["category"] == c) for c in ("done", "waiting", "needs_human", "at_risk", "unsupported")}
    if summary is None:
        summary = (f"{counts['done']} action(s) done, {counts['waiting']} waiting on replies, {counts['needs_human']} need you, "
                   f"{counts['at_risk']} schedule or promise risk(s), {counts['unsupported']} thing(s) Foreman can't do.")
    open_promises = [p["promise_id"] for p in list_promises(eng.conn) if p["entity"]["id"] in _entities(eng, job_id)
                     and p["status"] in ("open", "at_risk", "broken")]
    return {
        "job_id": job_id, "as_of_sim_date": eng.today, "status": "done" if job["status"] == "done" else "interim",
        "summary": summary, "lines": kept_all,
        "actions_taken": [r[0] for r in eng.conn.execute(
            "SELECT action_id FROM actions WHERE job_id=? AND status='confirmed' ORDER BY action_id", (job_id,))],
        "pending_approvals": [a["approval_id"] for a in eng.approvals_dicts(job_id)],
        "open_promises": open_promises, "flags": flags, "cost": llm_mod.cost_summary(eng.conn, job_id),
    }
