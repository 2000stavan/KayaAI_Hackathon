"""Schema-valid DUMMY payloads for the P1 MCP skeleton.

Every MCP response built from here carries "dummy": true, so nothing placeholder is
ever mistaken for a real result. IDs follow the Project Alpha conventions in
docs/07-MOCK-DATA.md, but the dataset itself is built in P2. Replaced by real
engine calls in P7 (output shapes stay the same).
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

SIM_START = "2027-01-11"
NOW = "2026-12-02T12:00:00Z"
DUMMY_NOTE = "DUMMY DATA (P1 skeleton): not a real result."


def _conf(score: float, basis: list[tuple[str, str, float]]) -> dict[str, Any]:
    band = "high" if score >= 0.8 else "medium" if score >= 0.5 else "low"
    return {
        "score": round(score, 2),
        "band": band,
        "needs_human": score < 0.5,
        "basis": [{"check": c, "result": r, "factor": f} for c, r, f in basis],
    }


def _src_email(msg: str, quote: str | None = None) -> dict[str, Any]:
    s: dict[str, Any] = {"type": "email", "ref": msg, "label": f"Email {msg} (dummy)"}
    if quote:
        s["locator"] = {"quote": quote}
    return s


def job(job_id: str = "JOB-0001", instruction: str | None = None, status: str = "active") -> dict[str, Any]:
    return {
        "job_id": job_id,
        "project_id": "ALPHA",
        "instruction": instruction
        or "Chase every submittal more than a week late, update the log as vendors reply, "
        "and tell me which ones put the schedule at risk.",
        "status": status,
        "goal": {
            "objective": f"{DUMMY_NOTE} Chase late submittals, keep the log current, report schedule risk.",
            "constraints": [{"kind": "scope", "text": "Submittals more than 7 days late", "value": 7}],
            "success_criteria": ["Every late submittal chased", "Log updated from replies", "At-risk items ranked"],
            "assumptions": [],
            "open_questions": [],
        },
        "created_sim_date": SIM_START,
        "created_at": NOW,
        "plan_version": 1,
    }


def steps(job_id: str = "JOB-0001") -> list[dict[str, Any]]:
    n = job_id.split("-")[1]
    sid = lambda i: f"STEP-{n}-{i:02d}"  # noqa: E731
    base = lambda i, typ, title, tool, tier, status, deps, inputs, reason: {  # noqa: E731
        "step_id": sid(i), "job_id": job_id, "seq": i, "type": typ, "title": title, "tool": tool,
        "inputs": inputs, "depends_on": deps, "tier": tier, "status": status, "result": None,
        "reason": reason, "sources": [], "confidence": _conf(1.0, []), "attempts": 0, "added_in_plan_version": 1,
    }
    s1 = base(1, "query", "Find submittals more than 7 days late", "read_submittal_log", "T0", "done", [],
              {"late_by_days_min": 7}, f"{DUMMY_NOTE} Needed to know what to chase.")
    s1["sources"] = [{"type": "file_row", "ref": "submittals.csv", "locator": {"row_id": "SUB-26-05"}, "label": "Submittal log (dummy)"}]
    s2 = base(2, "analyze", "Rank late submittals by schedule impact", "compute_impact", "T0", "done", [sid(1)],
              {"entity_id": "SUB-26-05"}, "Chase the items that hurt the critical path first.")
    s3 = base(3, "act", "Chase Kestrel Switchgear (fictional) about SUB-26-05, round 1", "send_email", "T2",
              "waiting_approval", [sid(2)], {"to_vendor": "VEN-07", "about": "SUB-26-05", "round": 1},
              "SUB-26-05 is late and drives A-2140 (critical).")
    s4 = base(4, "wait", "Wait for Kestrel reply about SUB-26-05", None, "T0", "pending", [sid(3)],
              {"vendor_id": "VEN-07", "entity": "SUB-26-05"}, "Give the vendor 3 days before chasing again.")
    s4["wait"] = {
        "condition": {"kind": "reply_from", "vendor_id": "VEN-07", "entity": "SUB-26-05"},
        "deadline_sim_date": "2027-01-14",
        "on_timeout": {"action": "follow_up", "next_round": 2, "escalate_after_round": 2},
    }
    s5 = base(5, "report", "Report at-risk submittals", None, "T0", "pending", [sid(4)], {}, "Final report to the PM.")
    return [s1, s2, s3, s4, s5]


def approval(approval_id: str = "APR-0001", job_id: str = "JOB-0001", status: str = "pending",
             decision: dict[str, Any] | None = None) -> dict[str, Any]:
    n = job_id.split("-")[1]
    return {
        "approval_id": approval_id,
        "job_id": job_id,
        "step_id": f"STEP-{n}-03",
        "action_id": "ACT-0001",
        "summary": "Send chase email to Kestrel Switchgear (fictional) about SUB-26-05",
        "draft": {
            "to": ["contact@kestrel.example.com"],
            "subject": "SUB-26-05 switchgear shop drawings: overdue",
            "body": f"[{DUMMY_NOTE}] Hello, the shop drawings for SUB-26-05 were due on 2027-01-04. "
            "Please confirm when we will receive them.",
        },
        "reason": "SUB-26-05 is 7+ days late and on the critical path to MS-ENERGIZE.",
        "sources": [{"type": "submittal", "ref": "SUB-26-05", "label": "Submittal log (dummy)"}],
        "confidence": _conf(0.9, [("entity_exists", "pass", 1.0), ("recipient_known", "pass", 0.9)]),
        "status": status,
        "decision": decision,
    }


def action(status: str = "awaiting_approval", payload: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "action_id": "ACT-0001",
        "action_key": "9f2c1a7be03d4411",
        "job_id": "JOB-0001",
        "step_id": "STEP-0001-03",
        "action_type": "send_email",
        "tier": "T2",
        "payload": payload or approval()["draft"],
        "status": status,
        "approval_id": "APR-0001",
        "external_ref": None,
        "before": None,
        "after": None,
    }


def promise() -> dict[str, Any]:
    quote = "we will have the revised shop drawings to you by Friday"
    return {
        "promise_id": "PRM-0001",
        "source_message_id": "MSG-0042",
        "quote": quote,
        "promisor": {"kind": "vendor", "id": "VEN-07", "name": "Kestrel Switchgear (fictional)"},
        "promisee": {"kind": "us", "id": "PM", "name": "Project Alpha PM"},
        "deliverable": "Revised shop drawings for 480 V switchgear",
        "entity": {"type": "submittal", "id": "SUB-26-05"},
        "due_text": "by Friday",
        "due": {"earliest": "2027-01-15", "latest": "2027-01-15", "soft": False},
        "status": "open",
        "supersedes": None,
        "superseded_by": None,
        "status_history": [{"status": "open", "sim_date": "2027-01-12", "reason": f"extracted ({DUMMY_NOTE})"}],
        "sources": [_src_email("MSG-0042", quote)],
        "confidence": _conf(1.0, [("quote_verbatim", "pass", 1.0), ("due_date", "exact", 1.0),
                                  ("entity_link", "explicit_id", 1.0), ("promisor", "known_contact", 1.0)]),
    }


def impact(entity_id: str = "SUB-26-05") -> dict[str, Any]:
    return {
        "impact_id": "IMP-0001",
        "trigger": {"type": "promise", "ref": "PRM-0001"},
        "slip_input_days": {"min": 3, "likely": 5, "max": 7},
        "milestone": "MS-ENERGIZE",
        "milestone_delay_days": {"min": 0, "likely": 2, "max": 4},
        "float_before_days": 3,
        "chain": [
            {"node": entity_id, "kind": "submittal"},
            {"node": "FAB-PO-118", "kind": "fabrication"},
            {"node": "DEL-PO-118", "kind": "delivery"},
            {"node": "A-2140", "kind": "activity", "name": "Install 480 V switchgear"},
            {"node": "MS-ENERGIZE", "kind": "milestone"},
        ],
        "on_critical_path": True,
        "rank": 1,
        "sources": [{
            "type": "computation", "ref": "cpm", "label": f"Critical path calculation ({DUMMY_NOTE})",
            "locator": {"inputs": [
                {"type": "submittal", "ref": entity_id},
                {"type": "po", "ref": "PO-118"},
                {"type": "activity", "ref": "A-2140"},
            ]},
        }],
        "confidence": _conf(0.85, [("chain_complete", "pass", 1.0), ("slip_input", "soft_promise", 0.85)]),
    }


def report(job_id: str = "JOB-0001") -> dict[str, Any]:
    imp = impact()
    return {
        "job_id": job_id,
        "as_of_sim_date": SIM_START,
        "status": "interim",
        "summary": f"{DUMMY_NOTE} 1 late submittal puts energization at risk; 1 chase awaits approval.",
        "lines": [
            {"text": "SUB-26-05 (Kestrel Switchgear, fictional) puts energization at risk by 0-4 days (likely 2).",
             "category": "at_risk", "sources": imp["sources"], "confidence": imp["confidence"]},
            {"text": "Chase email to Kestrel is waiting for your approval (APR-0001).",
             "category": "needs_human", "sources": [{"type": "submittal", "ref": "SUB-26-05"}],
             "confidence": _conf(0.9, [("entity_exists", "pass", 1.0), ("recipient_known", "pass", 0.9)])},
        ],
        "actions_taken": [],
        "pending_approvals": ["APR-0001"],
        "open_promises": ["PRM-0001"],
        "flags": [],
        "cost": {"model_calls": 0, "input_tokens": 0, "output_tokens": 0, "usd": 0.0, "wall_seconds": 0.0},
    }


def audit_entries(job_id: str = "JOB-0001") -> list[dict[str, Any]]:
    rows = [
        ("job_submitted", None, "PM submitted Job A: chase late submittals."),
        ("plan_created", None, "Planned 5 steps: find late submittals, rank by impact, chase, wait, report."),
        ("step_finished", "STEP-0001-01", "Found 1 submittal more than 7 days late (SUB-26-05)."),
        ("impact_computed", "STEP-0001-02", "SUB-26-05 uses all 3 days of float on the energization path."),
        ("approval_requested", "STEP-0001-03", "Chase email to Kestrel needs PM approval (external email, T2)."),
    ]
    return [
        {"audit_id": f"AUD-{i:06d}", "job_id": job_id, "step_id": step, "sim_date": SIM_START,
         "wall_time": NOW, "type": typ, "summary": f"{summary} [dummy]", "data": {}}
        for i, (typ, step, summary) in enumerate(rows, start=1)
    ]


def advance(days: int, sim_date: str = SIM_START) -> dict[str, Any]:
    after = (date.fromisoformat(sim_date) + timedelta(days=days)).isoformat()
    return {
        "sim_date_before": sim_date,
        "sim_date_after": after,
        "processed": {"events": 0, "promises_checked": 1, "steps_run": 0},
        "summary": f"{DUMMY_NOTE} Clock moved {days} day(s); no real processing yet.",
    }


WORLD_ROWS: dict[str, list[dict[str, Any]]] = {
    "submittals": [{"submittal_id": "SUB-26-05", "description": "480 V switchgear shop drawings",
                    "vendor_id": "VEN-07", "required_by_sim_date": "2027-01-04", "status": "not_submitted"}],
    "schedule": [{"activity_id": "A-2140", "name": "Install 480 V switchgear", "duration_wd": 10}],
    "mailbox": [{"message_id": "MSG-0042", "from": "contact@kestrel.example.com",
                 "subject": "RE: SUB-26-05", "body": "Hi, we will have the revised shop drawings to you by Friday."}],
    "pos": [{"po_id": "PO-118", "vendor_id": "VEN-07", "description": "480 V switchgear", "lead_time_weeks_quoted": 32}],
    "vendors": [{"vendor_id": "VEN-07", "name": "Kestrel Switchgear (fictional)", "trade": "electrical"}],
    "promises": [],
}
