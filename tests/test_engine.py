"""P3 tests: durable core. Approval gate, tiers, action keys, waits and D-18 policy, retries,
duplicate events, reversible writes, restart recovery, and REAL process kills."""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest

from foreman import policy, schemas
from foreman.calendar import add_working_days, working_days_between
from foreman.config import REPO_ROOT
from foreman.engine.executor import Engine, EngineError, action_key
from foreman.sim import runner

SCEN = REPO_ROOT / "scenarios"


@pytest.fixture(autouse=True)
def _fast_retries(monkeypatch):
    monkeypatch.setenv("FOREMAN_RETRY_SCALE", "0")
    monkeypatch.setenv("FOREMAN_PACE_SECONDS", "0")
    monkeypatch.delenv("FOREMAN_CRASH_AT", raising=False)


def _engine(tmp_path: Path) -> Engine:
    return Engine.open(tmp_path / "t.db", fresh=True)


CHASE = {"type": "act", "title": "Chase Kestrel about SUB-26-05 (round 1)", "tool": "send_email",
         "inputs": {"to_vendor": "VEN-07", "about": "SUB-26-05", "round": 1}, "reason": "late"}
WAIT = {"type": "wait", "title": "Wait for Kestrel (round 1)", "inputs": {"round": 1}, "depends_on": [1],
        "wait": {"condition": {"kind": "reply_from", "vendor_id": "VEN-07", "entity": "SUB-26-05"},
                 "deadline_sim_date": "2099-01-01", "on_timeout": {"action": "follow_up", "next_round": 9}}}


def _out(eng: Engine) -> list[sqlite3.Row]:
    return eng.conn.execute("SELECT * FROM mail_messages WHERE direction='out' AND action_key IS NOT NULL").fetchall()


# ---------- calendar and policy (D-18) ----------

def test_working_days() -> None:
    assert add_working_days("2027-01-11", 3) == "2027-01-14"   # Mon + 3 = Thu
    assert add_working_days("2027-01-14", 3) == "2027-01-19"   # Thu + 3 = Tue (skips weekend)
    assert working_days_between("2026-12-28", "2027-01-11") == 10
    assert working_days_between("2027-01-11", "2026-12-28") == -10


def test_policy_fills_timings_and_ignores_model_values() -> None:
    w = policy.fill_wait({"condition": {"kind": "reply_from"}, "deadline_sim_date": "2099-01-01",
                          "on_timeout": {"action": "follow_up", "next_round": 9}}, "2027-01-11", 1)
    assert w["deadline_sim_date"] == "2027-01-14"
    assert w["on_timeout"] == {"action": "follow_up", "next_round": 2, "escalate_after_round": 2}
    w2 = policy.fill_wait({"condition": {"kind": "reply_from"}}, "2027-01-14", 2)
    assert w2["on_timeout"]["action"] == "escalate"          # never a 3rd chase
    w3 = policy.fill_wait({"condition": {"kind": "reply_from"}}, "2027-01-11", 1, promise_latest_due="2027-01-20")
    assert w3["deadline_sim_date"] == "2027-01-21"           # open promise: latest due + 1 working day
    w4 = policy.fill_wait({"condition": {"kind": "days_elapsed", "days": 2}}, "2027-01-11")
    assert w4 == {"condition": {"kind": "days_elapsed", "days": 2}, "deadline_sim_date": "2027-01-13",
                  "on_timeout": {"action": "continue"}}
    for w_ in (w, w2, w3, w4):
        assert schemas.errors("StepWait", w_) == []


def test_action_key_is_deterministic() -> None:
    a = action_key("JOB-0001", "STEP-0001-02", "send_email", "x@example.com", 1)
    assert a == action_key("JOB-0001", "STEP-0001-02", "send_email", "x@example.com", 1)
    assert a != action_key("JOB-0001", "STEP-0001-02", "send_email", "x@example.com", 2)  # round 2 is a new action
    assert len(a) == 16


# ---------- approval gate and tiers ----------

def test_irreversible_action_never_runs_without_approval(tmp_path) -> None:
    eng = _engine(tmp_path)
    job = eng.submit_job("chase", [CHASE, WAIT])
    assert _out(eng) == []
    steps = {s["seq"]: s for s in eng.steps_dicts(job)}
    assert steps[1]["status"] == "waiting_approval"
    pending = eng.approvals_dicts(job)
    assert len(pending) == 1 and schemas.errors("Approval", pending[0]) == []
    assert "dana.whitfield@kestrel.example.com" in pending[0]["draft"]["to"]
    for _ in range(3):
        eng.next_day()
        eng.process_today()
    assert _out(eng) == []  # days pass, still nothing sent


def test_model_cannot_lower_an_email_to_t1(tmp_path) -> None:
    eng = _engine(tmp_path)
    job = eng.submit_job("chase", [{**CHASE, "tier": "T1"}])
    assert eng.steps_dicts(job)[0]["tier"] == "T2"
    assert eng.steps_dicts(job)[0]["status"] == "waiting_approval"


