"""P5 tests: Promise Ledger (dates, quote check, linking, lifecycle, D-18 hooks), citation checker,
and confidence. Scored against the planted answers in data/project_alpha/expected/promises.json."""

from __future__ import annotations

import json

import pytest

from foreman import schemas
from foreman.config import load_config
from foreman.engine.executor import Engine
from foreman.promises import dates, ledger, lifecycle
from foreman.promises.extract import RecordedExtractor
from foreman.promises.verify import quote_in
from foreman.trust import citations, confidence

CFG = load_config()
EXPECTED = json.loads((CFG.data_dir / "expected" / "promises.json").read_text(encoding="utf-8"))
RECORDED = CFG.data_dir / "recorded" / "promise_extractions.json"


@pytest.fixture()
def eng(tmp_path, monkeypatch):
    monkeypatch.setenv("FOREMAN_RETRY_SCALE", "0")
    e = Engine.open(tmp_path / "p.db", fresh=True)
    e.extractor = RecordedExtractor(RECORDED)
    return e


def _by_quote(eng):
    return {p["quote"]: p for p in ledger.list_promises(eng.conn)}


# ---------- dates (FR-12) ----------

@pytest.mark.parametrize("text,msg_date,expected", [
    ("by Friday", "2027-01-05", ("2027-01-08", "2027-01-08", False)),
    ("Friday", "2027-01-08", ("2027-01-15", "2027-01-15", False)),          # same weekday -> next week's
    ("by next Tuesday", "2027-01-07", ("2027-01-12", "2027-01-12", False)),   # said Thursday: only one reading
    ("by next Tuesday", "2027-01-04", ("2027-01-05", "2027-01-12", True)),    # said Monday: tomorrow or a week later
    ("next Friday", "2027-01-08", ("2027-01-15", "2027-01-15", False)),       # said Friday: next week's
    ("early next week", "2027-01-06", ("2027-01-11", "2027-01-13", True)),
    ("mid next week", "2027-01-06", ("2027-01-12", "2027-01-14", True)),
    ("by end of next week", "2026-12-31", ("2027-01-07", "2027-01-08", True)),
    ("end of month", "2026-12-23", ("2026-12-29", "2026-12-31", True)),
    ("in 2 weeks", "2026-12-18", ("2027-01-01", "2027-01-01", False)),
    ("in three days", "2027-01-11", ("2027-01-14", "2027-01-14", False)),
    ("in 3 business days", "2027-01-08", ("2027-01-13", "2027-01-13", False)),
    ("on March 18", "2027-01-07", ("2027-03-18", "2027-03-18", False)),
    ("22 Jan", "2026-12-30", ("2027-01-22", "2027-01-22", False)),
    ("1/22", "2027-01-05", ("2027-01-22", "2027-01-22", False)),
    ("2027-02-01", "2027-01-05", ("2027-02-01", "2027-02-01", False)),
    ("tomorrow", "2027-01-08", ("2027-01-09", "2027-01-09", False)),
])
def test_date_rules(text, msg_date, expected) -> None:
    d = dates.parse_due(text, msg_date)
    assert (d["earliest"], d["latest"], d["soft"]) == expected


@pytest.mark.parametrize("text", ["", "soon", "asap", "once the manufacturer confirms", "when we can"])
def test_unparseable_dates_are_none_not_guessed(text) -> None:
    assert dates.parse_due(text, "2027-01-08") is None


def test_every_planted_due_date(eng) -> None:
    msgs = {r["message_id"]: r["sim_date"] for r in eng.conn.execute("SELECT message_id, sim_date FROM mail_messages")}
    for p in EXPECTED["promises"]:
        assert dates.parse_due(p["due_text"], msgs[p["message_id"]]) == p["due"], p["message_id"]


# ---------- quote check (FR-11) ----------

def test_quote_check() -> None:
    body = "Sorry for the delay - we will have the revised shop drawings to you by Friday. One open item tho"
    assert quote_in("we will have the revised shop drawings to you by Friday", body)
    assert quote_in("We  will have the REVISED shop drawings\nto you by Friday", body)   # case and spacing only
    assert not quote_in("we'll send the revised drawings Friday", body)                    # paraphrase
    assert not quote_in("", body)


# ---------- the ledger against the planted answers ----------

