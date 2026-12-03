"""Slip analysis and ranking (P6.3-P6.5).

A slip of min / likely / max working days on one node is pushed through three CPM runs. For each
milestone with a target that the node leads to, we report:
- milestone_delay_days: how far past its TARGET the milestone lands (0 if still within target)
- float_before_days: how many days the node can slip before the milestone misses its target
- on_critical_path: whether the node already drives the milestone's current forecast
- chain: the driving path after the likely slip (or, if the slip doesn't drive the milestone,
  the route it would travel)
Every result cites a `computation` source whose inputs are the records behind each chain node.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from foreman.calendar import add_working_days
from foreman.impact import cpm
from foreman.impact.graph import Graph, build_graph, node_for_entity
from foreman.store.db import next_id, tx
from foreman.trust import confidence


class ImpactInputError(ValueError):
    pass


def _range(slip: dict[str, Any] | int | None) -> dict[str, int]:
    if slip is None:
        return {"min": 0, "likely": 0, "max": 0}
    if isinstance(slip, (int, float)):
        v = int(slip)
        return {"min": v, "likely": v, "max": v}
    r = {k: int(slip[k]) for k in ("min", "likely", "max")}
    if not (0 <= r["min"] <= r["likely"] <= r["max"]):
        raise ImpactInputError("slip must satisfy 0 <= min <= likely <= max")
    return r


def _finish_date(g: Graph, ef: int) -> str:
    return add_working_days(g.data_date, ef - 1)


def _sources(g: Graph, chain: list[str]) -> list[dict[str, Any]]:
    seen, inputs = set(), []
    for n in chain:
        src = g.nodes[n].source
        key = (src.get("type"), src.get("ref"))
        if src and key not in seen:
            seen.add(key)
            inputs.append({"type": src["type"], "ref": src["ref"]})
    return [{"type": "computation", "ref": "cpm", "label": "Critical path calculation over Project Alpha schedule",
             "locator": {"inputs": inputs}}]


def analyze(g: Graph, entity_id: str, slip: dict[str, Any] | int | None = None, *,
            milestones: list[str] | None = None, trigger: dict[str, str] | None = None,
            soft: bool | None = None) -> list[dict[str, Any]]:
    """ImpactResult dicts (without impact_id/rank, added when recorded) for each reachable target milestone."""
    node = node_for_entity(g, entity_id)
    if node is None:
        raise ImpactInputError(
            f"{entity_id} is not on the schedule graph (unknown, or an approved submittal with no delivery to track)")
    r = _range(slip)
    soft = (r["min"] != r["max"]) if soft is None else soft
    base = cpm.forward(g)
    runs = {k: cpm.forward(g, {node: v}) for k, v in r.items()}
    out = []
    for m in milestones or sorted(g.targets):
        if m not in g.targets:
            raise ImpactInputError(f"{m} has no target date")
        target = g.targets[m]
        fl_target = cpm.float_to(g, base, m, target)
        if node not in fl_target:
            continue  # this node doesn't lead to this milestone
        fl_forecast = cpm.float_to(g, base, m, base.ef[m])
        chain = cpm.driving_chain(g, runs["likely"], node, m) or cpm.longest_route(g, node, m)
        assumed = sum(1 for n in chain if g.nodes[n].kind == "fabrication" and g.nodes[n].duration == 0)
        lead_from_record = all(g.nodes[n].duration > 0 for n in chain if g.nodes[n].kind == "fabrication")
        out.append({
            "trigger": trigger or {"type": "manual", "ref": entity_id},
            "slip_input_days": r,
            "milestone": m,
            "milestone_delay_days": {k: max(0, runs[k].ef[m] - target) for k in r},
            "float_before_days": fl_target[node],
            "chain": [{"node": n, "kind": g.nodes[n].kind, **({"name": g.nodes[n].name} if g.nodes[n].kind in ("activity", "milestone") else {})}
                      for n in chain],
            "on_critical_path": fl_forecast[node] == 0,
            "rank": None,
            "sources": _sources(g, chain),
            "confidence": confidence.impact(assumed, lead_from_record, soft),
            "_detail": {"node": node, "milestone_forecast_before": _finish_date(g, base.ef[m]),
                        "milestone_forecast_after_likely": _finish_date(g, runs["likely"].ef[m]),
                        "milestone_target": g.target_dates[m],
                        "ef_before": base.ef[m], "ef_after": {k: runs[k].ef[m] for k in r}},
        })
    return out


def fmt_range(r: dict[str, int]) -> str:
    return str(r["min"]) if r["min"] == r["max"] else f"{r['min']}-{r['max']}"


def expected_slip(conn: sqlite3.Connection, g: Graph, entity_id: str, today: str,
                  promise: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """How many working days later than the schedule assumes an item will now arrive.

    The schedule is not re-statused as simulated days pass, so the graph still assumes a late submittal
    starts review at max(data date, required-by date) and a PO delivers on its promised delivery date.
    This works out the real expectation from the evidence, in code:
    - a live (open / at-risk) promise with a date: it arrives within that promise's window, but never before today;
    - a broken promise, or no dated promise: it isn't here yet, so at the earliest it arrives today.
    Returns {"slip": {min, likely, max}, "promise": promise or None, "why": text, "soft": bool}, or None if the item
    isn't one that is still waiting to arrive (already received, or not on the graph).
    """
    from foreman.calendar import add_working_days, working_days_between
    from foreman.impact.cpm import forward
    from foreman.promises.ledger import list_promises

    node = node_for_entity(g, entity_id)
    if node is None:
        return None
    n = g.nodes[node]
    if n.kind == "submittal":
        row = conn.execute("SELECT status FROM submittals WHERE submittal_id=?", (entity_id,)).fetchone()
        if not row or row[0] != "not_submitted":
            return None   # received: its review is already on the schedule
    elif n.kind != "delivery":
        return None
    # When the schedule expects it: the early start from the forward pass. For a PO with no promised date that is
    # after drawing approval and fabrication, not the data date, so it isn't "late" before it is even due.
    planned = forward(g).es[node]
    t = working_days_between(g.data_date, today)
    if promise is None:
        live = [p for p in list_promises(conn, entity_id=entity_id)
                if p["status"] in ("open", "at_risk", "broken") and p["due"]]
        promise = live[-1] if live else None
    if promise and promise["status"] != "broken" and promise["due"]:
        due = promise["due"]
        e = max(working_days_between(g.data_date, due["earliest"]), t)
        l = max(working_days_between(g.data_date, due["latest"]), t)
        when = due["latest"] if due["earliest"] == due["latest"] else f"{due['earliest']} to {due['latest']}"
        why = (f"{promise['promisor']['name']} promised \"{promise['quote']}\" ({when}, {promise['promise_id']}, "
               f"{promise['status'].replace('_', ' ')})")
        soft = e != l
    else:
        e = l = max(t, planned)
        if promise:
            why = (f"{promise['promisor']['name']}'s promise \"{promise['quote']}\" is broken ({promise['promise_id']}) "
                   f"and it still hasn't arrived as of {today}")
        elif t < planned:
            why = f"it isn't due until {add_working_days(g.data_date, planned)} on the current schedule"
        else:
            why = f"it still hasn't arrived as of {today}"
        soft = False
    lo, hi = max(0, e - planned), max(0, l - planned)
    return {"slip": {"min": lo, "likely": (lo + hi) // 2, "max": hi}, "promise": promise, "why": why, "soft": soft}


def rank(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Order by likely milestone delay (desc), then float before target (asc). Sets rank 1..n."""
    ordered = sorted(results, key=lambda x: (-x["milestone_delay_days"]["likely"], x["float_before_days"],
                                             x["trigger"]["ref"], x["milestone"]))
    for i, x in enumerate(ordered, start=1):
        x["rank"] = i
    return ordered


