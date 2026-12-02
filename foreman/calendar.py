"""Working-day calendar (Mon-Fri, holidays ignored), shared by waits and the Impact Graph."""

from __future__ import annotations

from datetime import date, timedelta


def d(s: str) -> date:
    return date.fromisoformat(s)


def iso(x: date) -> str:
    return x.isoformat()


def is_working_day(x: date) -> bool:
    return x.weekday() < 5


def add_working_days(start: str, n: int) -> str:
    """Date that is n working days after start (n may be negative). n=0 returns start."""
    cur, step, k = d(start), (1 if n >= 0 else -1), 0
    while k != n:
        cur += timedelta(days=step)
        if is_working_day(cur):
            k += step
    return iso(cur)


def working_days_between(a: str, b: str) -> int:
    """Number of working days from a to b (positive if b is later). Mirrors add_working_days."""
    da, db = d(a), d(b)
    step = 1 if db >= da else -1
    n, cur = 0, da
    while cur != db:
        cur += timedelta(days=step)
        if is_working_day(cur):
            n += step
    return n


def add_days(start: str, n: int) -> str:
    return iso(d(start) + timedelta(days=n))