def test_reject_cancels_the_chase_and_what_depends_on_it(tmp_path) -> None:
    eng = _engine(tmp_path)
    job = eng.submit_job("chase", [CHASE, WAIT])
    eng.decide_approval(eng.approvals_dicts(job)[0]["approval_id"], "reject", note="not now")
    assert _out(eng) == []
    assert [s["status"] for s in eng.steps_dicts(job)] == ["cancelled", "cancelled"]
    assert eng.job_dict(job)["status"] == "done"
    with pytest.raises(EngineError, match="already rejected"):
        eng.decide_approval(eng.approvals_dicts(job, status=None)[0]["approval_id"], "approve")


def test_edit_then_approve_sends_the_edited_text(tmp_path) -> None:
    eng = _engine(tmp_path)
    job = eng.submit_job("chase", [CHASE])
    apr = eng.approvals_dicts(job)[0]
    eng.decide_approval(apr["approval_id"], "edit", edited_payload={"body": "Edited by the PM."})
    msgs = _out(eng)
    assert len(msgs) == 1 and msgs[0]["body"] == "Edited by the PM."
    decided = eng.approvals_dicts(job, status=None)[0]
    assert decided["status"] == "edited_approved" and schemas.errors("Approval", decided) == []
    assert schemas.errors("Action", eng.action_dict(decided["action_id"])) == []


def test_out_of_office_contact_routes_to_delegate(tmp_path) -> None:
    eng = _engine(tmp_path)
    job = eng.submit_job("chase", [{**CHASE, "inputs": {"to_vendor": "VEN-05", "about": "SUB-23-02", "round": 1}}])
    apr = eng.approvals_dicts(job)[0]
    assert apr["draft"]["to"] == ["jamie.ortiz@halcyon.example.com"]
    assert "out of office until 2027-01-22" in apr["summary"]


# ---------- tools ----------

def test_reversible_write_keeps_old_value(tmp_path) -> None:
    eng = _engine(tmp_path)
    job = eng.submit_job("log", [{"type": "act", "title": "Mark SUB-26-10 approved", "tool": "update_log_field",
                                   "inputs": {"submittal_id": "SUB-26-10", "field": "status", "value": "approved"}}])
    step = eng.steps_dicts(job)[0]
    assert step["status"] == "done" and step["tier"] == "T1"
    act = eng.action_dict(step["result"]["action_id"])
    assert act["before"] == {"status": "under_review"} and act["after"] == {"status": "approved"}
    assert eng.conn.execute("SELECT status FROM submittals WHERE submittal_id='SUB-26-10'").fetchone()[0] == "approved"


def test_low_confidence_write_needs_approval(tmp_path) -> None:
    eng = _engine(tmp_path)
    low = {"score": 0.4, "band": "low", "needs_human": True, "basis": []}
    job = eng.submit_job("log", [{"type": "act", "title": "Guess a status", "tool": "update_log_field", "confidence": low,
                                   "inputs": {"submittal_id": "SUB-26-10", "field": "status", "value": "approved"}}])
    assert eng.steps_dicts(job)[0]["status"] == "waiting_approval"
    assert eng.conn.execute("SELECT status FROM submittals WHERE submittal_id='SUB-26-10'").fetchone()[0] == "under_review"
    eng.decide_approval(eng.approvals_dicts(job)[0]["approval_id"], "approve")
    assert eng.conn.execute("SELECT status FROM submittals WHERE submittal_id='SUB-26-10'").fetchone()[0] == "approved"
    assert eng.steps_dicts(job)[0]["status"] == "done"


def test_tool_not_built_yet_is_unsupported_not_faked(tmp_path, monkeypatch) -> None:
    from foreman import specialists
    monkeypatch.delitem(specialists.SPECIALISTS, "lead_time_specialist")  # registered, but no implementation
    eng = _engine(tmp_path)
    job = eng.submit_job("specialist", [{"type": "analyze", "title": "Lead time", "tool": "lead_time_specialist",
                                          "inputs": {"equipment_type": "switchgear"}}])
    assert eng.steps_dicts(job)[0]["status"] == "unsupported"


def test_bad_inputs_fail_the_step_not_the_engine(tmp_path) -> None:
    eng = _engine(tmp_path)
    job = eng.submit_job("x", [{**CHASE, "inputs": {"to_vendor": "VEN-99", "about": "SUB-26-05"}},
                               {"type": "act", "title": "bad field", "tool": "update_log_field",
                                "inputs": {"submittal_id": "SUB-26-05", "field": "vendor_id", "value": "x"}}])
    assert [s["status"] for s in eng.steps_dicts(job)] == ["failed", "failed"]


def test_plan_validation(tmp_path) -> None:
    eng = _engine(tmp_path)
    with pytest.raises(EngineError, match="not in the tool registry"):
        eng.submit_job("x", [{"type": "act", "title": "x", "tool": "delete_everything"}])
    with pytest.raises(EngineError, match="earlier steps"):
        eng.submit_job("x", [{"type": "query", "title": "x", "tool": "read_pos", "depends_on": [1]}])
    with pytest.raises(EngineError, match="not found"):
        eng.decide_approval("APR-9999", "approve")


