"""P0/P1 tests: shared schemas (checked with sample payloads) and the internal tool registry.
The MCP server itself is tested against the real engine in test_mcp.py."""

from __future__ import annotations

from typing import Any

import pytest

from foreman import dummy, schemas
from foreman.tools import TOOL_REGISTRY, effective_tier, policy_tier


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
def test_sample_payloads_match_schema(name: str, obj: dict[str, Any]) -> None:
    assert schemas.errors(name, obj) == []


def test_schema_rejects_bad_promise() -> None:
    bad = dummy.promise()
    del bad["quote"]
    bad["confidence"]["score"] = 1.5
    errs = schemas.errors("Promise", bad)
    assert any("quote" in e for e in errs) and any("score" in e for e in errs)


def test_schema_rejects_old_flag_shape() -> None:
    assert schemas.errors("Flag", {"reason": "citation_blocked", "detail": "x"})  # old 05 shape (D-15)


EXPECTED_TIERS = {
    "T0": {"read_mailbox", "read_submittal_log", "read_schedule", "read_pos", "read_vendors",
           "read_spec_index", "list_promises", "compute_impact", "lead_time_specialist", "spec_check_specialist"},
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