def test_ledger_matches_planted_promises(eng) -> None:
    eng.scan_mailbox()
    got = _by_quote(eng)
    for exp in EXPECTED["promises"]:
        p = got.get(exp["quote"])
        assert p is not None, f"missing: {exp['quote']}"
        assert p["source_message_id"] == exp["message_id"]
        assert p["due"] == exp["due"]
        assert p["entity"]["id"] == exp["entity"]
        promisor = "us" if p["promisor"]["kind"] == "us" else p["promisor"]["id"]
        assert promisor == exp["promisor"]
        if exp["expected_status_at_sim_start"] is not None:
            assert p["status"] == exp["expected_status_at_sim_start"], exp["message_id"]
        assert schemas.errors("Promise", p) == []
    assert len(got) == len(EXPECTED["promises"])   # nothing extra, nothing from must_not_extract


def test_paraphrase_is_rejected_and_audited(eng) -> None:
    eng.scan_mailbox()
    rejected = [r[0] for r in eng.conn.execute("SELECT summary FROM audit_log WHERE type='promise_rejected'")]
    assert any("we'll send the revised drawings on Friday for sure" in r for r in rejected)
    assert "we'll send the revised drawings on Friday for sure" not in _by_quote(eng)


def test_no_date_promise_needs_a_person(eng) -> None:
    eng.scan_mailbox()
    p = _by_quote(eng)["I'll also chase the computer room AC unit submittal internally and get back to you"]
    assert p["due"] is None and p["confidence"]["needs_human"] is True and p["confidence"]["band"] == "low"


def test_supersede_keeps_history(eng) -> None:
    eng.scan_mailbox()
    got = _by_quote(eng)
    old = got["We'll get the revised drawings over by end of next week"]
    new = got["we will have the revised shop drawings to you by Friday"]
    assert old["superseded_by"] == new["promise_id"] and new["supersedes"] == old["promise_id"]
    assert [h["status"] for h in old["status_history"]] == ["open", "superseded"]


def test_scan_is_idempotent(eng) -> None:
    first = eng.scan_mailbox()
    assert len(first) == len(EXPECTED["promises"])
    assert eng.scan_mailbox() == []
    assert len(ledger.list_promises(eng.conn)) == len(EXPECTED["promises"])


def test_confidence_factors() -> None:
    assert confidence.promise("exact", "explicit_id", "known_contact")["score"] == 1.0
    soft = confidence.promise("soft_range", "explicit_id", "known_contact")
    assert soft["score"] == 0.75 and soft["band"] == "medium" and not soft["needs_human"]
    worst = confidence.promise("soft_range", "vendor_and_keywords", "unknown_sender")   # the 0.42 example in 05 section 6
    assert worst["score"] == 0.42 and worst["needs_human"]
    assert confidence.minimum([soft, worst])["score"] == 0.42


# ---------- lifecycle (FR-13) ----------

def test_lifecycle_over_days(eng) -> None:
    eng.scan_mailbox()
    fa = _by_quote(eng)["fire alarm submittal is going out early next week"]
    assert fa["status"] == "at_risk"          # window 11-13 Jan has started on 11 Jan
    for _ in range(3):                         # -> Thu 14 Jan
        eng.next_day()
        eng.process_today()
    fa = _by_quote(eng)["fire alarm submittal is going out early next week"]
    assert fa["status"] == "broken"
    ours = _by_quote(eng)["I'll get you an updated switchgear install date by next Tuesday"]
    assert ours["status"] == "broken"          # our own promise to the superintendent, due Tue 12 Jan


def test_promise_kept_when_document_arrives(eng) -> None:
    eng.scan_mailbox()
    eng.ingest_event({"event_id": "EVT-7001", "kind": "document_received",
                      "data": {"entity_id": "SUB-26-05", "doc_type": "shop_drawings"}})
    eng.process_today()
    p = _by_quote(eng)["we will have the revised shop drawings to you by Friday"]
    assert p["status"] == "kept" and p["status_history"][-1]["status"] == "kept"


def test_new_inbound_email_is_scanned(eng, tmp_path) -> None:
    eng.scan_mailbox()
    eng.extractor._by_msg["MSG-1500"] = [{"quote": "drawings will be with you Tuesday", "promisor_hint": "", "promisee_hint": "",
                                          "deliverable": "Switchgear drawings", "due_text": "Tuesday", "entity_hint": "SUB-26-05"}]
    eng.ingest_event({"event_id": "EVT-7002", "kind": "inbound_email", "data": {
        "message_id": "MSG-1500", "from": "skyler.grant@kestrel.example.com", "to": ["sam.rivera@alpha-gc.example.com"],
        "subject": "RE: SUB-26-05", "body": "Hi Sam, drawings will be with you Tuesday."}})
    p = _by_quote(eng)["drawings will be with you Tuesday"]
    assert p["due"] == {"earliest": "2027-01-12", "latest": "2027-01-12", "soft": False}
    old = _by_quote(eng)["we will have the revised shop drawings to you by Friday"]
    assert old["status"] == "superseded"       # the new promise replaces the broken one


