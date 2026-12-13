"""Pure 2D distances between drawn objects (R3 blocker 14, lessons 22/1 and 32/10 step Ч1.22: «измерить расстояние
между объектами» on a drawing — KOMPAS's API7 has no 2D measurer). Exact, no sampling: the minimum between two curves
is at an intersection (0), on the line of the centres (two arcs), at the foot of a radius on a line (an arc and a
segment), or at an end point of one of them.

Primitives: ("point", (x, y)), ("segment", (x1, y1), (x2, y2)), ("arc", (xc, yc), r, start_deg, sweep_deg) — sweep
counter-clockwise, 360 = a full circle.
"""

from __future__ import annotations

import math
from typing import Any

Pt = tuple[float, float]
_EPS = 1e-12


def point(x: float, y: float) -> tuple[Any, ...]:
    return ("point", (float(x), float(y)))


def segment(x1: float, y1: float, x2: float, y2: float) -> tuple[Any, ...]:
    return ("segment", (float(x1), float(y1)), (float(x2), float(y2)))


def arc(xc: float, yc: float, r: float, a1: float = 0.0, a2: float = 360.0, ccw: bool = True) -> tuple[Any, ...]:
    """An arc from a1 to a2 (degrees), counter-clockwise unless ccw is False; a1 == a2 or a full turn = a circle."""
    if not ccw:
        a1, a2 = a2, a1
    sweep = (a2 - a1) % 360.0
    if sweep < 1e-9:
        sweep = 360.0
    return ("arc", (float(xc), float(yc)), float(r), a1 % 360.0, sweep)


def _d(p: Pt, q: Pt) -> float:
    return math.hypot(p[0] - q[0], p[1] - q[1])


def _on_arc(a: tuple[Any, ...], ang: float) -> bool:
    _, _, _, start, sweep = a
    return sweep >= 360.0 - 1e-9 or (ang - start) % 360.0 <= sweep + 1e-9


def _at(a: tuple[Any, ...], ang: float) -> Pt:
    (cx, cy), r = a[1], a[2]
    t = math.radians(ang)
    return (cx + r * math.cos(t), cy + r * math.sin(t))


def _ends(a: tuple[Any, ...]) -> list[Pt]:
    return [] if a[4] >= 360.0 - 1e-9 else [_at(a, a[3]), _at(a, a[3] + a[4])]


def _angle(c: Pt, p: Pt) -> float:
    return math.degrees(math.atan2(p[1] - c[1], p[0] - c[0])) % 360.0


def _pt_seg(p: Pt, s: tuple[Any, ...]) -> tuple[float, Pt]:
    a, b = s[1], s[2]
    dx, dy = b[0] - a[0], b[1] - a[1]
    ll = dx * dx + dy * dy
    t = 0.0 if ll < _EPS else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / ll))
    q = (a[0] + t * dx, a[1] + t * dy)
    return _d(p, q), q


def _pt_arc(p: Pt, a: tuple[Any, ...]) -> tuple[float, Pt]:
    c, r = a[1], a[2]
    if _d(p, c) > _EPS and _on_arc(a, _angle(c, p)):
        q = _at(a, _angle(c, p))
        return _d(p, q), q
    best = min(((_d(p, q), q) for q in _ends(a)), default=None)
    if best is None:                                 # p at the centre of a circle: any point is r away
        return r, _at(a, 0.0)
    return best


def _pt(p: Pt, other: tuple[Any, ...]) -> tuple[float, Pt]:
    if other[0] == "point":
        return _d(p, other[1]), other[1]
    return _pt_seg(p, other) if other[0] == "segment" else _pt_arc(p, other)


def _seg_cross(s: tuple[Any, ...], u: tuple[Any, ...]) -> Pt | None:
    (x1, y1), (x2, y2), (x3, y3), (x4, y4) = s[1], s[2], u[1], u[2]
    den = (x2 - x1) * (y4 - y3) - (y2 - y1) * (x4 - x3)
    if abs(den) < _EPS:
        return None
    t = ((x3 - x1) * (y4 - y3) - (y3 - y1) * (x4 - x3)) / den
    v = ((x3 - x1) * (y2 - y1) - (y3 - y1) * (x2 - x1)) / den
    if -1e-12 <= t <= 1 + 1e-12 and -1e-12 <= v <= 1 + 1e-12:
        return (x1 + t * (x2 - x1), y1 + t * (y2 - y1))
    return None


