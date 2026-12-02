"""Simulated clock: Foreman's "today" (FR-50). Stored in the database so it survives restarts."""

from __future__ import annotations

import sqlite3

from foreman.calendar import add_days, d


def init(conn: sqlite3.Connection, start_date: str) -> None:
    conn.execute(
        "INSERT INTO sim_clock (id, start_date, today, processed_through) VALUES (1, ?, ?, NULL) "
        "ON CONFLICT(id) DO NOTHING",
        (start_date, start_date),
    )


def today(conn: sqlite3.Connection) -> str:
    row = conn.execute("SELECT today FROM sim_clock WHERE id = 1").fetchone()
    if not row:
        raise RuntimeError("sim clock not initialised")
    return row[0]


def start_date(conn: sqlite3.Connection) -> str:
    return conn.execute("SELECT start_date FROM sim_clock WHERE id = 1").fetchone()[0]


def sim_day(conn: sqlite3.Connection) -> int:
    """Calendar days since the scenario start (scenario event days use this)."""
    return (d(today(conn)) - d(start_date(conn))).days


def processed_through(conn: sqlite3.Connection) -> str | None:
    return conn.execute("SELECT processed_through FROM sim_clock WHERE id = 1").fetchone()[0]


def set_today(conn: sqlite3.Connection, date_: str) -> None:
    conn.execute("UPDATE sim_clock SET today = ? WHERE id = 1", (date_,))


def mark_processed(conn: sqlite3.Connection) -> None:
    conn.execute("UPDATE sim_clock SET processed_through = today WHERE id = 1")


def next_day(conn: sqlite3.Connection) -> str:
    return add_days(today(conn), 1)