# ---------- D-18 hooks into waits ----------

CHASE = {"type": "act", "title": "Chase Ironbark about SUB-28-01 (round 1)", "tool": "send_email",
         "inputs": {"to_vendor": "VEN-06", "about": "SUB-28-01", "round": 1}}
WAIT = {"type": "wait", "title": "Wait for Ironbark (round 1)", "inputs": {"round": 1}, "depends_on": [1],
        "wait": {"condition": {"kind": "reply_from", "vendor_id": "VEN-06", "entity": "SUB-28-01"}}}


def test_open_promise_moves_wait_deadline(eng) -> None:
    eng.scan_mailbox()   # Ironbark promised "early next week" = by Wed 13 Jan
    job = eng.submit_job("chase fire alarm", [CHASE, WAIT])
    eng.decide_approval(eng.approvals_dicts(job)[0]["approval_id"], "approve")
    wait = eng.steps_dicts(job)[1]["wait"]
    assert wait["deadline_sim_date"] == "2027-01-14"   # latest due 13 Jan + 1 working day (policy would give 14 Jan too)


def test_broken_promise_times_out_the_wait(eng) -> None:
    eng.scan_mailbox()
    plan = [{**CHASE, "inputs": {"to_vendor": "VEN-05", "about": "PO-122", "round": 1}, "title": "Ask Halcyon about PO-122 (round 1)"},
            {**WAIT, "wait": {"condition": {"kind": "reply_from", "vendor_id": "VEN-05", "entity": "PO-122"}}}]
    job = eng.submit_job("chiller check", plan)
    eng.decide_approval(eng.approvals_dicts(job)[0]["approval_id"], "approve")
    assert eng.steps_dicts(job)[1]["wait"]["deadline_sim_date"] == "2027-03-19"   # promised 18 Mar + 1 working day
    # A new promise that breaks before then must time the wait out early.
    eng.extractor._by_msg["MSG-1600"] = [{"quote": "the chillers will ship tomorrow", "promisor_hint": "", "promisee_hint": "",
                                          "deliverable": "Chiller shipment", "due_text": "tomorrow", "entity_hint": "PO-122"}]
    eng.ingest_event({"event_id": "EVT-7003", "kind": "inbound_email", "data": {
        "message_id": "MSG-1600", "from": "jamie.ortiz@halcyon.example.com", "to": ["sam.rivera@alpha-gc.example.com"],
        "subject": "chillers", "body": "Update: the chillers will ship tomorrow."}})
    eng.process_today()
    # This reply names no PO, so it doesn't satisfy the wait by itself. The new promise is due Tue 12 Jan;
    # on Wed 13 Jan it breaks, which must time the wait out two months early and add chase round 2.
    for _ in range(2):
        eng.next_day()
        eng.process_today()
    revs = [r[0] for r in eng.conn.execute("SELECT summary FROM audit_log WHERE type='plan_revised'")]
    assert any("round 2" in r for r in revs), revs


# ---------- citation checker (F-11) ----------

def test_citations_valid_and_invalid(eng) -> None:
    eng.scan_mailbox()
    c = eng.conn
    ok = [{"type": "email", "ref": "MSG-0004", "locator": {"quote": "by Friday"}},
          {"type": "file_row", "ref": "pos.csv", "locator": {"row_id": "PO-118", "field": "amount"}},
          {"type": "activity", "ref": "A-2140"}, {"type": "submittal", "ref": "SUB-26-05"},
          {"type": "po", "ref": "PO-118", "locator": {"line": 2}}, {"type": "promise", "ref": "PRM-0001"},
          {"type": "spec", "ref": "UFGS 26 23 00"}, {"type": "vendor", "ref": "VEN-07"},
          {"type": "computation", "ref": "cpm", "locator": {"inputs": [{"type": "activity", "ref": "A-2140"}]}}]
    for s in ok:
        assert citations.check_source(c, s) == [], s
    bad = [{"type": "email", "ref": "MSG-9999"},
           {"type": "email", "ref": "MSG-0004", "locator": {"quote": "we'll deliver Monday"}},
           {"type": "file_row", "ref": "secret.csv", "locator": {"row_id": "x"}},
           {"type": "file_row", "ref": "pos.csv", "locator": {"row_id": "PO-999"}},
           {"type": "activity", "ref": "A-9999"}, {"type": "po", "ref": "PO-118", "locator": {"line": 9}},
           {"type": "spec", "ref": "UFGS 99 99 99"}, {"type": "vendor", "ref": "VEN-99"},
           {"type": "computation", "ref": "cpm", "locator": {"inputs": [{"type": "activity", "ref": "A-9999"}]}},
           {"type": "computation", "ref": "cpm"}, {"type": "made_up", "ref": "x"}]
    for s in bad:
        assert citations.check_source(c, s) != [], s


