"""Tool implementations against the simulated world (Project Alpha in SQLite).

- T0 read tools: return {"rows": [...], "sources": [...]} and change nothing.
- T1 write tools: apply a reversible change, keyed by action key (re-applying is a no-op), and
  return before/after so it can be undone.
- T2 tools: never run here directly. `build_payload` drafts what WOULD be sent; the executor
  sends it through the mail service only after human approval.

Specialist tools (lead_time_specialist, spec_check_specialist) live in foreman/specialists.py; the
executor checks their answers before using them. A registered tool with no implementation ends
`unsupported` instead of faking it.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from typing import Any

from foreman.calendar import working_days_between

INTERNAL_FROM = "sam.rivera@alpha-gc.example.com"  # PM mailbox (project.json approver CON-01)


class ToolInputError(ValueError):
    """The step's inputs are wrong or point at something that doesn't exist."""


def _rows(conn: sqlite3.Connection, sql: str, args: tuple = ()) -> list[dict[str, Any]]:
    return [dict(r) for r in conn.execute(sql, args).fetchall()]


# ------------------------------------------------------------------ T0 read tools

def read_submittal_log(conn, inputs, today):
    rows = _rows(conn, "SELECT * FROM submittals ORDER BY submittal_id")
    if inputs.get("submittal_id"):
        rows = [r for r in rows if r["submittal_id"] == inputs["submittal_id"]]
    if inputs.get("status"):
        rows = [r for r in rows if r["status"] == inputs["status"]]
    for r in rows:
        late = working_days_between(r["required_by_sim_date"], today)
        r["working_days_late"] = late if r["status"] == "not_submitted" and late > 0 else 0
    if inputs.get("late_by_days_min") is not None:
        # "At least N days late", and always actually late: 0 means "any late item", never "every submittal".
        rows = [r for r in rows if r["working_days_late"] >= max(1, int(inputs["late_by_days_min"]))]
    return {"rows": rows, "sources": [{"type": "submittal", "ref": r["submittal_id"]} for r in rows]}


def read_mailbox(conn, inputs, today):
    rows = _rows(conn, "SELECT message_id, thread_id, direction, sim_date, from_addr, subject, body, in_reply_to "
                       "FROM mail_messages ORDER BY sim_date, message_id")
    if inputs.get("vendor_id"):
        emails = {r["email"] for r in _rows(conn, "SELECT email FROM contacts WHERE vendor_id = ?", (inputs["vendor_id"],))}
        rows = [r for r in rows if r["from_addr"] in emails]
    if inputs.get("entity_id"):
        e = inputs["entity_id"]
        rows = [r for r in rows if e in (r["subject"] or "") or e in (r["body"] or "")]
    if inputs.get("since"):
        rows = [r for r in rows if r["sim_date"] >= inputs["since"]]
    return {"rows": rows, "sources": [{"type": "email", "ref": r["message_id"]} for r in rows]}


def read_schedule(conn, inputs, today):
    if inputs.get("activity_id"):
        rows = _rows(conn, "SELECT * FROM activities WHERE activity_id = ?", (inputs["activity_id"],))
        if not rows:
            raise ToolInputError(f"activity {inputs['activity_id']} not found")
    else:
        rows = _rows(conn, "SELECT * FROM activities ORDER BY activity_id")
    links = _rows(conn, "SELECT * FROM activity_links")
    return {"rows": rows, "links": links, "sources": [{"type": "activity", "ref": r["activity_id"]} for r in rows]}


def read_pos(conn, inputs, today):
    if inputs.get("po_id"):
        rows = _rows(conn, "SELECT * FROM pos WHERE po_id = ?", (inputs["po_id"],))
        if not rows:
            raise ToolInputError(f"PO {inputs['po_id']} not found")
    else:
        rows = _rows(conn, "SELECT * FROM pos ORDER BY po_id")
    for r in rows:
        r["lines"] = _rows(conn, "SELECT * FROM po_lines WHERE po_id = ? ORDER BY line", (r["po_id"],))
    return {"rows": rows, "sources": [{"type": "po", "ref": r["po_id"]} for r in rows]}


def read_vendors(conn, inputs, today):
    sql, args = "SELECT * FROM vendors", ()
    if inputs.get("vendor_id"):
        sql, args = sql + " WHERE vendor_id = ?", (inputs["vendor_id"],)
    rows = _rows(conn, sql + " ORDER BY vendor_id", args)
    for r in rows:
        r["contacts"] = _rows(conn, "SELECT * FROM contacts WHERE vendor_id = ?", (r["vendor_id"],))
    return {"rows": rows, "sources": [{"type": "vendor", "ref": r["vendor_id"]} for r in rows]}


def read_spec_index(conn, inputs, today):
    sql, args = "SELECT * FROM spec_index", ()
    if inputs.get("spec_ref"):
        sql, args = sql + " WHERE spec_ref = ?", (inputs["spec_ref"],)
    rows = _rows(conn, sql, args)
    return {"rows": rows, "sources": [{"type": "spec", "ref": r["spec_ref"]} for r in rows]}


# ------------------------------------------------------------------ T1 reversible writes

LOG_FIELDS = {"status", "submitted_sim_date", "required_by_sim_date"}


def update_log_field(conn, inputs, today, action_key):
    sid, field, value = inputs.get("submittal_id"), inputs.get("field"), inputs.get("value")
    if field not in LOG_FIELDS:
        raise ToolInputError(f"field {field!r} can't be updated (allowed: {sorted(LOG_FIELDS)})")
    row = conn.execute(f"SELECT {field} FROM submittals WHERE submittal_id = ?", (sid,)).fetchone()
    if not row:
        raise ToolInputError(f"submittal {sid} not found")
    before = row[0]
    conn.execute(f"UPDATE submittals SET {field} = ? WHERE submittal_id = ?", (value, sid))
    return {"before": {field: before}, "after": {field: value},
            "sources": [{"type": "submittal", "ref": sid, "locator": {"field": field}}]}


def add_internal_note(conn, inputs, today, action_key):
    conn.execute("INSERT INTO internal_notes (action_key, entity_id, note, sim_date) VALUES (?,?,?,?) "
                 "ON CONFLICT(action_key) DO NOTHING", (action_key, inputs.get("entity_id"), inputs.get("note", ""), today))
    return {"before": None, "after": {"note": inputs.get("note", "")}, "sources": []}


def create_draft(conn, inputs, today, action_key):
    payload = build_payload(conn, "send_email", inputs, today)
    conn.execute("INSERT INTO drafts (action_key, payload_json, sim_date) VALUES (?,?,?) ON CONFLICT(action_key) DO NOTHING",
                 (action_key, json.dumps(payload), today))
    return {"before": None, "after": {"draft": payload}, "sources": payload.get("sources", [])}


# ------------------------------------------------------------------ T2 payloads (sent only after approval)

def resolve_recipient(conn: sqlite3.Connection, vendor_id: str, today: str) -> tuple[dict[str, Any], str | None]:
    """Primary vendor contact, or their delegate while they are out of office (S2)."""
    if not conn.execute("SELECT 1 FROM vendors WHERE vendor_id = ?", (vendor_id,)).fetchone():
        raise ToolInputError(f"vendor {vendor_id} not found")
    # Primary contact = first listed in vendors.csv contact_ids, which is the lowest contact_id.
    c = conn.execute("SELECT * FROM contacts WHERE vendor_id = ? ORDER BY contact_id LIMIT 1", (vendor_id,)).fetchone()
    if c is None:
        raise ToolInputError(f"vendor {vendor_id} has no contact")
    c = dict(c)
    ooo = c.get("out_of_office_until")
    if ooo and ooo > today and c.get("delegate_id"):
        dlg = dict(conn.execute("SELECT * FROM contacts WHERE contact_id = ?", (c["delegate_id"],)).fetchone())
        return dlg, f"{c['name']} is out of office until {ooo}; sent to their named delegate {dlg['name']}."
    return c, None


def _entity_line(conn, about: str, today: str) -> tuple[str, list[dict[str, Any]], str]:
    """(sentence fragment, sources, kind). kind: late_submittal | po | submittal | other."""
    s = conn.execute("SELECT * FROM submittals WHERE submittal_id = ?", (about,)).fetchone()
    if s:
        src = [{"type": "submittal", "ref": about, "locator": {"field": "required_by_sim_date"}}]
        if s["status"] == "not_submitted" and s["required_by_sim_date"] < today:
            return f"{about} ({s['description']}), which was due on {s['required_by_sim_date']}", src, "late_submittal"
        return f"{about} ({s['description']}, due {s['required_by_sim_date']})", src, "submittal"
    p = conn.execute("SELECT * FROM pos WHERE po_id = ?", (about,)).fetchone()
    if p:
        promised = f", currently promised for {p['promised_delivery_sim_date']}" if p["promised_delivery_sim_date"] else ""
        return f"{about} ({p['description']}{promised})", [{"type": "po", "ref": about}], "po"
    a = conn.execute("SELECT * FROM activities WHERE activity_id = ?", (about,)).fetchone()
    if a:
        return f"{about} ({a['name']})", [{"type": "activity", "ref": about}], "other"
    raise ToolInputError(f"{about} is not a known submittal, PO or activity")


def _broken_promise_line(conn, about: str) -> tuple[str, list[dict[str, Any]]]:
    """' On <date> you wrote: "<exact quote>" (due <date>).' for the latest BROKEN vendor promise about this item,
    quoted word for word from the Promise Ledger (verified against its email when extracted), with its sources.
    Empty if there is none: we never claim a promise that isn't on record."""
    row = conn.execute("SELECT json FROM promises WHERE entity_id=? AND status='broken' ORDER BY due_latest DESC, "
                       "promise_id DESC LIMIT 1", (about,)).fetchone()
    if not row:
        return "", []
    p = json.loads(row[0])
    if p["promisor"]["kind"] != "vendor" or not p.get("due"):
        return "", []
    msg = conn.execute("SELECT sim_date FROM mail_messages WHERE message_id=?", (p["source_message_id"],)).fetchone()
    due = p["due"]
    when = due["latest"] if due["earliest"] == due["latest"] else f"{due['earliest']} to {due['latest']}"
    said = f" On {msg[0]} your team wrote" if msg else " Your team wrote"
    return (f'{said}: "{p["quote"]}" (due {when}).',
            [{"type": "promise", "ref": p["promise_id"]},
             {"type": "email", "ref": p["source_message_id"], "locator": {"quote": p["quote"]}}])


