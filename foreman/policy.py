"""Follow-up and escalation policy (D-18, docs/05-ARCHITECTURE.md section 5a; P3.13).

The model decides WHAT a wait step waits for (wait.condition). This module decides WHEN to
act if nothing arrives: it always sets wait.deadline_sim_date and wait.on_timeout, overwriting
anything the model put there. Change timings here, never in a prompt.
"""

from __future__ import annotations

from typing import Any

from foreman.calendar import add_working_days

FOLLOW_UP_POLICY: dict[str, dict[str, int] | None] = {
    "reply_from": {"wait_wd": 3, "max_rounds": 2},
    "document_received": {"wait_wd": 3, "max_rounds": 2},
    "days_elapsed": None,  # plain pause: no follow-up, the plan just continues
}

# D-22: after a vendor has pushed its date for the same item back this many times, a new date no longer moves the
# wait deadline (chasing and escalation carry on as normal) and the report asks a person to step in.
MAX_DATE_SLIPS = 2

# Retry policy for failing tools (F-19): attempts per sim day and the wall-clock backoff between them.
RETRY_ATTEMPTS_PER_DAY = 3
RETRY_BACKOFF_SECONDS = (1, 2)  # waits before attempt 2 and attempt 3 (scaled by FOREMAN_RETRY_SCALE)
RETRY_DAYS = 2  # the day it first fails, plus one retry on the next working day; then needs a human


def fill_wait(wait: dict[str, Any], start_sim_date: str, round_: int = 1,
              promise_latest_due: str | None = None) -> dict[str, Any]:
    """Return a copy of `wait` with deadline and on_timeout set from policy."""
    cond = dict(wait.get("condition") or {})
    kind = cond.get("kind")
    if kind not in FOLLOW_UP_POLICY:
        raise ValueError(f"unknown wait condition kind {kind!r}")
    rule = FOLLOW_UP_POLICY[kind]
    if rule is None:
        days = int(cond.get("days") or 1)
        return {"condition": cond, "deadline_sim_date": add_working_days(start_sim_date, days),
                "on_timeout": {"action": "continue"}}
    deadline = add_working_days(start_sim_date, rule["wait_wd"])
    if promise_latest_due:
        # An open promise moves the deadline to its latest due date + 1 working day.
        deadline = add_working_days(promise_latest_due, 1)
    if round_ < rule["max_rounds"]:
        on_timeout = {"action": "follow_up", "next_round": round_ + 1, "escalate_after_round": rule["max_rounds"]}
    else:
        on_timeout = {"action": "escalate", "escalate_after_round": rule["max_rounds"]}
    return {"condition": cond, "deadline_sim_date": deadline, "on_timeout": on_timeout}
