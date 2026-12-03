"""Optional real email (foreman/world/real_mail.py), tested with fake SMTP and IMAP servers: nothing leaves the machine."""

from __future__ import annotations

import json
from email.message import EmailMessage
from pathlib import Path

import pytest

from foreman.engine.executor import Engine
from foreman.world import real_mail

INBOX = "test-inbox@example.com"
CHASE = {"type": "act", "title": "Chase Kestrel about SUB-26-05 (round 1)", "tool": "send_email",
         "inputs": {"to_vendor": "VEN-07", "about": "SUB-26-05", "round": 1}, "reason": "late"}


class FakeSMTP:
    sent: list[EmailMessage] = []
    fail = False

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def login(self, user, pw):
        if FakeSMTP.fail:
            raise OSError("connection refused")

    def send_message(self, m):
        FakeSMTP.sent.append(m)


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv("FOREMAN_REAL_EMAIL_TO", INBOX)
    monkeypatch.setenv("FOREMAN_SMTP_USER", "foreman.demo@example.com")
    monkeypatch.setenv("FOREMAN_SMTP_PASSWORD", "app-password")
    FakeSMTP.sent, FakeSMTP.fail = [], False
    monkeypatch.setattr(real_mail, "ACTIVE", True)
    monkeypatch.setattr(real_mail.smtplib, "SMTP_SSL", lambda *a, **k: FakeSMTP())


def _approved_chase(tmp_path: Path) -> tuple[Engine, str]:
    eng = Engine.open(tmp_path / "t.db", fresh=True)
    job = eng.submit_job("chase", [CHASE])
    [apr] = eng.approvals_dicts(job)
    eng.decide_approval(apr["approval_id"], "approve")
    return eng, job


def test_settings_alone_do_not_send_from_tests_or_scenarios(tmp_path, monkeypatch) -> None:
    """A .env with mail settings must not make the test suite or scenario runs send real email."""
    monkeypatch.setenv("FOREMAN_REAL_EMAIL_TO", INBOX)
    monkeypatch.setenv("FOREMAN_SMTP_USER", "foreman.demo@example.com")
    monkeypatch.setenv("FOREMAN_SMTP_PASSWORD", "app-password")
    monkeypatch.setattr(real_mail, "ACTIVE", False)
    eng, _ = _approved_chase(tmp_path)
    assert not real_mail.enabled()
    assert eng.conn.execute("SELECT COUNT(*) FROM real_outbox").fetchone()[0] == 0


def test_off_by_default_nothing_is_queued(tmp_path, monkeypatch) -> None:
    for k in ("FOREMAN_REAL_EMAIL_TO", "FOREMAN_SMTP_USER", "FOREMAN_SMTP_PASSWORD"):
        monkeypatch.delenv(k, raising=False)
    eng, _ = _approved_chase(tmp_path)
    assert not real_mail.enabled()
    assert eng.conn.execute("SELECT COUNT(*) FROM real_outbox").fetchone()[0] == 0


def test_approved_send_goes_only_to_the_test_inbox_once(tmp_path, on) -> None:
    eng, _ = _approved_chase(tmp_path)
    [m] = FakeSMTP.sent
    assert m["To"] == INBOX                                  # never the fictional vendor address
    assert "dana.whitfield@kestrel.example.com" in m.get_content()   # the body says who it was meant for
    assert m["Message-ID"].startswith("<foreman-MSG-") and m["Message-ID"].endswith("@foreman.invalid>")
    assert eng.conn.execute("SELECT status FROM real_outbox").fetchone()[0] == "sent"
    real_mail.flush(eng.conn)
    eng.process_today()
    assert len(FakeSMTP.sent) == 1                           # nothing sent twice


def test_smtp_down_keeps_it_pending_then_sends_later(tmp_path, on) -> None:
    FakeSMTP.fail = True
    eng, _ = _approved_chase(tmp_path)
    row = eng.conn.execute("SELECT status, error FROM real_outbox").fetchone()
    assert row[0] == "pending" and "connection refused" in row[1]
    FakeSMTP.fail = False
    eng.process_today()                                      # the outbox is flushed on the next pass
    assert len(FakeSMTP.sent) == 1
    assert eng.conn.execute("SELECT status FROM real_outbox").fetchone()[0] == "sent"


def _reply(to_msg: EmailMessage, body: str, mid: str = "<r1@phone.example>") -> bytes:
    r = EmailMessage()
    r["From"], r["To"], r["Subject"] = INBOX, "foreman.demo@example.com", f"Re: {to_msg['Subject']}"
    r["Message-ID"], r["In-Reply-To"], r["References"] = mid, to_msg["Message-ID"], to_msg["Message-ID"]
    r.set_content(body)
    return bytes(r)


