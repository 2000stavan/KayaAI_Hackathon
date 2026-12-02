"""Foreman MCP server (stdio).

P1 SKELETON: all 12 tools from docs/04-FEATURES.md F-01 are exposed and return
schema-valid DUMMY JSON (marked "dummy": true). In P7 each handler is wired to the
real engine; the output shapes stay the same, so Amber-side callers don't change.

Run:  uv run foreman-mcp
"""

from __future__ import annotations

from typing import Any, Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from foreman import dummy, schemas

# Error convention: raise ToolError for anything the CALLER can fix (bad argument,
# unknown ID). Its message reaches the client. Any other exception is treated by the
# SDK as a server crash and its message is hidden.

INSTRUCTIONS = """\
Foreman is a durable construction agent for Project Alpha (a fictional data center).
Give it a job in plain English with submit_job; move simulated time with advance_clock;
review and approve irreversible actions with list_pending_approvals and decide_approval;
read results with get_report, get_promises, get_impact and get_audit_trail.
Every output item carries sources and a confidence score.
NOTE: this build is the P1 skeleton and returns DUMMY data (every response has "dummy": true).
"""

server = MCPServer(name="foreman", instructions=INSTRUCTIONS, version="0.1.0")

# Minimal in-memory state so the skeleton behaves plausibly across calls.
# Replaced by the SQLite store in P3.
_state: dict[str, Any] = {"next_job": 1, "sim_date": dummy.SIM_START, "jobs": {}}


def _out(name: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Mark as dummy and validate against the shared schema before returning."""
    payload = {**payload, "dummy": True}
    schemas.validate(f"Out_{name}", payload)
    return payload


def _job(job_id: str) -> dict[str, Any]:
    """Look up a job that was really submitted. Never invent one for an unknown ID."""
    job = _state["jobs"].get(job_id)
    if job is None:
        raise ToolError(f"Job {job_id} not found. Submit a job first with submit_job.")
    return job


@server.tool()
def submit_job(instruction: str, project_id: str = "ALPHA") -> dict[str, Any]:
    """Give Foreman a job in plain English. Returns the job, its structured goal and the initial plan."""
    job_id = f"JOB-{_state['next_job']:04d}"
    _state["next_job"] += 1
    job = dummy.job(job_id, instruction=instruction)
    job["project_id"] = project_id
    job["created_sim_date"] = _state["sim_date"]
    _state["jobs"][job_id] = job
    return _out("submit_job", {"job": job, "plan": dummy.steps(job_id)})


@server.tool()
def get_job_status(job_id: str) -> dict[str, Any]:
    """Current plan, step statuses, waits and pending approvals for a job."""
    job = _job(job_id)
    return _out("get_job_status", {
        "job": job,
        "steps": dummy.steps(job_id),
        "pending_approvals": [dummy.approval(job_id=job_id)],
        "sim_date": _state["sim_date"],
    })


@server.tool()
def list_pending_approvals(job_id: str | None = None) -> dict[str, Any]:
    """Irreversible actions waiting for a human decision (optionally for one job)."""
    if job_id is not None:
        _job(job_id)
    return _out("list_pending_approvals", {"approvals": [dummy.approval(job_id=job_id or "JOB-0001")]})


@server.tool()
def decide_approval(
    approval_id: str,
    decision: Literal["approve", "reject", "edit"],
    edited_payload: dict[str, Any] | None = None,
    note: str | None = None,
) -> dict[str, Any]:
    """Approve, reject, or edit-then-approve a pending irreversible action."""
    status = {"approve": "approved", "reject": "rejected", "edit": "edited_approved"}[decision]
    decided = {"by": "pm", "note": note, "edited_draft": edited_payload if decision == "edit" else None,
               "decided_sim_date": _state["sim_date"]}
    apr = dummy.approval(approval_id=approval_id, status=status, decision=decided)
    act_status = "rejected" if decision == "reject" else "confirmed"
    payload = edited_payload if decision == "edit" and edited_payload else None
    return _out("decide_approval", {"approval": apr, "action": dummy.action(status=act_status, payload=payload)})


@server.tool()
def get_report(job_id: str) -> dict[str, Any]:
    """Structured report for a job: lines with sources and confidence, actions, approvals, promises, flags, cost."""
    _job(job_id)
    rep = dummy.report(job_id)
    rep["as_of_sim_date"] = _state["sim_date"]
    return _out("get_report", {"report": rep})


@server.tool()
def get_promises(
    job_id: str | None = None,
    status: Literal["open", "kept", "at_risk", "broken", "superseded", "cancelled"] | None = None,
) -> dict[str, Any]:
    """Promises extracted from messages (Promise Ledger), each with its exact quote and source email."""
    items = [dummy.promise()]
    if status:
        items = [p for p in items if p["status"] == status]
    return _out("get_promises", {"promises": items})


@server.tool()
def get_impact(entity_id: str | None = None, promise_id: str | None = None) -> dict[str, Any]:
    """Schedule impact (critical path) of a slip: milestone delay range and the chain of activities."""
    return _out("get_impact", {"impact": dummy.impact(entity_id or "SUB-26-05")})


@server.tool()
def get_audit_trail(job_id: str, since_day: int | None = None, until_day: int | None = None) -> dict[str, Any]:
    """Every action, model call, specialist call, decision and event for a job, in order."""
    _job(job_id)
    return _out("get_audit_trail", {"entries": dummy.audit_entries(job_id)})


@server.tool()
def cancel_job(job_id: str) -> dict[str, Any]:
    """Cancel a job. Pending approvals are withdrawn; nothing already sent is undone."""
    job = {**_job(job_id), "status": "cancelled"}
    _state["jobs"][job_id] = job
    return _out("cancel_job", {"job": job})


@server.tool()
def advance_clock(days: int = 1) -> dict[str, Any]:
    """Move simulated time forward by N days and process what is due (events, promises, waits)."""
    if days < 1 or days > 60:
        raise ToolError("days must be between 1 and 60")
    result = dummy.advance(days, _state["sim_date"])
    _state["sim_date"] = result["sim_date_after"]
    return _out("advance_clock", result)


@server.tool()
def inject_event(event: dict[str, Any]) -> dict[str, Any]:
    """Feed an event into the simulation now (e.g. your own vendor reply as kind=inbound_email)."""
    event = {"sim_day": 0, **event}
    errs = schemas.errors("Event", event)
    if errs:
        return _out("inject_event", {"event_id": str(event.get("event_id", "")), "accepted": False,
                                     "summary": "Rejected: " + "; ".join(errs)})
    return _out("inject_event", {"event_id": event["event_id"], "accepted": True,
                                 "summary": f"{dummy.DUMMY_NOTE} Event accepted but not processed yet."})


@server.tool()
def get_world_state(what: Literal["submittals", "schedule", "mailbox", "pos", "vendors", "promises"]) -> dict[str, Any]:
    """Read-only view of the simulated project world."""
    return _out("get_world_state", {
        "what": what,
        "rows": dummy.WORLD_ROWS[what],
        "sources": [{"type": "file_row", "ref": f"{what} (dummy)", "label": "Placeholder until the P2 dataset"}],
    })


MCP_TOOL_NAMES = [
    "submit_job", "get_job_status", "list_pending_approvals", "decide_approval", "get_report",
    "get_promises", "get_impact", "get_audit_trail", "cancel_job", "advance_clock",
    "inject_event", "get_world_state",
]


def main() -> None:
    server.run("stdio")


if __name__ == "__main__":
    main()