def _impact_notice(conn: sqlite3.Connection, about: str) -> tuple[str, str, list[dict[str, Any]]]:
    """Notification text written ONLY from the Impact Graph's numbers (no model wording), with its sources."""
    from foreman.impact.graph import build_graph, node_for_entity
    from foreman.impact.slip import analyze

    g = build_graph(conn)
    if node_for_entity(g, about) is None:
        raise ToolInputError(f"{about} isn't on the schedule, so there is no impact to notify about")
    po = conn.execute("SELECT description, promised_delivery_sim_date FROM pos WHERE po_id=?", (about,)).fetchone()
    sub = conn.execute("SELECT description, required_by_sim_date FROM submittals WHERE submittal_id=?", (about,)).fetchone()
    act = conn.execute("SELECT name FROM activities WHERE activity_id=?", (about,)).fetchone()
    what = po["description"] if po else sub["description"] if sub else act["name"] if act else about
    lines = [f"Heads-up from the Project Alpha project team about {about} ({what})."]
    if po and po["promised_delivery_sim_date"]:
        lines.append(f"Promised delivery is now {po['promised_delivery_sim_date']}.")
    sources: list[dict[str, Any]] = []
    for r in analyze(g, about, 0):
        d = r["_detail"]
        late = r["milestone_delay_days"]["likely"]
        status = "within its target" if late == 0 else f"{late} working day(s) past its target"
        chain = " -> ".join(c.get("name") or c["node"] for c in r["chain"])
        lines.append(f"- {r['milestone']}: forecast {d['milestone_forecast_after_likely']} against target "
                     f"{d['milestone_target']}, {status}. Path: {chain}.")
        sources += r["sources"]
    lines.append("\nCalculated from the current schedule. Please reply if this changes your plans or dates.")
    return f"{about}: schedule impact", "\n".join(lines), sources


