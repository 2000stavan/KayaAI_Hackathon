"""P7 tests: every scenario (including the Job A demo), the broken-promise flow, missing documents,
the submittal log update, and the timeline view."""

from __future__ import annotations

import json
import sqlite3

import pytest

from foreman.config import REPO_ROOT, load_config
from foreman.engine.executor import Engine
from foreman.promises.extract import RecordedExtractor
from foreman.sim import runner, timeline

SCEN = REPO_ROOT / "scenarios"
ALL = sorted(p.stem for p in SCEN.glob("*.json"))


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setenv("FOREMAN_RETRY_SCALE", "0")
    monkeypatch.setenv("FOREMAN_PACE_SECONDS", "0")
    monkeypatch.delenv("FOREMAN_CRASH_AT", raising=False)


def test_every_must_have_scenario_exists() -> None:
    assert {"S1", "S1-escalate", "S2", "S3", "S4", "S5", "S6", "S7", "S8", "S9", "S11", "DEMO-A"} <= set(ALL)


@pytest.mark.parametrize("name", ALL)
def test_scenario(tmp_path, name) -> None:
    card = runner.run(runner.load_scenario(SCEN / f"{name}.json"), tmp_path / f"{name}.db", fresh=True)
    assert card["passed"], card["failures"]
    assert card["duplicate_external_actions"] == 0 and card["t2_without_approval"] == 0


def _eng(tmp_path) -> Engine:
    e = Engine.open(tmp_path / "p7.db", fresh=True)
    e.extractor = RecordedExtractor(load_config().data_dir / "recorded" / "promise_extractions.json")
    e.scan_mailbox()
    return e


def test_broken_promise_gets_an_impact(tmp_path) -> None:
    eng = _eng(tmp_path)
    rows = [json.loads(r[0]) for r in eng.conn.execute("SELECT json FROM impacts")]
    by_trigger = {r["trigger"]["ref"]: r for r in rows if r["trigger"]["type"] == "promise"}
    kestrel = next(p for p in eng.conn.execute("SELECT promise_id, json FROM promises")
                   if json.loads(p[1])["quote"] == "we will have the revised shop drawings to you by Friday")
    imp = by_trigger[kestrel[0]]
    # The slip is measured against what the SCHEDULE assumes, not the promise date: on the data date (11 Jan) the
    # schedule already has the drawings starting review today, so a promise broken on 8 Jan adds 0 days yet.
    assert imp["chain"][0]["node"] == "SUB-26-05" and imp["slip_input_days"]["likely"] == 0


def test_expected_slip_follows_the_evidence(tmp_path) -> None:
    """Promise window -> slip range; broken or no promise -> 'not here today'; received -> none."""
    from foreman.impact.graph import build_graph
    from foreman.impact.slip import analyze, expected_slip

    eng = _eng(tmp_path)
    g = build_graph(eng.conn)
    kestrel = next(json.loads(p[0]) for p in eng.conn.execute("SELECT json FROM promises")
                   if json.loads(p[0])["quote"] == "we will have the revised shop drawings to you by Friday")
    # Broken promise, still not here on 19 Jan (working day 6): 6 days later than the schedule assumes.
    exp = expected_slip(eng.conn, g, "SUB-26-05", "2027-01-19", promise=kestrel)
    assert exp["slip"] == {"min": 6, "likely": 6, "max": 6} and not exp["soft"]
    # A live soft promise for 18-20 Jan, seen on 19 Jan: arrives on working day 6 or 7.
    soft = {**kestrel, "status": "at_risk", "due": {"earliest": "2027-01-18", "latest": "2027-01-20", "soft": True}}
    exp = expected_slip(eng.conn, g, "SUB-26-05", "2027-01-19", promise=soft)
    assert exp["slip"] == {"min": 6, "likely": 6, "max": 7} and exp["soft"]
    res = {r["milestone"]: r for r in analyze(g, "SUB-26-05", exp["slip"])}
    assert res["MS-ENERGIZE"]["milestone_delay_days"] == {"min": 3, "likely": 3, "max": 4}   # 3 days of float
    # Already received (under review) -> nothing is still waiting to arrive.
    assert expected_slip(eng.conn, g, "SUB-26-10", "2027-01-19") is None


