"""Critical Path Method over the Impact Graph (P6.2). Deterministic code, no model involved.

Conventions (project.json `scheduling_conventions`): working-day indices from the data date;
EF = ES + duration; EF = k means "finished at the end of working day k-1"; finish-to-start links
with lag; a node starts no earlier than its min_start.
"""

from __future__ import annotations

from dataclasses import dataclass

from foreman.impact.graph import Graph


class CycleError(ValueError):
    pass


@dataclass
class Pass:
    es: dict[str, int]
    ef: dict[str, int]


def topo_order(g: Graph) -> list[str]:
    indeg = {n: len(g.preds[n]) for n in g.nodes}
    ready = sorted(n for n, d in indeg.items() if d == 0)
    order: list[str] = []
    while ready:
        n = ready.pop(0)
        order.append(n)
        for s, _ in sorted(g.succs[n]):
            indeg[s] -= 1
            if indeg[s] == 0:
                ready.append(s)
        ready.sort()
    if len(order) != len(g.nodes):
        raise CycleError("schedule has a dependency loop")
    return order


def forward(g: Graph, extra_delay: dict[str, int] | None = None) -> Pass:
    """Early dates. `extra_delay` makes a node finish N working days later (a slip)."""
    extra = extra_delay or {}
    es: dict[str, int] = {}
    ef: dict[str, int] = {}
    for n in topo_order(g):
        node = g.nodes[n]
        start = max([node.min_start] + [ef[p] + lag for p, lag in g.preds[n]])
        es[n] = start
        ef[n] = start + node.duration + extra.get(n, 0)
    return Pass(es, ef)


def float_to(g: Graph, p: Pass, milestone: str, finish_limit: int) -> dict[str, int]:
    """Total float of every node that leads to `milestone`, if the milestone may finish by
    `finish_limit` (its target index, or its current EF for criticality). Nodes that don't
    lead to the milestone are absent."""
    late_finish: dict[str, int] = {milestone: finish_limit}
    for n in reversed(topo_order(g)):
        if n == milestone:
            continue
        cands = [late_finish[s] - g.nodes[s].duration - lag for s, lag in g.succs[n] if s in late_finish]
        if cands:
            late_finish[n] = min(cands)
    return {n: lf - p.ef[n] for n, lf in late_finish.items()}


def driving_chain(g: Graph, p: Pass, start: str, milestone: str) -> list[str] | None:
    """Path from `start` to `milestone` where every link is driving (successor starts exactly when
    this node finishes). None if the slip doesn't drive the milestone. Ties broken by node id."""
    def walk(n: str, path: list[str]) -> list[str] | None:
        if n == milestone:
            return path
        for s, lag in sorted(g.succs[n]):
            if p.es[s] == p.ef[n] + lag:
                found = walk(s, path + [s])
                if found:
                    return found
        return None

    return walk(start, [start])


def longest_route(g: Graph, start: str, milestone: str) -> list[str] | None:
    """The longest path from start to milestone (the route a slip would travel). None if unreachable."""
    best: dict[str, tuple[int, list[str]]] = {}

    def visit(n: str) -> tuple[int, list[str]] | None:
        if n == milestone:
            return (0, [n])
        if n in best:
            return best[n]
        options = []
        for s, lag in sorted(g.succs[n]):
            r = visit(s)
            if r is not None:
                options.append((r[0] + g.nodes[s].duration + lag, [n] + r[1]))
        res = max(options, key=lambda o: o[0]) if options else None
        if res is not None:
            best[n] = res
        return res

    r = visit(start)
    return r[1] if r else None
