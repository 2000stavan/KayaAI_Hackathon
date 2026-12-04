"""Foreman MCP server (stdio), backed by the real engine (P7.1).

Same 12 tools and output shapes as the P1 skeleton (schemas/foreman.schema.json), now running
the durable engine on the SQLite database at FOREMAN_DB. Every response is validated against its
schema before it is returned. Errors a caller can fix come back as ToolError with a clear reason.

Model use (D-20): if XAI_API_KEY is set, submit_job can take a plain-English instruction alone and
the model plans it; promises in new emails are extracted by the model; schedule or PO changes can
trigger a replan. Without a key, submit_job needs a `plan`, and promises in the seed mailbox are
read with the hand-written stand-in (FOREMAN_EXTRACTOR=recorded) so the demo still works offline.

Run:  uv run foreman-mcp
"""

from __future__ import annotations

import functools
import os
import threading
from typing import Any, Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from foreman import schemas
from foreman.calendar import add_days
from foreman.config import load_config
from foreman.engine import llm as llm_mod
from foreman.engine.executor import Engine, EngineError
from foreman.sim import clock
from foreman.store import audit

INSTRUCTIONS = """\
Foreman is a durable construction agent for Project Alpha (a fictional data center; all companies and
people are synthetic). Give it a job with submit_job; move simulated time with advance_clock; review
irreversible actions with list_pending_approvals and decide_approval (nothing irreversible happens
without approval); read results with get_report, get_promises, get_impact and get_audit_trail.
Every output item carries sources and a confidence score.
"""

server = MCPServer(name="foreman", instructions=INSTRUCTIONS, version="0.2.0")
_ENGINE: dict[str, Any] = {}


def _llm():
    return _ENGINE.get("llm")


def get_engine() -> Engine:
    """Open the engine once per process (resumes any jobs from the database)."""
    if "eng" in _ENGINE:
        return _ENGINE["eng"]
    cfg = load_config()
    eng = Engine.open(cfg.db_path)
    try:
        llm = llm_mod.make_llm(cfg)
    except llm_mod.LLMNotConfigured:
        llm = None
    mode = os.getenv("FOREMAN_EXTRACTOR") or ("model" if llm else "recorded")
    if mode == "model" and llm:
        from foreman.promises.extract import ModelExtractor
        eng.extractor = ModelExtractor(llm, eng.conn)
    elif mode == "recorded":
        from foreman.promises.extract import RecordedExtractor
        eng.extractor = RecordedExtractor(cfg.data_dir / "recorded" / "promise_extractions.json")
    if llm:
        from foreman.engine.agent import install_replan_hook
        install_replan_hook(eng, llm)
    eng.scan_mailbox()
    _ENGINE.update(eng=eng, llm=llm)
    return eng


def reset_engine() -> None:
    """Tests: close and forget the engine so the next call reopens it (e.g. with a new FOREMAN_DB)."""
    with _LOCK:
        eng = _ENGINE.pop("eng", None)
        _ENGINE.pop("llm", None)
        if eng is not None:
            eng.conn.close()


def _out(name: str, payload: dict[str, Any]) -> dict[str, Any]:
    errs = schemas.errors(f"Out_{name}", payload)
    if errs:  # a server bug, not a caller mistake: never return output that breaks the contract
        raise RuntimeError(f"{name} produced invalid output: {errs[:3]}")
    return payload


_LOCK = threading.RLock()  # one tool call at a time: the engine and its SQLite connection are not concurrent


def _guard(fn):
    """Serialise calls, and turn caller-fixable errors into ToolError so their message reaches the client
    (CLAUDE.md rule 11)."""
    @functools.wraps(fn)
    def wrapped(*a, **k):
        with _LOCK:
            try:
                return fn(*a, **k)
            except ToolError:
                raise
            except (EngineError, llm_mod.LLMError, ValueError) as e:
                raise ToolError(str(e)) from e
    return wrapped


def _job(eng: Engine, job_id: str) -> dict[str, Any]:
    try:
        return eng.job_dict(job_id)
    except EngineError:
        raise ToolError(f"Job {job_id} not found. Submit a job first with submit_job.") from None


