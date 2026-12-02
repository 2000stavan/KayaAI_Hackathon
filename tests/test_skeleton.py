"""P0/P1 tests: schemas, dummy payloads, tool registry and the MCP skeleton."""

from __future__ import annotations

import asyncio
import json
import sys
from typing import Any

import pytest
from mcp import Client

from foreman import dummy, schemas
from foreman.mcp_server import MCP_TOOL_NAMES, server
from foreman.tools import TOOL_REGISTRY, effective_tier, policy_tier

# ---------- schemas and dummy payloads ----------

@pytest.mark.parametrize("name,obj", [
    ("Job", dummy.job()),
    ("Approval", dummy.approval()),
    ("Action", dummy.action()),
    ("Promise", dummy.promise()),
    ("ImpactResult", dummy.impact()),
    ("Report", dummy.report()),
    *[("Step", s) for s in dummy.steps()],
    *[("AuditEntry", a) for a in dummy.audit_entries()],
])
def test_dummy_payloads_match_schema(name: str, obj: dict[str, Any]) -> None:
    assert schemas.errors(name, obj) == []


def test_schema_rejects_bad_promise() -> None:
    bad = dummy.promise()
    del bad["quote"]
    bad["confidence"]["score"] = 1.5
    errs = schemas.errors("Promise", bad)
    assert any("quote" in e for e in errs) and any("score" in e for e in errs)


def test_schema_rejects_unknown_flag_shape() -> None:
    assert schemas.errors("Flag", {"reason": "citation_blocked", "detail": "x"})  # old 05 shape (D-15)


# ---------- tool registry (D-17) ----------

EXPECTED_TIERS = {
    "T0": {"read_mailbox", "read_submittal_log", "read_schedule", "read_pos", "read_vendors",
           "read_spec_index", "list_promises", "compute_impact", "lead_time_specialist"},
    "T1": {"update_log_field", "add_internal_note", "create_draft"},
    "T2": {"send_email", "notify_external", "issue_po"},
}


def test_registry_matches_docs() -> None:
    for t in TOOL_REGISTRY:
        assert schemas.errors("ToolSpec", t) == []
    got = {tier: {t["name"] for t in TOOL_REGISTRY if t["tier"] == tier} for tier in EXPECTED_TIERS}
    assert got == EXPECTED_TIERS


def test_model_can_raise_but_never_lower_tier() -> None:
    assert effective_tier("send_email", model_suggested="T1") == "T2"
    assert effective_tier("update_log_field", model_suggested="T2") == "T2"
    assert effective_tier("update_log_field", confidence=0.4) == "T2"
    assert effective_tier("update_log_field", confidence=0.6) == "T1"
    assert policy_tier("unknown_tool") == "T2"


# ---------- MCP server (in-process) ----------

JOB = "<job_id from submit_job>"  # placeholder, filled in at run time

CALLS: dict[str, dict[str, Any]] = {
    "submit_job": {"instruction": "Chase every submittal more than a week late."},
    "get_job_status": {"job_id": JOB},
    "list_pending_approvals": {},
    "decide_approval": {"approval_id": "APR-0001", "decision": "approve"},
    "get_report": {"job_id": JOB},
    "get_promises": {},
    "get_impact": {"entity_id": "SUB-26-05"},
    "get_audit_trail": {"job_id": JOB},
    "cancel_job": {"job_id": JOB},
    "advance_clock": {"days": 3},
    "inject_event": {"event": {"event_id": "EVT-9001", "kind": "inbound_email",
                               "data": {"message_id": "MSG-9001", "body": "we'll send it early next week"}}},
    "get_world_state": {"what": "submittals"},
}


def _payload(result: Any) -> dict[str, Any]:
    structured = getattr(result, "structured_content", None) or getattr(result, "structuredContent", None)
    if structured is not None:
        return structured
    return json.loads(result.content[0].text)


def test_mcp_lists_all_tools_and_each_returns_valid_json() -> None:
    assert set(CALLS) == set(MCP_TOOL_NAMES)

    async def run() -> None:
        async with Client(server) as client:
            tools = await client.list_tools()
            assert {t.name for t in tools.tools} == set(MCP_TOOL_NAMES)
            job_id = None
            for name, args in CALLS.items():
                args = {k: (job_id if v == JOB else v) for k, v in args.items()}
                result = await client.call_tool(name, args)
                is_error = getattr(result, "is_error", None) or getattr(result, "isError", False)
                assert not is_error, f"{name} errored: {result}"
                data = _payload(result)
                assert data.get("dummy") is True
                assert schemas.errors(f"Out_{name}", data) == [], name
                if name == "submit_job":
                    job_id = data["job"]["job_id"]

    asyncio.run(run())


def _error_text(result: Any) -> str:
    assert getattr(result, "is_error", None) or getattr(result, "isError", False), "expected an error result"
    return result.content[0].text


def test_caller_errors_reach_the_client() -> None:
    async def run() -> None:
        async with Client(server) as client:
            text = _error_text(await client.call_tool("advance_clock", {"days": 0}))
            assert "days must be between 1 and 60" in text

    asyncio.run(run())


@pytest.mark.parametrize("tool", ["get_job_status", "get_report", "get_audit_trail", "cancel_job", "list_pending_approvals"])
@pytest.mark.parametrize("job_id", ["JOB-0099", "abc"])
def test_unknown_job_is_an_error_not_an_invented_job(tool: str, job_id: str) -> None:
    async def run() -> None:
        async with Client(server) as client:
            text = _error_text(await client.call_tool(tool, {"job_id": job_id}))
            assert f"Job {job_id} not found" in text

    asyncio.run(run())


def test_inject_event_rejects_invalid_event() -> None:
    async def run() -> None:
        async with Client(server) as client:
            data = _payload(await client.call_tool("inject_event", {"event": {"kind": "nonsense"}}))
            assert data["accepted"] is False

    asyncio.run(run())


def test_stdio_server_starts() -> None:
    """Launch the real stdio entry point as a subprocess, as Claude Desktop would."""
    from mcp import StdioServerParameters

    params = StdioServerParameters(command=sys.executable, args=["-m", "foreman.mcp_server"])

    async def run() -> None:
        async with Client(params) as client:
            tools = await client.list_tools()
            assert len(tools.tools) == 12

    asyncio.run(run())
