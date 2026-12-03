"""SQLite store: connection, schema migrations, transactions and ID allocation (P3.1).

Durability design (D-03): current state lives in tables; every state change happens inside
`tx()` and is committed before the engine moves on. The audit log is a separate, append-only
record for humans; it is not used to rebuild state.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from foreman.world.loader import WORLD_SCHEMA

STATE_SCHEMA = """
CREATE TABLE IF NOT EXISTS real_outbox (message_id TEXT PRIMARY KEY, status TEXT NOT NULL, sent_at TEXT, error TEXT);
CREATE TABLE IF NOT EXISTS counters (name TEXT PRIMARY KEY, value INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS sim_clock (
  id INTEGER PRIMARY KEY CHECK (id = 1), start_date TEXT NOT NULL, today TEXT NOT NULL,
  processed_through TEXT);
CREATE TABLE IF NOT EXISTS jobs (
  job_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, instruction TEXT NOT NULL, status TEXT NOT NULL,
  goal_json TEXT, created_sim_date TEXT NOT NULL, created_at TEXT NOT NULL, plan_version INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS steps (
  step_id TEXT PRIMARY KEY, job_id TEXT NOT NULL REFERENCES jobs(job_id), seq INTEGER NOT NULL,
  type TEXT NOT NULL, title TEXT NOT NULL, tool TEXT, inputs_json TEXT NOT NULL, depends_on_json TEXT NOT NULL,
  tier TEXT NOT NULL, status TEXT NOT NULL, wait_json TEXT, result_json TEXT, reason TEXT NOT NULL,
  sources_json TEXT NOT NULL, confidence_json TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
  added_in_plan_version INTEGER NOT NULL, meta_json TEXT NOT NULL DEFAULT '{}',
  UNIQUE (job_id, seq));
CREATE TABLE IF NOT EXISTS plan_revisions (
  job_id TEXT NOT NULL, version INTEGER NOT NULL, diff_json TEXT NOT NULL, created_sim_date TEXT NOT NULL,
  PRIMARY KEY (job_id, version));
CREATE TABLE IF NOT EXISTS actions (
  action_id TEXT PRIMARY KEY, action_key TEXT NOT NULL UNIQUE, job_id TEXT NOT NULL, step_id TEXT NOT NULL,
  action_type TEXT NOT NULL, tier TEXT NOT NULL, payload_json TEXT NOT NULL, status TEXT NOT NULL,
  approval_id TEXT, external_ref TEXT, before_json TEXT, after_json TEXT);
CREATE TABLE IF NOT EXISTS approvals (
  approval_id TEXT PRIMARY KEY, job_id TEXT NOT NULL, step_id TEXT NOT NULL, action_id TEXT NOT NULL,
  summary TEXT NOT NULL, draft_json TEXT NOT NULL, reason TEXT NOT NULL, sources_json TEXT NOT NULL,
  confidence_json TEXT NOT NULL, status TEXT NOT NULL, decision_json TEXT);
CREATE TABLE IF NOT EXISTS events (
  event_id TEXT PRIMARY KEY, sim_day INTEGER NOT NULL, kind TEXT NOT NULL, data_json TEXT NOT NULL,
  received_sim_date TEXT NOT NULL, processed INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS scheduled_events (
  scenario_id TEXT NOT NULL, sim_day INTEGER NOT NULL, event_id TEXT NOT NULL, event_json TEXT NOT NULL,
  delivered INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (scenario_id, sim_day, event_id));
CREATE TABLE IF NOT EXISTS scenario_runs (
  scenario_id TEXT PRIMARY KEY, job_id TEXT NOT NULL, start_day INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS promises (
  promise_id TEXT PRIMARY KEY, source_message_id TEXT NOT NULL, entity_id TEXT, due_earliest TEXT,
  due_latest TEXT, soft INTEGER, status TEXT NOT NULL, json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS promise_scans (
  message_id TEXT PRIMARY KEY, scanned_sim_date TEXT NOT NULL, extractor TEXT NOT NULL,
  candidates INTEGER NOT NULL, accepted INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS impacts (impact_id TEXT PRIMARY KEY, trigger_ref TEXT, json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS audit_log (
  seq INTEGER PRIMARY KEY AUTOINCREMENT, job_id TEXT, step_id TEXT, sim_date TEXT NOT NULL,
  wall_time TEXT NOT NULL, type TEXT NOT NULL, summary TEXT NOT NULL, data_json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tool_faults (tool TEXT PRIMARY KEY, remaining_failures INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS internal_notes (
  action_key TEXT PRIMARY KEY, entity_id TEXT, note TEXT NOT NULL, sim_date TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS drafts (action_key TEXT PRIMARY KEY, payload_json TEXT NOT NULL, sim_date TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS issued_pos (action_key TEXT PRIMARY KEY, payload_json TEXT NOT NULL, sim_date TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sim_state (key TEXT PRIMARY KEY, value_json TEXT NOT NULL);
"""


def connect(path: Path | str) -> sqlite3.Connection:
    """Open the database in autocommit mode; transactions are explicit via tx().
    check_same_thread=False: the MCP SDK runs tool calls on worker threads. Callers that share one
    connection across threads must serialise access (the MCP server holds a lock per call)."""
    conn = sqlite3.connect(str(path), isolation_level=None, timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    if str(path) != ":memory:":
        conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=FULL")
    migrate(conn)
    return conn


def migrate(conn: sqlite3.Connection) -> None:
    conn.executescript(WORLD_SCHEMA + STATE_SCHEMA)


@contextmanager
def tx(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """One atomic, durable unit of work. Nested use joins the outer transaction."""
    if conn.in_transaction:
        yield conn
        return
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")


def next_id(conn: sqlite3.Connection, name: str) -> int:
    """Allocate the next integer for a counter. Call inside tx()."""
    conn.execute("INSERT INTO counters (name, value) VALUES (?, 0) ON CONFLICT(name) DO NOTHING", (name,))
    conn.execute("UPDATE counters SET value = value + 1 WHERE name = ?", (name,))
    return conn.execute("SELECT value FROM counters WHERE name = ?", (name,)).fetchone()[0]


def state_get(conn: sqlite3.Connection, key: str, default=None):
    import json

    row = conn.execute("SELECT value_json FROM sim_state WHERE key = ?", (key,)).fetchone()
    return json.loads(row[0]) if row else default


def state_set(conn: sqlite3.Connection, key: str, value) -> None:
    import json

    conn.execute(
        "INSERT INTO sim_state (key, value_json) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json",
        (key, json.dumps(value)),
    )
