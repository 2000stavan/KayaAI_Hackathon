"""P4 tests: model layer (request shape, usage, cost, validation, logging), intake, planner checks,
replanning, the report, and the model-backed promise extractor. All with fakes: no API calls."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from foreman import schemas
from foreman.config import load_config
from foreman.engine import agent, llm as llm_mod
from foreman.engine.executor import Engine, EngineError
from foreman.engine.report import build_report
from foreman.promises import ledger
from foreman.promises.extract import CANDIDATES_OUT, ModelExtractor


@pytest.fixture()
def eng(tmp_path, monkeypatch):
    monkeypatch.setenv("FOREMAN_RETRY_SCALE", "0")
    return Engine.open(tmp_path / "a.db", fresh=True)


# ---------- model layer ----------

def test_cost_from_price_table() -> None:
    assert llm_mod.cost_usd("grok-4.7", 10_000, 0, 1_000) == pytest.approx(0.02 + 0.006)
    assert llm_mod.cost_usd("grok-4.7", 10_000, 4_000, 0) == pytest.approx((6_000 * 2.0 + 4_000 * 0.5) / 1e6)
    assert llm_mod.cost_usd("grok-4.3", 100_000, 0, 0) == pytest.approx(0.125)
    assert llm_mod.cost_usd("grok-4.7", 200_000, 0, 0) == pytest.approx(0.8)     # long prompt: double rate
    assert llm_mod.cost_usd("unknown-model", 1000, 0, 1000) == 0.0


class _FakeResponses:
    def __init__(self, text, usage, model="grok-4.7"):
        self.text, self.usage, self.model, self.kwargs = text, usage, model, None

    def create(self, **kwargs):
        self.kwargs = kwargs
        return SimpleNamespace(output_text=self.text, usage=self.usage, model=self.model)


def _client(text, usage):
    r = _FakeResponses(text, usage)
    return SimpleNamespace(responses=r), r


SCHEMA = {"type": "object", "additionalProperties": False, "required": ["x"], "properties": {"x": {"type": "integer"}}}


def test_request_shape_and_usage_names() -> None:
    cfg = load_config()
    usage = SimpleNamespace(input_tokens=1000, output_tokens=200, input_tokens_details=SimpleNamespace(cached_tokens=100),
                            output_tokens_details=SimpleNamespace(reasoning_tokens=50))
    client, r = _client('{"x": 3}', usage)
    out = llm_mod.OpenAICompatibleLLM(cfg, client=client).complete_json(
        purpose="t", system="sys", user="u", schema_name="thing", schema=SCHEMA)
    assert out.data == {"x": 3} and out.input_tokens == 1000 and out.cached_tokens == 100 and out.reasoning_tokens == 50
    assert out.usd == pytest.approx(llm_mod.cost_usd("grok-4.7", 1000, 100, 200))
    k = r.kwargs
    assert k["text"]["format"] == {"type": "json_schema", "name": "thing", "schema": SCHEMA, "strict": True}
    assert k["reasoning"] == {"effort": cfg.reasoning_effort} and k["model"] == cfg.model and k["instructions"] == "sys"
    # the docs' example uses chat-style names; both are read
    client2, _ = _client('{"x": 1}', {"prompt_tokens": 7, "completion_tokens": 3, "cost_in_nano_usd": 123_000})
    out2 = llm_mod.OpenAICompatibleLLM(cfg, client=client2).complete_json(purpose="t", system="s", user="u",
                                                                          schema_name="n", schema=SCHEMA)
    assert (out2.input_tokens, out2.output_tokens, out2.usd) == (7, 3, 0.000123)   # provider-reported cost wins


@pytest.mark.parametrize("text,match", [("not json", "did not return JSON"), ('{"x": "three"}', "doesn't match its schema")])
def test_bad_model_output_is_rejected(text, match) -> None:
    client, _ = _client(text, {})
    with pytest.raises(llm_mod.LLMError, match=match):
        llm_mod.OpenAICompatibleLLM(load_config(), client=client).complete_json(
            purpose="t", system="s", user="u", schema_name="n", schema=SCHEMA)


def test_no_key_is_reported_clearly(monkeypatch) -> None:
    from dataclasses import replace
    with pytest.raises(llm_mod.LLMNotConfigured, match="XAI_API_KEY"):
        llm_mod.make_llm(replace(load_config(), api_key=None))


def test_call_logs_and_retries_once(eng) -> None:
    fake = llm_mod.FakeLLM({"t": [{"x": "bad"}, {"x": 5}]})
    assert llm_mod.call(eng.conn, fake, purpose="t", system="s", user="u", schema_name="n", schema=SCHEMA) == {"x": 5}
    rows = [json.loads(r[0]) for r in eng.conn.execute("SELECT data_json FROM audit_log WHERE type='model_called'")]
    assert [r["ok"] for r in rows] == [False, True]
    assert "api_key" not in json.dumps(rows).lower()


# ---------- intake and planning ----------

GOAL = {"objective": "Chase late submittals and report schedule risk", "constraints": [{"kind": "scope", "text": "> 7 working days late", "value": 7}],
        "success_criteria": ["Late submittals chased"], "assumptions": [], "open_questions": [],
        "capabilities_missing": ["Phone the vendor"]}


def _step(type_, title, tool, inputs, deps=(), wait=None, tier=None):
    return {"type": type_, "title": title, "tool": tool, "inputs_json": json.dumps(inputs), "depends_on": list(deps),
            "reason": "because", "tier_suggestion": tier, "wait_condition": wait}


GOOD_PLAN = {"notes": "", "steps": [
    _step("query", "Find late submittals", "read_submittal_log", {"late_by_days_min": 7}),
    _step("analyze", "Rank by schedule impact", "compute_impact", {"entity_ids": ["SUB-26-05", "SUB-26-09"]}, [1]),
    _step("act", "Chase Kestrel about SUB-26-05 (round 1)", "send_email", {"to_vendor": "VEN-07", "about": "SUB-26-05", "round": 1}, [2]),
    _step("wait", "Wait for Kestrel (round 1)", None, {"round": 1}, [3],
          {"kind": "reply_from", "vendor_id": "VEN-07", "entity": "SUB-26-05", "days": None}),
    _step("report", "Report back", None, {}, [4]),
]}


def test_instruction_to_durable_job(eng) -> None:
    fake = llm_mod.FakeLLM({"intake": GOAL, "plan": GOOD_PLAN})
    job = agent.run_instruction(eng, fake, "Chase every submittal more than a week late and tell me what's at risk.")
    j = eng.job_dict(job)
    assert schemas.errors("Job", j) == [] and "capabilities_missing" not in j["goal"]
    steps = eng.steps_dicts(job)
    assert [s["tool"] for s in steps] == ["read_submittal_log", "compute_impact", "send_email", None, None]
    assert steps[2]["status"] == "waiting_approval" and steps[2]["tier"] == "T2"
    assert agent.capabilities_missing(eng.conn, job) == ["Phone the vendor"]
    # model calls made before the job existed are counted against it
    assert llm_mod.cost_summary(eng.conn, job)["model_calls"] == 2
    # the model never sets wait timings (D-18): the planner schema has no field for them
    assert "deadline_sim_date" not in json.dumps(agent.STEP_OUT)


def test_invented_id_goes_back_to_the_model_then_passes(eng) -> None:
    bad = {"notes": "", "steps": [_step("act", "Chase", "send_email", {"to_vendor": "VEN-99", "about": "SUB-26-05"}),
                                  _step("report", "Report", None, {}, [1])]}
    fake = llm_mod.FakeLLM({"intake": GOAL, "plan": [bad, GOOD_PLAN]})
    job = agent.run_instruction(eng, fake, "chase")
    assert len(eng.steps_dicts(job)) == 5
    second_plan_call = [c for c in fake.calls if c["purpose"] == "plan"][1]
    assert "VEN-99" in second_plan_call["user"] and "rejected by the checks" in second_plan_call["user"]


@pytest.mark.parametrize("bad_step,msg", [
    (_step("act", "x", "send_email", {"to_vendor": "VEN-07", "about": "SUB-99-99"}), "not an ID"),
    (_step("query", "x", "read_pos", {}, [3]), "earlier step"),
    (_step("query", "x", "read_pos", {}, wait={"kind": "reply_from", "vendor_id": None, "entity": None, "days": None}), "only wait steps"),
    (_step("wait", "x", None, {}), "needs wait_condition"),
    (_step("act", "x", None, {}), "need a tool"),
])
def test_plan_checks(eng, bad_step, msg) -> None:
    fake = llm_mod.FakeLLM({"intake": GOAL, "plan": [{"notes": "", "steps": [bad_step]}] * 2})
    with pytest.raises(agent.PlanError, match=msg):
        agent.run_instruction(eng, fake, "x")
    assert eng.conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 0   # nothing half-created


def test_unknown_tool_is_blocked_by_the_schema(eng) -> None:
    hacked = json.loads(json.dumps(GOOD_PLAN))
    hacked["steps"][0]["tool"] = "delete_database"
    fake = llm_mod.FakeLLM({"intake": GOAL, "plan": [hacked, GOOD_PLAN]})
    job = agent.run_instruction(eng, fake, "x")
    assert eng.steps_dicts(job)[0]["tool"] == "read_submittal_log"


# ---------- replanning ----------

def test_replan_cancels_and_adds(eng) -> None:
    job = agent.run_instruction(eng, llm_mod.FakeLLM({"intake": GOAL, "plan": GOOD_PLAN}), "chase")
    diff = {"reason": "Halcyon chillers slipped; ask about them too", "cancel": [{"seq": 5, "reason": "replace report"}],
            "add": [_step("act", "Ask Halcyon about PO-122 (round 1)", "send_email", {"to_vendor": "VEN-05", "about": "PO-122"}),
                    _step("report", "Report back", None, {}, [6])]}
    applied = agent.replan(eng, llm_mod.FakeLLM({"replan": diff}), job, "PO-122 delivery moved", "EVT-1")
    steps = {s["seq"]: s for s in eng.steps_dicts(job)}
    assert steps[5]["status"] == "cancelled" and steps[6]["tool"] == "send_email" and steps[7]["type"] == "report"
    assert eng.job_dict(job)["plan_version"] == 2 and applied["reason"].startswith("Halcyon")
    assert "jamie.ortiz" in eng.approvals_dicts(job)[-1]["draft"]["to"][0]   # out-of-office routing still applies


def test_replan_cannot_touch_finished_steps(eng) -> None:
    job = agent.run_instruction(eng, llm_mod.FakeLLM({"intake": GOAL, "plan": GOOD_PLAN}), "chase")
    bad = {"reason": "x", "cancel": [{"seq": 1, "reason": "redo"}], "add": []}
    with pytest.raises(agent.PlanError, match="already done"):
        agent.replan(eng, llm_mod.FakeLLM({"replan": [bad, bad]}), job, "x")
    assert agent.replan(eng, llm_mod.FakeLLM({"replan": {"reason": "fine", "cancel": [], "add": []}}), job, "x") is None


# ---------- report ----------

def _job_a(eng):
    from foreman.promises.extract import RecordedExtractor
    eng.extractor = RecordedExtractor(load_config().data_dir / "recorded" / "promise_extractions.json")
    eng.scan_mailbox()
    job = agent.run_instruction(eng, llm_mod.FakeLLM({"intake": GOAL, "plan": GOOD_PLAN}), "chase")
    eng.decide_approval(eng.approvals_dicts(job)[0]["approval_id"], "approve")
    return job


def test_report_without_model(eng) -> None:
    job = _job_a(eng)
    rep = build_report(eng, job)
    assert schemas.errors("Report", rep) == []
    texts = [l["text"] for l in rep["lines"]]
    assert any(t.startswith("Sent an email to dana.whitfield@kestrel.example.com") for t in texts)
    assert any("we will have the revised shop drawings to you by Friday" in t and "broken" in t for t in texts)
    risks = [t for t in texts if t.startswith("Schedule risk")]
    assert risks[0].startswith("Schedule risk #1: SUB-26-05 is on the critical path")
    below = risks[1:] + [t for t in texts if "more item(s) checked have plenty of float" in t]
    assert any("SUB-26-09" in t for t in below)                           # lighting ranks below switchgear
    assert any("Phone the vendor" in t for t in texts)                    # can't-do is reported, not hidden
    assert all(l["sources"] for l in rep["lines"] if l["category"] in ("done", "at_risk", "waiting", "info"))
    assert rep["cost"]["model_calls"] == 2 and rep["pending_approvals"] == []


def test_report_model_can_reword_but_not_add_facts(eng) -> None:
    job = _job_a(eng)

    def write(user):
        facts = json.loads(user)["facts"]
        return {"summary": "Switchgear is the big risk.",
                "lines": [{"fact_id": facts[0]["fact_id"], "text": "Reworded first fact."},
                          {"fact_id": "F999", "text": "Kestrel promised Monday (MSG-9999)."}]}

    rep = build_report(eng, job, llm_mod.FakeLLM({"write_report": write}))
    texts = [l["text"] for l in rep["lines"]]
    assert texts[0] == "Reworded first fact." and rep["summary"] == "Switchgear is the big risk."
    assert not any("MSG-9999" in t for t in texts)                        # invented fact dropped
    assert len(rep["lines"]) == len(build_report(eng, job)["lines"])     # nothing lost, nothing added


# ---------- model-backed promise extraction ----------

def test_model_extractor_output_still_goes_through_the_checks(eng) -> None:
    fake = llm_mod.FakeLLM({"extract_promises": {"candidates": [
        {"quote": "we will have the revised shop drawings to you by Friday", "promisor_hint": "Skyler", "promisee_hint": "Sam",
         "deliverable": "drawings", "due_text": "by Friday", "entity_hint": "SUB-26-05"},
        {"quote": "drawings guaranteed Monday", "promisor_hint": "Skyler", "promisee_hint": "Sam",     # hallucinated quote
         "deliverable": "drawings", "due_text": "Monday", "entity_hint": "SUB-26-05"}]}})
    found = ledger.process_message(eng.conn, "MSG-0004", ModelExtractor(fake, eng.conn), eng.today)
    assert [p["quote"] for p in found] == ["we will have the revised shop drawings to you by Friday"]
    assert eng.conn.execute("SELECT COUNT(*) FROM audit_log WHERE type='promise_rejected'").fetchone()[0] == 1
    assert "character for character" in fake.calls[0]["system"]
    assert CANDIDATES_OUT["properties"]["candidates"]["items"]["required"] == [
        "quote", "promisor_hint", "promisee_hint", "deliverable", "due_text", "entity_hint"]


def test_apply_plan_diff_refuses_finished_job(eng) -> None:
    job = eng.submit_job("x", [{"type": "query", "title": "read", "tool": "read_pos"}])
    assert eng.job_dict(job)["status"] == "done"
    with pytest.raises(EngineError, match="can't change"):
        eng.apply_plan_diff(job, cancel=[], add=[], reason="x", trigger={})
