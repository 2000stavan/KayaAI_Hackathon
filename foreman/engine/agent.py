"""Agent layer (P4.2-P4.5, P4.7): instruction -> goal -> plan, and replanning on events.

The model PROPOSES (goal, steps, plan diffs). The code DECIDES: every step is checked against the
tool registry, every ID in its inputs must exist in the database, tiers come from code policy,
and wait timings come from FOLLOW_UP_POLICY (D-18). A plan that fails the checks goes back to the
model once with the errors; after that the job is refused rather than guessed.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from foreman import tools
from foreman.engine import llm as llm_mod
from foreman.engine.context import known_emails, known_ids, snapshot, tool_menu
from foreman.engine.executor import Engine, EngineError
from foreman.store.db import state_get, state_set

TOOL_NAMES = [t["name"] for t in tools.TOOL_REGISTRY]
ID_INPUT_KEYS = ("to_vendor", "vendor_id", "about", "submittal_id", "entity_id", "po_id", "activity_id", "spec_ref")


class PlanError(EngineError):
    """The model couldn't produce a plan that passes the checks."""


# ------------------------------------------------------------------ output schemas (strict, all fields required)

GOAL_OUT = {
    "type": "object", "additionalProperties": False,
    "required": ["objective", "constraints", "success_criteria", "assumptions", "open_questions", "capabilities_missing"],
    "properties": {
        "objective": {"type": "string"},
        "constraints": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["kind", "text", "value"],
            "properties": {"kind": {"enum": ["deadline", "budget", "scope", "other"]}, "text": {"type": "string"},
                           "value": {"type": ["string", "number", "null"]}}}},
        "success_criteria": {"type": "array", "items": {"type": "string"}},
        "assumptions": {"type": "array", "items": {"type": "string"}},
        "open_questions": {"type": "array", "items": {"type": "string"}},
        "capabilities_missing": {"type": "array", "items": {"type": "string"}},
    },
}

STEP_OUT = {
    "type": "object", "additionalProperties": False,
    "required": ["type", "title", "tool", "inputs_json", "depends_on", "reason", "tier_suggestion", "wait_condition"],
    "properties": {
        "type": {"enum": ["query", "act", "wait", "analyze", "report"]},
        "title": {"type": "string"},
        "tool": {"enum": TOOL_NAMES + [None]},
        "inputs_json": {"type": "string", "description": "JSON object with the tool's inputs, e.g. {\"to_vendor\":\"VEN-07\"}"},
        "depends_on": {"type": "array", "items": {"type": "integer"}},
        "reason": {"type": "string"},
        "tier_suggestion": {"enum": ["T0", "T1", "T2", None]},
        "wait_condition": {"anyOf": [{"type": "null"}, {
            "type": "object", "additionalProperties": False, "required": ["kind", "vendor_id", "entity", "days"],
            "properties": {"kind": {"enum": ["reply_from", "document_received", "days_elapsed"]},
                           "vendor_id": {"type": ["string", "null"]}, "entity": {"type": ["string", "null"]},
                           "days": {"type": ["integer", "null"]}}}]},
    },
}

PLAN_OUT = {"type": "object", "additionalProperties": False, "required": ["steps", "notes"],
            "properties": {"steps": {"type": "array", "items": STEP_OUT}, "notes": {"type": "string"}}}

REPLAN_OUT = {
    "type": "object", "additionalProperties": False, "required": ["reason", "cancel", "add"],
    "properties": {
        "reason": {"type": "string"},
        "cancel": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["seq", "reason"],
                                              "properties": {"seq": {"type": "integer"}, "reason": {"type": "string"}}}},
        "add": {"type": "array", "items": STEP_OUT},
    },
}

# ------------------------------------------------------------------ prompts

SYSTEM_BASE = (
    "You are Foreman, a careful construction project engineer agent working on Project Alpha, a fictional "
    "data center. You only use facts from the project snapshot and tool list you are given. Never invent "
    "vendors, people, IDs, dates, model numbers or documents. If information is missing, say so instead of guessing."
)

INTAKE_SYSTEM = SYSTEM_BASE + (
    "\n\nTask: turn the project manager's instruction into a structured goal, the way an experienced project "
    "engineer would read it. Make sensible working assumptions and list them in assumptions (for example 'more "
    "than a week late' = more than 5 working days past the required date). Only put something in open_questions "
    "if the job can't be done properly without the answer (for example a budget figure for an order); at most 2. "
    "In capabilities_missing list only parts the INSTRUCTION actually asks for that no listed tool can do (for "
    "example 'book a crane'); don't list things the job doesn't need. Usually it is empty."
)