def worst_per_entity(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep one result per entity: the milestone it hurts most."""
    best: dict[str, dict[str, Any]] = {}
    for x in results:
        k = x["trigger"]["ref"]
        cur = best.get(k)
        if cur is None or (x["milestone_delay_days"]["likely"], -x["float_before_days"]) > \
                (cur["milestone_delay_days"]["likely"], -cur["float_before_days"]):
            best[k] = x
    return list(best.values())


def record(conn: sqlite3.Connection, results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Give results IDs and store them (impacts table). Returns shared-format ImpactResults.

    Idempotent: a result identical to one already stored (same trigger, inputs and outcome) gets that one's ID back
    and nothing is written, so building the same report twice gives the same IMP ids and doesn't grow the table.
    A changed result (new evidence, new schedule) gets a new ID, so the history is kept."""
    def _key(d: dict[str, Any]) -> str:
        return json.dumps({k: v for k, v in d.items() if k != "impact_id"}, sort_keys=True)

    stored = []
    pending = []
    for x in results:
        res = {k: v for k, v in x.items() if not k.startswith("_")}
        body = {**res, "detail": x.get("_detail")}
        key = _key(body)
        hit = next((json.loads(r[0])["impact_id"] for r in conn.execute(
            "SELECT json FROM impacts WHERE trigger_ref=? ORDER BY impact_id DESC", (res["trigger"]["ref"],))
            if _key(json.loads(r[0])) == key), None)
        res["impact_id"] = hit
        pending.append((res, body))
        stored.append(res)
    if any(r["impact_id"] is None for r, _ in pending):
        with tx(conn):
            for res, body in pending:
                if res["impact_id"] is None:
                    res["impact_id"] = f"IMP-{next_id(conn, 'impact'):04d}"
                    conn.execute("INSERT INTO impacts VALUES (?,?,?)", (res["impact_id"], res["trigger"]["ref"],
                                                                        json.dumps({**body, "impact_id": res["impact_id"]})))
    return stored


def compute_impact_tool(conn: sqlite3.Connection, inputs: dict[str, Any], today: str) -> dict[str, Any]:
    """Tool handler (T0). inputs: entity_id (or entity_ids), slip_days {min,likely,max} or int, milestone?"""
    g = build_graph(conn)
    ids = inputs.get("entity_ids") or ([inputs["entity_id"]] if inputs.get("entity_id") else [])
    if not ids:
        raise ImpactInputError("compute_impact needs entity_id or entity_ids")
    ms = [inputs["milestone"]] if inputs.get("milestone") else None
    results: list[dict[str, Any]] = []
    for e in ids:
        results += analyze(g, e, inputs.get("slip_days"), milestones=ms,
                           trigger={"type": inputs.get("trigger_type", "manual"), "ref": e})
    ranked = rank(worst_per_entity(results) if len(ids) > 1 else results)
    rows = record(conn, ranked)
    sources = [s for r in rows for s in r["sources"]]
    return {"rows": rows, "sources": sources}
