"""Promise Ledger (P5.1-P5.5, F-09): extract -> check -> store -> track.

For each message:
1. The extractor (model, or a recorded stand-in) proposes candidates.
2. Code checks, in order: schema -> quote word for word (else REJECTED) -> due date parse
   (dates.py; unparseable -> due=null, needs a person) -> entity link -> parties -> confidence.
3. A newer promise from the same promisor about the same entity supersedes the older one.
Every acceptance and rejection is written to the audit log.
"""

from __future__ import annotations

import json
import re
import sqlite3
from typing import Any

from foreman.promises import dates, verify
from foreman.promises.extract import Extractor, valid_candidates
from foreman.store import audit
from foreman.store.db import next_id, tx
from foreman.trust import confidence

ID_RE = re.compile(r"\b(SUB-\d{2}-\d{2}|PO-\d{3}|A-\d{4}|MS-[A-Z0-9]+(?:-[A-Z0-9]+)*)\b")
STOPWORDS = {"the", "and", "for", "with", "of", "to", "a", "an", "on", "in", "unit", "units", "data", "product",
             "submittal", "submittals", "drawings", "shop", "package", "delivery"}


def _message(conn: sqlite3.Connection, message_id: str) -> dict[str, Any] | None:
    r = conn.execute("SELECT * FROM mail_messages WHERE message_id=?", (message_id,)).fetchone()
    if not r:
        return None
    return {"message_id": r["message_id"], "thread_id": r["thread_id"], "direction": r["direction"],
            "sim_date": r["sim_date"], "from": r["from_addr"], "to": json.loads(r["to_json"]),
            "subject": r["subject"] or "", "body": r["body"] or "", "in_reply_to": r["in_reply_to"],
            "action_key": r["action_key"]}


def _contact(conn: sqlite3.Connection, email: str) -> dict[str, Any] | None:
    r = conn.execute("SELECT * FROM contacts WHERE email=?", (email,)).fetchone()
    return dict(r) if r else None


def _known_entity(conn: sqlite3.Connection, eid: str) -> tuple[str, str | None] | None:
    """(entity type, owning vendor) if the id exists."""
    if r := conn.execute("SELECT vendor_id FROM submittals WHERE submittal_id=?", (eid,)).fetchone():
        return "submittal", r[0]
    if r := conn.execute("SELECT vendor_id FROM pos WHERE po_id=?", (eid,)).fetchone():
        return "po", r[0]
    if conn.execute("SELECT 1 FROM activities WHERE activity_id=?", (eid,)).fetchone():
        return "other", None
    return None


def _thread_text(conn: sqlite3.Connection, msg: dict[str, Any]) -> str:
    """Subject lines up the reply chain (a reply like "expect it end of month" names nothing itself)."""
    out, seen, cur = [], set(), msg.get("in_reply_to")
    while cur and cur not in seen:
        seen.add(cur)
        p = _message(conn, cur)
        if not p:
            break
        out.append(p["subject"])
        cur = p["in_reply_to"]
    return " ".join(out)


def link_entity(conn: sqlite3.Connection, cand: dict[str, Any], msg: dict[str, Any],
                promisor_vendor: str | None, promisor_is_us: bool) -> tuple[dict[str, Any], str]:
    """Return (entity, check result). Check result is one of confidence.PROMISE_ENTITY's keys."""
    texts = [cand["quote"], msg["subject"], msg["body"], _thread_text(conn, msg)]
    ids_in_text = [i for t in texts for i in ID_RE.findall(t or "") if _known_entity(conn, i)]
    hint = cand.get("entity_hint")
    known_hint = _known_entity(conn, hint) if hint else None
    if hint and known_hint and hint in ids_in_text:
        return {"type": known_hint[0], "id": hint}, "explicit_id"
    if not known_hint and ids_in_text:
        eid = ids_in_text[0]
        return {"type": _known_entity(conn, eid)[0], "id": eid}, "explicit_id"
    if known_hint and (promisor_is_us or known_hint[1] == promisor_vendor):
        return {"type": known_hint[0], "id": hint}, "vendor_and_keywords"
    if promisor_vendor:  # keyword match against this vendor's open items
        words = {w for w in re.findall(r"[a-z]{3,}", (cand.get("deliverable", "") + " " + cand["quote"]).lower())} - STOPWORDS
        hits = []
        for r in conn.execute("SELECT submittal_id AS id, description FROM submittals WHERE vendor_id=? "
                              "UNION ALL SELECT po_id, description FROM pos WHERE vendor_id=?", (promisor_vendor, promisor_vendor)):
            desc = set(re.findall(r"[a-z]{3,}", r["description"].lower())) - STOPWORDS
            if len(words & desc) >= 2:
                hits.append(r["id"])
        if len(hits) == 1:
            return {"type": _known_entity(conn, hits[0])[0], "id": hits[0]}, "vendor_and_keywords"
    return {"type": "other", "id": None}, "no_match"


