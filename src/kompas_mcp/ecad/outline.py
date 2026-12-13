"""IDF outlines (board, cut-outs, package) into sketch entities and areas. No KOMPAS.

An IDF loop is a list of points (loop, x, y, angle). A point with angle 0 ends a straight segment from the point
before; a non-zero angle ends an ARC from the point before, swept by that angle (degrees, positive counter-clockwise);
360 makes a full CIRCLE whose centre is the point before and whose radius reaches this point (IDF 3.0, 4.1.4).
Loop 0 of a board is its outline, any other loop a cut-out (s253: the Mentor sample has a cut-out loop 1 and seven
arcs; the Rele capacitor ECAP6 is a 360° circle).
"""

from __future__ import annotations

import math
from typing import Any

Point = tuple[int, float, float, float]


class OutlineError(ValueError):
    """A loop the sketch cannot take (too few points, zero-length arc); the message names the loop."""


def loops(outline: list[Point]) -> dict[int, list[Point]]:
    out: dict[int, list[Point]] = {}
    for p in outline:
        out.setdefault(p[0], []).append(p)
    return out


def _arc(x0: float, y0: float, x1: float, y1: float, sweep_deg: float) -> dict[str, Any]:
    th = math.radians(sweep_deg)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    dx, dy = x1 - x0, y1 - y0
    chord = math.hypot(dx, dy)
    if chord < 1e-9:
        raise OutlineError("an arc of zero chord")
    d = (chord / 2) / math.tan(th / 2)          # signed distance from the chord's middle to the centre (left: +)
    xc, yc = cx - dy / chord * d, cy + dx / chord * d
    r = math.hypot(x0 - xc, y0 - yc)
    a0 = math.degrees(math.atan2(y0 - yc, x0 - xc))
    a1 = math.degrees(math.atan2(y1 - yc, x1 - xc))
    return {"type": "arc", "xc": xc, "yc": yc, "r": r, "a1": a0, "a2": a1, "ccw": sweep_deg > 0}


def loop_entities(loop: list[Point]) -> list[dict[str, Any]]:
    """Sketch entities (line / arc / circle in the server's sketch_create format) of one closed loop."""
    if len(loop) == 2 and abs(abs(loop[1][3]) - 360) < 1e-9:
        (_, xc, yc, _), (_, x, y, _) = loop
        return [{"type": "circle", "xc": xc, "yc": yc, "r": math.hypot(x - xc, y - yc)}]
    if len(loop) < 3:
        raise OutlineError(f"loop {loop[0][0] if loop else '?'} has {len(loop)} points: not a closed contour")
    pts = list(loop)
    if (pts[0][1], pts[0][2]) != (pts[-1][1], pts[-1][2]):
        pts.append((pts[0][0], pts[0][1], pts[0][2], 0.0))          # close it with a straight segment
    ents: list[dict[str, Any]] = []
    for (_, x0, y0, _), (_, x1, y1, a) in zip(pts, pts[1:], strict=False):
        if abs(a) < 1e-9:
            ents.append({"type": "line", "x1": x0, "y1": y0, "x2": x1, "y2": y1})
        elif abs(abs(a) - 360) < 1e-9:
            raise OutlineError(f"loop {pts[0][0]}: a 360° point inside a polygon")
        else:
            ents.append(_arc(x0, y0, x1, y1, a))
    return ents


def loop_area(loop: list[Point]) -> float:
    """Area enclosed by one loop (mm²), arcs included."""
    if len(loop) == 2 and abs(abs(loop[1][3]) - 360) < 1e-9:
        (_, xc, yc, _), (_, x, y, _) = loop
        return math.pi * ((x - xc) ** 2 + (y - yc) ** 2)
    pts = list(loop)
    if (pts[0][1], pts[0][2]) != (pts[-1][1], pts[-1][2]):
        pts.append((pts[0][0], pts[0][1], pts[0][2], 0.0))
    s = 0.0
    for (_, x0, y0, _), (_, x1, y1, a) in zip(pts, pts[1:], strict=False):
        s += (x0 * y1 - x1 * y0) / 2
        if abs(a) > 1e-9:
            th = math.radians(a)
            r = math.hypot(x1 - x0, y1 - y0) / (2 * abs(math.sin(th / 2)))
            s += r * r / 2 * (th - math.sin(th))
    return abs(s)


def board_area(outline: list[Point]) -> float:
    """Outline loop 0 minus the cut-out loops (holes of .DRILLED_HOLES not included)."""
    ls = loops(outline)
    if 0 not in ls:
        raise OutlineError("no loop 0 (the board outline)")
    return loop_area(ls[0]) - sum(loop_area(v) for k, v in ls.items() if k != 0)


MIN_AREA_MM2 = 1e-4         # a package loop of less area is a line drawn there and back (pass 66 F-A2)


def package_entities(outline: list[Point]) -> tuple[list[dict[str, Any]], str | None]:
    """Sketch entities of a package body: its loops with area. A package outline of no area (pass 66 F-A2:
    «DB15M/RA» of Digdemo goes there and back) becomes the box of its points (note says so); when even the box
    is flat the entities are empty and the note says the package is left out."""
    good = [lp for lp in loops(outline).values() if loop_area(lp) > MIN_AREA_MM2]
    if good:
        return [e for lp in good for e in loop_entities(lp)], None
    xs, ys = [q[1] for q in outline], [q[2] for q in outline]
    if not xs or max(xs) - min(xs) < 1e-3 or max(ys) - min(ys) < 1e-3:
        return [], "no area, no box: components left out"
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    ents = [{"type": "line", "x1": a[0], "y1": a[1], "x2": b[0], "y2": b[1]} for a, b in
            (((x0, y0), (x1, y0)), ((x1, y0), (x1, y1)), ((x1, y1), (x0, y1)), ((x0, y1), (x0, y0)))]
    return ents, "no area: the box of its points is used"