def _line_circle(s: tuple[Any, ...], a: tuple[Any, ...]) -> list[Pt]:
    """The points where the SEGMENT meets the full circle of a."""
    (x1, y1), (x2, y2) = s[1], s[2]
    (cx, cy), r = a[1], a[2]
    dx, dy = x2 - x1, y2 - y1
    fx, fy = x1 - cx, y1 - cy
    qa, qb, qc = dx * dx + dy * dy, 2 * (fx * dx + fy * dy), fx * fx + fy * fy - r * r
    disc = qb * qb - 4 * qa * qc
    if qa < _EPS or disc < 0:
        return []
    out = []
    for sgn in (-1.0, 1.0):
        t = (-qb + sgn * math.sqrt(disc)) / (2 * qa)
        if -1e-12 <= t <= 1 + 1e-12:
            out.append((x1 + t * dx, y1 + t * dy))
    return out


def _circle_circle(a: tuple[Any, ...], b: tuple[Any, ...]) -> list[Pt]:
    (x0, y0), r0, (x1, y1), r1 = a[1], a[2], b[1], b[2]
    d = math.hypot(x1 - x0, y1 - y0)
    if d < _EPS or d > r0 + r1 + 1e-12 or d < abs(r0 - r1) - 1e-12:
        return []
    k = (r0 * r0 - r1 * r1 + d * d) / (2 * d)
    h = math.sqrt(max(0.0, r0 * r0 - k * k))
    mx, my = x0 + k * (x1 - x0) / d, y0 + k * (y1 - y0) / d
    return [(mx + sgn * h * (y1 - y0) / d, my - sgn * h * (x1 - x0) / d) for sgn in (1.0, -1.0)]


def distance(p: tuple[Any, ...], q: tuple[Any, ...]) -> tuple[float, Pt, Pt]:
    """The minimum distance between two primitives and the closest points (on p, on q)."""
    kinds = (p[0], q[0])
    if p[0] == "point":
        dist, b = _pt(p[1], q)
        return dist, p[1], b
    if q[0] == "point":
        dist, a = _pt(q[1], p)
        return dist, a, q[1]
    cands: list[tuple[float, Pt, Pt]] = []
    if kinds == ("segment", "segment"):
        x = _seg_cross(p, q)
        if x is not None:
            return 0.0, x, x
    if "arc" in kinds and "segment" in kinds:
        s, a = (p, q) if p[0] == "segment" else (q, p)
        for x in _line_circle(s, a):
            if _on_arc(a, _angle(a[1], x)):
                return 0.0, x, x
        # the foot of the radius on the segment's line: both ways along it
        dist_c, foot = _pt_seg(a[1], s)
        if dist_c > _EPS:
            for sgn in (1.0, -1.0):
                ang = _angle(a[1], foot) if sgn > 0 else (_angle(a[1], foot) + 180.0) % 360.0
                if _on_arc(a, ang):
                    on_a = _at(a, ang)
                    dd, on_s = _pt_seg(on_a, s)
                    cands.append((dd, on_s, on_a) if s is p else (dd, on_a, on_s))
    if kinds == ("arc", "arc"):
        for x in _circle_circle(p, q):
            if _on_arc(p, _angle(p[1], x)) and _on_arc(q, _angle(q[1], x)):
                return 0.0, x, x
        if _d(p[1], q[1]) > _EPS:                    # the line of the centres: each arc both ways
            ang = _angle(p[1], q[1])
            for ap in (ang, (ang + 180.0) % 360.0):
                for aq in (ang, (ang + 180.0) % 360.0):
                    if _on_arc(p, ap) and _on_arc(q, aq):
                        cands.append((_d(_at(p, ap), _at(q, aq)), _at(p, ap), _at(q, aq)))
    ends_p = [p[1], p[2]] if p[0] == "segment" else _ends(p)
    ends_q = [q[1], q[2]] if q[0] == "segment" else _ends(q)
    for e in ends_p:
        dd, b = _pt(e, q)
        cands.append((dd, e, b))
    for e in ends_q:
        dd, a = _pt(e, p)
        cands.append((dd, a, e))
    if not cands:                                    # two full circles with one centre
        rp, rq = p[2], q[2]
        return abs(rp - rq), _at(p, 0.0), _at(q, 0.0)
    return min(cands, key=lambda c: c[0])