@server.tool()
@_guard
def submit_job(instruction: str, project_id: str = "ALPHA", plan: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Give Foreman a job in plain English. With a model configured, Foreman plans it itself. Otherwise (or to
    script it) pass `plan`: a list of steps {type, title, tool, inputs, depends_on, reason, wait?}. Returns the
    job and its plan. Irreversible steps wait for approval."""
    eng = get_engine()
    if plan:
        job_id = eng.submit_job(instruction, plan, project_id=project_id)
    else:
        if _llm() is None:
            raise ToolError("No model is configured (set XAI_API_KEY in .env, or FOREMAN_API_KEY for OpenRouter; see "
                            ".env.example), so Foreman can't plan from the instruction alone. Pass a `plan`, or "
                            "configure the model.")
        from foreman.engine.agent import run_instruction
        job_id = run_instruction(eng, _llm(), instruction, project_id=project_id)
    return _out("submit_job", {"job": eng.job_dict(job_id), "plan": eng.steps_dicts(job_id)})


@server.tool()
@_guard
def get_job_status(job_id: str) -> dict[str, Any]:
    """Current plan, step statuses, waits and pending approvals for a job."""
    eng = get_engine()
    job = _job(eng, job_id)
    return _out("get_job_status", {"job": job, "steps": eng.steps_dicts(job_id),
                                   "pending_approvals": eng.approvals_dicts(job_id), "sim_date": eng.today})


@server.tool()
@_guard
def list_pending_approvals(job_id: str | None = None) -> dict[str, Any]:
    """Irreversible actions waiting for a human decision (optionally for one job), with the full draft, reason,
    sources and confidence."""
    eng = get_engine()
    if job_id is not None:
        _job(eng, job_id)
    return _out("list_pending_approvals", {"approvals": eng.approvals_dicts(job_id)})


@server.tool()
@_guard
def decide_approval(approval_id: str, decision: Literal["approve", "reject", "edit"],
                    edited_payload: dict[str, Any] | None = None, note: str | None = None) -> dict[str, Any]:
    """Approve, reject, or edit-then-approve a pending irreversible action. Edits replace fields of the draft
    (e.g. {"body": "..."})."""
    eng = get_engine()
    eng.decide_approval(approval_id, decision, edited_payload=edited_payload, note=note)
    apr = next(a for a in eng.approvals_dicts(status=None) if a["approval_id"] == approval_id)
    return _out("decide_approval", {"approval": apr, "action": eng.action_dict(apr["action_id"])})


@server.tool()
@_guard
def get_report(job_id: str, reword_with_model: bool = False) -> dict[str, Any]:
    """Structured report: lines with sources and confidence (most urgent first when reworded), actions taken,
    pending approvals, open promises, flags, and model cost. Set reword_with_model to have the model reword
    the facts (it can't add any)."""
    eng = get_engine()
    _job(eng, job_id)
    from foreman.engine.report import build_report
    return _out("get_report", {"report": build_report(eng, job_id, _llm() if reword_with_model else None)})


@server.tool()
@_guard
def get_promises(job_id: str | None = None,
                 status: Literal["open", "kept", "at_risk", "broken", "superseded", "cancelled"] | None = None) -> dict[str, Any]:
    """Promises from the Promise Ledger, each with its exact quote and source email. With job_id, only promises
    about that job's submittals and POs."""
    eng = get_engine()
    from foreman.promises.ledger import list_promises
    rows = list_promises(eng.conn, status=status)
    if job_id is not None:
        _job(eng, job_id)
        from foreman.engine.report import _entities
        ents = set(_entities(eng, job_id))
        rows = [p for p in rows if p["entity"]["id"] in ents]
    return _out("get_promises", {"promises": rows})


@server.tool()
@_guard
def get_impact(entity_id: str | None = None, promise_id: str | None = None,
               slip_days: dict[str, int] | int | None = None) -> dict[str, Any]:
    """Schedule impact (critical path) of a submittal, PO or activity slipping: days past each milestone's target,
    float before the target, and the chain of activities. Without slip_days, the slip is what the evidence implies
    today: the promise's date window (promise_id, or the item's latest live promise), or "still not here today".
    slip_days may be a number or {min, likely, max}."""
    eng = get_engine()
    from foreman.impact.graph import build_graph
    from foreman.impact.slip import ImpactInputError, analyze, expected_slip, rank, record
    from foreman.promises.ledger import list_promises

    trigger, p = None, None
    if promise_id:
        p = next((x for x in list_promises(eng.conn) if x["promise_id"] == promise_id), None)
        if p is None:
            raise ToolError(f"Promise {promise_id} not found")
        entity_id = p["entity"]["id"]
        if not entity_id:
            raise ToolError(f"Promise {promise_id} isn't linked to a submittal or PO")
        trigger = {"type": "promise", "ref": promise_id}
    if not entity_id:
        raise ToolError("Give entity_id or promise_id")
    g = build_graph(eng.conn)
    soft = None
    if slip_days is None:
        exp = expected_slip(eng.conn, g, entity_id, eng.today, promise=p)
        if exp:
            slip_days, soft = exp["slip"], exp["soft"]
            if exp["promise"] and trigger is None:
                trigger = {"type": "promise", "ref": exp["promise"]["promise_id"]}
    try:
        res = rank(analyze(g, entity_id, slip_days, trigger=trigger or {"type": "manual", "ref": entity_id}, soft=soft))
    except ImpactInputError as e:
        raise ToolError(str(e)) from e
    if not res:
        raise ToolError(f"{entity_id} doesn't lead to any milestone with a target date")
    stored = record(eng.conn, res)
    return _out("get_impact", {"impact": stored[0], "all_milestones": stored})


@server.tool()
@_guard
def get_audit_trail(job_id: str, since_day: int | None = None, until_day: int | None = None) -> dict[str, Any]:
    """Every action, model call, specialist call, decision and event for a job, in order. Days are counted from
    the scenario start (day 0). Use until_day to see what Foreman knew on that day."""
    eng = get_engine()
    _job(eng, job_id)
    start = clock.start_date(eng.conn)
    entries = audit.entries(eng.conn, job_id, until_sim_date=add_days(start, until_day) if until_day is not None else None)
    if since_day is not None:
        entries = [e for e in entries if e["sim_date"] >= add_days(start, since_day)]
    return _out("get_audit_trail", {"entries": entries})


@server.tool()
@_guard
def cancel_job(job_id: str) -> dict[str, Any]:
    """Cancel a job. Pending approvals are withdrawn; nothing already sent is undone."""
    eng = get_engine()
    _job(eng, job_id)
    eng.cancel_job(job_id)
    return _out("cancel_job", {"job": eng.job_dict(job_id)})


@server.tool()
@_guard
def advance_clock(days: int = 1) -> dict[str, Any]:
    """Move simulated time forward by N days, processing each day: promises are re-checked, waits time out or
    are met, follow-ups are planned (policy D-18), blocked steps are retried."""
    if days < 1 or days > 60:
        raise ToolError("days must be between 1 and 60")
    eng = get_engine()
    from foreman.world import real_mail
    before = eng.today
    seq0 = eng.conn.execute("SELECT COALESCE(MAX(seq),0) FROM audit_log").fetchone()[0]
    mail = None
    if real_mail.enabled():   # replies from the real test inbox arrive like any vendor email
        try:
            mail = real_mail.poll(eng)
        except Exception as e:   # noqa: BLE001 - mail being down must not stop the clock
            mail = {"error": f"{type(e).__name__}: {str(e)[:200]}"}
    if clock.processed_through(eng.conn) != eng.today:
        eng.process_today()
    for _ in range(days):
        eng.next_day()
        eng.process_today()
    counts = {t: n for t, n in eng.conn.execute(
        "SELECT type, COUNT(*) FROM audit_log WHERE seq > ? GROUP BY type", (seq0,))}
    return _out("advance_clock", {
        "sim_date_before": before, "sim_date_after": eng.today,
        "processed": {"events": counts.get("event_received", 0), "promises_checked": counts.get("promise_status_changed", 0),
                      "steps_run": counts.get("step_started", 0)},
        "summary": (f"Moved from {before} to {eng.today}: {counts.get('promise_status_changed', 0)} promise status change(s), "
                    f"{counts.get('plan_revised', 0)} plan change(s), {counts.get('approval_requested', 0)} new approval(s) "
                    f"waiting, {counts.get('action_confirmed', 0)} action(s) completed."
                    + (f" Real inbox: {mail['new']} new repl(ies)." if mail and "new" in mail else "")
                    + (f" Real inbox check failed: {mail['error']}." if mail and "error" in mail else "")
                    + (f" {counts['promise_extraction_failed']} email(s) couldn't be read (model unavailable); "
                       f"they'll be retried." if counts.get("promise_extraction_failed") else "")),
        **({"real_mail": mail} if mail is not None else {}),
    })


@server.tool()
@_guard
def inject_event(event: dict[str, Any]) -> dict[str, Any]:
    """Feed an event in now, e.g. your own vendor reply: {"event_id": "EVT-...", "kind": "inbound_email", "data":
    {"message_id": "MSG-...", "from": "<vendor contact email>", "to": [...], "subject": "...", "body": "..."}}.
    Other kinds: schedule_change, po_change, document_received, tool_failure, approver_unavailable."""
    eng = get_engine()
    event = {"sim_day": clock.sim_day(eng.conn), **event}
    errs = schemas.errors("Event", event)
    if errs:
        return _out("inject_event", {"event_id": str(event.get("event_id", "")), "accepted": False,
                                     "summary": "Rejected: " + "; ".join(errs)})
    accepted = eng.ingest_event(event)
    eng.process_today()
    summary = ("Accepted and processed." if accepted else
               f"Event {event['event_id']} was already received earlier; ignored (no duplicate processing).")
    return _out("inject_event", {"event_id": event["event_id"], "accepted": accepted, "summary": summary})


@server.tool()
@_guard
def get_world_state(what: Literal["submittals", "schedule", "mailbox", "pos", "vendors", "promises",
                                  "specialists"]) -> dict[str, Any]:
    """Read-only view of the simulated project world, with sources. "specialists" lists the specialist agents Foreman
    can hand work to: what each takes in, what it returns, and how its answers are checked."""
    eng = get_engine()
    from foreman.trust import confidence as conf
    if what == "specialists":
        from foreman import specialists
        res = specialists.describe()
        return _out("get_world_state", {"what": what, "rows": res["rows"], "sources": res["sources"],
                                        "confidence": conf.from_factors([("registry_description", "direct", 1.0)])})
    from foreman.world import handlers
    tool = {"submittals": "read_submittal_log", "schedule": "read_schedule", "mailbox": "read_mailbox",
            "pos": "read_pos", "vendors": "read_vendors", "promises": "list_promises"}[what]
    res = handlers.READ_TOOLS[tool](eng.conn, {}, eng.today)
    # Records are copied, not inferred: confidence 1.0. Promises were extracted from email and keep their own
    # scores, so the view is as confident as its weakest promise.
    c = (conf.minimum([r["confidence"] for r in res["rows"] if r.get("confidence")]) if what == "promises"
         else conf.from_factors([("read_from_project_records", "direct", 1.0)]))
    return _out("get_world_state", {"what": what, "rows": res["rows"], "sources": res["sources"], "confidence": c})


MCP_TOOL_NAMES = [
    "submit_job", "get_job_status", "list_pending_approvals", "decide_approval", "get_report",
    "get_promises", "get_impact", "get_audit_trail", "cancel_job", "advance_clock",
    "inject_event", "get_world_state",
]


def main() -> None:
    from foreman.world import real_mail
    real_mail.activate()   # the live demo is the only place real email may go out
    server.run("stdio")


if __name__ == "__main__":
    main()
