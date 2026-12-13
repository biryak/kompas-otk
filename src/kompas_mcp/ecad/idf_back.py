"""The way back to ECAD (plan 10-И П4): the board sketch's line segments / arcs / circles into IDF loops and holes,
a component's placement matrix into an IDF placement. No KOMPAS.

IDF 3.0 (4.1.4): a loop is points (loop, x, y, angle); the angle of a point is the sweep of the arc that ENDS there
(positive counter-clockwise, 0 a straight segment, 360 a circle whose centre is the point before). Loop 0 is the
outline (counter-clockwise), the other loops cut-outs (clockwise); the first point is repeated at the end.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .outline import Point, loop_area

TOL_MM = 1e-3            # sketch ends closer than this are one point


@dataclass(frozen=True)
class Edge:
    """A segment (sweep 0) or an arc (sweep ≠ 0, degrees, + counter-clockwise) from (x0, y0) to (x1, y1)."""
    x0: float
    y0: float
    x1: float
    y1: float
    sweep: float = 0.0

    def reversed(self) -> Edge:
        return Edge(self.x1, self.y1, self.x0, self.y0, -self.sweep)


class LoopError(ValueError):
    """The sketch lines do not close into loops; the message says where."""


def arc_edge(xc: float, yc: float, r: float, a1: float, a2: float, clockwise: bool) -> Edge:
    """An IArc (angles in degrees; KOMPAS Direction True = clockwise, s-dbg_arc_dir) as an Edge."""
    sweep = (a1 - a2) % 360 if clockwise else (a2 - a1) % 360
    if sweep < 1e-9:
        sweep = 360.0
    p0 = (xc + r * math.cos(math.radians(a1)), yc + r * math.sin(math.radians(a1)))
    p1 = (xc + r * math.cos(math.radians(a2)), yc + r * math.sin(math.radians(a2)))
    return Edge(p0[0], p0[1], p1[0], p1[1], -sweep if clockwise else sweep)


def _same(ax: float, ay: float, bx: float, by: float) -> bool:
    return abs(ax - bx) <= TOL_MM and abs(ay - by) <= TOL_MM


def chain(edges: list[Edge]) -> list[list[Edge]]:
    """Closed chains of the edges, each in walking order. An end met by no other edge (an open contour, a stray
    line) is a LoopError naming the point."""
    left = list(edges)
    out: list[list[Edge]] = []
    while left:
        cur = [left.pop(0)]
        while not _same(cur[-1].x1, cur[-1].y1, cur[0].x0, cur[0].y0):
            x, y = cur[-1].x1, cur[-1].y1
            k = next((i for i, e in enumerate(left) if _same(e.x0, e.y0, x, y) or _same(e.x1, e.y1, x, y)), None)
            if k is None:
                raise LoopError(f"the board contour is open at ({x:.3f}; {y:.3f}): no line goes on from there")
            e = left.pop(k)
            cur.append(e if _same(e.x0, e.y0, x, y) else e.reversed())
        out.append(cur)
    return out


def _points(loop_no: int, edges: list[Edge]) -> list[Point]:
    pts: list[Point] = [(loop_no, edges[0].x0, edges[0].y0, 0.0)]
    pts += [(loop_no, e.x1, e.y1, e.sweep) for e in edges]
    return pts


def _signed(edges: list[Edge]) -> float:
    """Signed area (+ counter-clockwise) of a closed chain, arcs included."""
    s = 0.0
    for e in edges:
        s += (e.x0 * e.y1 - e.x1 * e.y0) / 2
        if abs(e.sweep) > 1e-9:
            th = math.radians(e.sweep)
            r = math.hypot(e.x1 - e.x0, e.y1 - e.y0) / (2 * abs(math.sin(th / 2)))
            s += math.copysign(r * r / 2 * (abs(th) - math.sin(abs(th))), th)
    return s


def outline_points(edges: list[Edge], circles: list[tuple[float, float, float]] = ()) -> list[Point]:
    """IDF outline points: the closed chains (+ circles given as cut-outs) — the largest is loop 0 turned
    counter-clockwise, the others cut-outs turned clockwise."""
    chains = chain(edges)
    loops: list[tuple[float, list[Point]]] = []
    for ch in chains:
        if _signed(ch) < 0:
            ch = [e.reversed() for e in reversed(ch)]
        loops.append((abs(_signed(ch)), [(0, *p[1:]) for p in _points(0, ch)]))
    for xc, yc, r in circles:
        loops.append((math.pi * r * r, [(0, xc, yc, 0.0), (0, xc + r, yc, -360.0)]))
    if not loops:
        raise LoopError("the board sketch has no contour")
    loops.sort(key=lambda t: -t[0])
    out: list[Point] = []
    for n, (_, pts) in enumerate(loops):
        if n == 0 and len(pts) == 2:
            pts = [pts[0], (0, pts[1][1], pts[1][2], 360.0)]
        elif n > 0 and len(pts) > 2:            # a cut-out walks clockwise
            rev = list(reversed(pts))
            pts = [(0, rev[0][1], rev[0][2], 0.0)] + [(0, rev[i + 1][1], rev[i + 1][2], -rev[i][3])
                                                         for i in range(len(rev) - 1)]
        out += [(n, x, y, a) for _, x, y, a in pts]
    return out


def outline_area(outline: list[Point]) -> float:
    from .outline import loops
    ls = loops(outline)
    return loop_area(ls[0]) - sum(loop_area(v) for k, v in ls.items() if k != 0)


def local(m: list[float], board: list[float]) -> list[float]:
    """A component's IPlacement3D matrix (rows: X, Y, Z axes, origin; point' = point · M) in the board part's own
    axes: M · B⁻¹ — the user may have moved the whole unit."""
    rb = [board[0:3], board[4:7], board[8:11]]
    tb = board[12:15]
    rows = [m[0:3], m[4:7], m[8:11]]
    o = [m[12] - tb[0], m[13] - tb[1], m[14] - tb[2]]

    def to_board(v: list[float]) -> list[float]:          # v · Rbᵀ
        return [sum(v[k] * rb[j][k] for k in range(3)) for j in range(3)]

    rx, ry, rz, oo = (to_board(v) for v in (*rows, o))
    return [*rx, 0.0, *ry, 0.0, *rz, 0.0, *oo, 1.0]


def placement(m: list[float], thickness: float) -> tuple[float, float, float, float, str]:
    """(x, y, z above its side's surface, rotation deg, TOP | BOTTOM) of a board-frame matrix; the reverse of
    com_ecad.placement_matrix (s257)."""
    top = m[10] > 0
    rot = math.degrees(math.atan2(m[1] if top else -m[1], m[0])) % 360
    if abs(rot - 360) < 1e-6:
        rot = 0.0
    z = m[14] - thickness if top else -m[14]
    return m[12], m[13], z, rot, "TOP" if top else "BOTTOM"


def tilted(m: list[float]) -> bool:
    """The component's Z axis is not along the board's normal: IDF cannot say it."""
    return abs(abs(m[10]) - 1.0) > 1e-6