def build_payload(conn: sqlite3.Connection, tool: str, inputs: dict[str, Any], today: str) -> dict[str, Any]:
    """Draft for an irreversible action. Deterministic wording (P4 may let the model draft the text)."""
    if tool == "issue_po":
        if not inputs.get("vendor_id") or not inputs.get("lines"):
            raise ToolInputError("issue_po needs vendor_id and lines")
        return {"vendor_id": inputs["vendor_id"], "lines": inputs["lines"], "sources": [{"type": "vendor", "ref": inputs["vendor_id"]}]}
    sources: list[dict[str, Any]] = []
    note = None
    if inputs.get("to"):
        to = list(inputs["to"])
        contact_id = None
    elif inputs.get("to_vendor"):
        contact, note = resolve_recipient(conn, inputs["to_vendor"], today)
        to, contact_id = [contact["email"]], contact["contact_id"]
        sources.append({"type": "vendor", "ref": inputs["to_vendor"]})
    else:
        raise ToolInputError(f"{tool} needs 'to' or 'to_vendor'")
    subject, body = inputs.get("subject"), inputs.get("body") or inputs.get("message")
    about, round_ = inputs.get("about"), int(inputs.get("round", 1))
    if tool == "notify_external" and about and not body:
        subject, body, src = _impact_notice(conn, about)
        sources += src
        about = None
    if about:
        line, src, kind = _entity_line(conn, about, today)
        sources += src
        if not body and kind == "other":
            raise ToolInputError(f"There is no standard message for {about}: give the email a subject and body")
        if not subject:
            subject = (f"{about}: follow-up" + (f" (reminder {round_})" if round_ > 1 else "") if kind == "late_submittal"
                       else f"{about}: please confirm the delivery date")
        if not body:
            greeting = "Following up again" if round_ > 1 else "Following up"
            if kind == "late_submittal":
                held, psrc = _broken_promise_line(conn, about)
                sources += psrc
                body = (f"{greeting} on {line}.{held} We have not received it yet and it affects our schedule. "
                        f"Please confirm the date we will receive it.\n\nProject Alpha project team")
            else:  # a PO, or a submittal that isn't late: ask for confirmation, don't claim anything is overdue
                body = (f"{greeting} on {line}. Please confirm the current delivery date, or let us know if anything "
                        f"has changed.\n\nProject Alpha project team")
    if not subject or not body:
        raise ToolInputError(f"{tool} needs a subject and body (or an 'about' entity to write them from)")
    payload = {"to": to, "cc": list(inputs.get("cc", [])), "subject": subject, "body": body,
               "in_reply_to": inputs.get("in_reply_to"), "sources": sources}
    if contact_id:
        payload["recipient_contact_id"] = contact_id
    if note:
        payload["routing_note"] = note
    return payload


