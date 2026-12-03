"""Real email, optional (off unless configured): the simulated mail boundary plus a real round trip to ONE test inbox.

Why: to show the loop is real. After the PM approves a chase, a real email lands in a test inbox; someone replies from
their phone as the vendor; Foreman reads the reply, extracts the promise and carries on.

Safety rules, enforced here in code:
- Every real email goes to exactly one address, FOREMAN_REAL_EMAIL_TO, never to the (fictional) vendor address it was
  meant for. The body says who it was meant for.
- Only emails that went through approval and the mail service (action key, outbox row) are ever sent.
- A reply is read only if it answers one of Foreman's own emails (its In-Reply-To / References carry our Message-ID);
  everything else in the inbox is ignored. It enters as an ordinary inbound_email event from the vendor contact the
  original was meant for, so the rest of the system treats it exactly like a scenario reply.

Exactly once: the outbox row is written in the same transaction as the simulated send, and marked sent after SMTP
accepts it. A crash between those two can send it twice; the Message-ID is the same both times (derived from the
action key), which lets the receiving mailbox drop the copy. That is at-least-once with a dedupe key, stated plainly.

Configuration (.env, never committed): FOREMAN_REAL_EMAIL_TO, FOREMAN_SMTP_USER, FOREMAN_SMTP_PASSWORD (a Gmail app
password, for example), optional FOREMAN_SMTP_HOST (smtp.gmail.com), FOREMAN_SMTP_PORT (465), FOREMAN_IMAP_HOST
(imap.gmail.com). Check it with:  uv run foreman-mail test   and read replies with:  uv run foreman-mail poll
"""

from __future__ import annotations

import argparse
import email
import email.policy
import hashlib
import imaplib
import json
import os
import re
import smtplib
import sqlite3
import sys
from datetime import datetime, timezone
from email.message import EmailMessage
from email.utils import make_msgid
from typing import Any

import foreman.config  # noqa: F401  (loads .env, so the settings below are seen)

DOMAIN = "foreman.invalid"   # Message-ID domain; never a real host

# Real email also needs the PROCESS to opt in: only the MCP server (the live demo) and `foreman-mail` call activate().
# Tests, scenario runs and the offline demo never do, so a .env with mail settings can't make them send real email.
ACTIVE = False


def activate() -> None:
    global ACTIVE
    ACTIVE = True


def settings() -> dict[str, Any] | None:
    """The real-mail settings, or None when real email is off (the default)."""
    to, user, pw = (os.getenv(k, "").strip() for k in ("FOREMAN_REAL_EMAIL_TO", "FOREMAN_SMTP_USER", "FOREMAN_SMTP_PASSWORD"))
    if not (to and user and pw):
        return None
    return {"to": to, "user": user, "password": pw, "smtp_host": os.getenv("FOREMAN_SMTP_HOST", "smtp.gmail.com"),
            "smtp_port": int(os.getenv("FOREMAN_SMTP_PORT", "465")), "imap_host": os.getenv("FOREMAN_IMAP_HOST", "imap.gmail.com")}


def enabled() -> bool:
    return ACTIVE and settings() is not None


def message_id_for(msg_id: str, action_key: str) -> str:
    """Deterministic Message-ID: the same email always carries the same one (dedupe key for a resend)."""
    return f"<foreman-{msg_id}-{action_key}@{DOMAIN}>"


def queue(conn: sqlite3.Connection, message_id: str) -> None:
    """Called inside the mail service's send transaction: the outbox row commits with the send, or not at all."""
    conn.execute("INSERT INTO real_outbox (message_id, status) VALUES (?, 'pending') ON CONFLICT(message_id) DO NOTHING",
                 (message_id,))


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def build(row: sqlite3.Row, cfg: dict[str, Any]) -> EmailMessage:
    meant_for = ", ".join(json.loads(row["to_json"]))
    m = EmailMessage()
    m["From"] = cfg["user"]
    m["To"] = cfg["to"]            # ONLY the test inbox, whatever the original address was
    m["Subject"] = row["subject"]
    m["Message-ID"] = message_id_for(row["message_id"], row["action_key"])
    m["X-Foreman-Message"] = row["message_id"]
    m.set_content(f"[Foreman demo: this email was meant for {meant_for} (a fictional vendor contact). "
                  f"Reply to it as that vendor and Foreman will read your reply.]\n\n{row['body']}")
    return m


def flush(conn: sqlite3.Connection, smtp_factory=None) -> dict[str, Any]:
    """Send every pending outbox row. Never raises: a failure stays pending with its error, for the next flush."""
    cfg = settings()
    pending = conn.execute("SELECT m.* FROM real_outbox o JOIN mail_messages m ON m.message_id = o.message_id "
                           "WHERE o.status = 'pending' ORDER BY m.message_id").fetchall()
    if not cfg or not pending:
        return {"sent": 0, "failed": 0}
    sent = failed = 0
    try:
        factory = smtp_factory or (lambda: smtplib.SMTP_SSL(cfg["smtp_host"], cfg["smtp_port"], timeout=30))
        with factory() as s:
            s.login(cfg["user"], cfg["password"])
            for row in pending:
                try:
                    s.send_message(build(row, cfg))
                    conn.execute("UPDATE real_outbox SET status='sent', sent_at=?, error=NULL WHERE message_id=?",
                                 (_now(), row["message_id"]))
                    sent += 1
                except Exception as e:   # noqa: BLE001 - keep it pending, report it
                    conn.execute("UPDATE real_outbox SET error=? WHERE message_id=?", (str(e)[:300], row["message_id"]))
                    failed += 1
    except Exception as e:   # noqa: BLE001 - can't connect or log in: everything stays pending
        conn.execute("UPDATE real_outbox SET error=? WHERE status='pending'", (f"SMTP: {e}"[:300],))
        failed = len(pending)
    return {"sent": sent, "failed": failed}