PLAN_RULES = """
Rules for the plan:
- Use ONLY the tools listed. Each step's inputs_json is a JSON object using that tool's input names.
- Reference ONLY IDs that appear in the snapshot (VEN-.., SUB-..-.., PO-..., A-...., MS-..., MSG-....).
- To email a vendor: tool send_email, inputs {"to_vendor": "<VEN id>", "about": "<SUB or PO id>", "round": 1}.
  The system writes the text and routes it to the right contact. Every send waits for the PM's approval automatically.
  That standard text is a CHASE for a late submittal (or a delivery-date check for a PO). For any other purpose
  (coordination, a question, an activity) write "subject" and "body" yourself, using only facts in the snapshot.
- After each chase add a wait step: type "wait", tool null, inputs_json "{\\"round\\": 1}", depends_on the chase,
  wait_condition {"kind": "reply_from", "vendor_id": "<VEN id>", "entity": "<same id>", "days": null}.
  Do NOT choose how long to wait or when to chase again: a fixed company policy decides that.
- To tell people about a schedule impact (e.g. our site superintendent, the MEP coordinator, an affected
  subcontractor): tool notify_external, inputs {"to": ["<email from people>"], "about": "<PO, SUB or activity id>"}.
  The system writes the message at send time from the computed impact, so leave subject and body out. Use only
  emails listed under people. It also waits for the PM's approval. Notify only people the impact really affects.
- To draft (not send) a note or status update: create_draft with {"to": [...], "subject": "...", "body": "..."};
  write the body only from facts in the snapshot.
- To judge schedule risk use compute_impact with {"entity_ids": [...]}. The schedule already includes every date
  in the snapshot (e.g. a PO's new promised_delivery), so do NOT add slip_days for a change that has already been
  recorded; that would count it twice. Use slip_days only for "what if it slips N more days" questions.
- To see commitments use list_promises; to read records use the read_* tools.
- When a step needs expertise we don't have, hand it to a specialist: lead_time_specialist {"po_id": "<PO id>"} for
  whether a quoted lead time is believable, spec_check_specialist {"po_id": "<PO id>"} to check an offer against the
  spec. The system checks each answer and shows any disagreement to the PM; do not decide it yourself.
- update_log_field may only change status, submitted_sim_date or required_by_sim_date.
- depends_on lists earlier step numbers (1-based). Steps run in order once their dependencies are done.
- Finish with exactly one step of type "report" (tool null) that depends on the steps it summarises.
- Keep it short: 12 steps at most. Leave out anything the tools can't do; it is reported separately.
- wait_condition must be null for every step that isn't a wait. tier_suggestion may be null.
"""

PLAN_SYSTEM = SYSTEM_BASE + "\n\nTask: plan the job as a list of steps.\n" + PLAN_RULES

REPLAN_SYSTEM = SYSTEM_BASE + (
    "\n\nTask: something changed while a job was running. Decide whether the plan needs to change. You may cancel "
    "steps that are not finished (by their seq number) and add new steps. New steps are numbered after the last "
    "existing step, in the order you list them; depends_on may reference existing or new step numbers. If nothing "
    "needs to change, return empty cancel and add lists.\n" + PLAN_RULES
)


def _user(**parts: Any) -> str:
    return "\n\n".join(f"## {k}\n{v if isinstance(v, str) else json.dumps(v, indent=1, default=str)}" for k, v in parts.items())


# ------------------------------------------------------------------ checking model steps

def _check_ids(value: Any, ids: set[str], path: str, errs: list[str]) -> None:
    if isinstance(value, str):
        if value not in ids:
            errs.append(f"{path}: '{value}' is not an ID in the project")
    elif isinstance(value, list):
        for i, v in enumerate(value):
            _check_ids(v, ids, f"{path}[{i}]", errs)


