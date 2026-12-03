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
from foreman.impact.slip import analyze, expected_slip, fmt_range, record
from foreman.policy import MAX_DATE_SLIPS
from foreman.promises.ledger import date_slips, list_promises
from foreman.specialists import SPECIALISTS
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
    "merge or invent facts. Put the most urgent facts first. Also write a 2-3 sentence summary that STARTS with the "
    "direct answer to the instruction or what was done for it; mention other risks after that."
)
FULL = confidence.from_factors([("from_records", "direct", 1.0)])
MAX_ROWS = 10
MAX_INFO_RISKS = 3


def _fmt_submittals(rows):
    items = [f"{r['submittal_id']} ({r['description']}, {r['status'].replace('_', ' ')}"
             + (f", {r['working_days_late']} working days late)" if r.get("working_days_late") else ")") for r in rows[:MAX_ROWS]]
    return (f"{len(rows)} found: " + "; ".join(items) if rows else "none found"), [{"type": "submittal", "ref": r["submittal_id"]} for r in rows[:MAX_ROWS]]


def _fmt_mail(rows):
    items = [f"{r['message_id']} ({r['sim_date']}, from {r['from_addr']}: \"{r['subject']}\")" for r in rows[:MAX_ROWS]]
    return (f"{len(rows)} email(s): " + "; ".join(items) if rows else "no matching emails"), [{"type": "email", "ref": r["message_id"]} for r in rows[:MAX_ROWS]]


def _fmt_pos(rows):
    items = [f"{r['po_id']} ({r['description']}, promised delivery {r['promised_delivery_sim_date'] or 'after drawing approval'}, "
             f"installs into {r['linked_activity_id']})" for r in rows[:MAX_ROWS]]
    return (f"{len(rows)} PO(s): " + "; ".join(items) if rows else "no POs"), [{"type": "po", "ref": r["po_id"]} for r in rows[:MAX_ROWS]]


def _fmt_vendors(rows):
    return (f"{len(rows)} vendor(s): " + "; ".join(f"{r['vendor_id']} {r['name']}" for r in rows[:MAX_ROWS])), \
        [{"type": "vendor", "ref": r["vendor_id"]} for r in rows[:MAX_ROWS]]


def _fmt_promises(rows):
    items = [f"{p['promise_id']} {p['promisor']['name']} about {p['entity']['id'] or 'no linked item'}: \"{p['quote']}\" ({p['status']})"
             for p in rows[:MAX_ROWS]]
    return (f"{len(rows)} promise(s): " + "; ".join(items) if rows else "no promises"), [{"type": "promise", "ref": p["promise_id"]} for p in rows[:MAX_ROWS]]


def _fmt_specs(rows):
    return (f"{len(rows)} spec section(s): " + "; ".join(f"{r['spec_ref']} {r['title']}" for r in rows[:MAX_ROWS])), \
        [{"type": "spec", "ref": r["spec_ref"]} for r in rows[:MAX_ROWS]]


ANSWER_FORMATS = {"read_submittal_log": _fmt_submittals, "read_mailbox": _fmt_mail, "read_pos": _fmt_pos,
                  "read_vendors": _fmt_vendors, "list_promises": _fmt_promises, "read_spec_index": _fmt_specs}


_INPUT_SOURCE = {"vendor_id": "vendor", "po_id": "po", "submittal_id": "submittal", "activity_id": "activity", "spec_ref": "spec"}
_PREFIX_SOURCE = (("SUB-", "submittal"), ("PO-", "po"), ("A-", "activity"), ("VEN-", "vendor"))


def _searched_for(conn, inputs: dict[str, Any]) -> list[dict[str, Any]]:
    """Sources for a search that found nothing: the real records it searched for (so "none found" is still cited)."""
    out = [{"type": t, "ref": inputs[k]} for k, t in _INPUT_SOURCE.items() if isinstance(inputs.get(k), str)]
    e = inputs.get("entity_id")
    if isinstance(e, str):
        out += [{"type": t, "ref": e} for p, t in _PREFIX_SOURCE if e.startswith(p)][:1]
    return [s for s in out if not citations.check_source(conn, s)]