def test_broken_promise_adds_a_follow_up_to_a_job_that_stopped_watching(tmp_path) -> None:
    eng = _eng(tmp_path)
    plan = [{"type": "act", "title": "Chase Ironbark about SUB-28-01 (round 1)", "tool": "send_email",
             "inputs": {"to_vendor": "VEN-06", "about": "SUB-28-01", "round": 1}},
            {"type": "wait", "title": "Wait for Ironbark (round 1)", "inputs": {"round": 1}, "depends_on": [1],
             "wait": {"condition": {"kind": "reply_from", "vendor_id": "VEN-06", "entity": "SUB-28-01"}}},
            # keeps the job running; only RUNNING jobs get follow-ups (a finished job reports the broken promise instead)
            {"type": "wait", "title": "Hold the job open for 10 working days", "inputs": {},
             "wait": {"condition": {"kind": "days_elapsed", "days": 10}}}]
    job = eng.submit_job("chase fire alarm", plan)
    eng.decide_approval(eng.approvals_dicts(job)[0]["approval_id"], "approve")
    eng.ingest_event({"event_id": "EVT-7101", "kind": "inbound_email", "data": {
        "message_id": "MSG-7101", "from": "reese.novak@ironbark.example.com", "to": ["sam.rivera@alpha-gc.example.com"],
        "subject": "RE: SUB-28-01", "body": "SUB-28-01 is with our designer, more soon."}})
    eng.process_today()
    assert eng.steps_dicts(job)[1]["status"] == "done"      # reply received, wait over
    for _ in range(3):                                       # Ironbark's 'early next week' (by 13 Jan) breaks on 14 Jan
        eng.next_day()
        eng.process_today()
    steps = eng.steps_dicts(job)
    assert [s["title"] for s in steps[3:]] == ["Chase VEN-06 about SUB-28-01 (round 2)", "Wait for VEN-06 about SUB-28-01 (round 2)"]
    assert steps[3]["status"] == "waiting_approval"           # still needs the PM's approval
    assert any("PRM-" in r[0] and "broke" in r[0] for r in eng.conn.execute(
        "SELECT summary FROM audit_log WHERE type='plan_revised'"))


def test_complete_document_updates_the_log_and_keeps_the_promise(tmp_path) -> None:
    eng = _eng(tmp_path)
    eng.ingest_event({"event_id": "EVT-7201", "kind": "document_received", "data": {"entity_id": "SUB-26-07", "doc_type": "package"}})
    eng.process_today()
    row = eng.conn.execute("SELECT status, submitted_sim_date FROM submittals WHERE submittal_id='SUB-26-07'").fetchone()
    assert tuple(row) == ("submitted", "2027-01-11")
    ev = json.loads(eng.conn.execute("SELECT data_json FROM events WHERE event_id='EVT-7201'").fetchone()[0])
    assert ev["log_update"]["before"]["status"] == "not_submitted"          # old value kept
    bluefin = [json.loads(r[0]) for r in eng.conn.execute("SELECT json FROM promises WHERE entity_id='SUB-26-07'")]
    assert bluefin[0]["status"] == "kept"


def test_incomplete_document_does_not_keep_the_promise(tmp_path) -> None:
    eng = _eng(tmp_path)
    eng.ingest_event({"event_id": "EVT-7301", "kind": "document_received",
                      "data": {"entity_id": "SUB-26-07", "doc_type": "package", "missing_items": ["fuel tank drawing"]}})
    eng.process_today()
    assert eng.conn.execute("SELECT status FROM submittals WHERE submittal_id='SUB-26-07'").fetchone()[0] == "not_submitted"
    bluefin = [json.loads(r[0]) for r in eng.conn.execute("SELECT json FROM promises WHERE entity_id='SUB-26-07'")]
    assert bluefin[0]["status"] == "broken"


def test_timeline_shows_what_was_known_by_a_date(tmp_path) -> None:
    db = tmp_path / "t.db"
    card = runner.run(runner.load_scenario(SCEN / "S1-escalate.json"), db, fresh=True)
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    early = timeline.collect(conn, card["job_id"], until="2027-01-12")
    full = timeline.collect(conn, card["job_id"])
    assert list(early["days"]) == ["2027-01-11"]
    assert "2027-01-19" in full["days"]
    assert any("Escalated to a person" in e["summary"] for e in full["days"]["2027-01-19"])
    page = timeline.render_html(full)
    assert page.startswith("<!doctype html>") and "prefers-color-scheme: dark" in page and "<script" not in page
    assert "Escalated to a person" in timeline.render_text(full)