def test_invented_citation_is_blocked_s12(eng) -> None:
    """S12: a (fake) model output citing a message that doesn't exist never reaches the user."""
    items = [{"text": "SUB-26-05 is late", "sources": [{"type": "submittal", "ref": "SUB-26-05"}]},
             {"text": "Kestrel promised Monday", "sources": [{"type": "email", "ref": "MSG-9999", "locator": {"quote": "Monday"}}]},
             {"text": "No source at all", "sources": []}]
    kept, flags = citations.filter_items(eng.conn, items)
    assert [k["text"] for k in kept] == ["SUB-26-05 is late"]
    assert len(flags) == 2 and all(schemas.errors("Flag", f) == [] for f in flags)
    assert eng.conn.execute("SELECT COUNT(*) FROM audit_log WHERE type='citation_blocked'").fetchone()[0] == 2


def test_list_promises_tool_in_a_plan(eng) -> None:
    eng.scan_mailbox()
    job = eng.submit_job("broken promises", [{"type": "query", "title": "Broken promises", "tool": "list_promises",
                                              "inputs": {"status": "broken"}}])
    step = eng.steps_dicts(job)[0]
    assert step["status"] == "done" and step["result"]["row_count"] == 3
    assert all(s["type"] == "promise" for s in step["sources"])


# ---------- D-22: a vendor that keeps pushing its date back ----------

def _kestrel_says(eng, msg_id, event_id, quote, due_text):
    eng.extractor._by_msg[msg_id] = [{"quote": quote, "promisor_hint": "", "promisee_hint": "",
                                      "deliverable": "Switchgear drawings", "due_text": due_text, "entity_hint": "SUB-26-05"}]
    eng.ingest_event({"event_id": event_id, "kind": "inbound_email", "data": {
        "message_id": msg_id, "from": "skyler.grant@kestrel.example.com", "to": ["sam.rivera@alpha-gc.example.com"],
        "subject": "RE: SUB-26-05", "body": f"Hi Sam, sorry, {quote}."}})


def test_repeated_date_slips_stop_extending_the_wait_and_need_a_person(eng) -> None:
    from foreman.engine.report import build_report
    from foreman.policy import MAX_DATE_SLIPS

    eng.scan_mailbox()
    plan = [{"type": "act", "title": "Chase Kestrel about SUB-26-05 (round 1)", "tool": "send_email",
             "inputs": {"to_vendor": "VEN-07", "about": "SUB-26-05", "round": 1}},
            {"type": "wait", "title": "Wait for Kestrel (round 1)", "inputs": {"round": 1}, "depends_on": [1],
             "wait": {"condition": {"kind": "reply_from", "vendor_id": "VEN-07", "entity": "SUB-26-05"}}}]
    job = eng.submit_job("chase", plan)
    # Seed mail: "end of next week" (to 8 Jan) then "by Friday" (8 Jan): same date, not a slip.
    assert ledger.date_slips(eng.conn, "VEN-07", "SUB-26-05")["count"] == 0
    _kestrel_says(eng, "MSG-1601", "EVT-7601", "the drawings will be with you Jan 20", "Jan 20")
    s = ledger.date_slips(eng.conn, "VEN-07", "SUB-26-05")
    assert s["count"] == 1 and s["dates"][-1] == "2027-01-20"
    assert ledger.latest_open_due(eng.conn, "VEN-07", "SUB-26-05") == "2027-01-20"   # one slip still buys time
    _kestrel_says(eng, "MSG-1602", "EVT-7602", "we now expect the drawings Jan 29", "Jan 29")
    s = ledger.date_slips(eng.conn, "VEN-07", "SUB-26-05")
    assert s["count"] == MAX_DATE_SLIPS == 2 and s["dates"] == ["2027-01-08", "2027-01-20", "2027-01-29"]
    assert ledger.latest_open_due(eng.conn, "VEN-07", "SUB-26-05") is None           # no more extensions
    texts = [l["text"] for l in build_report(eng, job)["lines"] if l["category"] == "needs_human"]
    assert any("pushed its date for SUB-26-05 back 2 times (2027-01-08 -> 2027-01-20 -> 2027-01-29)" in t for t in texts)