def test_steps_match_shared_schema(tmp_path) -> None:
    eng = _engine(tmp_path)
    job = eng.submit_job("chase", [CHASE, WAIT])
    eng.decide_approval(eng.approvals_dicts(job)[0]["approval_id"], "approve")
    assert schemas.errors("Job", eng.job_dict(job)) == []
    for s in eng.steps_dicts(job):
        assert schemas.errors("Step", s) == [], s["step_id"]


# ---------- scenarios ----------

@pytest.mark.parametrize("name", ["S1", "S1-escalate", "S6", "S7", "S8"])
def test_scenario_passes(tmp_path, name) -> None:
    card = runner.run(runner.load_scenario(SCEN / f"{name}.json"), tmp_path / f"{name}.db", fresh=True)
    assert card["passed"], card["failures"]
    assert card["duplicate_external_actions"] == 0 and card["t2_without_approval"] == 0


def test_restart_loads_plan_and_keeps_wait_deadline(tmp_path) -> None:
    db = tmp_path / "r.db"
    eng = Engine.open(db, fresh=True)
    job = eng.submit_job("chase", [CHASE, WAIT])
    eng.decide_approval(eng.approvals_dicts(job)[0]["approval_id"], "approve")
    deadline = eng.steps_dicts(job)[1]["wait"]["deadline_sim_date"]
    eng.conn.close()
    eng2 = Engine.open(db)  # "restart"
    steps = eng2.steps_dicts(job)
    assert steps[1]["status"] == "waiting" and steps[1]["wait"]["deadline_sim_date"] == deadline == "2027-01-14"
    types = [r[0] for r in eng2.conn.execute("SELECT type FROM audit_log")]
    assert types.count("plan_created") == 1 and "resumed" in types
    assert len(_out(eng2)) == 1


# ---------- real process kills (S7) ----------

def _run_cli(db: Path, extra_env: dict[str, str], fresh: bool) -> subprocess.CompletedProcess:
    env = {**os.environ, "FOREMAN_RETRY_SCALE": "0", "FOREMAN_PACE_SECONDS": "0", **extra_env}
    env.pop("FOREMAN_CRASH_AT", None) if "FOREMAN_CRASH_AT" not in extra_env else None
    cmd = [sys.executable, "-m", "foreman.sim.runner", str(SCEN / "S7.json"), "--db", str(db), "--json"]
    return subprocess.run(cmd + (["--fresh"] if fresh else []), env=env, capture_output=True, text=True, timeout=120)


@pytest.mark.parametrize("point,recovery", [("after_intended", "retried_after_restart"), ("after_send", "reconciled")])
def test_hard_kill_at_each_point_then_resume(tmp_path, point, recovery) -> None:
    db = tmp_path / "kill.db"
    first = _run_cli(db, {"FOREMAN_CRASH_AT": point}, fresh=True)
    assert first.returncode == 137, first.stderr  # died like kill -9
    second = _run_cli(db, {}, fresh=False)
    card = json.loads(second.stdout)
    assert card["passed"], card["failures"]
    assert card["outbound_messages"] == 1 and card["duplicate_external_actions"] == 0
    assert card["plans_created"] == 1 and card["resumed"] >= 1
    assert recovery in card["audit_types"]


def test_real_sigkill_mid_send(tmp_path) -> None:
    """A genuine hard kill from outside, timed by watching the database (what Ctrl+C on camera does).
    proc.kill() is SIGKILL on POSIX and TerminateProcess on Windows (which has no SIGKILL)."""
    db = tmp_path / "sig.db"
    env = {**os.environ, "FOREMAN_RETRY_SCALE": "0", "FOREMAN_PACE_SECONDS": "1"}
    env.pop("FOREMAN_CRASH_AT", None)
    # Output goes to DEVNULL: an unread pipe can fill up and stall the child.
    proc = subprocess.Popen([sys.executable, "-m", "foreman.sim.runner", str(SCEN / "S7.json"), "--db", str(db),
                             "--fresh", "--json"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.time() + 60
    killed = False
    while time.time() < deadline and proc.poll() is None:
        hit = None
        if db.exists():
            # Read-only and only once the runner has created the file: opening (or creating) it earlier makes
            # the runner's --fresh delete fail on Windows, where an open file can't be removed.
            try:
                c = sqlite3.connect(f"{db.as_uri()}?mode=ro", uri=True, timeout=1)
                try:
                    hit = c.execute("SELECT 1 FROM audit_log WHERE type='action_intended'").fetchone()
                finally:
                    c.close()
            except sqlite3.Error:
                hit = None
        if hit:
            proc.kill()
            killed = True
            break
        time.sleep(0.05)
    proc.wait(timeout=30)
    assert killed, "never saw the send start"
    second = _run_cli(db, {}, fresh=False)
    card = json.loads(second.stdout)
    assert card["passed"], card["failures"]
    assert card["outbound_messages"] == 1 and card["duplicate_external_actions"] == 0 and card["resumed"] >= 1