def _parties(conn: sqlite3.Connection, msg: dict[str, Any]) -> tuple[dict, dict, str | None, bool, str]:
    sender = _contact(conn, msg["from"])
    first_to = _contact(conn, msg["to"][0]) if msg["to"] else None
    if sender is None:
        promisor = {"kind": "other", "id": None, "name": msg["from"]}
        return promisor, _party(first_to), None, False, "unknown_sender"
    if sender["vendor_id"] == "INTERNAL":
        promisor = {"kind": "us", "id": sender["contact_id"], "name": sender["name"]}
        promisee = _party(first_to, internal_kind="other")
        return promisor, promisee, None, True, "known_contact"
    vname = conn.execute("SELECT name FROM vendors WHERE vendor_id=?", (sender["vendor_id"],)).fetchone()[0]
    promisor = {"kind": "vendor", "id": sender["vendor_id"], "name": vname}
    return promisor, _party(first_to), sender["vendor_id"], False, "known_contact"


def _party(c: dict[str, Any] | None, internal_kind: str = "us") -> dict[str, Any]:
    if c is None:
        return {"kind": "other", "id": None, "name": "unknown"}
    if c["vendor_id"] == "INTERNAL":
        return {"kind": internal_kind, "id": c["contact_id"], "name": c["name"]}
    return {"kind": "vendor", "id": c["vendor_id"], "name": c["name"]}


def process_message(conn: sqlite3.Connection, message_id: str, extractor: Extractor, today: str) -> list[dict[str, Any]]:
    """Extract, check and store the promises in one message. Safe to call twice (scans are recorded)."""
    if conn.execute("SELECT 1 FROM promise_scans WHERE message_id=?", (message_id,)).fetchone():
        return []
    msg = _message(conn, message_id)
    if msg is None:
        raise ValueError(f"message {message_id} not found")
    raw = extractor.extract(msg)
    cands, bad = valid_candidates(raw)
    accepted: list[dict[str, Any]] = []
    with tx(conn):
        for err in bad:
            audit.write(conn, "promise_rejected", f"Rejected a malformed promise candidate from {message_id}: {err}",
                        data={"message_id": message_id, "extractor": extractor.name})
        promisor, promisee, vendor, is_us, sender_check = _parties(conn, msg)
        for c in cands:
            if not verify.quote_in(c["quote"], msg["body"]):
                audit.write(conn, "promise_rejected",
                            f"Rejected: the quote isn't in {message_id} word for word: \"{c['quote']}\"",
                            data={"message_id": message_id, "quote": c["quote"], "extractor": extractor.name})
                continue
            nq = verify.normalize(c["quote"])
            dup = conn.execute("SELECT 1 FROM promises WHERE source_message_id=? AND lower(json_extract(json,'$.quote'))=?",
                               (message_id, nq)).fetchone()
            if dup:
                continue
            due = dates.parse_due(c.get("due_text"), msg["sim_date"])
            due_check = "unparseable" if due is None else ("soft_range" if due["soft"] else "exact")
            entity, entity_check = link_entity(conn, c, msg, vendor, is_us)
            conf = confidence.promise(due_check, entity_check, sender_check)
            if due is None:
                conf = {**conf, "needs_human": True}
            pid = f"PRM-{next_id(conn, 'promise'):04d}"
            p = {
                "promise_id": pid, "source_message_id": message_id, "quote": c["quote"],
                "promisor": promisor, "promisee": promisee, "deliverable": c.get("deliverable", ""),
                "entity": entity, "due_text": c.get("due_text", ""), "due": due, "status": "open",
                "supersedes": None, "superseded_by": None,
                "status_history": [{"status": "open", "sim_date": today, "reason": f"extracted from {message_id}"}],
                "sources": [{"type": "email", "ref": message_id, "locator": {"quote": c["quote"]},
                             "label": f"Email {message_id} from {msg['from']}, {msg['sim_date']}"}],
                "confidence": conf,
            }
            _supersede(conn, p, msg["sim_date"], today)
            _store(conn, p)
            audit.write(conn, "promise_extracted",
                        f"Promise from {promisor['name']}: \"{c['quote']}\" (due {_due_str(due)}, confidence {conf['score']})",
                        data={"promise_id": pid, "message_id": message_id, "extractor": extractor.name})
            accepted.append(p)
        conn.execute("INSERT INTO promise_scans VALUES (?,?,?,?,?)",
                     (message_id, today, extractor.name, len(raw), len(accepted)))
    return accepted


def _due_str(due: dict[str, Any] | None) -> str:
    if not due:
        return "no date given"
    return due["earliest"] if due["earliest"] == due["latest"] else f"{due['earliest']} to {due['latest']}"