def _entities(eng: Engine, job_id: str) -> list[str]:
    seen: list[str] = []
    for s in eng.steps_dicts(job_id):
        vals = [s["inputs"].get(k) for k in ("about", "entity_id", "submittal_id", "po_id")]
        vals += list(s["inputs"].get("entity_ids") or [])
        if s.get("wait"):
            vals.append(s["wait"]["condition"].get("entity"))
        # Rows from a FILTERED read belong to the job (e.g. "late submittals"); reading the whole log doesn't
        # make every submittal part of the job.
        rows = (s.get("result") or {}).get("rows", []) if s["tool"] == "read_submittal_log" else []
        if rows and len(rows) <= MAX_ROWS and any(s["inputs"].get(k) is not None for k in ("late_by_days_min", "status", "submittal_id")):
            vals += [row.get("submittal_id") for row in rows]
        for v in vals:
            if v and v not in seen:
                seen.append(v)
    return seen


def facts(eng: Engine, job_id: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    conn = eng.conn

    def add(category: str, text: str, sources: list[dict[str, Any]], conf: dict[str, Any] | None = None,
            self_action: bool = False) -> None:
        out.append({"fact_id": f"F{len(out) + 1}", "category": category, "text": text, "sources": sources,
                    "confidence": conf or FULL, "_self": self_action})

    # Answers found by read steps (so question-type jobs get their answer, with the rows cited).
    for s in eng.steps_dicts(job_id):
        if s["status"] != "done" or s["tool"] not in ANSWER_FORMATS:
            continue
        rows = (s.get("result") or {}).get("rows") or []
        text, srcs = ANSWER_FORMATS[s["tool"]](rows)
        if not rows:
            srcs = _searched_for(conn, s["inputs"])
        if text:
            add("info", f"{s['title']}: {text}", srcs)

    # Specialists (F-20): what each one said, then anything the conductor's checks flagged. A disagreement
    # with the records is never settled by Foreman: both sides are shown with sources and a person decides.
    for s in eng.steps_dicts(job_id):
        if s["status"] != "done" or s["tool"] not in SPECIALISTS:
            continue
        r = s.get("result") or {}
        add("info", f"Specialist {r.get('specialist')} (mock, answers from a synthetic reference) says: {r.get('summary')}.",
            s["sources"], r.get("confidence"))
        for f in r.get("flags", []):
            label = "Specialist disagrees with the records" if f["code"] == "conflict" else f"Open item from {f['specialist']}"
            add("needs_human", f"{label}: {f['message']}.", f["sources"], r.get("confidence"))

    # Reversible changes Foreman made itself (drafts, notes, log edits). Old values are kept on the action.
    for a in conn.execute("SELECT * FROM actions WHERE job_id=? AND status='confirmed' AND tier='T1' ORDER BY action_id", (job_id,)):
        p, after, before = json.loads(a["payload_json"]), json.loads(a["after_json"] or "null"), json.loads(a["before_json"] or "null")
        if a["action_type"] == "create_draft":
            d = (after or {}).get("draft", {})
            body = " ".join((d.get("body") or "").split())
            preview = body if len(body) <= 600 else body[:600] + "…"
            add("done", f"Draft written, NOT sent ({a['action_id']}): \"{d.get('subject', '')}\" to {', '.join(d.get('to', []))}. "
                        f"Check it before sending; it was written by the model from the project records: \"{preview}\"",
                d.get("sources", []), self_action=True)
        elif a["action_type"] == "update_log_field":
            add("done", f"Submittal log updated ({a['action_id']}): {p.get('submittal_id')} {p.get('field')} {before} -> {after}.",
                [{"type": "submittal", "ref": p.get("submittal_id")}])
        elif a["action_type"] == "add_internal_note":
            add("done", f"Internal note added on {p.get('entity_id')} ({a['action_id']}): {p.get('note', '')}", [], self_action=True)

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
            what = {"reply_from": "a reply", "document_received": "a document"}.get(c["kind"], c["kind"].replace("_", " "))
            add("waiting", f"Waiting for {what} from {c.get('vendor_id')} about {c.get('entity')} "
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

    # D-22: a vendor that keeps pushing its date back needs a person, not another polite email.
    seen_pairs = set()
    for p in list_promises(conn):
        pair = (p["promisor"].get("id"), p["entity"]["id"])
        if p["promisor"].get("kind") != "vendor" or pair[1] not in ents or pair in seen_pairs:
            continue
        seen_pairs.add(pair)
        s = date_slips(conn, *pair)
        if s["count"] >= MAX_DATE_SLIPS:
            add("needs_human", f"{p['promisor']['name']} has pushed its date for {pair[1]} back {s['count']} times "
                               f"({' -> '.join(s['dates'])}). New dates no longer extend the wait (policy D-22): "
                               f"a call from you is likely more useful than another email.",
                [{"type": "promise", "ref": pid} for pid in s["promise_ids"]])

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
        elif (ev["kind"] == "inbound_email" and not conn.execute(
                "SELECT 1 FROM promise_scans WHERE message_id=?", (d.get("message_id"),)).fetchone()
              and conn.execute("SELECT 1 FROM audit_log WHERE type='promise_extraction_failed' AND json_extract(data_json,"
                               "'$.message_id')=?", (d.get("message_id"),)).fetchone()
              and any(e in f"{d.get('subject', '')} {d.get('body', '')}" for e in ents)):
            add("needs_human", f"Reply {d['message_id']} from {d.get('from')} couldn't be read for promises (the model was "
                               f"unavailable); it will be retried. Please read it yourself in the meantime.",
                [{"type": "email", "ref": d["message_id"]}])
        elif ev["kind"] == "document_received" and d.get("entity_id") in ents and d.get("missing_items"):
            add("needs_human", f"{d['entity_id']} arrived incomplete ({ev['event_id']}): missing {', '.join(d['missing_items'])}.",
                [{"type": "submittal", "ref": d["entity_id"]}] if conn.execute(
                    "SELECT 1 FROM submittals WHERE submittal_id=?", (d["entity_id"],)).fetchone() else [])

    # Schedule risk: for each of the job's submittals and POs, the slip the evidence now implies (latest live
    # promise, or "still not here today"), pushed through the Impact Graph against each milestone target.
    g = build_graph(conn)

    def _effect(x: dict[str, Any]) -> dict[str, Any]:
        """What THIS item's slip does to one milestone: how far it moves the forecast, and how much of the
        milestone's lateness past its target it is responsible for (other work may already make it late)."""
        d, t = x["_detail"], g.targets[x["milestone"]]
        moved = {k: d["ef_after"][k] - d["ef_before"] for k in ("min", "likely", "max")}
        past = {k: max(0, d["ef_after"][k] - t) for k in moved}
        caused = {k: max(0, min(moved[k], past[k])) for k in moved}
        return {"x": x, "moved": moved, "past": past, "caused": caused, "already": max(0, d["ef_before"] - t)}

    risks = []
    for e in ents:
        if node_for_entity(g, e) is None:
            continue
        exp = expected_slip(conn, g, e, eng.today)
        slip = exp["slip"] if exp else {"min": 0, "likely": 0, "max": 0}
        trigger = ({"type": "promise", "ref": exp["promise"]["promise_id"]} if exp and exp["promise"]
                   else {"type": "manual", "ref": e})
        res = analyze(g, e, slip, trigger=trigger, soft=bool(exp and exp["soft"]))
        if res:
            effs = [_effect(x) for x in res]
            top = max(effs, key=lambda f: (f["caused"]["likely"], f["moved"]["likely"], -f["x"]["float_before_days"]))
            moving = sorted((f for f in effs if f["moved"]["max"] > 0), key=lambda f: g.targets[f["x"]["milestone"]])
            risks.append((top["x"], e, exp, top, moving))
    if risks:
        risks.sort(key=lambda t: (-t[3]["caused"]["likely"], -t[3]["moved"]["likely"],
                                  t[0]["float_before_days"] - t[0]["slip_input_days"]["max"], t[1]))
        stored = record(conn, [t[0] for t in risks])
        shown_info, rest = 0, []
        for i, (r, (_, ent, exp, top, moving)) in enumerate(zip(stored, risks), start=1):
            r["_entity"] = ent
            crit = "is on the critical path to" if r["on_critical_path"] else "feeds"
            slip, fl = r["slip_input_days"], r["float_before_days"]
            left = fl - slip["max"]
            if slip["max"] > 0:
                cat = "at_risk" if top["caused"]["max"] > 0 or 0 <= left <= 5 else "info"
            else:
                cat = "at_risk" if r["on_critical_path"] or fl <= 5 else "info"
            if cat == "info":
                if shown_info >= MAX_INFO_RISKS:   # keep the report readable: summarise the comfortable ones
                    rest.append(r)
                    continue
                shown_info += 1
            srcs = r["sources"] + ([{"type": "promise", "ref": exp["promise"]["promise_id"]}]
                                   if exp and exp["promise"] else [])
            if slip["max"] > 0:
                chain = " -> ".join(c["node"] for c in r["chain"])
                parts = []
                for f in moving:
                    m, target = f["x"]["milestone"], g.target_dates[f["x"]["milestone"]]
                    likely = f" (likely {f['moved']['likely']})" if f["moved"]["min"] != f["moved"]["max"] else ""
                    if f["past"]["max"] > 0:
                        was = f"; it was already {f['already']} behind before this" if f["already"] else ""
                        parts.append(f"{m} moves {fmt_range(f['moved'])} working day(s) later{likely}, to "
                                     f"{fmt_range(f['past'])} past its target {target}{was}")
                    else:
                        parts.append(f"{m} moves {fmt_range(f['moved'])} working day(s) later{likely} but still meets "
                                     f"its target {target}")
                if parts:
                    effect = "; ".join(parts)
                elif left >= 0:
                    effect = f"No milestone moves: {r['milestone']} still has {left} working day(s) of float left"
                else:
                    effect = "No milestone moves because of it: other work is driving the schedule"
                cp = f" (on the critical path to {r['milestone']})" if r["on_critical_path"] else ""
                add(cat, f"Schedule risk #{i}: {ent}{cp}: {exp['why']}, so it arrives {fmt_range(slip)} working day(s) later "
                         f"than the schedule assumes. {effect}. Path: {chain} ({r['impact_id']}).",
                    srcs, r["confidence"])
            else:
                margin = (f"with {fl} working day(s) of float before the target; any further slip beyond that delays the milestone"
                          if fl >= 0 else f"and is already {-fl} working day(s) behind the target")
                add(cat, f"Schedule risk #{i}: {ent} {crit} {r['milestone']}, {margin} ({r['impact_id']}).",
                    srcs, r["confidence"])
        if rest:
            lo, hi = min(r["float_before_days"] for r in rest), max(r["float_before_days"] for r in rest)
            add("info", f"{len(rest)} more item(s) checked have plenty of float ({lo} to {hi} working days): "
                        + ", ".join(r["_entity"] for r in rest) + ".",
                [s for r in rest for s in r["sources"]], confidence.minimum([r["confidence"] for r in rest]))
    return out


def build_report(eng: Engine, job_id: str, llm: llm_mod.LLM | None = None) -> dict[str, Any]:
    job = eng.job_dict(job_id)
    fs = facts(eng, job_id)
    lines = [{"text": f["text"], "category": f["category"], "sources": f["sources"], "confidence": f["confidence"],
              "_fact": f["fact_id"], "_self": f.get("_self", False)} for f in fs]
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
    # Lines about Foreman's own actions (a draft it wrote, a note it added) or things it can't do / needs from
    # you have nothing external to cite; every other line must carry sources that pass the checker.
    exempt = [l for l in lines if not l["sources"] and (l["_self"] or l["category"] in ("unsupported", "needs_human"))]
    lines = [{k: v for k, v in l.items() if k not in ("_fact", "_self")} for l in lines]
    free = [{k: v for k, v in l.items() if k not in ("_fact", "_self")} for l in exempt]
    needs_src = [l for l in lines if l not in free]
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
