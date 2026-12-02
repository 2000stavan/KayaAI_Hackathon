"""Confidence from checks the code ran (D-08, D-16; docs/05-ARCHITECTURE.md section 6).

score = product of factors (promises, impacts, plan steps); report lines take the minimum.
Bands: >= 0.80 high, 0.50-0.79 medium (flagged), < 0.50 low -> needs_human.
Every result carries `basis` so the score can be explained. Factors are first guesses, to be
tuned on Friday (see the tuning note in 05 section 6).
"""

from __future__ import annotations

from typing import Any

HIGH, MEDIUM = 0.80, 0.50


def band(score: float) -> str:
    return "high" if score >= HIGH else "medium" if score >= MEDIUM else "low"


def from_factors(basis: list[tuple[str, str, float]]) -> dict[str, Any]:
    score = 1.0
    for _, _, f in basis:
        score *= f
    score = round(score, 2)
    return {"score": score, "band": band(score), "needs_human": score < MEDIUM,
            "basis": [{"check": c, "result": r, "factor": f} for c, r, f in basis]}


def minimum(confs: list[dict[str, Any]]) -> dict[str, Any]:
    """Report lines: as confident as their weakest input."""
    if not confs:
        return from_factors([])
    low = min(confs, key=lambda c: c["score"])
    return {**low, "basis": [{"check": "weakest_input", "result": f"min of {len(confs)}", "factor": low["score"]}]}


# Promise factors (05 section 6). A quote that isn't found word for word never gets a score:
# the promise is rejected outright.
PROMISE_DUE = {"exact": 1.0, "soft_range": 0.75, "unparseable": 0.4}
PROMISE_ENTITY = {"explicit_id": 1.0, "vendor_and_keywords": 0.8, "no_match": 0.4}
PROMISE_PROMISOR = {"known_contact": 1.0, "unknown_sender": 0.7}


def promise(due: str, entity: str, promisor: str) -> dict[str, Any]:
    return from_factors([("quote_verbatim", "pass", 1.0), ("due_date", due, PROMISE_DUE[due]),
                         ("entity_link", entity, PROMISE_ENTITY[entity]),
                         ("promisor", promisor, PROMISE_PROMISOR[promisor])])


# Impact factors (05 section 6)
IMPACT_ASSUMED_LINK = 0.7
IMPACT_DEFAULT_LEAD_TIME = 0.6
IMPACT_SOFT_SLIP = 0.85


def impact(assumed_links: int, lead_time_from_record: bool, soft_slip: bool) -> dict[str, Any]:
    basis = [("chain_in_schedule_data", "complete" if assumed_links == 0 else f"{assumed_links} assumed link(s)",
              round(IMPACT_ASSUMED_LINK ** assumed_links, 4)),
             ("lead_time_source", "po_record" if lead_time_from_record else "default", 1.0 if lead_time_from_record else IMPACT_DEFAULT_LEAD_TIME),
             ("slip_input", "soft_range" if soft_slip else "exact", IMPACT_SOFT_SLIP if soft_slip else 1.0)]
    return from_factors(basis)
