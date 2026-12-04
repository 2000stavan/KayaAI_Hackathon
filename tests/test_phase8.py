"""P8 tests: generality support. Job C through the runner (fake model), impact notices written from the
Impact Graph only, email address checks, entity-aware email text, report answers and limits, unseen runner."""

from __future__ import annotations

import json

import pytest

from foreman import schemas
from foreman.config import REPO_ROOT, load_config
from foreman.engine import agent, llm as llm_mod
from foreman.engine.executor import Engine
from foreman.engine.report import build_report
from foreman.sim import runner, unseen
from foreman.world.handlers import ToolInputError, build_payload


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setenv("FOREMAN_RETRY_SCALE", "0")
    monkeypatch.setenv("FOREMAN_PACE_SECONDS", "0")


@pytest.fixture()
def eng(tmp_path):
    return Engine.open(tmp_path / "p8.db", fresh=True)


def _step(type_, title, tool, inputs, deps=(), wait=None):
    return {"type": type_, "title": title, "tool": tool, "inputs_json": json.dumps(inputs), "depends_on": list(deps),
            "reason": "r", "tier_suggestion": None, "wait_condition": wait}


GOAL = {"objective": "o", "constraints": [], "success_criteria": [], "assumptions": [], "open_questions": [], "capabilities_missing": []}


# ---------- email addresses and email text ----------

def test_planner_rejects_unknown_email(eng) -> None:
    bad = {"notes": "", "steps": [_step("act", "Tell someone", "notify_external", {"to": ["boss@realcompany.com"], "about": "PO-122"}),
                                  _step("report", "r", None, {}, [1])]}
    with pytest.raises(agent.PlanError, match="not a known contact email"):
        agent.run_instruction(eng, llm_mod.FakeLLM({"intake": GOAL, "plan": [bad, bad]}), "x")


def test_impact_notice_is_written_from_the_impact_graph(eng) -> None:
    eng.conn.execute("UPDATE pos SET promised_delivery_sim_date='2027-04-01' WHERE po_id='PO-122'")
    p = build_payload(eng.conn, "notify_external", {"to": ["casey.morgan@alpha-gc.example.com"], "about": "PO-122"}, eng.today)
    assert p["subject"] == "PO-122: schedule impact"
    assert "Promised delivery is now 2027-04-01." in p["body"]
    assert "MS-HALL1-RFS: forecast 2027-06-24 against target 2027-06-23, 1 working day(s) past its target" in p["body"]  # EX-2
    assert p["sources"] and p["sources"][0]["type"] == "computation"
    with pytest.raises(ToolInputError, match="isn't on the schedule"):
        build_payload(eng.conn, "notify_external", {"to": ["casey.morgan@alpha-gc.example.com"], "about": "SUB-26-11"}, eng.today)


def test_email_text_depends_on_what_the_item_is(eng) -> None:
    chase = build_payload(eng.conn, "send_email", {"to_vendor": "VEN-07", "about": "SUB-26-05"}, eng.today)
    assert "We have not received it yet" in chase["body"]
    po = build_payload(eng.conn, "send_email", {"to_vendor": "VEN-05", "about": "PO-122"}, eng.today)
    assert "not received" not in po["body"] and "currently promised for 2027-03-18" in po["body"]
    assert po["subject"] == "PO-122: please confirm the delivery date"
    future = build_payload(eng.conn, "send_email", {"to_vendor": "VEN-07", "about": "SUB-26-12"}, eng.today)
    assert "not received" not in future["body"]                       # not late yet, so no "overdue" claim
    with pytest.raises(ToolInputError, match="give the email a subject and body"):
        build_payload(eng.conn, "send_email", {"to_vendor": "VEN-08", "about": "A-3100"}, eng.today)
    ok = build_payload(eng.conn, "send_email", {"to_vendor": "VEN-08", "about": "A-3100", "subject": "Roof lift", "body": "Can you confirm?"}, eng.today)
    assert ok["body"] == "Can you confirm?"


# ---------- report ----------