def to_engine_steps(raw_steps: list[dict[str, Any]], ids: set[str], first_seq: int = 1,
                    existing: dict[int, str] | None = None,
                    emails: set[str] | None = None) -> tuple[list[dict[str, Any]], list[str]]:
    """Convert model steps to engine plan specs. Returns (specs, errors)."""
    specs, errs = [], []
    existing = existing or {}
    for i, s in enumerate(raw_steps):
        seq, where = first_seq + i, f"step {first_seq + i}"
        try:
            inputs = json.loads(s["inputs_json"] or "{}")
        except json.JSONDecodeError:
            errs.append(f"{where}: inputs_json is not valid JSON")
            continue
        if not isinstance(inputs, dict):
            errs.append(f"{where}: inputs_json must be a JSON object")
            continue
        for k in ("entity_ids",) + ID_INPUT_KEYS:
            if k in inputs and inputs[k] is not None:
                _check_ids(inputs[k], ids, f"{where} inputs.{k}", errs)
        for k in ("to", "cc"):   # people may only be addressed by an email that is in the contact list
            if k in inputs and inputs[k] is not None:
                addrs = inputs[k] if isinstance(inputs[k], list) else [inputs[k]]
                for a in addrs:
                    if emails is not None and a not in emails:
                        errs.append(f"{where} inputs.{k}: '{a}' is not a known contact email")
        for d in s["depends_on"]:
            if not (1 <= d < seq):
                errs.append(f"{where}: depends_on {d} must be an earlier step number")
        typ, tool = s["type"], s["tool"]
        spec: dict[str, Any] = {"type": typ, "title": s["title"], "tool": tool, "inputs": inputs,
                                "depends_on": list(s["depends_on"]), "reason": s["reason"]}
        if s.get("tier_suggestion"):
            spec["tier"] = s["tier_suggestion"]
        if typ == "wait":
            wc = s.get("wait_condition")
            if not wc:
                errs.append(f"{where}: a wait step needs wait_condition")
                continue
            if tool is not None:
                errs.append(f"{where}: a wait step must have tool null")
            for k in ("vendor_id", "entity"):
                if wc.get(k):
                    _check_ids(wc[k], ids, f"{where} wait_condition.{k}", errs)
            cond = {k: v for k, v in wc.items() if v is not None}
            spec["wait"] = {"condition": cond}
            spec["inputs"] = {"round": int(inputs.get("round", 1))}
        elif s.get("wait_condition"):
            errs.append(f"{where}: only wait steps may have wait_condition")
        if typ == "report" and tool is not None:
            errs.append(f"{where}: the report step must have tool null")
        if typ in ("query", "act") and tool is None:
            errs.append(f"{where}: {typ} steps need a tool")
        specs.append(spec)
    return specs, errs


# ------------------------------------------------------------------ intake and planning

def intake(eng: Engine, llm: llm_mod.LLM, instruction: str) -> dict[str, Any]:
    snap = snapshot(eng.conn, eng.today)
    return llm_mod.call(eng.conn, llm, purpose="intake", system=INTAKE_SYSTEM, schema_name="goal", schema=GOAL_OUT,
                        user=_user(instruction=instruction, project_snapshot=snap, tools=tool_menu()))


def plan(eng: Engine, llm: llm_mod.LLM, instruction: str, goal: dict[str, Any], attempts: int = 2) -> list[dict[str, Any]]:
    snap = snapshot(eng.conn, eng.today)
    ids = known_ids(eng.conn)
    feedback = ""
    for _ in range(attempts):
        user = _user(instruction=instruction, goal=goal, project_snapshot=snap, tools=tool_menu())
        if feedback:
            user += "\n\n## Your previous plan was rejected by the checks. Fix these problems:\n" + feedback
        out = llm_mod.call(eng.conn, llm, purpose="plan", system=PLAN_SYSTEM, schema_name="plan", schema=PLAN_OUT, user=user)
        specs, errs = to_engine_steps(out["steps"], ids, emails=known_emails(eng.conn))
        if not specs:
            errs.append("the plan has no steps")
        if not errs:
            return specs
        feedback = "\n".join(f"- {e}" for e in errs)
    raise PlanError("The model's plan failed the checks twice:\n" + feedback)


def run_instruction(eng: Engine, llm: llm_mod.LLM, instruction: str, project_id: str = "ALPHA",
                    extra_on_create=None) -> str:
    """Plain-English job in, durable job out. Model calls made before the job existed are attributed to it."""
    if not instruction.strip():
        raise EngineError("instruction is empty")
    start = eng.conn.execute("SELECT COALESCE(MAX(seq), 0) FROM audit_log").fetchone()[0]
    goal = intake(eng, llm, instruction)
    specs = plan(eng, llm, instruction, goal)
    missing = goal.pop("capabilities_missing", [])

    def on_create(conn: sqlite3.Connection, job_id: str) -> None:
        conn.execute("UPDATE audit_log SET job_id=? WHERE seq>? AND job_id IS NULL AND type IN ('model_called')",
                     (job_id, start))
        state_set(conn, f"job:{job_id}:capabilities_missing", missing)
        if extra_on_create:   # same transaction as the job, e.g. the scenario runner recording its run
            extra_on_create(conn, job_id)

    return eng.submit_job(instruction, specs, project_id=project_id, goal=goal, on_create=on_create)