def compute_impact(conn, inputs, today):
    """Impact Graph (P6): deterministic critical-path maths. See foreman/impact/slip.py."""
    from foreman.impact.slip import ImpactInputError, compute_impact_tool

    try:
        return compute_impact_tool(conn, inputs, today)
    except ImpactInputError as e:
        raise ToolInputError(str(e)) from e


def list_promises(conn, inputs, today):
    """Promise Ledger (P5): tracked promises, each citing its source email and exact quote."""
    from foreman.promises.ledger import list_promises as _list

    rows = _list(conn, status=inputs.get("status"), entity_id=inputs.get("entity_id"))
    return {"rows": rows, "sources": [{"type": "promise", "ref": p["promise_id"]} for p in rows]}


READ_TOOLS: dict[str, Callable[..., dict[str, Any]]] = {
    "read_submittal_log": read_submittal_log, "read_mailbox": read_mailbox, "read_schedule": read_schedule,
    "read_pos": read_pos, "read_vendors": read_vendors, "read_spec_index": read_spec_index,
    "compute_impact": compute_impact, "list_promises": list_promises,
}
WRITE_TOOLS: dict[str, Callable[..., dict[str, Any]]] = {
    "update_log_field": update_log_field, "add_internal_note": add_internal_note, "create_draft": create_draft,
}
SEND_TOOLS = {"send_email", "notify_external"}
IRREVERSIBLE_TOOLS = SEND_TOOLS | {"issue_po"}