# ------------------------------------------------------------------ replies

_OURS = re.compile(r"<foreman-(MSG-\d+)-([0-9a-f]+)@" + re.escape(DOMAIN) + r">")


def _text(m: email.message.Message) -> str:
    part = m.get_body(preferencelist=("plain",)) if hasattr(m, "get_body") else None
    if part is None:
        for p in m.walk():
            if p.get_content_type() == "text/plain":
                part = p
                break
    if part is None:
        return ""
    raw = part.get_payload(decode=True) or b""
    return raw.decode(part.get_content_charset() or "utf-8", errors="replace")


def strip_quoted(body: str) -> str:
    """Only what the replier wrote: drop quoted lines ('> ...') and everything from 'On ... wrote:' down."""
    out = []
    for line in body.splitlines():
        if re.match(r"^\s*On .+wrote:\s*$", line) or line.strip().startswith("-----Original Message"):
            break
        if line.lstrip().startswith(">"):
            continue
        out.append(line)
    return "\n".join(out).strip()


def to_event(conn: sqlite3.Connection, raw: bytes) -> dict[str, Any] | None:
    """An inbound_email event for a reply to one of OUR emails, or None for anything else."""
    m = email.message_from_bytes(raw, policy=email.policy.default)
    refs = f"{m.get('In-Reply-To', '')} {m.get('References', '')}"
    orig = None
    for hit in _OURS.finditer(refs):
        # Same MSG id AND same action key: a reply to an email from an earlier run (another database, which reused
        # MSG-9001) must not be taken as a reply to this one.
        orig = conn.execute("SELECT * FROM mail_messages WHERE message_id=? AND action_key=? AND direction='out'",
                            hit.groups()).fetchone()
        if orig is not None:
            break
    if orig is None:
        return None
    body = strip_quoted(_text(m))
    if not body:
        return None
    key = hashlib.sha256((m.get("Message-ID") or raw[:2000].decode("latin-1")).encode()).hexdigest()[:12]
    to = json.loads(orig["to_json"])
    return {"event_id": f"EVT-MAIL-{key}", "kind": "inbound_email",
            "data": {"message_id": f"MSG-R{key}", "from": to[0] if to else "", "to": [orig["from_addr"]],
                     "subject": str(m.get("Subject", "")), "body": body, "in_reply_to": orig["message_id"],
                     "thread_id": orig["thread_id"]}}


def poll(eng, imap_factory=None) -> dict[str, Any]:
    """Read replies from the test inbox into the engine as events (duplicates are ignored by event id)."""
    cfg = settings()
    if not cfg:
        return {"checked": 0, "new": 0, "note": "real email is off"}
    factory = imap_factory or (lambda: imaplib.IMAP4_SSL(cfg["imap_host"]))
    checked = new = 0
    with factory() as im:
        im.login(cfg["user"], cfg["password"])
        im.select("INBOX", readonly=True)
        typ, data = im.search(None, f'(HEADER In-Reply-To "{DOMAIN}")')
        ids = data[0].split() if typ == "OK" and data and data[0] else []
        for num in ids[-50:]:
            typ, parts = im.fetch(num, "(RFC822)")
            raw = next((p[1] for p in parts if isinstance(p, tuple)), None)
            if not raw:
                continue
            checked += 1
            ev = to_event(eng.conn, raw)
            if ev and eng.ingest_event(ev):
                new += 1
    if new:
        eng.process_today()
    return {"checked": checked, "new": new}


def main(argv: list[str] | None = None) -> int:
    from foreman.config import load_config
    from foreman.engine.executor import Engine

    ap = argparse.ArgumentParser(description="Real email for the Foreman demo (one test inbox).")
    ap.add_argument("command", choices=["status", "test", "send", "poll"],
                    help="status: show settings and outbox; test: send one test email; send: flush the outbox; "
                         "poll: read replies into the engine")
    ap.add_argument("--db", default=str(load_config().db_path))
    args = ap.parse_args(argv)
    activate()
    cfg = settings()
    if not cfg:
        print("Real email is off. Set FOREMAN_REAL_EMAIL_TO, FOREMAN_SMTP_USER and FOREMAN_SMTP_PASSWORD in .env.")
        return 1
    if args.command == "test":
        m = EmailMessage()
        m["From"], m["To"], m["Subject"] = cfg["user"], cfg["to"], "Foreman: real email test"
        m["Message-ID"] = make_msgid(domain=DOMAIN)
        m.set_content("If you can read this, Foreman can send real email to the test inbox.")
        with smtplib.SMTP_SSL(cfg["smtp_host"], cfg["smtp_port"], timeout=30) as s:
            s.login(cfg["user"], cfg["password"])
            s.send_message(m)
        print(f"Sent a test email to {cfg['to']}.")
        return 0
    eng = Engine.open(args.db)
    if args.command == "status":
        rows = eng.conn.execute("SELECT status, COUNT(*) FROM real_outbox GROUP BY status").fetchall()
        print(f"Real email ON: everything goes to {cfg['to']} via {cfg['smtp_host']}. Outbox: "
              + (", ".join(f"{n} {s}" for s, n in rows) or "empty"))
    elif args.command == "send":
        print(flush(eng.conn))
    else:
        print(poll(eng))
    return 0


if __name__ == "__main__":
    sys.exit(main())
