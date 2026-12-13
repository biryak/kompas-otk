"""Развёртка жгута (plan 10-И П8, Э12, s276) without KOMPAS: the branches of a harness from its wires' routes, laid
flat at their true lengths.

A wire's route is its spline's vertices (assembly frame) and the length along the spline between each two (s276:
IMathCurve3D.GetMetricLength). Nodes: a connector (all its pins — a wire ends at the connector, the pins are its
inside) and each route vertex shared within END_TOL_MM; a branch is the stretch between two nodes with the wires
along it, its length the longest of theirs. The branches must make a tree (a ring of branches cannot be laid flat
without cutting it).

Layout: the longest path is the trunk along +X; a branch leaves its node at 45°, 90°, 135° to the side, alternating
up and down, and goes on straight; its own side branches the same way. Overlaps are told, not untangled."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

END_TOL_MM = 0.01
SIDE_ANGLES = (45.0, -45.0, 90.0, -90.0, 135.0, -135.0, 30.0, -30.0)


@dataclass
class Branch:
    a: int
    b: int
    wires: list[str] = field(default_factory=list)
    lengths: list[float] = field(default_factory=list)

    @property
    def length(self) -> float:
        return max(self.lengths)

    @property
    def drawn(self) -> int:
        """Whole mm, rounded up: a branch is never drawn shorter than its longest wire there."""
        return math.ceil(self.length - 1e-6)


@dataclass
class Topology:
    nodes: list[str]                       # a connector's designator, or "" for a branching point
    branches: list[Branch]
    paths: dict[str, list[Branch]] = field(default_factory=dict)     # a wire's branches, end to end

    def wire_mm(self, name: str) -> int:
        """A wire's length along the развёртка: its branches as drawn (whole mm up each)."""
        return sum(b.drawn for b in self.paths.get(name, []))


def topology(wires: list[dict[str, Any]], tol: float = END_TOL_MM) -> Topology:
    """`wires`: {name, points: [[x, y, z], …], segments: [mm, …] (one fewer), ends: (address | None, address |
    None)}. ValueError naming a ring of branches or a wire whose route is not read."""
    nodes: list[str] = []
    where: list[tuple[float, float, float]] = []
    by_conn: dict[str, int] = {}

    def node_at(p: Any, conn: str | None) -> int:
        if conn:
            if conn not in by_conn:
                by_conn[conn] = len(nodes)
                nodes.append(conn)
                where.append(tuple(p))
            return by_conn[conn]
        for k, q in enumerate(where):
            if not nodes[k] and math.dist(p, q) <= tol:
                return k
        nodes.append("")
        where.append(tuple(p))
        return len(nodes) - 1

    branches: dict[tuple[int, int], Branch] = {}
    routes: list[tuple[dict[str, Any], list[int]]] = []
    users: dict[int, set[str]] = {}
    for w in wires:
        pts, segs = w["points"], w["segments"]
        if len(pts) < 2 or len(segs) != len(pts) - 1:
            raise ValueError(f"wire {w['name']}: its route is not read")
        ends = w.get("ends") or (None, None)
        conns = [ends[0].split(":")[0] if ends[0] else None] + [None] * (len(pts) - 2) + \
                [ends[1].split(":")[0] if ends[1] else None]
        ids = [node_at(p, c) for p, c in zip(pts, conns, strict=True)]
        if not conns[0]:
            ids[0] = node_at(pts[0], f"?{w['name']}:a")         # a free end ends its own stretch
        if not conns[-1]:
            ids[-1] = node_at(pts[-1], f"?{w['name']}:b")
        for k in ids:
            users.setdefault(k, set()).add(w["name"])
        routes.append((w, ids))
    # pass 67 F-C6: a node is a connector or a point two wires or more share; a wire's own route points are no
    # nodes — its length through them goes to the stretch between the nodes (two wires from two pins of XT1 through
    # their own points to a shared one make ONE branch XT1–node, not a ring)
    real = {k for k in range(len(nodes)) if nodes[k] or len(users.get(k, ())) > 1}
    paths: dict[str, list[Branch]] = {}
    for w, ids in routes:
        start, acc = ids[0], 0.0
        for k in range(1, len(ids)):
            acc += float(w["segments"][k - 1])
            if ids[k] not in real:
                continue
            a, b, length = start, ids[k], acc
            start, acc = ids[k], 0.0
            if a == b:
                continue                   # a jumper inside one connector: not a branch
            key = (min(a, b), max(a, b))
            br = branches.setdefault(key, Branch(*key))
            br.wires.append(w["name"])
            br.lengths.append(length)
            paths.setdefault(w["name"], []).append(br)
    keep = sorted({k for br in branches.values() for k in (br.a, br.b)})
    renum = {k: i for i, k in enumerate(keep)}
    nodes = ["" if nodes[k].startswith("?") else nodes[k] for k in keep]
    for br in branches.values():
        br.a, br.b = renum[br.a], renum[br.b]
    parent = list(range(len(nodes)))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for br in branches.values():
        ra, rb = find(br.a), find(br.b)
        if ra == rb:
            raise ValueError(f"the branches of wires {', '.join(sorted(set(br.wires)))} close a ring (two routes "
                             "between the same connectors or shared points): a harness laid flat is a tree — let the "
                             "wires of one bundle pass the same shared points")
        parent[ra] = rb
    return Topology(nodes, list(branches.values()), paths)


