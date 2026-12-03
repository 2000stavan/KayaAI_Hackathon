"""Internal tool registry: the single list of tools the planner may use, with tiers.

This is the code version of docs/06-DATA-MODEL.md section 15 (decision D-17).
The tier policy (docs/05-ARCHITECTURE.md section 5) is derived from it.

These are Foreman's *internal* tools (what a plan step can call). The MCP tools
that Amber calls (submit_job, get_report, ...) live in foreman/mcp_server.py.
"""

from __future__ import annotations

from typing import Any

T0, T1, T2 = "T0", "T1", "T2"
TIER_ORDER = {T0: 0, T1: 1, T2: 2}


def _spec(name: str, tier: str, description: str, inputs: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "name": name,
        "description": description,
        "tier": tier,
        "input_schema": {"type": "object", "properties": inputs or {}},
        "output_schema": {"type": "object"},
    }


TOOL_REGISTRY: list[dict[str, Any]] = [
    # T0: read or compute
    _spec("read_mailbox", T0, "Search the project mailbox by vendor, entity or date range.",
          {"vendor_id": {"type": "string"}, "entity_id": {"type": "string"}, "since": {"type": "string"}}),
    _spec("read_submittal_log", T0, "Read submittal log rows, optionally filtered by submittal_id, status, or lateness "
          "(late_by_days_min = at least that many working days late; each row has working_days_late).",
          {"submittal_id": {"type": "string"}, "status": {"type": "string"}, "late_by_days_min": {"type": "integer"}}),
    _spec("read_schedule", T0, "Read schedule activities and links.", {"activity_id": {"type": "string"}}),
    _spec("read_pos", T0, "Read purchase orders and their lines.", {"po_id": {"type": "string"}}),
    _spec("read_vendors", T0, "Read vendor and contact directory entries.", {"vendor_id": {"type": "string"}}),
    _spec("read_spec_index", T0, "Read the specification section index.", {"spec_ref": {"type": "string"}}),
    _spec("list_promises", T0, "List tracked promises by status or entity.",
          {"status": {"type": "string"}, "entity_id": {"type": "string"}}),
    _spec("compute_impact", T0, "Run the critical-path Impact Graph for an entity or slip.",
          {"entity_id": {"type": "string"}, "slip_days": {"type": "object"}}),
    # Specialists (F-20): expert answers the conductor checks before using (foreman/specialists.py). Mocks.
    _spec("lead_time_specialist", T0, "Specialist (mock): typical lead-time range (P10/P50/P90 weeks after order) for the "
          "equipment on a PO, cross-checked against the vendor's quoted lead time.",
          {"po_id": {"type": "string"}, "equipment_type": {"type": "string"}}),
    _spec("spec_check_specialist", T0, "Specialist (mock): checks what a PO and its vendor quote offer against the spec "
          "section's requirements; anything missing or left open goes to a person.",
          {"po_id": {"type": "string"}, "spec_ref": {"type": "string"}}),
    # T1: reversible write
    _spec("update_log_field", T1, "Update one submittal log field; the old value is kept so it can be undone.",
          {"submittal_id": {"type": "string"}, "field": {"type": "string"}, "value": {}}),
    _spec("add_internal_note", T1, "Add an internal note to an entity.",
          {"entity_id": {"type": "string"}, "note": {"type": "string"}}),
    _spec("create_draft", T1, "Create an email draft (not sent).",
          {"to": {"type": "array"}, "subject": {"type": "string"}, "body": {"type": "string"}}),
    # T2: irreversible, always needs human approval
    _spec("send_email", T2, "Send an external email. Always requires approval.",
          {"to": {"type": "array"}, "subject": {"type": "string"}, "body": {"type": "string"}}),
    _spec("notify_external", T2, "Notify an owner, client or other external party. Always requires approval.",
          {"to": {"type": "array"}, "message": {"type": "string"}}),
    _spec("issue_po", T2, "Issue a purchase order (demo only). Always requires approval.",
          {"vendor_id": {"type": "string"}, "lines": {"type": "array"}}),
]

TOOLS_BY_NAME: dict[str, dict[str, Any]] = {t["name"]: t for t in TOOL_REGISTRY}


def policy_tier(tool_name: str) -> str:
    """Tier from the code policy. Unknown tools are treated as T2 (safest)."""
    tool = TOOLS_BY_NAME.get(tool_name)
    return tool["tier"] if tool else T2


def effective_tier(tool_name: str, model_suggested: str | None = None, confidence: float | None = None) -> str:
    """max(policy tier, model-suggested tier, confidence escalation). The model can raise, never lower."""
    tiers = [policy_tier(tool_name)]
    if model_suggested in TIER_ORDER:
        tiers.append(model_suggested)
    if confidence is not None and confidence < 0.5 and tiers[0] == T1:
        tiers.append(T2)
    return max(tiers, key=TIER_ORDER.__getitem__)