def test_report_answers_questions_and_limits_noise(eng) -> None:
    plan = {"notes": "", "steps": [
        _step("query", "POs waiting on drawings", "read_pos", {}),
        _step("query", "Whole submittal log", "read_submittal_log", {}),
        _step("analyze", "Impact", "compute_impact", {"entity_ids": ["SUB-26-05", "SUB-26-09", "SUB-28-01", "SUB-23-02", "SUB-26-07", "PO-123"]}, [1]),
        _step("act", "Draft owner note", "create_draft", {"to": ["sam.rivera@alpha-gc.example.com"], "subject": "Status", "body": "PO-118 waits on drawings."}),
        _step("report", "r", None, {}, [1, 2, 3, 4])]}
    job = agent.run_instruction(eng, llm_mod.FakeLLM({"intake": GOAL, "plan": plan}), "Which POs wait on drawings?")
    rep = build_report(eng, job)
    assert schemas.errors("Report", rep) == []
    texts = [l["text"] for l in rep["lines"]]
    assert any(t.startswith("POs waiting on drawings: 6 PO(s): PO-118 (480 V switchgear lineup, promised delivery after drawing approval") for t in texts)
    assert any("Draft written, NOT sent" in t and "PO-118 waits on drawings." in t for t in texts)   # draft text shown
    risk = [t for t in texts if t.startswith("Schedule risk")]
    assert len([t for t in risk if "feeds" in t]) <= 3                   # comfortable items capped...
    assert any(t.startswith("2 more item(s) checked have plenty of float") for t in texts)   # ...and summarised
    # reading the whole (unfiltered) log doesn't drag all 15 submittals into the job
    assert not any("SUB-26-11" in t for t in risk)


# ---------- Job C through the runner, with a fake model ----------

def test_job_c_through_the_runner(tmp_path, monkeypatch) -> None:
    plan = {"notes": "", "steps": [
        _step("query", "Read PO-122", "read_pos", {"po_id": "PO-122"}),
        _step("analyze", "Impact of the slip", "compute_impact", {"entity_ids": ["PO-122"]}, [1]),
        _step("act", "Tell the super, MEP coordinator and Juniper", "notify_external",
              {"to": ["casey.morgan@alpha-gc.example.com", "riley.chen@alpha-gc.example.com", "emerson.hale@juniper.example.com"],
               "about": "PO-122"}, [2]),
        _step("report", "Report", None, {}, [3])]}
    fake = llm_mod.FakeLLM({"intake": GOAL, "plan": plan, "extract_promises": lambda user: {"candidates": []}})
    monkeypatch.setattr(llm_mod, "make_llm", lambda cfg=None: fake)
    sc = runner.load_scenario(REPO_ROOT / "scenarios" / "live" / "JOB-C.json")
    card = runner.run(sc, tmp_path / "jobc.db", fresh=True)
    assert card["passed"], card["failures"]
    assert card["outbound_messages"] == 1 and card["t2_without_approval"] == 0
    assert any("PO-122 is on the critical path to MS-HALL1-RFS, and is already 1 working day(s) behind the target" in l
               for l in card["report_lines"])
    assert any("changed from 2027-03-18 to 2027-04-01" in l for l in card["report_lines"])    # flagged, not accepted


# ---------- unseen runner ----------

def test_unseen_runner_records_outcomes(tmp_path, monkeypatch) -> None:
    plans = {"intake": [GOAL, {**GOAL, "capabilities_missing": ["book a crane"]}],
             "plan": [{"notes": "", "steps": [_step("query", "Read POs", "read_pos", {}), _step("report", "r", None, {}, [1])]},
                      {"notes": "", "steps": [_step("report", "r", None, {})]}],
             "write_report": lambda user: {"summary": "Answer first.", "lines": []}}
    fake = llm_mod.FakeLLM(plans)
    monkeypatch.setattr(llm_mod, "make_llm", lambda cfg=None: fake)
    r1 = unseen.run_job({"id": "U1", "instruction": "List the POs."}, tmp_path / "u1.db")
    r2 = unseen.run_job({"id": "U2", "instruction": "Book a crane."}, tmp_path / "u2.db")
    assert r1["outcome"] == "done" and r1["summary"] == "Answer first." and r1["plan"][0].startswith("1. [query] Read POs")
    assert r2["capabilities_missing"] == ["book a crane"]
    md = unseen.render([r1, r2], "scenarios/unseen/jobs.json", "Unseen jobs")
    assert "| U1 | List the POs. | done |  |  |" in md and "**Can't do:** book a crane" in md
    monkeypatch.setattr(llm_mod, "make_llm", lambda cfg=None: (_ for _ in ()).throw(llm_mod.LLMNotConfigured("no key")))
    r3 = unseen.run_job({"id": "U3", "instruction": "x"}, tmp_path / "u3.db")
    assert r3["outcome"] == "refused" and "no key" in r3["error"]