def _supersede(conn: sqlite3.Connection, new: dict[str, Any], new_msg_date: str, today: str) -> None:
    if not new["entity"]["id"]:
        return
    for r in conn.execute("SELECT * FROM promises WHERE entity_id=? AND status IN ('open','at_risk','broken')",
                          (new["entity"]["id"],)).fetchall():
        old = json.loads(r["json"])
        if old["promisor"].get("id") != new["promisor"].get("id"):
            continue
        old_date = _message(conn, old["source_message_id"])["sim_date"]
        if old_date > new_msg_date:
            continue
        old["status"], old["superseded_by"] = "superseded", new["promise_id"]
        old["status_history"].append({"status": "superseded", "sim_date": today,
                                      "reason": f"newer promise {new['promise_id']} from {new['source_message_id']}"})
        new["supersedes"] = old["promise_id"]
        _store(conn, old)
        audit.write(conn, "promise_status_changed",
                    f"{old['promise_id']} superseded by {new['promise_id']} (newer promise about {old['entity']['id']}).",
                    data={"promise_id": old["promise_id"], "status": "superseded"})


def _store(conn: sqlite3.Connection, p: dict[str, Any]) -> None:
    due = p["due"] or {}
    conn.execute(
        "INSERT INTO promises VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(promise_id) DO UPDATE SET "
        "due_earliest=excluded.due_earliest, due_latest=excluded.due_latest, soft=excluded.soft, "
        "status=excluded.status, json=excluded.json",
        (p["promise_id"], p["source_message_id"], p["entity"]["id"], due.get("earliest"), due.get("latest"),
         1 if due.get("soft") else 0, p["status"], json.dumps(p)))


def scan_mailbox(conn: sqlite3.Connection, extractor: Extractor, today: str) -> list[dict[str, Any]]:
    """Scan every message not yet scanned, oldest first. Our own automated sends are skipped."""
    out: list[dict[str, Any]] = []
    for r in conn.execute("SELECT message_id FROM mail_messages WHERE action_key IS NULL "
                          "AND message_id NOT IN (SELECT message_id FROM promise_scans) "
                          "ORDER BY sim_date, message_id").fetchall():
        out += process_message(conn, r[0], extractor, today)
    return out


def list_promises(conn: sqlite3.Connection, status: str | None = None, entity_id: str | None = None) -> list[dict[str, Any]]:
    sql, args = "SELECT json FROM promises WHERE 1=1", []
    if status:
        sql, args = sql + " AND status=?", [*args, status]
    if entity_id:
        sql, args = sql + " AND entity_id=?", [*args, entity_id]
    return [json.loads(r[0]) for r in conn.execute(sql + " ORDER BY promise_id", args)]


def date_slips(conn: sqlite3.Connection, vendor_id: str | None, entity_id: str | None) -> dict[str, Any]:
    """How many times this vendor has pushed its date for this item back (D-22).

    Walks the vendor's dated promises about the item in message order; each time a newer promise's latest due
    date is later than the one before, that's one slip. Returns {"count", "dates", "promise_ids"} for the chain.
    """
    if not entity_id or not vendor_id:
        return {"count": 0, "dates": [], "promise_ids": []}
    rows = []
    for p in list_promises(conn, entity_id=entity_id):
        if p["promisor"].get("id") != vendor_id or not p["due"]:
            continue
        msg = _message(conn, p["source_message_id"])
        rows.append(((msg["sim_date"] if msg else ""), p["promise_id"], p))
    rows.sort(key=lambda r: (r[0], r[1]))
    count, dates_, ids, prev = 0, [], [], None
    for _, pid, p in rows:
        latest = p["due"]["latest"]
        if prev is not None and latest > prev:
            count += 1
        if prev is None or latest != prev:
            dates_.append(latest)
            ids.append(pid)
        prev = latest
    return {"count": count, "dates": dates_, "promise_ids": ids}


def latest_open_due(conn: sqlite3.Connection, vendor_id: str | None, entity_id: str | None) -> str | None:
    """Latest due date of an open/at-risk promise from this vendor about this entity (D-18 deadline shift).

    D-22: once the vendor has pushed the date back MAX_DATE_SLIPS times, a new date no longer buys it more time:
    the wait keeps the normal policy deadline, so moving the date can't postpone chasing and escalation forever.
    """
    from foreman.policy import MAX_DATE_SLIPS

    if not entity_id:
        return None
    if date_slips(conn, vendor_id, entity_id)["count"] >= MAX_DATE_SLIPS:
        return None
    best = None
    for p in list_promises(conn, entity_id=entity_id):
        if p["status"] in ("open", "at_risk") and p["due"] and p["promisor"].get("id") == vendor_id:
            best = max(best or p["due"]["latest"], p["due"]["latest"])
    return best


def broken_since(conn: sqlite3.Connection, vendor_id: str | None, entity_id: str | None, since: str) -> dict | None:
    """A promise from this vendor about this entity that broke AFTER `since` (counts as a wait timeout).
    Strictly after: a promise that was already broken when the chase went out is why we chased."""
    if not entity_id:
        return None
    for p in list_promises(conn, status="broken", entity_id=entity_id):
        if p["promisor"].get("id") != vendor_id:
            continue
        broke = [h["sim_date"] for h in p["status_history"] if h["status"] == "broken"]
        if broke and broke[-1] > since:
            return p
    return None
