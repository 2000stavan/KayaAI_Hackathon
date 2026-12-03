"""Simulated mail service: the external boundary for irreversible sends (P3.3, F-05, D-07).

It lives behind its own table (mail_messages) and its own transactions, separate from the
engine's action records. Sending is idempotent by action key: a repeated key returns the
message already sent instead of sending again. That is what makes a restart safe.

Honesty note (README): a real email provider would also need a transactional outbox and a
send that is safe to repeat. This boundary simulates that guarantee.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from foreman.store.db import next_id, tx
from foreman.world import real_mail


class ToolFailure(RuntimeError):
    """The external tool failed (simulated outage). The caller may retry."""


def _consume_fault(conn: sqlite3.Connection, tool: str) -> bool:
    with tx(conn):
        row = conn.execute("SELECT remaining_failures FROM tool_faults WHERE tool = ?", (tool,)).fetchone()
        if row and row[0] > 0:
            conn.execute("UPDATE tool_faults SET remaining_failures = remaining_failures - 1 WHERE tool = ?", (tool,))
            return True
    return False


def set_fault(conn: sqlite3.Connection, tool: str, failures: int) -> None:
    conn.execute(
        "INSERT INTO tool_faults (tool, remaining_failures) VALUES (?, ?) "
        "ON CONFLICT(tool) DO UPDATE SET remaining_failures = excluded.remaining_failures",
        (tool, failures),
    )


def lookup(conn: sqlite3.Connection, action_key: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM mail_messages WHERE action_key = ?", (action_key,)).fetchone()
    return _row(row) if row else None


def send(conn: sqlite3.Connection, action_key: str, payload: dict[str, Any], sim_date: str,
         from_addr: str, tool: str = "send_email") -> dict[str, Any]:
    """Send once per action key. Returns the message (existing one if the key was already used)."""
    existing = lookup(conn, action_key)
    if existing:
        return {**existing, "already_sent": True}
    if _consume_fault(conn, tool):
        raise ToolFailure(f"{tool}: simulated mail server error")
    with tx(conn):
        again = lookup(conn, action_key)  # re-check inside the transaction
        if again:
            return {**again, "already_sent": True}
        mid = f"MSG-{9000 + next_id(conn, 'outbound_message')}"
        thread = None
        if payload.get("in_reply_to"):
            r = conn.execute("SELECT thread_id FROM mail_messages WHERE message_id = ?", (payload["in_reply_to"],)).fetchone()
            thread = r[0] if r else None
        conn.execute(
            "INSERT INTO mail_messages (message_id, action_key, thread_id, direction, sim_date, from_addr, to_json, "
            "cc_json, subject, body, in_reply_to, attachments_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (mid, action_key, thread or f"THR-{mid}", "out", sim_date, from_addr, json.dumps(payload.get("to", [])),
             json.dumps(payload.get("cc", [])), payload.get("subject", ""), payload.get("body", ""),
             payload.get("in_reply_to"), "[]"),
        )
        if real_mail.enabled():   # outbox row commits with the send (optional real copy to the test inbox)
            real_mail.queue(conn, mid)
    if real_mail.enabled():
        real_mail.flush(conn)
    return {**lookup(conn, action_key), "already_sent": False}


def deliver_inbound(conn: sqlite3.Connection, msg: dict[str, Any], sim_date: str) -> bool:
    """Store an inbound email (from a scenario event). Returns False if the message id already exists."""
    exists = conn.execute("SELECT 1 FROM mail_messages WHERE message_id = ?", (msg["message_id"],)).fetchone()
    if exists:
        return False
    conn.execute(
        "INSERT INTO mail_messages (message_id, action_key, thread_id, direction, sim_date, from_addr, to_json, "
        "cc_json, subject, body, in_reply_to, attachments_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (msg["message_id"], None, msg.get("thread_id") or f"THR-{msg['message_id']}", "in", sim_date, msg["from"],
         json.dumps(msg.get("to", [])), json.dumps(msg.get("cc", [])), msg.get("subject", ""), msg.get("body", ""),
         msg.get("in_reply_to"), json.dumps(msg.get("attachments", []))),
    )
    return True


def _row(r: sqlite3.Row) -> dict[str, Any]:
    return {
        "message_id": r["message_id"], "action_key": r["action_key"], "thread_id": r["thread_id"],
        "direction": r["direction"], "sim_date": r["sim_date"], "from": r["from_addr"],
        "to": json.loads(r["to_json"]), "cc": json.loads(r["cc_json"]), "subject": r["subject"],
        "body": r["body"], "in_reply_to": r["in_reply_to"], "attachments": json.loads(r["attachments_json"]),
    }


def messages(conn: sqlite3.Connection, direction: str | None = None) -> list[dict[str, Any]]:
    sql, args = "SELECT * FROM mail_messages", []
    if direction:
        sql += " WHERE direction = ?"
        args.append(direction)
    return [_row(r) for r in conn.execute(sql + " ORDER BY sim_date, message_id", args).fetchall()]