def test_late_filter_means_at_least_and_submittal_id_filter(tmp_path) -> None:
    """Live rehearsal 3 Dec: Grok asked for submittals 'late_by_days_min: 10' to confirm SUB-26-05 (exactly 10
    working days late) and got everything EXCEPT it, because the filter was 'more than'."""
    from foreman.engine.executor import Engine
    from foreman.world.handlers import read_submittal_log

    eng = Engine.open(tmp_path / "f.db", fresh=True)
    ids = [r["submittal_id"] for r in read_submittal_log(eng.conn, {"late_by_days_min": 10}, eng.today)["rows"]]
    assert "SUB-26-05" in ids and "SUB-23-02" not in ids          # 10 days late is "at least 10"; 8 is not
    one = read_submittal_log(eng.conn, {"submittal_id": "SUB-26-05"}, eng.today)
    assert [r["submittal_id"] for r in one["rows"]] == ["SUB-26-05"] and one["rows"][0]["working_days_late"] == 10
    assert one["sources"] == [{"type": "submittal", "ref": "SUB-26-05"}]
    # 0 means "any late item": approved or on-time submittals never come back from a lateness filter.
    any_late = read_submittal_log(eng.conn, {"late_by_days_min": 0}, eng.today)["rows"]
    assert any_late and all(r["status"] == "not_submitted" and r["working_days_late"] > 0 for r in any_late)
    assert any_late == read_submittal_log(eng.conn, {"late_by_days_min": 1}, eng.today)["rows"]


def test_chase_quotes_the_broken_promise_word_for_word(tmp_path) -> None:
    """The chase reminds the vendor of its own broken promise, quoted from the ledger and cited; no promise, no claim."""
    from foreman.promises.extract import RecordedExtractor

    eng = Engine.open(tmp_path / "c.db", fresh=True)
    eng.extractor = RecordedExtractor(load_config().data_dir / "recorded" / "promise_extractions.json")
    eng.scan_mailbox()
    p = build_payload(eng.conn, "send_email", {"to_vendor": "VEN-07", "about": "SUB-26-05"}, eng.today)
    assert 'On 2027-01-05 your team wrote: "we will have the revised shop drawings to you by Friday" (due 2027-01-08).' in p["body"]
    assert {"type": "email", "ref": "MSG-0004", "locator": {"quote": "we will have the revised shop drawings to you by Friday"}} in p["sources"]
    q = build_payload(eng.conn, "send_email", {"to_vendor": "VEN-05", "about": "SUB-23-02"}, eng.today)   # no promise on record
    assert "wrote" not in q["body"] and not any(s["type"] == "promise" for s in q["sources"])


def test_command_line_mistakes_get_a_clear_message_not_a_traceback(tmp_path, capsys) -> None:
    """Final check 4 Dec: a judge without a key, or with a typo, sees what to do instead of a Python traceback.
    Unseen jobs without a model must stop BEFORE running, or every job would be recorded as 'refused'."""
    from foreman.sim import demo, timeline

    assert unseen.main([str(tmp_path / "jobs.json")]) == 1
    assert "BRIEF.md" in capsys.readouterr().err
    assert unseen.main([str(REPO_ROOT / "scenarios" / "unseen" / "practice_jobs.json")]) == 1   # tests never have a key
    assert "Unseen jobs need the live model" in capsys.readouterr().err
    assert not list((REPO_ROOT / "scenarios" / "unseen").glob("practice_results*.md.tmp"))
    assert runner.main([str(tmp_path / "nope.json")]) == 1
    assert runner.main([str(REPO_ROOT / "scenarios" / "live" / "JOB-C.json"), "--db", str(tmp_path / "c.db"), "--fresh"]) == 1
    assert "No API key" in capsys.readouterr().err
    assert demo.main(["--live", "--db", str(tmp_path / "l.db")]) == 1
    db = tmp_path / "t.db"
    runner.run(runner.load_scenario(REPO_ROOT / "scenarios" / "S1.json"), db, fresh=True)
    assert timeline.main(["--db", str(db), "--job", "JOB-9"]) == 1
    assert "no job JOB-9" in capsys.readouterr().err
    assert timeline.main(["--db", str(tmp_path / "none.db"), "--job", "JOB-0001"]) == 1