def _adj(t: Topology) -> dict[int, list[tuple[int, Branch]]]:
    adj: dict[int, list[tuple[int, Branch]]] = {k: [] for k in range(len(t.nodes))}
    for br in t.branches:
        adj[br.a].append((br.b, br))
        adj[br.b].append((br.a, br))
    return adj


def _farthest(adj: dict[int, list[tuple[int, Branch]]], start: int, banned: set[int]) -> tuple[float, list[int]]:
    """The longest path from `start` not entering `banned`: (length, nodes)."""
    best = (0.0, [start])
    stack = [(start, -1, 0.0, [start])]
    while stack:
        n, prev, d, path = stack.pop()
        if d > best[0]:
            best = (d, path)
        for m, br in adj[n]:
            if m != prev and m not in banned:
                stack.append((m, n, d + br.drawn, [*path, m]))
    return best


@dataclass
class Flat:
    xy: dict[int, tuple[float, float]]
    trunk: list[int]
    overlaps: list[tuple[str, str]]


def layout(t: Topology) -> Flat:
    """The tree flat in X–Y, every branch at its length in whole mm up (Branch.drawn); several trees (no shared
    route) side by side in Y."""
    adj = _adj(t)
    xy: dict[int, tuple[float, float]] = {}
    trunk: list[int] = []
    y0 = 0.0
    for comp_start in range(len(t.nodes)):
        if comp_start in xy or not adj[comp_start]:
            continue
        _, p = _farthest(adj, comp_start, set())
        _, path = _farthest(adj, p[-1], set())
        if not trunk:
            trunk = path
        xy[path[0]] = (0.0, y0)
        _lay(adj, path, 0.0, xy)
        y0 = min(v[1] for v in xy.values()) - 60.0
    for k in range(len(t.nodes)):
        xy.setdefault(k, (0.0, y0))
    return Flat(xy, trunk, _overlaps(t, xy))


def _lay(adj: dict[int, list[tuple[int, Branch]]], path: list[int], ang: float,
         xy: dict[int, tuple[float, float]]) -> None:
    """Lay `path` (its first node placed) straight at `ang`, then the side branches of each of its nodes."""
    rad = math.radians(ang)
    for k in range(1, len(path)):
        br = next(b for m, b in adj[path[k - 1]] if m == path[k])
        x, y = xy[path[k - 1]]
        xy[path[k]] = (x + br.drawn * math.cos(rad), y + br.drawn * math.sin(rad))
    for n in path:
        sides = 0
        for m, _ in adj[n]:
            if m in xy:
                continue
            _, sub = _farthest(adj, m, set(xy))
            a = ang + SIDE_ANGLES[sides % len(SIDE_ANGLES)]
            sides += 1
            first = next(b for mm, b in adj[n] if mm == m)
            x, y = xy[n]
            r = math.radians(a)
            xy[m] = (x + first.drawn * math.cos(r), y + first.drawn * math.sin(r))
            _lay(adj, sub, a, xy)


def _cross(p1: tuple[float, float], p2: tuple[float, float], q1: tuple[float, float],
           q2: tuple[float, float]) -> bool:
    def o(a: tuple[float, float], b: tuple[float, float], c: tuple[float, float]) -> float:
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    d1, d2, d3, d4 = o(q1, q2, p1), o(q1, q2, p2), o(p1, p2, q1), o(p1, p2, q2)
    return d1 * d2 < 0 and d3 * d4 < 0


def _overlaps(t: Topology, xy: dict[int, tuple[float, float]]) -> list[tuple[str, str]]:
    out = []
    bs = t.branches
    for i in range(len(bs)):
        for j in range(i + 1, len(bs)):
            if {bs[i].a, bs[i].b} & {bs[j].a, bs[j].b}:
                continue
            if _cross(xy[bs[i].a], xy[bs[i].b], xy[bs[j].a], xy[bs[j].b]):
                out.append((label(t, bs[i]), label(t, bs[j])))
    return out


def label(t: Topology, br: Branch) -> str:
    def name(k: int) -> str:
        return t.nodes[k] or f"узел {k}"
    return f"{name(br.a)}–{name(br.b)}"
