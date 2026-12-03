"""Impact Graph structure (P6.1): schedule activities plus derived supply-chain nodes.

Built from the database (so schedule_change / po_change events are reflected), following the
rules written in data/project_alpha/project.json:

- approved submittal with a PO   -> DEL-<po> (1 wd, start >= promised delivery) -> install activity
- approved submittal, no PO      -> nothing
- not approved, with a PO        -> <submittal> review -> FAB-<po> -> DEL-<po> (1 wd) -> install activity
- not approved, no PO            -> <submittal> review -> install activity
- review node start: not_submitted -> >= max(data date, required_by); under_review -> data date,
  with duration = review days left.

Working day 0 is the project data date. Round 1 simplification: progress during the
simulation is not re-statused into the schedule; slips come in as explicit inputs.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field

from foreman.calendar import working_days_between


@dataclass
class Node:
    id: str
    kind: str                 # submittal | fabrication | delivery | activity | milestone
    duration: int
    name: str = ""
    min_start: int = 0        # start-no-earlier-than, as a working-day index
    source: dict = field(default_factory=dict)   # what record this node comes from (for citations)


@dataclass
class Graph:
    data_date: str
    nodes: dict[str, Node]
    preds: dict[str, list[tuple[str, int]]]     # node -> [(predecessor, lag)]
    succs: dict[str, list[tuple[str, int]]]
    targets: dict[str, int]                     # milestone -> target index (EF must be <= this)
    target_dates: dict[str, str]

    def add_link(self, a: str, b: str, lag: int = 0) -> None:
        self.preds[b].append((a, lag))
        self.succs[a].append((b, lag))


def _idx(data_date: str, d: str) -> int:
    return working_days_between(data_date, d)


def build_graph(conn: sqlite3.Connection) -> Graph:
    meta = {r[0]: json.loads(r[1]) for r in conn.execute("SELECT key, value_json FROM project_meta")}
    dd = meta["data_date"]
    nodes: dict[str, Node] = {}
    for a in conn.execute("SELECT * FROM activities"):
        kind = "milestone" if a["is_milestone"] else "activity"
        nodes[a["activity_id"]] = Node(a["activity_id"], kind, int(a["duration_wd"]), a["name"],
                                       source={"type": "activity", "ref": a["activity_id"]})
    g = Graph(dd, nodes, {n: [] for n in nodes}, {n: [] for n in nodes}, {}, {})

    def add(node: Node) -> None:
        g.nodes[node.id] = node
        g.preds.setdefault(node.id, [])
        g.succs.setdefault(node.id, [])

    for l in conn.execute("SELECT * FROM activity_links"):
        g.add_link(l["pred_id"], l["succ_id"], int(l["lag_wd"]))

    pos = {p["po_id"]: dict(p) for p in conn.execute("SELECT * FROM pos")}
    for s in conn.execute("SELECT * FROM submittals ORDER BY submittal_id"):
        po = pos.get(s["linked_po_id"]) if s["linked_po_id"] else None
        install = s["linked_activity_id"]
        if s["status"] == "approved":
            if po and po["promised_delivery_sim_date"]:
                d = f"DEL-{po['po_id']}"
                add(Node(d, "delivery", 1, f"Delivery of {po['description']}",
                         min_start=max(0, _idx(dd, po["promised_delivery_sim_date"])),
                         source={"type": "po", "ref": po["po_id"]}))
                g.add_link(d, install)
            continue
        sid = s["submittal_id"]
        if s["status"] in ("under_review", "submitted") and s["submitted_sim_date"]:
            sub = _idx(dd, s["submitted_sim_date"])
            if sub > 0:   # received during the simulation: its review starts the day it arrived
                dur, start = int(s["review_days"]), sub
            else:
                dur, start = max(0, int(s["review_days"]) + sub), 0
        else:
            dur, start = int(s["review_days"]), max(0, _idx(dd, s["required_by_sim_date"]))
        add(Node(sid, "submittal", dur, f"Submittal review: {s['description']}", min_start=start,
                 source={"type": "submittal", "ref": sid}))
        if po:
            f, d = f"FAB-{po['po_id']}", f"DEL-{po['po_id']}"
            add(Node(f, "fabrication", int(po["fab_after_approval_wd"] or 0), f"Fabrication: {po['description']}",
                     source={"type": "po", "ref": po["po_id"]}))
            add(Node(d, "delivery", 1, f"Delivery of {po['description']}", source={"type": "po", "ref": po["po_id"]}))
            g.add_link(sid, f)
            g.add_link(f, d)
            g.add_link(d, install)
        else:
            g.add_link(sid, install)

    for m in meta.get("milestones", []):
        if m.get("target_date"):
            g.targets[m["activity_id"]] = _idx(dd, m["target_date"]) + 1
            g.target_dates[m["activity_id"]] = m["target_date"]
    return g


def node_for_entity(g: Graph, entity_id: str) -> str | None:
    """Map a submittal / PO / activity id to the graph node a slip applies to."""
    if entity_id in g.nodes:
        return entity_id
    if f"DEL-{entity_id}" in g.nodes:   # a PO: its delivery
        return f"DEL-{entity_id}"
    return None
