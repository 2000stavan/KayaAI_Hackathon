"""P7.1 tests: the MCP server on the real engine. Every tool, end to end, with schema-valid output."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from typing import Any

import pytest
from mcp import Client, StdioServerParameters

from foreman import mcp_server, schemas
from foreman.mcp_server import MCP_TOOL_NAMES, server

PLAN = [
    {"type": "query", "title": "Find late submittals", "tool": "read_submittal_log", "inputs": {"late_by_days_min": 7}},
    {"type": "act", "title": "Chase Kestrel about SUB-26-05 (round 1)", "tool": "send_email",
     "inputs": {"to_vendor": "VEN-07", "about": "SUB-26-05", "round": 1}, "depends_on": [1]},
    {"type": "wait", "title": "Wait for Kestrel (round 1)", "inputs": {"round": 1}, "depends_on": [2],
     "wait": {"condition": {"kind": "reply_from", "vendor_id": "VEN-07", "entity": "SUB-26-05"}}},
    {"type": "report", "title": "Report back", "depends_on": [3]},
]
REPLY = {"event_id": "EVT-5001", "kind": "inbound_email", "data": {
    "message_id": "MSG-5001", "from": "skyler.grant@kestrel.example.com", "to": ["sam.rivera@alpha-gc.example.com"],
    "subject": "RE: SUB-26-05: follow-up", "body": "Sam, revised SUB-26-05 drawings go out Thursday."}}


@pytest.fixture(autouse=True)
def fresh_engine(tmp_path, monkeypatch):
    monkeypatch.setenv("FOREMAN_DB", str(tmp_path / "mcp.db"))
    monkeypatch.setenv("FOREMAN_EXTRACTOR", "recorded")
    monkeypatch.setenv("FOREMAN_RETRY_SCALE", "0")
    monkeypatch.delenv("XAI_API_KEY", raising=False)
    mcp_server.reset_engine()
    yield
    mcp_server.reset_engine()


def _data(r: Any) -> dict[str, Any]:
    assert not r.is_error, r.content[0].text
    return r.structured_content


def _err(r: Any) -> str:
    assert r.is_error
    return r.content[0].text


def run(coro):
    return asyncio.run(coro)


def test_full_job_through_mcp() -> None:
    async def go():
        async with Client(server) as c:
            assert {t.name for t in (await c.list_tools()).tools} == set(MCP_TOOL_NAMES)
            d = _data(await c.call_tool("submit_job", {"instruction": "Chase the late switchgear drawings.", "plan": PLAN}))
            job = d["job"]["job_id"]
            assert [s["status"] for s in d["plan"]] == ["done", "waiting_approval", "pending", "pending"]

            apr = _data(await c.call_tool("list_pending_approvals", {"job_id": job}))["approvals"]
            assert len(apr) == 1 and apr[0]["draft"]["to"] == ["dana.whitfield@kestrel.example.com"]
            dec = _data(await c.call_tool("decide_approval", {"approval_id": apr[0]["approval_id"], "decision": "approve"}))
            assert dec["action"]["status"] == "confirmed" and dec["action"]["external_ref"].startswith("MSG-9")

            adv = _data(await c.call_tool("advance_clock", {"days": 1}))
            assert adv["sim_date_after"] == "2027-01-12"
            inj = _data(await c.call_tool("inject_event", {"event": REPLY}))
            assert inj["accepted"] is True
            again = _data(await c.call_tool("inject_event", {"event": REPLY}))
            assert again["accepted"] is False and "already received" in again["summary"]

            st = _data(await c.call_tool("get_job_status", {"job_id": job}))
            assert st["job"]["status"] == "done"

            rep = _data(await c.call_tool("get_report", {"job_id": job}))["report"]
            assert schemas.errors("Report", rep) == []
            assert any("SUB-26-05" in l["text"] and "critical path" in l["text"] for l in rep["lines"])

            proms = _data(await c.call_tool("get_promises", {"job_id": job}))["promises"]
            broken = [p for p in proms if p["status"] == "broken" and p["entity"]["id"] == "SUB-26-05"]
            assert len(broken) == 1 and broken[0]["quote"] == "we will have the revised shop drawings to you by Friday"
            assert {p["entity"]["id"] for p in proms} >= {"SUB-26-05", "SUB-26-09"}   # the job read all late submittals
            imp = _data(await c.call_tool("get_impact", {"promise_id": broken[0]["promise_id"]}))
            assert imp["impact"]["trigger"] == {"type": "promise", "ref": broken[0]["promise_id"]}

            trail = _data(await c.call_tool("get_audit_trail", {"job_id": job, "until_day": 0}))["entries"]
            assert trail and all(e["sim_date"] <= "2027-01-11" for e in trail)
            assert any(e["type"] == "action_confirmed" for e in trail)

            for what in ("submittals", "schedule", "mailbox", "pos", "vendors", "promises", "specialists"):
                ws = _data(await c.call_tool("get_world_state", {"what": what}))
                assert ws["rows"], what
                assert 0 <= ws["confidence"]["score"] <= 1 and ws["confidence"]["basis"], what   # D-25
                if what != "promises":
                    assert ws["confidence"]["score"] == 1.0, what
            sp = _data(await c.call_tool("get_world_state", {"what": "specialists"}))
            assert {r["name"] for r in sp["rows"]} == {"lead_time_specialist", "spec_check_specialist"}
            assert all(r["mock"] and r["takes_in"] and r["returns"] for r in sp["rows"])

            cancelled = _data(await c.call_tool("cancel_job", {"job_id": job}))
            assert cancelled["job"]["status"] == "cancelled"
    run(go())


def test_errors_reach_the_caller() -> None:
    async def go():
        async with Client(server) as c:
            assert "No model is configured" in _err(await c.call_tool("submit_job", {"instruction": "Chase everything."}))
            assert "not found" in _err(await c.call_tool("get_job_status", {"job_id": "JOB-0099"}))
            assert "not in the tool registry" in _err(await c.call_tool(
                "submit_job", {"instruction": "x", "plan": [{"type": "act", "title": "x", "tool": "delete_everything"}]}))
            assert "not on the schedule graph" in _err(await c.call_tool("get_impact", {"entity_id": "SUB-99-99"}))
            assert "Approval APR-0999 not found" in _err(await c.call_tool(
                "decide_approval", {"approval_id": "APR-0999", "decision": "approve"}))
            assert "between 1 and 60" in _err(await c.call_tool("advance_clock", {"days": 0}))
            bad = _data(await c.call_tool("inject_event", {"event": {"kind": "nonsense"}}))
            assert bad["accepted"] is False
    run(go())


def test_restart_keeps_jobs(tmp_path) -> None:
    async def first():
        async with Client(server) as c:
            return _data(await c.call_tool("submit_job", {"instruction": "chase", "plan": PLAN}))["job"]["job_id"]
    job = run(first())
    mcp_server.reset_engine()          # like Claude Desktop restarting the server

    async def second():
        async with Client(server) as c:
            st = _data(await c.call_tool("get_job_status", {"job_id": job}))
            assert st["steps"][1]["status"] == "waiting_approval"
            assert len(st["pending_approvals"]) == 1
    run(second())


def test_stdio_server_on_real_engine(tmp_path) -> None:
    env = {**os.environ, "FOREMAN_DB": str(tmp_path / "stdio.db"), "FOREMAN_EXTRACTOR": "recorded"}
    env.pop("XAI_API_KEY", None)
    params = StdioServerParameters(command=sys.executable, args=["-m", "foreman.mcp_server"], env=env)

    async def go():
        async with Client(params) as c:
            assert len((await c.list_tools()).tools) == 12
            d = _data(await c.call_tool("submit_job", {"instruction": "chase", "plan": PLAN}))
            assert d["job"]["job_id"] == "JOB-0001"
            assert "dummy" not in json.dumps(d)
    run(go())
