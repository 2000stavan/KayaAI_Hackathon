"""Project snapshot handed to the model (intake, planner, replanner).

The model only ever sees facts from the database, with their IDs, so it can reference real
records and nothing else. Everything here is read-only and compact.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from foreman import tools
from foreman.calendar import add_working_days, working_days_between
from foreman.promises.ledger import list_promises


def snapshot(conn: sqlite3.Connection, today: str, *, recent_emails: int = 15) -> dict[str, Any]:
    meta = {r[0]: json.loads(r[1]) for r in conn.execute("SELECT key, value_json FROM project_meta")}
    try:
        from foreman.impact import cpm
        from foreman.impact.graph import build_graph

        g = build_graph(conn)
        p = cpm.forward(g)
        forecasts = {m: add_working_days(g.data_date, p.ef[m] - 1) for m in g.targets}
    except Exception:  # schedule problems must not stop planning; the planner just sees no forecast
        forecasts = {}
    vendors = []
    for v in conn.execute("SELECT vendor_id, name, trade FROM vendors ORDER BY vendor_id"):
        c = conn.execute("SELECT name, email, out_of_office_until FROM contacts WHERE vendor_id=? ORDER BY contact_id LIMIT 1",
                         (v["vendor_id"],)).fetchone()
        vendors.append({"vendor_id": v["vendor_id"], "name": v["name"], "trade": v["trade"],
                        "primary_contact": c["name"] if c else None,
                        "out_of_office_until": c["out_of_office_until"] if c else None})
    subs = []
    for s in conn.execute("SELECT * FROM submittals ORDER BY submittal_id"):
        late = working_days_between(s["required_by_sim_date"], today) if s["status"] == "not_submitted" else 0
        subs.append({"submittal_id": s["submittal_id"], "description": s["description"], "vendor_id": s["vendor_id"],
                     "status": s["status"], "required_by": s["required_by_sim_date"],
                     "working_days_late": max(0, late), "po_id": s["linked_po_id"], "install_activity": s["linked_activity_id"]})
    pos = [{"po_id": r["po_id"], "vendor_id": r["vendor_id"], "description": r["description"],
            "promised_delivery": r["promised_delivery_sim_date"], "install_activity": r["linked_activity_id"]}
           for r in conn.execute("SELECT * FROM pos ORDER BY po_id")]
    promises = [{"promise_id": p["promise_id"], "entity": p["entity"]["id"], "promisor": p["promisor"].get("id"),
                 "status": p["status"], "due": p["due"], "quote": p["quote"], "message_id": p["source_message_id"]}
                for p in list_promises(conn) if p["status"] != "superseded"]
    emails = [{"message_id": r["message_id"], "date": r["sim_date"], "from": r["from_addr"], "subject": r["subject"]}
              for r in conn.execute("SELECT message_id, sim_date, from_addr, subject FROM mail_messages "
                                    "ORDER BY sim_date DESC, message_id DESC LIMIT ?", (recent_emails,))]
    milestones = [{"activity_id": m["activity_id"], "name": m["name"], "target_date": m.get("target_date"),
                   "forecast_finish": forecasts.get(m["activity_id"])} for m in meta.get("milestones", [])]
    people = [{"contact_id": r["contact_id"], "name": r["name"], "role": r["role"],
               "company": "our team" if r["vendor_id"] == "INTERNAL" else r["vendor_id"], "email": r["email"],
               "out_of_office_until": r["out_of_office_until"]}
              for r in conn.execute("SELECT * FROM contacts ORDER BY contact_id")]
    activities = [{"activity_id": r["activity_id"], "name": r["name"], "trade": r["trade"]}
                  for r in conn.execute("SELECT activity_id, name, trade FROM activities ORDER BY activity_id")]
    return {
        "project": meta.get("name"), "today": today, "data_date": meta.get("data_date"),
        "note": "All companies, people and model numbers are fictional (synthetic dataset).",
        "milestones": milestones, "vendors": vendors, "people": people, "activities": activities,
        "submittals": subs, "purchase_orders": pos, "promises": promises, "recent_emails": emails,
    }


def tool_menu() -> list[dict[str, Any]]:
    return [{"name": t["name"], "tier": t["tier"], "description": t["description"],
             "inputs": sorted(t["input_schema"].get("properties", {}))} for t in tools.TOOL_REGISTRY]


def known_ids(conn: sqlite3.Connection) -> set[str]:
    ids: set[str] = set()
    for sql in ("SELECT vendor_id FROM vendors", "SELECT submittal_id FROM submittals", "SELECT po_id FROM pos",
                "SELECT activity_id FROM activities", "SELECT message_id FROM mail_messages",
                "SELECT promise_id FROM promises", "SELECT spec_ref FROM spec_index", "SELECT contact_id FROM contacts"):
        ids |= {r[0] for r in conn.execute(sql)}
    return ids


def known_emails(conn: sqlite3.Connection) -> set[str]:
    return {r[0] for r in conn.execute("SELECT email FROM contacts")}
