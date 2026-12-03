"""The durable job engine (P3): step state machine, approval gate, retries, waits, follow-ups,
event intake, simulated days and restart recovery.

Rules this file enforces (see docs/05-ARCHITECTURE.md):
- Every state change is committed (store.db.tx) before the engine moves on (D-03).
- Irreversible actions (T2) only run after a human approves them; the tier comes from code
  policy and the model can only raise it (D-17, foreman.tools.effective_tier).
- External sends go through the mail service with a deterministic action key, in separate
  steps: record `intended` -> send -> record `confirmed` (D-07). A kill between any two of
  these is safe: resume() reconciles by asking the mail service about the key.
- Follow-up timing comes from foreman.policy, never from the plan (D-18).
- Resume loads the plan from the database; it never regenerates it.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import time
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from foreman import policy, specialists, tools
from foreman.config import Config, load_config
from foreman.promises import ledger, lifecycle
from foreman.promises.extract import Extractor
from foreman.sim import clock
from foreman.store import audit
from foreman.store.db import connect, next_id, state_get, state_set, tx
from foreman.world import handlers, mail_service, real_mail
from foreman.world.handlers import ToolInputError
from foreman.world.loader import load_into_db, read_dataset
from foreman.world.mail_service import ToolFailure

TERMINAL = {"done", "cancelled", "unsupported", "failed", "missing_input"}  # missing_input: replaced by a request step
ENDED_BADLY = {"cancelled", "unsupported", "failed"}


def action_key(job_id: str, step_id: str, action_type: str, recipient: str, round_: int) -> str:
    """Deterministic key: the same logical action always gets the same key (F-05)."""
    raw = f"{job_id}|{step_id}|{action_type}|{recipient}|{round_}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _conf(score: float = 1.0, basis: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    band = "high" if score >= 0.8 else "medium" if score >= 0.5 else "low"
    return {"score": round(score, 2), "band": band, "needs_human": score < 0.5, "basis": basis or []}


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _wait_what(c: dict[str, Any]) -> str:
    """'a reply from VEN-07 about SUB-26-05' (not 'reply from' with nothing after it)."""
    if c.get("kind") == "days_elapsed":
        return f"{c.get('days') or 1} working day(s) to pass"
    what = {"reply_from": "a reply", "document_received": "a document"}.get(c.get("kind"), str(c.get("kind", "")).replace("_", " "))
    return what + (f" from {c['vendor_id']}" if c.get("vendor_id") else "") + (f" about {c['entity']}" if c.get("entity") else "")


class EngineError(ValueError):
    """A request the caller can fix (unknown ID, wrong state). The MCP layer turns it into ToolError."""


class Engine:
    def __init__(self, conn: sqlite3.Connection, cfg: Config | None = None):
        self.conn = conn
        self.cfg = cfg or load_config()
        # Hooks for later phases: called with (engine, event_dict) after an event is applied (P5 promises).
        self.event_hooks: list[Callable[[Engine, dict[str, Any]], None]] = []
        # Promise extractor (P5): model-backed in P4, or a RecordedExtractor offline. None = don't extract.
        self.extractor: Extractor | None = None

    def scan_mailbox(self) -> list[dict[str, Any]]:
        """Extract promises from every message not yet scanned, then update promise statuses for today."""
        if self.extractor is None:
            return []
        found: list[dict[str, Any]] = []
        for (mid,) in self.conn.execute("SELECT message_id FROM mail_messages WHERE action_key IS NULL AND message_id NOT IN "
                                        "(SELECT message_id FROM promise_scans) ORDER BY sim_date, message_id").fetchall():
            found += self._read_promises(mid)
        self._evaluate_promises()
        return found

    def _read_promises(self, message_id: str) -> list[dict[str, Any]]:
        """Extract the promises in one email. If the model is down (no credit, outage), the email stays unscanned,
        the failure is audited and the report says so; the next day's processing tries it again. A model failure
        must never lose a vendor's reply or stop the clock."""
        from foreman.engine.llm import LLMError
        try:
            return ledger.process_message(self.conn, message_id, self.extractor, self.today)
        except LLMError as e:
            with tx(self.conn):
                audit.write(self.conn, "promise_extraction_failed",
                            f"Couldn't read the promises in {message_id}: the model is unavailable ({str(e)[:160]}). "
                            f"It will be tried again on the next day processed.", data={"message_id": message_id})
            return []

    # ------------------------------------------------------------------ setup

    @classmethod
    def open(cls, db_path: Path | str | None = None, cfg: Config | None = None, *, fresh: bool = False,
             data_dir: Path | None = None) -> Engine:
        cfg = cfg or load_config()
        path = Path(db_path or cfg.db_path)
        if fresh and str(path) != ":memory:":
            for suffix in ("", "-wal", "-shm"):
                p = Path(str(path) + suffix)
                if p.exists():
                    try:
                        p.unlink()
                    except PermissionError as e:   # Windows can't delete a file another process has open
                        raise EngineError(
                            f"Can't start fresh: {p} is open in another process (for example the MCP server that "
                            f"Claude Desktop runs, or another Foreman run). Close it, or use a different database "
                            f"with --db / FOREMAN_DB.") from e
        conn = connect(path)
        eng = cls(conn, cfg)
        if not conn.execute("SELECT 1 FROM activities LIMIT 1").fetchone():
            ds = read_dataset(data_dir or cfg.data_dir)
            load_into_db(conn, ds)
        with tx(conn):
            data_date = json.loads(conn.execute("SELECT value_json FROM project_meta WHERE key='data_date'").fetchone()[0])
            clock.init(conn, data_date)
        eng.resume()
        return eng

    @property
    def today(self) -> str:
        return clock.today(self.conn)

    def _pace(self) -> None:
        if self.cfg.pace_seconds > 0:
            time.sleep(self.cfg.pace_seconds)

    def _crash_point(self, name: str) -> None:
        if self.cfg.crash_at == name:  # TEST ONLY: behaves like `kill -9` at a precise point
            os._exit(137)

    # ------------------------------------------------------------------ jobs and plans

    def submit_job(self, instruction: str, plan: list[dict[str, Any]], *, project_id: str = "ALPHA",
                   goal: dict[str, Any] | None = None,
                   on_create: Callable[[sqlite3.Connection, str], None] | None = None) -> str:
        """Create a job from a plan. In P3 the plan is given (scripted); in P4 the planner produces it."""
        if not instruction.strip():
            raise EngineError("instruction is empty")
        if not plan:
            raise EngineError("plan has no steps")
        with tx(self.conn):
            n = next_id(self.conn, "job")
            job_id = f"JOB-{n:04d}"
            self.conn.execute(
                "INSERT INTO jobs VALUES (?,?,?,?,?,?,?,?)",
                (job_id, project_id, instruction, "active", json.dumps(goal) if goal else None, self.today, _now(), 1),
            )
            for i, spec in enumerate(plan, start=1):
                self._insert_step(job_id, n, i, spec, plan_version=1)
            self.conn.execute("INSERT INTO plan_revisions VALUES (?,?,?,?)",
                              (job_id, 1, json.dumps({"initial_plan": plan}), self.today))
            audit.write(self.conn, "job_submitted", f"Job submitted: {instruction}", job_id=job_id)
            audit.write(self.conn, "plan_created", f"Planned {len(plan)} steps.", job_id=job_id,
                        data={"steps": [s.get("title") for s in plan]})
            if on_create:  # runs in the SAME transaction, e.g. the scenario runner records its run
                on_create(self.conn, job_id)
        self.run_until_idle()
        return job_id

    def _insert_step(self, job_id: str, job_n: int, seq: int, spec: dict[str, Any], plan_version: int) -> str:
        step_id = f"STEP-{job_n:04d}-{seq:02d}"
        typ = spec.get("type")
        if typ not in {"query", "act", "wait", "analyze", "report"}:
            raise EngineError(f"step {seq}: bad type {typ!r}")
        tool = spec.get("tool")
        if tool is not None and tool not in tools.TOOLS_BY_NAME:
            raise EngineError(f"step {seq}: tool {tool!r} is not in the tool registry")
        if typ == "wait" and not (spec.get("wait") or {}).get("condition"):
            raise EngineError(f"step {seq}: wait step needs wait.condition")
        deps = []
        for d in spec.get("depends_on", []):
            dep_seq = d if isinstance(d, int) else int(str(d).rsplit("-", 1)[-1])
            if dep_seq >= seq:
                raise EngineError(f"step {seq}: can only depend on earlier steps (got {d})")
            deps.append(f"STEP-{job_n:04d}-{dep_seq:02d}")
        tier = tools.effective_tier(tool, spec.get("tier")) if tool else "T0"
        wait = None
        if typ == "wait":
            # D-18: only the condition comes from the plan; timings are filled from policy when the wait starts.
            wait = {"condition": spec["wait"]["condition"]}
        self.conn.execute(
            "INSERT INTO steps (step_id, job_id, seq, type, title, tool, inputs_json, depends_on_json, tier, status, "
            "wait_json, result_json, reason, sources_json, confidence_json, attempts, added_in_plan_version, meta_json) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (step_id, job_id, seq, typ, spec.get("title") or f"Step {seq}", tool, json.dumps(spec.get("inputs", {})),
             json.dumps(deps), tier, "pending", json.dumps(wait) if wait else None, None, spec.get("reason", ""),
             json.dumps(spec.get("sources", [])), json.dumps(spec.get("confidence") or _conf()), 0, plan_version, "{}"),
        )
        return step_id

    def apply_plan_diff(self, job_id: str, *, cancel: list[dict[str, Any]], add: list[dict[str, Any]], reason: str,
                        trigger: dict[str, Any]) -> dict[str, Any]:
        """Apply a checked plan change (FR-06). Finished steps are never touched."""
        job = self._job_row(job_id)
        if job["status"] not in ("active", "needs_human"):
            raise EngineError(f"Job {job_id} is {job['status']}; its plan can't change")
        job_n = int(job_id.split("-")[1])
        version = job["plan_version"] + 1
        with tx(self.conn):
            cancelled = []
            for c in cancel:
                sid = f"STEP-{job_n:04d}-{int(c['seq']):02d}"
                status = self._step_status(sid)
                if status in TERMINAL:
                    raise EngineError(f"{sid} is already {status} and can't be cancelled")
                self._set_status(sid, "cancelled")
                self.conn.execute("UPDATE approvals SET status='rejected', decision_json=? WHERE step_id=? AND status='pending'",
                                  (json.dumps({"by": "system", "note": "plan changed", "edited_draft": None,
                                               "decided_sim_date": self.today}), sid))
                self.conn.execute("UPDATE actions SET status='rejected' WHERE step_id=? AND status='awaiting_approval'", (sid,))
                cancelled.append({"step_id": sid, "reason": c.get("reason", "")})
            max_seq = self.conn.execute("SELECT MAX(seq) FROM steps WHERE job_id=?", (job_id,)).fetchone()[0]
            added = []
            for i, spec in enumerate(add, start=1):
                # negative depends_on = relative to this new step (-1 = the step added just before it)
                deps = [d if d > 0 else max_seq + i + d for d in spec.get("depends_on", [])]
                added.append(self._insert_step(job_id, job_n, max_seq + i, {**spec, "depends_on": deps}, plan_version=version))
            if self._job_row(job_id)["status"] == "needs_human" and added:
                self.conn.execute("UPDATE jobs SET status='active' WHERE job_id=?", (job_id,))
            self.conn.execute("UPDATE jobs SET plan_version=? WHERE job_id=?", (version, job_id))
            diff = {"plan_version_from": version - 1, "plan_version_to": version,
                    "trigger": {"event_id": trigger.get("event_id"), "summary": trigger.get("summary", "")},
                    "add": [{"step_id": a} for a in added], "cancel": cancelled, "modify": [], "reason": reason}
            self.conn.execute("INSERT INTO plan_revisions VALUES (?,?,?,?)", (job_id, version, json.dumps(diff), self.today))
            audit.write(self.conn, "plan_revised",
                        f"Plan changed ({trigger.get('summary', '')}): {len(cancelled)} step(s) cancelled, "
                        f"{len(added)} added. Why: {reason}", job_id=job_id, data=diff)
        self.run_until_idle()
        return diff

    def cancel_job(self, job_id: str) -> None:
        self._job_row(job_id)
        with tx(self.conn):
            self.conn.execute("UPDATE jobs SET status='cancelled' WHERE job_id=?", (job_id,))
            self.conn.execute(f"UPDATE steps SET status='cancelled' WHERE job_id=? AND status NOT IN "
                              f"({','.join('?' * len(TERMINAL))})", (job_id, *TERMINAL))
            self.conn.execute("UPDATE approvals SET status='rejected', decision_json=? WHERE job_id=? AND status='pending'",
                              (json.dumps({"by": "system", "note": "job cancelled", "edited_draft": None,
                                           "decided_sim_date": self.today}), job_id))
            self.conn.execute("UPDATE actions SET status='rejected' WHERE job_id=? AND status='awaiting_approval'", (job_id,))
            audit.write(self.conn, "step_finished", "Job cancelled; pending approvals withdrawn. Nothing already sent is undone.",
                        job_id=job_id)

    # ------------------------------------------------------------------ the executor loop

    def run_until_idle(self) -> int:
        """Run every step that can run now. Returns the number of steps run."""
        ran = 0
        while True:
            self._promote_pending()
            row = self.conn.execute(
                "SELECT s.step_id FROM steps s JOIN jobs j ON j.job_id = s.job_id "
                "WHERE s.status = 'ready' AND j.status = 'active' ORDER BY s.job_id, s.seq LIMIT 1").fetchone()
            if not row:
                break
            self._run_step(row[0])
            ran += 1
        self._update_job_statuses()
        return ran

    def _promote_pending(self) -> None:
        rows = self.conn.execute("SELECT step_id, depends_on_json FROM steps WHERE status='pending'").fetchall()
        for r in rows:
            deps = json.loads(r["depends_on_json"])
            statuses = [self._step_status(d) for d in deps]
            bad = [(d, s) for d, s in zip(deps, statuses) if s in ENDED_BADLY]
            with tx(self.conn):
                if bad:
                    self._set_status(r["step_id"], "cancelled")
                    audit.write(self.conn, "step_finished",
                                f"Step skipped because {bad[0][0]} ended {bad[0][1]}.", step_id=r["step_id"],
                                job_id=self._job_of(r["step_id"]))
                elif all(s == "done" for s in statuses):
                    self._set_status(r["step_id"], "ready")

    def _run_step(self, step_id: str) -> None:
        step = self._step_row(step_id)
        job_id = step["job_id"]
        with tx(self.conn):
            self._set_status(step_id, "running")
            audit.write(self.conn, "step_started", f"Started: {step['title']}", job_id=job_id, step_id=step_id)
        self._pace()
        inputs = json.loads(step["inputs_json"])
        typ, tool = step["type"], step["tool"]

        if typ == "wait":
            self._start_wait(step)
            return
        if tool is None:
            # report and analysis steps without a tool: nothing external to do in P3 (P4 writes reports).
            with tx(self.conn):
                self._finish(step_id, {"note": f"{typ} step completed"})
            return
        if tool in specialists.SPECIALISTS:
            return self._run_specialist(step, inputs)
        if tool in handlers.READ_TOOLS:
            try:
                result = handlers.READ_TOOLS[tool](self.conn, inputs, self.today)
            except ToolInputError as e:
                return self._fail(step, str(e))
            with tx(self.conn):
                audit.write(self.conn, "tool_called", f"Read with {tool}: {len(result.get('rows', []))} row(s).",
                            job_id=job_id, step_id=step_id, data={"tool": tool, "inputs": inputs})
                self._finish(step_id, {"row_count": len(result.get("rows", [])), "rows": result.get("rows", [])},
                             sources=result.get("sources", []))
            return
        conf = json.loads(step["confidence_json"]).get("score", 1.0)
        tier = tools.effective_tier(tool, step["tier"], conf)
        if tool in handlers.WRITE_TOOLS and tier == "T1":
            return self._run_reversible(step, inputs)
        if tool in handlers.WRITE_TOOLS or tool in handlers.IRREVERSIBLE_TOOLS:
            return self._request_approval(step, inputs, tier)
        # Tool is in the registry but no implementation exists yet (e.g. compute_impact before P6).
        with tx(self.conn):
            self._set_status(step_id, "unsupported")
            audit.write(self.conn, "step_finished", f"Can't do this yet: tool {tool} is not available in this build.",
                        job_id=job_id, step_id=step_id, data={"flag": "unsupported", "tool": tool})

    def _run_specialist(self, step: sqlite3.Row, inputs: dict[str, Any]) -> None:
        """Ask a specialist, then check its answer before using it (F-20): schema, citations, cross-check."""
        step_id, job_id = step["step_id"], step["job_id"]
        sp = specialists.SPECIALISTS[step["tool"]]
        try:
            out = sp.run(self.conn, inputs, self.today)
        except ToolInputError as e:
            with tx(self.conn):
                audit.write(self.conn, "specialist_called", f"Asked {sp.name}; it could not answer: {e}",
                            job_id=job_id, step_id=step_id, data={"specialist": sp.name, "inputs": inputs, "error": str(e)})
            return self._fail(step, str(e))
        problems = specialists.validate(self.conn, sp, out)
        if problems:
            with tx(self.conn):
                audit.write(self.conn, "specialist_called", f"Asked {sp.name}; its answer was REJECTED and not used: "
                            f"{'; '.join(problems[:3])}", job_id=job_id, step_id=step_id,
                            data={"specialist": sp.name, "inputs": inputs, "answer": out, "rejected": problems})
            return self._fail(step, f"{sp.name} gave an answer that failed the checks: {'; '.join(problems[:3])}")
        flags = sp.cross_check(self.conn, inputs, out)
        with tx(self.conn):
            note = f" Flagged for you: {len(flags)} item(s) where it disagrees with the records or leaves something open." if flags else                 " Checked against the records: no disagreement."
            audit.write(self.conn, "specialist_called", f"Asked {sp.name} (mock): {out['summary']}.{note}",
                        job_id=job_id, step_id=step_id,
                        data={"specialist": sp.name, "inputs": inputs, "answer": out["answer"], "mock": out["mock"],
                              "flags": [{k: f[k] for k in ("code", "entity", "message")} for f in flags]})
            self._finish(step_id, {"specialist": sp.name, "summary": out["summary"], "answer": out["answer"],
                                   "confidence": out["confidence"], "flags": flags}, sources=out["sources"])

    def _run_reversible(self, step: sqlite3.Row, inputs: dict[str, Any]) -> None:
        step_id, job_id, tool = step["step_id"], step["job_id"], step["tool"]
        key = action_key(job_id, step_id, tool, str(inputs.get("submittal_id") or inputs.get("entity_id") or ""), 1)
        try:
            with tx(self.conn):
                self._apply_reversible(step, inputs, key)
        except ToolInputError as e:  # transaction rolled back; nothing changed
            self._fail(step, str(e))

    def _apply_reversible(self, step: sqlite3.Row, inputs: dict[str, Any], key: str,
                          action_id: str | None = None) -> str:
        """Apply a T1 change inside the caller's transaction. Re-applying the same key is a no-op."""
        step_id, job_id, tool = step["step_id"], step["job_id"], step["tool"]
        done = self.conn.execute("SELECT action_id FROM actions WHERE action_key=? AND status='confirmed'", (key,)).fetchone()
        if done:  # already applied before a restart
            self._finish(step_id, {"action_id": done[0], "already_applied": True})
            return done[0]
        result = handlers.WRITE_TOOLS[tool](self.conn, inputs, self.today, key)
        if action_id:  # an escalated T1 change that a person approved
            self.conn.execute("UPDATE actions SET status='confirmed', external_ref=?, before_json=?, after_json=? "
                              "WHERE action_id=?", (action_id, json.dumps(result.get("before")),
                                                    json.dumps(result.get("after")), action_id))
            audit.write(self.conn, "action_confirmed", f"Approved change by {tool} applied (old value kept).",
                        job_id=job_id, step_id=step_id, data={"action_id": action_id, "before": result.get("before")})
            self._finish(step_id, {"action_id": action_id}, sources=result.get("sources", []))
            return action_id
        aid = f"ACT-{next_id(self.conn, 'action'):04d}"
        self.conn.execute(
            "INSERT INTO actions VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (aid, key, job_id, step_id, tool, "T1", json.dumps(inputs), "confirmed", None, None,
             json.dumps(result.get("before")), json.dumps(result.get("after"))))
        audit.write(self.conn, "action_confirmed", f"Reversible change by {tool} (old value kept): {result.get('after')}",
                    job_id=job_id, step_id=step_id, data={"action_id": aid, "before": result.get("before")})
        self._finish(step_id, {"action_id": aid}, sources=result.get("sources", []))
        return aid

    def _request_approval(self, step: sqlite3.Row, inputs: dict[str, Any], tier: str) -> None:
        step_id, job_id, tool = step["step_id"], step["job_id"], step["tool"]
        if tool in handlers.WRITE_TOOLS:
            # A reversible change escalated to approval (low confidence): the draft is the change itself.
            payload = {"tool": tool, "inputs": inputs, "sources": []}
        else:
            try:
                payload = handlers.build_payload(self.conn, tool, inputs, self.today)
            except ToolInputError as e:
                return self._fail(step, str(e))
        recipient = (",".join(payload.get("to", [])) or str(payload.get("vendor_id", ""))
                     or str(inputs.get("submittal_id") or inputs.get("entity_id") or ""))
        key = action_key(job_id, step_id, tool, recipient, int(inputs.get("round", 1)))
        sources = payload.pop("sources", [])
        with tx(self.conn):
            aid = f"ACT-{next_id(self.conn, 'action'):04d}"
            apr = f"APR-{next_id(self.conn, 'approval'):04d}"
            self.conn.execute("INSERT INTO actions VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                              (aid, key, job_id, step_id, tool, tier, json.dumps(payload), "awaiting_approval", apr,
                               None, None, None))
            summary = f"{step['title']}" + (f" ({payload['routing_note']})" if payload.get("routing_note") else "")
            self.conn.execute("INSERT INTO approvals VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                              (apr, job_id, step_id, aid, summary, json.dumps(payload), step["reason"] or summary,
                               json.dumps(sources), step["confidence_json"], "pending", None))
            self._set_status(step_id, "waiting_approval")
            audit.write(self.conn, "approval_requested",
                        f"Needs your approval ({tier}, can't be undone): {summary}", job_id=job_id, step_id=step_id,
                        data={"approval_id": apr, "action_id": aid, "to": payload.get("to")})

    # ------------------------------------------------------------------ approvals and sending

    def decide_approval(self, approval_id: str, decision: str, *, edited_payload: dict[str, Any] | None = None,
                        note: str | None = None, by: str = "pm") -> None:
        apr = self.conn.execute("SELECT * FROM approvals WHERE approval_id=?", (approval_id,)).fetchone()
        if not apr:
            raise EngineError(f"Approval {approval_id} not found")
        if apr["status"] != "pending":
            raise EngineError(f"Approval {approval_id} is already {apr['status']}")
        if decision not in {"approve", "reject", "edit"}:
            raise EngineError("decision must be approve, reject or edit")
        if decision == "edit" and not edited_payload:
            raise EngineError("edit needs edited_payload")
        status = {"approve": "approved", "reject": "rejected", "edit": "edited_approved"}[decision]
        dec = {"by": by, "note": note, "edited_draft": edited_payload if decision == "edit" else None,
               "decided_sim_date": self.today}
        with tx(self.conn):
            self.conn.execute("UPDATE approvals SET status=?, decision_json=? WHERE approval_id=?",
                              (status, json.dumps(dec), approval_id))
            if decision == "edit":
                payload = {**json.loads(apr["draft_json"]), **edited_payload}
                self.conn.execute("UPDATE actions SET payload_json=? WHERE action_id=?", (json.dumps(payload), apr["action_id"]))
            if decision == "reject":
                self.conn.execute("UPDATE actions SET status='rejected' WHERE action_id=?", (apr["action_id"],))
                self._set_status(apr["step_id"], "cancelled")
            audit.write(self.conn, "approval_decided", f"{by} {status.replace('_', ' ')} {approval_id}: {apr['summary']}",
                        job_id=apr["job_id"], step_id=apr["step_id"], data={"decision": decision, "note": note})
        if decision != "reject":
            self._execute_action(apr["action_id"])
        self.run_until_idle()

    def _execute_action(self, action_id: str) -> bool:
        """intended -> send (mail service, keyed) -> confirmed. Each arrow is its own commit."""
        act = self.conn.execute("SELECT * FROM actions WHERE action_id=?", (action_id,)).fetchone()
        step_id, job_id = act["step_id"], act["job_id"]
        payload = json.loads(act["payload_json"])
        with tx(self.conn):
            self.conn.execute("UPDATE actions SET status='intended' WHERE action_id=?", (action_id,))
            self._set_status(step_id, "running")
            audit.write(self.conn, "action_intended", f"About to {act['action_type']} to {payload.get('to') or payload.get('vendor_id')}.",
                        job_id=job_id, step_id=step_id, data={"action_id": action_id, "action_key": act["action_key"]})
        self._crash_point("after_intended")
        self._pace()

        result = self._send_with_retries(act, payload)
        if result is None:
            return False
        if result.get("applied"):  # approved reversible change: already confirmed in _apply_reversible
            return True
        self._crash_point("after_send")
        self._pace()
        with tx(self.conn):
            self.conn.execute("UPDATE actions SET status='confirmed', external_ref=? WHERE action_id=?",
                              (result["ref"], action_id))
            audit.write(self.conn, "action_confirmed",
                        f"Done: {act['action_type']} ({result['ref']})" + (" - it had already gone out before a restart, not sent again." if result.get("already") else "."),
                        job_id=job_id, step_id=step_id, data={"action_id": action_id, "ref": result["ref"]})
            self._finish(step_id, {"action_id": action_id, "external_ref": result["ref"]})
        return True

    def _send_once(self, act: sqlite3.Row, payload: dict[str, Any]) -> dict[str, Any]:
        if act["action_type"] in handlers.WRITE_TOOLS:
            with tx(self.conn):
                self._apply_reversible(self._step_row(act["step_id"]), payload["inputs"], act["action_key"],
                                       action_id=act["action_id"])
            return {"ref": act["action_id"], "already": False, "applied": True}
        if act["action_type"] == "issue_po":
            with tx(self.conn):
                existing = self.conn.execute("SELECT 1 FROM issued_pos WHERE action_key=?", (act["action_key"],)).fetchone()
                if not existing:
                    self.conn.execute("INSERT INTO issued_pos VALUES (?,?,?)", (act["action_key"], json.dumps(payload), self.today))
            return {"ref": f"PO-ISSUED-{act['action_key'][:6]}", "already": bool(existing)}
        msg = mail_service.send(self.conn, act["action_key"], payload, self.today, handlers.INTERNAL_FROM, act["action_type"])
        return {"ref": msg["message_id"], "already": msg.get("already_sent", False)}

    def _send_with_retries(self, act: sqlite3.Row, payload: dict[str, Any]) -> dict[str, Any] | None:
        step_id, job_id = act["step_id"], act["job_id"]
        for attempt in range(1, policy.RETRY_ATTEMPTS_PER_DAY + 1):
            try:
                return self._send_once(act, payload)
            except ToolFailure as e:
                with tx(self.conn):
                    self.conn.execute("UPDATE steps SET attempts = attempts + 1 WHERE step_id=?", (step_id,))
                    audit.write(self.conn, "retry", f"{act['action_type']} failed (attempt {attempt} of "
                                f"{policy.RETRY_ATTEMPTS_PER_DAY} today): {e}", job_id=job_id, step_id=step_id)
                if attempt < policy.RETRY_ATTEMPTS_PER_DAY:
                    time.sleep(policy.RETRY_BACKOFF_SECONDS[attempt - 1] * self.cfg.retry_scale)
        meta = self._meta(step_id)
        meta["retry_day"] = meta.get("retry_day", 0) + 1
        escalate = meta["retry_day"] >= policy.RETRY_DAYS
        from foreman.calendar import add_working_days
        meta["retry_on"] = None if escalate else add_working_days(self.today, 1)
        meta["needs_human"] = escalate
        with tx(self.conn):
            self._set_status(step_id, "blocked")
            self._set_meta(step_id, meta)
            msg = ("Still failing after a retry on the next working day: needs a person." if escalate
                   else f"Blocked after {policy.RETRY_ATTEMPTS_PER_DAY} failed attempts; will retry on {meta['retry_on']}. "
                        "Other steps carry on.")
            audit.write(self.conn, "step_blocked", msg, job_id=job_id, step_id=step_id,
                        data={"flag": "tool_failure", "needs_human": escalate})
        return None

    # ------------------------------------------------------------------ waits (D-18)

    def _start_wait(self, step: sqlite3.Row) -> None:
        wait = json.loads(step["wait_json"])
        inputs = json.loads(step["inputs_json"])
        cond = wait["condition"]
        # D-18: an open promise moves the deadline to its latest due date + 1 working day.
        due = ledger.latest_open_due(self.conn, cond.get("vendor_id"), cond.get("entity"))
        filled = policy.fill_wait(wait, self.today, int(inputs.get("round", 1)),
                                  promise_latest_due=due if due and due >= self.today else None)
        meta = {**self._meta(step["step_id"]), "wait_started": self.today}
        with tx(self.conn):
            self.conn.execute("UPDATE steps SET wait_json=? WHERE step_id=?", (json.dumps(filled), step["step_id"]))
            self._set_meta(step["step_id"], meta)
            self._set_status(step["step_id"], "waiting")
            audit.write(self.conn, "step_started",
                        f"Waiting for {_wait_what(filled['condition'])} until {filled['deadline_sim_date']} "
                        f"(policy D-18, then {filled['on_timeout']['action'].replace('_', ' ')}).",
                        job_id=step["job_id"], step_id=step["step_id"], data={"wait": filled})
        self._check_wait(self._step_row(step["step_id"]))

    def _wait_met(self, step: sqlite3.Row) -> dict[str, Any] | None:
        wait = json.loads(step["wait_json"])
        cond, started = wait["condition"], self._meta(step["step_id"]).get("wait_started", self.today)
        kind = cond["kind"]
        if kind == "days_elapsed":
            return {"elapsed": True} if self.today >= wait["deadline_sim_date"] else None
        entity = cond.get("entity")
        if kind == "reply_from":
            emails = {r[0] for r in self.conn.execute("SELECT email FROM contacts WHERE vendor_id=?", (cond.get("vendor_id"),))}
            ours = {r[0] for r in self.conn.execute(
                "SELECT m.message_id FROM mail_messages m JOIN actions a ON a.action_key = m.action_key WHERE a.job_id=?",
                (step["job_id"],))}
            for m in self.conn.execute("SELECT * FROM mail_messages WHERE direction='in' AND sim_date >= ? ORDER BY sim_date, message_id",
                                       (started,)):
                if m["from_addr"] in emails and (
                        (entity and (entity in (m["subject"] or "") or entity in (m["body"] or ""))) or m["in_reply_to"] in ours):
                    return {"reply_message_id": m["message_id"],
                            "sources": [{"type": "email", "ref": m["message_id"]}]}
            return None
        if kind == "document_received":
            incomplete = None
            after = json.loads(step["inputs_json"]).get("after_event")
            min_rowid = 0
            if after:
                r = self.conn.execute("SELECT rowid FROM events WHERE event_id=?", (after,)).fetchone()
                min_rowid = r[0] if r else 0
            for e in self.conn.execute("SELECT rowid, * FROM events WHERE kind='document_received' AND received_sim_date >= ? "
                                       "AND rowid > ? ORDER BY rowid", (started, min_rowid)):
                data = json.loads(e["data_json"])
                if data.get("entity_id") != entity:
                    continue
                if data.get("missing_items"):
                    incomplete = {"event_id": e["event_id"], "doc_type": data.get("doc_type"),
                                  "missing_items": data["missing_items"]}
                else:
                    return {"event_id": e["event_id"], "doc_type": data.get("doc_type")}
            return incomplete
        return None

    def _check_wait(self, step: sqlite3.Row) -> None:
        met = self._wait_met(step)
        step_id, job_id = step["step_id"], step["job_id"]
        if met and met.get("missing_items"):
            self._request_missing(step, met)
            self.run_until_idle()
            return
        if met:
            with tx(self.conn):
                self._finish(step_id, met, sources=met.pop("sources", []))
            return
        wait = json.loads(step["wait_json"])
        if wait["condition"]["kind"] == "days_elapsed":
            return
        cond = wait["condition"]
        started = self._meta(step_id).get("wait_started", self.today)
        broken = ledger.broken_since(self.conn, cond.get("vendor_id"), cond.get("entity"), started)
        if self.today < wait["deadline_sim_date"] and not broken:
            return
        if broken:  # D-18: a broken promise counts as the timeout of the current round
            with tx(self.conn):
                audit.write(self.conn, "step_finished",
                            f"{broken['promise_id']} broke (\"{broken['quote']}\"), so this wait times out now (policy D-18).",
                            job_id=job_id, step_id=step_id, data={"promise_id": broken["promise_id"]})
            wait = {**wait, "deadline_sim_date": self.today}
        action = wait["on_timeout"]["action"]
        if action == "follow_up":
            self._follow_up(step, wait)
        elif action == "escalate":
            meta = {**self._meta(step_id), "escalated": True, "needs_human": True}
            note = (f"No response after {wait['on_timeout'].get('escalate_after_round', 2)} chases "
                    f"({wait['condition'].get('entity')}). Escalated to a person; no more emails will be sent automatically.")
            with tx(self.conn):
                self._set_status(step_id, "blocked")
                self._set_meta(step_id, meta)
                key = action_key(job_id, step_id, "add_internal_note", wait["condition"].get("entity") or "", 1)
                self.conn.execute("INSERT INTO internal_notes VALUES (?,?,?,?) ON CONFLICT(action_key) DO NOTHING",
                                  (key, wait["condition"].get("entity"), note, self.today))
                audit.write(self.conn, "step_blocked", note, job_id=job_id, step_id=step_id,
                            data={"flag": "needs_human", "policy": "D-18"})

    def _follow_up(self, wait_step: sqlite3.Row, wait: dict[str, Any]) -> None:
        job_id, step_id = wait_step["job_id"], wait_step["step_id"]
        next_round = int(wait["on_timeout"]["next_round"])
        chase = next((self._step_row(d) for d in json.loads(wait_step["depends_on_json"])
                      if self._step_row(d)["tool"] in handlers.SEND_TOOLS), None)
        if chase is None:
            with tx(self.conn):
                self._set_status(step_id, "blocked")
                audit.write(self.conn, "step_blocked", "Wait timed out but there is no chase to repeat; needs a person.",
                            job_id=job_id, step_id=step_id, data={"flag": "needs_human"})
            return
        chase_inputs = {**json.loads(chase["inputs_json"]), "round": next_round}
        wait_inputs = {**json.loads(wait_step["inputs_json"]), "round": next_round}
        job_n = int(job_id.split("-")[1])
        with tx(self.conn):
            job = self._job_row(job_id)
            version = job["plan_version"] + 1
            max_seq = self.conn.execute("SELECT MAX(seq) FROM steps WHERE job_id=?", (job_id,)).fetchone()[0]
            title = chase["title"].split(" (round")[0] + f" (round {next_round})"
            new_chase = self._insert_step(job_id, job_n, max_seq + 1, {
                "type": "act", "title": title, "tool": chase["tool"], "inputs": chase_inputs,
                "reason": f"No reply by {wait['deadline_sim_date']}; follow-up policy D-18 sends round {next_round}.",
            }, plan_version=version)
            new_wait = self._insert_step(job_id, job_n, max_seq + 2, {
                "type": "wait", "title": wait_step["title"].split(" (round")[0] + f" (round {next_round})",
                "inputs": wait_inputs, "depends_on": [max_seq + 1],
                "wait": {"condition": wait["condition"]},
            }, plan_version=version)
            # Steps that waited on the old wait now wait on the new one.
            for r in self.conn.execute("SELECT step_id, depends_on_json FROM steps WHERE job_id=?", (job_id,)).fetchall():
                deps = json.loads(r["depends_on_json"])
                if step_id in deps and r["step_id"] != new_wait:
                    self.conn.execute("UPDATE steps SET depends_on_json=? WHERE step_id=?",
                                      (json.dumps([new_wait if d == step_id else d for d in deps]), r["step_id"]))
            self._finish(step_id, {"timed_out": True, "follow_up_step": new_chase})
            self.conn.execute("UPDATE jobs SET plan_version=? WHERE job_id=?", (version, job_id))
            diff = {"plan_version_from": version - 1, "plan_version_to": version,
                    "trigger": {"event_id": None, "summary": f"No reply by {wait['deadline_sim_date']}"},
                    "add": [new_chase, new_wait], "cancel": [], "modify": [], "reason": "Follow-up policy D-18"}
            self.conn.execute("INSERT INTO plan_revisions VALUES (?,?,?,?)", (job_id, version, json.dumps(diff), self.today))
            audit.write(self.conn, "plan_revised",
                        f"No reply by {wait['deadline_sim_date']}: added chase round {next_round} (policy D-18).",
                        job_id=job_id, step_id=step_id, data=diff)

    def _request_missing(self, wait_step: sqlite3.Row, met: dict[str, Any]) -> None:
        """S5 / T1-09: a document arrived but is incomplete. Ask for exactly what's missing, then wait again."""
        job_id, step_id = wait_step["job_id"], wait_step["step_id"]
        cond = json.loads(wait_step["wait_json"])["condition"]
        entity, vendor, items = cond.get("entity"), cond.get("vendor_id"), list(met["missing_items"])
        missing = ", ".join(items)
        job_n = int(job_id.split("-")[1])
        with tx(self.conn):
            self._set_status(step_id, "missing_input")
            self.conn.execute("UPDATE steps SET result_json=? WHERE step_id=?", (json.dumps(met), step_id))
            audit.write(self.conn, "step_finished", f"The {met.get('doc_type') or 'document'} for {entity} arrived "
                        f"({met['event_id']}) but is missing: {missing}.", job_id=job_id, step_id=step_id,
                        data={"flag": "missing_input", "missing_items": items})
            if not vendor:
                audit.write(self.conn, "step_blocked", f"Can't ask for the missing {missing}: no vendor on this wait.",
                            job_id=job_id, step_id=step_id, data={"flag": "needs_human"})
                return
            job = self._job_row(job_id)
            version = job["plan_version"] + 1
            max_seq = self.conn.execute("SELECT MAX(seq) FROM steps WHERE job_id=?", (job_id,)).fetchone()[0]
            ask = self._insert_step(job_id, job_n, max_seq + 1, {
                "type": "act", "title": f"Ask {vendor} for the missing {missing} ({entity})", "tool": "send_email",
                "inputs": {"to_vendor": vendor, "about": entity, "round": 1,
                           "subject": f"{entity}: missing {missing}",
                           "body": (f"Thank you for the {met.get('doc_type') or 'submission'} for {entity}. It is missing: "
                                    f"{missing}. Please send exactly these so we can start the review.\n\nProject Alpha project team")},
                "reason": f"{entity} arrived incomplete; asking for exactly what's missing ({missing}).",
            }, plan_version=version)
            new_wait = self._insert_step(job_id, job_n, max_seq + 2, {
                "type": "wait", "title": f"Wait for the missing {missing} ({entity})",
                # only documents that arrive AFTER this incomplete one count (else it would match itself again)
                "inputs": {"round": 1, "after_event": met["event_id"]},
                "depends_on": [max_seq + 1], "wait": {"condition": cond},
            }, plan_version=version)
            for r in self.conn.execute("SELECT step_id, depends_on_json FROM steps WHERE job_id=?", (job_id,)).fetchall():
                deps = json.loads(r["depends_on_json"])
                if step_id in deps and r["step_id"] != new_wait:
                    self.conn.execute("UPDATE steps SET depends_on_json=? WHERE step_id=?",
                                      (json.dumps([new_wait if d == step_id else d for d in deps]), r["step_id"]))
            self.conn.execute("UPDATE jobs SET plan_version=? WHERE job_id=?", (version, job_id))
            diff = {"plan_version_from": version - 1, "plan_version_to": version,
                    "trigger": {"event_id": met["event_id"], "summary": f"{entity} incomplete: missing {missing}"},
                    "add": [ask, new_wait], "cancel": [], "modify": [], "reason": "Missing input (T1-09)"}
            self.conn.execute("INSERT INTO plan_revisions VALUES (?,?,?,?)", (job_id, version, json.dumps(diff), self.today))
            audit.write(self.conn, "plan_revised", f"{entity} is incomplete: added a request for exactly the missing {missing}.",
                        job_id=job_id, step_id=step_id, data=diff)

    # ------------------------------------------------------------------ promises -> impact and follow-up (P7.2)

    def _evaluate_promises(self) -> list[dict[str, Any]]:
        changed = lifecycle.evaluate_all(self.conn, self.today)
        for p in changed:
            if p["status"] == "broken":
                self._on_broken(p)
        return changed

    def _on_broken(self, p: dict[str, Any]) -> None:
        """FR-14: a broken promise gets its schedule impact computed, and any running job that cares about it
        gets a follow-up (unless a wait is already watching it; then D-18 times that wait out instead)."""
        from foreman.impact.graph import build_graph
        from foreman.impact.slip import analyze, expected_slip, record

        eid = p["entity"]["id"]
        if not eid:
            return
        g = build_graph(self.conn)
        # Slip measured against what the SCHEDULE assumes (not against the promise date): it isn't here today.
        exp = expected_slip(self.conn, g, eid, self.today, promise=p)
        if exp:   # FR-14: always recorded, even when the schedule already allows for it (slip 0)
            late = exp["slip"]["likely"]
            res = analyze(g, eid, exp["slip"], trigger={"type": "promise", "ref": p["promise_id"]}, soft=False)
            if res:
                worst = max(res, key=lambda r: (r["milestone_delay_days"]["likely"], -r["float_before_days"]))
                stored = record(self.conn, [worst])[0]
                lateness = (f"so it is at least {late} working day(s) later than the schedule assumes"
                            if late > 0 else "but the schedule still allows for that today, so nothing has moved yet")
                with tx(self.conn):
                    audit.write(self.conn, "impact_computed",
                                f"{p['promise_id']} broke: {eid} still hasn't arrived, {lateness}. {worst['milestone']}: "
                                f"{worst['milestone_delay_days']['likely']} day(s) past target, "
                                f"{worst['float_before_days']} day(s) of float before this slip ({stored['impact_id']}).",
                                data={"promise_id": p["promise_id"], "impact_id": stored["impact_id"]})
        vendor = p["promisor"]["id"] if p["promisor"]["kind"] == "vendor" else None
        if not vendor:
            return
        for j in self.conn.execute("SELECT job_id FROM jobs WHERE status IN ('active','needs_human')").fetchall():
            steps = self.steps_dicts(j[0])
            about = [s for s in steps if eid in json.dumps(s["inputs"]) or (s.get("wait") and s["wait"]["condition"].get("entity") == eid)
                     or (json.loads(self._step_row(s["step_id"])["wait_json"] or "{}").get("condition", {}).get("entity") == eid)]
            if not about:
                continue
            if any(s["status"] not in TERMINAL for s in about):
                continue   # something live already handles it (a wait, a pending chase, an approval)
            rounds = [int(s["inputs"].get("round", 1)) for s in about if s["tool"] in handlers.SEND_TOOLS]
            nxt = (max(rounds) + 1) if rounds else 1
            if nxt > (policy.FOLLOW_UP_POLICY["reply_from"] or {}).get("max_rounds", 2):
                with tx(self.conn):
                    audit.write(self.conn, "step_blocked", f"{p['promise_id']} broke and {eid} has already been chased "
                                f"{nxt - 1} time(s): needs a person (policy D-18).", job_id=j[0],
                                data={"flag": "needs_human", "promise_id": p["promise_id"]})
                continue
            self.apply_plan_diff(j[0], cancel=[], add=[
                {"type": "act", "title": f"Chase {vendor} about {eid} (round {nxt})", "tool": "send_email",
                 "inputs": {"to_vendor": vendor, "about": eid, "round": nxt},
                 "reason": f"{p['promise_id']} broke: \"{p['quote']}\"."},
                {"type": "wait", "title": f"Wait for {vendor} about {eid} (round {nxt})", "inputs": {"round": nxt},
                 "depends_on": [-1], "wait": {"condition": {"kind": "reply_from", "vendor_id": vendor, "entity": eid}}},
            ], reason=f"{p['promise_id']} broke", trigger={"event_id": None, "summary": f"Promise {p['promise_id']} broke"})

    # ------------------------------------------------------------------ events and days

    def ingest_event(self, event: dict[str, Any]) -> bool:
        """Apply one event (scenario or inject_event). Duplicate event ids are ignored (FR-36)."""
        with tx(self.conn):
            try:
                self.conn.execute("INSERT INTO events (event_id, sim_day, kind, data_json, received_sim_date) VALUES (?,?,?,?,?)",
                                  (event["event_id"], int(event.get("sim_day", clock.sim_day(self.conn))), event["kind"],
                                   json.dumps(event.get("data", {})), self.today))
            except sqlite3.IntegrityError:
                audit.write(self.conn, "duplicate_event_ignored", f"Event {event['event_id']} arrived again; ignored.",
                            data={"event_id": event["event_id"]})
                return False
            summary = self._apply_event(event)
            self.conn.execute("UPDATE events SET processed=1 WHERE event_id=?", (event["event_id"],))
            audit.write(self.conn, "event_received", summary, data={"event_id": event["event_id"], "kind": event["kind"]})
        if event["kind"] == "inbound_email" and self.extractor is not None:
            self._read_promises(event["data"]["message_id"])
            self._evaluate_promises()
        for hook in self.event_hooks:
            hook(self, event)
        return True

    def _apply_event(self, ev: dict[str, Any]) -> str:
        kind, data = ev["kind"], ev.get("data", {})
        if kind == "inbound_email":
            mail_service.deliver_inbound(self.conn, data, self.today)
            return f"Email {data.get('message_id')} from {data.get('from')}: {data.get('subject', '')}"
        if kind == "tool_failure":
            mail_service.set_fault(self.conn, data["tool"], int(data.get("fail_count", 1)))
            return f"Tool {data['tool']} will fail the next {data.get('fail_count', 1)} time(s) (simulated outage)."
        if kind == "schedule_change":
            if data.get("field") != "duration_wd":
                raise EngineError("schedule_change supports field=duration_wd only")
            self.conn.execute("UPDATE activities SET duration_wd=? WHERE activity_id=?", (int(data["new"]), data["activity_id"]))
            return f"Schedule change: {data['activity_id']} duration {data.get('old')} -> {data['new']} ({data.get('reason', '')})"
        if kind == "po_change":
            allowed = {"amount", "promised_delivery_sim_date", "lead_time_weeks_quoted", "fab_after_approval_wd"}
            if data.get("field") not in allowed:
                raise EngineError(f"po_change field must be one of {sorted(allowed)}")
            self.conn.execute(f"UPDATE pos SET {data['field']}=? WHERE po_id=?", (data["new"], data["po_id"]))
            return f"PO change: {data['po_id']} {data['field']} {data.get('old')} -> {data['new']}"
        if kind == "document_received":
            eid = data.get("entity_id")
            if data.get("missing_items"):
                return f"Document received for {eid} ({data.get('doc_type')}) but incomplete: missing {', '.join(data['missing_items'])}."
            s = self.conn.execute("SELECT status, submitted_sim_date FROM submittals WHERE submittal_id=?", (eid,)).fetchone()
            if s and s["status"] == "not_submitted":
                # Update the submittal log as the vendor delivers (Job A). Reversible: the old values are in the audit data.
                self.conn.execute("UPDATE submittals SET status='submitted', submitted_sim_date=? WHERE submittal_id=?",
                                  (self.today, eid))
                ev["data"] = {**data, "log_update": {"before": {"status": "not_submitted", "submitted_sim_date": s["submitted_sim_date"]},
                                                     "after": {"status": "submitted", "submitted_sim_date": self.today}}}
                self.conn.execute("UPDATE events SET data_json=? WHERE event_id=?", (json.dumps(ev["data"]), ev["event_id"]))
                return (f"Document received for {eid} ({data.get('doc_type')}). Submittal log updated: status not_submitted -> "
                        f"submitted, submitted {self.today} (old values kept in this event).")
            return f"Document received for {eid}: {data.get('doc_type')}"
        if kind == "approver_unavailable":
            state_set(self.conn, "approver_unavailable_until", data.get("until_sim_date"))
            return f"Approver {data.get('approver', 'PM')} unavailable until {data.get('until_sim_date')}."
        raise EngineError(f"unknown event kind {kind!r}")

    def approver_available(self) -> bool:
        until = state_get(self.conn, "approver_unavailable_until")
        return not until or self.today >= until

    def process_today(self, scheduled: list[dict[str, Any]] | None = None) -> None:
        """Everything due today: events, blocked retries, waits, runnable steps. Safe to re-run after a crash."""
        if real_mail.enabled():
            real_mail.flush(self.conn)   # anything a crash left in the real-mail outbox
        for ev in scheduled or []:
            self.ingest_event(ev)
        self.scan_mailbox()         # retries any email whose promises couldn't be read earlier (model was down)
        self._evaluate_promises()   # promises can break or be kept today
        self._retry_blocked()
        for s in self.conn.execute("SELECT step_id FROM steps WHERE status='waiting'").fetchall():
            self._check_wait(self._step_row(s[0]))
        self.run_until_idle()
        with tx(self.conn):
            clock.mark_processed(self.conn)

    def next_day(self) -> str:
        with tx(self.conn):
            new = clock.next_day(self.conn)
            clock.set_today(self.conn, new)
            audit.write(self.conn, "clock_advanced", f"Simulated date is now {new}.", sim_date=new)
        return new

    def _retry_blocked(self) -> None:
        for s in self.conn.execute("SELECT step_id FROM steps WHERE status='blocked'").fetchall():
            meta = self._meta(s[0])
            if meta.get("retry_on") and meta["retry_on"] <= self.today:
                act = self.conn.execute("SELECT action_id FROM actions WHERE step_id=? AND status='intended'", (s[0],)).fetchone()
                if act:
                    with tx(self.conn):
                        audit.write(self.conn, "retry", f"Retrying the blocked step on {self.today}.", step_id=s[0],
                                    job_id=self._job_of(s[0]))
                    self._execute_action(act[0])

    # ------------------------------------------------------------------ restart recovery (F-04)

    def resume(self) -> dict[str, int]:
        counts = {"reconciled": 0, "resent": 0, "reset": 0}
        intended = self.conn.execute(
            "SELECT a.* FROM actions a JOIN steps s ON s.step_id = a.step_id "
            "WHERE a.status='intended' AND s.status != 'blocked'").fetchall()
        for act in intended:
            if act["action_type"] == "issue_po":
                sent = self.conn.execute("SELECT 1 FROM issued_pos WHERE action_key=?", (act["action_key"],)).fetchone()
                ref = f"PO-ISSUED-{act['action_key'][:6]}" if sent else None
            else:
                msg = mail_service.lookup(self.conn, act["action_key"])
                ref = msg["message_id"] if msg else None
            if ref:
                with tx(self.conn):
                    self.conn.execute("UPDATE actions SET status='confirmed', external_ref=? WHERE action_id=?", (ref, act["action_id"]))
                    self._finish(act["step_id"], {"action_id": act["action_id"], "external_ref": ref})
                    audit.write(self.conn, "reconciled",
                                f"After restart: {act['action_type']} had already gone out ({ref}); marked done, not sent again.",
                                job_id=act["job_id"], step_id=act["step_id"], data={"action_key": act["action_key"]})
                counts["reconciled"] += 1
            else:
                with tx(self.conn):
                    audit.write(self.conn, "retried_after_restart",
                                f"After restart: {act['action_type']} had not gone out yet; sending it now with the same key.",
                                job_id=act["job_id"], step_id=act["step_id"], data={"action_key": act["action_key"]})
                self._execute_action(act["action_id"])
                counts["resent"] += 1
        with tx(self.conn):
            cur = self.conn.execute("UPDATE steps SET status='ready' WHERE status='running'")
            counts["reset"] = cur.rowcount
            active = self.conn.execute("SELECT COUNT(*) FROM jobs WHERE status IN ('active','needs_human')").fetchone()[0]
            if active:
                audit.write(self.conn, "resumed",
                            f"Resumed {active} active job(s) from saved state: {counts['reconciled']} action(s) reconciled, "
                            f"{counts['resent']} re-sent with the same key, {counts['reset']} interrupted step(s) restarted. "
                            "The plan was loaded, not regenerated.", data=counts)
        if active:
            self.run_until_idle()
        return counts

    # ------------------------------------------------------------------ helpers

    def _job_row(self, job_id: str) -> sqlite3.Row:
        row = self.conn.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()
        if not row:
            raise EngineError(f"Job {job_id} not found")
        return row

    def _step_row(self, step_id: str) -> sqlite3.Row:
        row = self.conn.execute("SELECT * FROM steps WHERE step_id=?", (step_id,)).fetchone()
        if not row:
            raise EngineError(f"Step {step_id} not found")
        return row

    def _step_status(self, step_id: str) -> str:
        r = self.conn.execute("SELECT status FROM steps WHERE step_id=?", (step_id,)).fetchone()
        return r[0] if r else "failed"

    def _job_of(self, step_id: str) -> str | None:
        r = self.conn.execute("SELECT job_id FROM steps WHERE step_id=?", (step_id,)).fetchone()
        return r[0] if r else None

    def _set_status(self, step_id: str, status: str) -> None:
        self.conn.execute("UPDATE steps SET status=? WHERE step_id=?", (status, step_id))

    def _meta(self, step_id: str) -> dict[str, Any]:
        return json.loads(self._step_row(step_id)["meta_json"] or "{}")

    def _set_meta(self, step_id: str, meta: dict[str, Any]) -> None:
        self.conn.execute("UPDATE steps SET meta_json=? WHERE step_id=?", (json.dumps(meta), step_id))

    def _finish(self, step_id: str, result: dict[str, Any], sources: list[dict[str, Any]] | None = None) -> None:
        self.conn.execute("UPDATE steps SET status='done', result_json=? WHERE step_id=?", (json.dumps(result), step_id))
        if sources:
            self.conn.execute("UPDATE steps SET sources_json=? WHERE step_id=?", (json.dumps(sources), step_id))
        audit.write(self.conn, "step_finished", f"Finished: {self._step_row(step_id)['title']}",
                    job_id=self._job_of(step_id), step_id=step_id)

    def _fail(self, step: sqlite3.Row, why: str) -> None:
        with tx(self.conn):
            self._set_status(step["step_id"], "failed")
            self.conn.execute("UPDATE steps SET result_json=? WHERE step_id=?", (json.dumps({"error": why}), step["step_id"]))
            audit.write(self.conn, "step_finished", f"Failed: {step['title']}: {why}", job_id=step["job_id"],
                        step_id=step["step_id"], data={"flag": "missing_input", "error": why})

    def _update_job_statuses(self) -> None:
        for j in self.conn.execute("SELECT job_id FROM jobs WHERE status IN ('active','needs_human')").fetchall():
            st = [r[0] for r in self.conn.execute("SELECT status FROM steps WHERE job_id=?", (j[0],))]
            # pending steps don't count: they only move if something ahead of them is live or retryable
            runnable = any(s in {"ready", "running", "waiting", "waiting_approval"} for s in st)
            retryable = any(self._meta(r[0]).get("retry_on") for r in self.conn.execute(
                "SELECT step_id FROM steps WHERE job_id=? AND status='blocked'", (j[0],)))
            if all(s in TERMINAL for s in st):
                new = "done"
            elif not runnable and not retryable:
                new = "needs_human"
            else:
                new = "active"
            with tx(self.conn):
                self.conn.execute("UPDATE jobs SET status=? WHERE job_id=?", (new, j[0]))

    # ------------------------------------------------------------------ read models (shared formats, docs/06)

    def job_dict(self, job_id: str) -> dict[str, Any]:
        j = self._job_row(job_id)
        return {"job_id": j["job_id"], "project_id": j["project_id"], "instruction": j["instruction"], "status": j["status"],
                "goal": json.loads(j["goal_json"]) if j["goal_json"] else None, "created_sim_date": j["created_sim_date"],
                "created_at": j["created_at"], "plan_version": j["plan_version"]}

    def steps_dicts(self, job_id: str) -> list[dict[str, Any]]:
        out = []
        for s in self.conn.execute("SELECT * FROM steps WHERE job_id=? ORDER BY seq", (job_id,)).fetchall():
            d = {"step_id": s["step_id"], "job_id": s["job_id"], "seq": s["seq"], "type": s["type"], "title": s["title"],
                 "tool": s["tool"], "inputs": json.loads(s["inputs_json"]), "depends_on": json.loads(s["depends_on_json"]),
                 "tier": s["tier"], "status": s["status"], "result": json.loads(s["result_json"]) if s["result_json"] else None,
                 "reason": s["reason"], "sources": json.loads(s["sources_json"]),
                 "confidence": json.loads(s["confidence_json"]), "attempts": s["attempts"],
                 "added_in_plan_version": s["added_in_plan_version"]}
            if s["wait_json"] and "deadline_sim_date" in json.loads(s["wait_json"]):
                d["wait"] = json.loads(s["wait_json"])
            out.append(d)
        return out

    def approvals_dicts(self, job_id: str | None = None, status: str | None = "pending") -> list[dict[str, Any]]:
        sql, args = "SELECT * FROM approvals WHERE 1=1", []
        if job_id:
            sql, args = sql + " AND job_id=?", [*args, job_id]
        if status:
            sql, args = sql + " AND status=?", [*args, status]
        return [{"approval_id": a["approval_id"], "job_id": a["job_id"], "step_id": a["step_id"], "action_id": a["action_id"],
                 "summary": a["summary"], "draft": json.loads(a["draft_json"]), "reason": a["reason"],
                 "sources": json.loads(a["sources_json"]), "confidence": json.loads(a["confidence_json"]),
                 "status": a["status"], "decision": json.loads(a["decision_json"]) if a["decision_json"] else None}
                for a in self.conn.execute(sql + " ORDER BY approval_id", args).fetchall()]

    def action_dict(self, action_id: str) -> dict[str, Any]:
        a = self.conn.execute("SELECT * FROM actions WHERE action_id=?", (action_id,)).fetchone()
        if not a:
            raise EngineError(f"Action {action_id} not found")
        return {"action_id": a["action_id"], "action_key": a["action_key"], "job_id": a["job_id"], "step_id": a["step_id"],
                "action_type": a["action_type"], "tier": a["tier"], "payload": json.loads(a["payload_json"]),
                "status": a["status"], "approval_id": a["approval_id"], "external_ref": a["external_ref"],
                "before": json.loads(a["before_json"]) if a["before_json"] else None,
                "after": json.loads(a["after_json"]) if a["after_json"] else None}