def capabilities_missing(conn: sqlite3.Connection, job_id: str) -> list[str]:
    return state_get(conn, f"job:{job_id}:capabilities_missing", []) or []


# ------------------------------------------------------------------ automatic replan trigger (P4.4)

def jobs_affected(eng: Engine, event: dict[str, Any]) -> list[str]:
    """Active jobs that reference the record a schedule or PO change touches."""
    d = event.get("data", {})
    if event["kind"] == "po_change":
        keys = {d.get("po_id")}
    elif event["kind"] == "schedule_change":
        act = d.get("activity_id")
        keys = {act} | {r[0] for r in eng.conn.execute(
            "SELECT submittal_id FROM submittals WHERE linked_activity_id=? UNION SELECT po_id FROM pos WHERE linked_activity_id=?",
            (act, act))}
    else:
        return []
    keys.discard(None)
    out = []
    for j in eng.conn.execute("SELECT job_id FROM jobs WHERE status IN ('active','needs_human') ORDER BY job_id").fetchall():
        blob = json.dumps(eng.steps_dicts(j[0]))
        if any(k in blob for k in keys):
            out.append(j[0])
    return out


def install_replan_hook(eng: Engine, llm: llm_mod.LLM) -> None:
    """When a schedule or PO change touches a running job, ask the model whether its plan should change.
    Failures are logged, never fatal: the deterministic engine keeps running the current plan."""
    from foreman.store import audit
    from foreman.store.db import tx

    def hook(e: Engine, event: dict[str, Any]) -> None:
        for job_id in jobs_affected(e, event):
            summary = f"{event['kind'].replace('_', ' ')}: {json.dumps(event.get('data', {}))}"
            try:
                replan(e, llm, job_id, summary, event.get("event_id"))
            except (PlanError, llm_mod.LLMError) as err:
                with tx(e.conn):
                    audit.write(e.conn, "plan_revised", f"Tried to adjust the plan after {event['event_id']} but kept the "
                                f"current plan: {str(err)[:200]}", job_id=job_id, data={"ok": False})

    eng.event_hooks.append(hook)


# ------------------------------------------------------------------ replanning (FR-06)

def replan(eng: Engine, llm: llm_mod.LLM, job_id: str, trigger_summary: str, event_id: str | None = None,
           attempts: int = 2) -> dict[str, Any] | None:
    """Ask the model whether the plan should change; apply a checked diff. Returns the applied diff or None."""
    job = eng.job_dict(job_id)
    steps = eng.steps_dicts(job_id)
    max_seq = max(s["seq"] for s in steps)
    current = [{"seq": s["seq"], "type": s["type"], "title": s["title"], "tool": s["tool"], "inputs": s["inputs"],
                "status": s["status"]} for s in steps]
    ids = known_ids(eng.conn)
    feedback = ""
    for _ in range(attempts):
        user = _user(what_changed=trigger_summary, job_instruction=job["instruction"], goal=job["goal"],
                     current_plan=current, next_new_step_number=max_seq + 1,
                     project_snapshot=snapshot(eng.conn, eng.today), tools=tool_menu())
        if feedback:
            user += "\n\n## Your previous change was rejected by the checks. Fix these problems:\n" + feedback
        out = llm_mod.call(eng.conn, llm, purpose="replan", system=REPLAN_SYSTEM, schema_name="plan_diff",
                           schema=REPLAN_OUT, user=user, job_id=job_id)
        errs: list[str] = []
        by_seq = {s["seq"]: s for s in steps}
        for c in out["cancel"]:
            s = by_seq.get(c["seq"])
            if s is None:
                errs.append(f"cancel: step {c['seq']} does not exist")
            elif s["status"] in ("done", "cancelled", "failed", "unsupported"):
                errs.append(f"cancel: step {c['seq']} is already {s['status']} and can't be changed")
        specs, step_errs = to_engine_steps(out["add"], ids, first_seq=max_seq + 1, emails=known_emails(eng.conn))
        errs += step_errs
        if not errs:
            if not out["cancel"] and not specs:
                return None
            return eng.apply_plan_diff(job_id, cancel=out["cancel"], add=specs, reason=out["reason"],
                                       trigger={"event_id": event_id, "summary": trigger_summary})
        feedback = "\n".join(f"- {e}" for e in errs)
    raise PlanError("The model's plan change failed the checks twice:\n" + feedback)