class FakeIMAP:
    def __init__(self, raws):
        self.raws = raws

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def login(self, *a):
        pass

    def select(self, *a, **k):
        return "OK", [b"1"]

    def search(self, *a):
        return "OK", [" ".join(str(i + 1) for i in range(len(self.raws))).encode()]

    def fetch(self, num, what):
        return "OK", [(b"1 (RFC822)", self.raws[int(num) - 1])]


def test_a_real_reply_comes_back_as_the_vendors_email_once(tmp_path, on) -> None:
    eng, _ = _approved_chase(tmp_path)
    [sent] = FakeSMTP.sent
    reply = _reply(sent, "Drawings will be with you by Friday.\n\nOn Mon, someone wrote:\n> Following up on SUB-26-05")
    stranger = EmailMessage()
    stranger["From"], stranger["Subject"], stranger["Message-ID"] = "spam@example.com", "hello", "<x@y>"
    stranger.set_content("not a reply to Foreman")
    raws = [reply, bytes(stranger)]
    assert real_mail.poll(eng, imap_factory=lambda: FakeIMAP(raws)) == {"checked": 2, "new": 1}
    msg = eng.conn.execute("SELECT * FROM mail_messages WHERE direction='in' AND message_id LIKE 'MSG-R%'").fetchone()
    assert msg["from_addr"] == "dana.whitfield@kestrel.example.com"          # treated as the vendor's reply
    assert msg["body"] == "Drawings will be with you by Friday."             # quoted text stripped
    assert msg["in_reply_to"].startswith("MSG-9")
    assert real_mail.poll(eng, imap_factory=lambda: FakeIMAP(raws))["new"] == 0   # polling again changes nothing


def test_strip_quoted() -> None:
    assert real_mail.strip_quoted("Yes, Friday.\n> old\nOn Tue, 5 Jan 2027, PM wrote:\n> more") == "Yes, Friday."


def test_a_reply_to_an_earlier_runs_email_is_ignored(tmp_path, on) -> None:
    """Every fresh database reuses MSG-9001, so the action key in the Message-ID decides whose email it answers."""
    eng, _ = _approved_chase(tmp_path)
    [sent] = FakeSMTP.sent
    old = EmailMessage()
    old["Subject"] = sent["Subject"]
    old["Message-ID"] = sent["Message-ID"].replace("-MSG-9001-", "-MSG-9001-0000") if "-MSG-9001-" in sent["Message-ID"] \
        else "<foreman-MSG-9001-00000000@foreman.invalid>"
    raws = [_reply(old, "Old run: drawings by Friday.", mid="<old@phone.example>")]
    assert real_mail.poll(eng, imap_factory=lambda: FakeIMAP(raws)) == {"checked": 1, "new": 0}


class _DownThenUp:
    """An extractor whose model is out of credit until `up` is set."""
    name = "model:test"

    def __init__(self):
        self.up = False

    def extract(self, message):
        from foreman.engine.llm import LLMError
        if not self.up:
            raise LLMError("extract_promises: model call failed (PermissionDeniedError: Error code: 403)")
        return [{"quote": "Drawings will be with you by Friday.", "promisor_hint": "Kestrel", "promisee_hint": "us",
                 "deliverable": "drawings", "due_text": "by Friday",
                 "entity_hint": "SUB-26-05"}] if "Friday" in message["body"] else []


def test_model_down_keeps_the_reply_says_so_and_retries(tmp_path, on) -> None:
    eng, job = _approved_chase(tmp_path)
    eng.extractor = _DownThenUp()
    [sent] = FakeSMTP.sent
    raws = [_reply(sent, "Drawings will be with you by Friday.")]
    assert real_mail.poll(eng, imap_factory=lambda: FakeIMAP(raws))["new"] == 1      # no exception, reply kept
    mid = eng.conn.execute("SELECT message_id FROM mail_messages WHERE message_id LIKE 'MSG-R%'").fetchone()[0]
    assert eng.conn.execute("SELECT COUNT(*) FROM audit_log WHERE type='promise_extraction_failed'").fetchone()[0] >= 1
    from foreman.engine.report import build_report
    texts = [l["text"] for l in build_report(eng, job)["lines"]]
    assert any(mid in t and "couldn't be read" in t for t in texts)
    eng.extractor.up = True
    eng.process_today()                                                               # the retry
    q = [json.loads(r[0])["quote"] for r in eng.conn.execute("SELECT json FROM promises WHERE source_message_id=?", (mid,))]
    assert q == ["Drawings will be with you by Friday."]
    assert not any("couldn't be read" in l["text"] for l in build_report(eng, job)["lines"])
