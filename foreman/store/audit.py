"""Append-only audit log (P3.2, F-13). Every entry needs a plain-English summary."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any

AUDIT_TYPES = {
    "job_submitted", "plan_created", "plan_revised", "step_started", "step_finished", "tool_called",
    "model_called", "specialist_called", "action_intended", "action_confirmed", "reconciled",
    "retried_after_restart", "approval_requested", "approval_decided", "event_received",
    "duplicate_event_ignored", "promise_extracted", "promise_rejected", "promise_status_changed",
    "promise_extraction_failed",
    "impact_computed", "citation_blocked", "retry", "step_blocked", "resumed", "clock_advanced",
}


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def write(conn: sqlite3.Connection, type_: str, summary: str, *, job_id: str | None = None,
          step_id: str | None = None, data: dict[str, Any] | None = None, sim_date: str | None = None) -> None:
    if type_ not in AUDIT_TYPES:
        raise ValueError(f"unknown audit type {type_!r}")
    if not summary.strip():
        raise ValueError("audit summary must be plain English, not empty")
    if sim_date is None:
        row = conn.execute("SELECT today FROM sim_clock WHERE id = 1").fetchone()
        sim_date = row[0] if row else "1970-01-01"
    conn.execute(
        "INSERT INTO audit_log (job_id, step_id, sim_date, wall_time, type, summary, data_json) VALUES (?,?,?,?,?,?,?)",
        (job_id, step_id, sim_date, _now(), type_, summary, json.dumps(data or {})),
    )


def entries(conn: sqlite3.Connection, job_id: str | None = None, until_sim_date: str | None = None) -> list[dict[str, Any]]:
    sql = "SELECT * FROM audit_log WHERE 1=1"
    args: list[Any] = []
    if job_id:
        sql += " AND (job_id = ? OR job_id IS NULL)"
        args.append(job_id)
    if until_sim_date:
        sql += " AND sim_date <= ?"
        args.append(until_sim_date)
    rows = conn.execute(sql + " ORDER BY seq", args).fetchall()
    return [
        {"audit_id": f"AUD-{r['seq']:06d}", "job_id": r["job_id"], "step_id": r["step_id"], "sim_date": r["sim_date"],
         "wall_time": r["wall_time"], "type": r["type"], "summary": r["summary"], "data": json.loads(r["data_json"])}
        for r in rows
    ]
