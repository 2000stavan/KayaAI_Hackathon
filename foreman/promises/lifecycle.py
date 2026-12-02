"""Promise lifecycle (P5.5, FR-13): open -> at_risk -> broken, or kept; superseded is set by the ledger.

Evaluated every simulated day (and after each new message):
- kept:    the promised thing happened. For a submittal: its status moved to submitted / under review /
           approved, or a document_received event arrived for it after the promise was made.
- broken:  the latest due date has passed and it wasn't kept.
- at_risk: today is inside the due window (on or after the earliest date) and it isn't kept yet.
- open:    otherwise, including promises with no date (those are flagged for a person instead).
A broken promise can still become kept if the thing arrives late.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from foreman.promises.ledger import _message, _store, list_promises
from foreman.store import audit
from foreman.store.db import tx


def _kept(conn: sqlite3.Connection, p: dict[str, Any]) -> str | None:
    eid, etype = p["entity"]["id"], p["entity"]["type"]
    if not eid or etype != "submittal":
        return None
    made = _message(conn, p["source_message_id"])["sim_date"]
    s = conn.execute("SELECT status, submitted_sim_date FROM submittals WHERE submittal_id=?", (eid,)).fetchone()
    if s and s["status"] in ("submitted", "under_review", "approved") and (s["submitted_sim_date"] or "") >= made:
        return f"{eid} is now {s['status'].replace('_', ' ')}"
    for e in conn.execute("SELECT event_id, data_json, received_sim_date FROM events WHERE kind='document_received' "
                          "AND received_sim_date >= ?", (made,)):
        d = json.loads(e["data_json"])
        if d.get("entity_id") == eid and not d.get("missing_items"):   # an incomplete document doesn't keep a promise
            return f"document for {eid} received ({e['event_id']})"
    return None


def status_on(conn: sqlite3.Connection, p: dict[str, Any], today: str) -> tuple[str, str]:
    if p["status"] in ("superseded", "cancelled", "kept"):
        return p["status"], "unchanged"
    if why := _kept(conn, p):
        return "kept", why
    due = p["due"]
    if not due:
        return "open", "no due date"
    if today > due["latest"]:
        return "broken", f"due by {due['latest']} and not received"
    if today >= due["earliest"]:
        return "at_risk", f"due window {due['earliest']} to {due['latest']} has started"
    return "open", "not due yet"


def evaluate_all(conn: sqlite3.Connection, today: str) -> list[dict[str, Any]]:
    """Update every live promise for `today`. Returns the promises whose status changed."""
    changed = []
    with tx(conn):
        for p in list_promises(conn):
            new, why = status_on(conn, p, today)
            if new == p["status"]:
                continue
            p["status"] = new
            p["status_history"].append({"status": new, "sim_date": today, "reason": why})
            _store(conn, p)
            audit.write(conn, "promise_status_changed",
                        f"{p['promise_id']} ({p['promisor']['name']}, {p['entity']['id'] or 'no entity'}) is now {new}: {why}.",
                        data={"promise_id": p["promise_id"], "status": new})
            changed.append(p)
    return changed
