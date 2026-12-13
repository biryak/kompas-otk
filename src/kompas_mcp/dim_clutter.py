"""Dimension texts must not lie on each other (user report 27.11.2026: on a drawing of «Корпус» ⌀60, ⌀54, ⌀37,04 and
M42×2 stood in one place). Pure geometry, no COM: the boxes a dimension's text and lines take on the sheet, whether
two dimensions clash, and where to move a linear dimension's line.

Calibrated on a live drawing (spike s136, A3, scale 1): for a LINEAR dimension (X1, Y1, X2, Y2 its ends, X3, Y3 the
text anchor, in view mm; IDimensionText.Width the real text width):
- horizontal: the line is at y = Y3 from X1 to X2; the text lies ABOVE it, x from X3 to X3 + width, ≈0.7 mm up;
- vertical: the line is at x = X3; the text is left of it, y from Y3 to Y3 + width (turned), ≈0.7 mm to the left.
A round dimension (⌀, R) (spike s137): a line from the circle's edge at its angle to the centre, the number along it
about half way — the line and a box round the number are taken (the box KOMPAS gives for the whole object is a square
round the line: any two ⌀ of concentric circles would clash).
"""

from __future__ import annotations

from typing import Any

Box = tuple[float, float, float, float]
Seg = tuple[float, float, float, float]
TEXT_H = 3.5          # mm, the visible height of a dimension number (ГОСТ 2.304 size 3.5)
GAP = 0.7             # mm between the line and its text
MARGIN = 2.0           # mm of air two numbers need between them
STEP = 7.0            # mm a line moves outward each try (ГОСТ 2.307: ≥ 7 mm between parallel lines)
TRIES = 5
ANGLES = (45.0, 135.0, 225.0, 315.0, 30.0, 150.0, 210.0, 330.0, 60.0, 120.0, 240.0, 300.0)


def linear_text_box(orient: str, x3: float, y3: float, width: float, ox: float = 0.0, oy: float = 0.0,
                    scale: float = 1.0) -> Box:
    """The box of a linear dimension's text on the sheet (ox, oy = the view's place; the view's coordinates times
    `scale` are sheet mm — live, ASCON's «Опора» at 1:2 s141; the width is already sheet mm)."""
    x, y = ox + scale * x3, oy + scale * y3
    if orient == "vertical":
        return (x - GAP - TEXT_H, y, x - GAP, y + width)
    return (x, y + GAP, x + width, y + GAP + TEXT_H)


def linear_segments(orient: str, x1: float, y1: float, x2: float, y2: float, x3: float, y3: float,
                    ox: float = 0.0, oy: float = 0.0, scale: float = 1.0) -> list[Seg]:
    """The dimension line and the two extension lines of a horizontal / vertical dimension (aligned: none — their
    texts are still checked)."""
    def X(v: float) -> float:
        return ox + scale * v

    def Y(v: float) -> float:
        return oy + scale * v
    if orient == "horizontal":
        return [(X(x1), Y(y3), X(x2), Y(y3)), (X(x1), Y(y1), X(x1), Y(y3)), (X(x2), Y(y2), X(x2), Y(y3))]
    if orient == "vertical":
        return [(X(x3), Y(y1), X(x3), Y(y2)), (X(x1), Y(y1), X(x3), Y(y1)), (X(x2), Y(y2), X(x3), Y(y2))]
    return []


def round_item_parts(xc: float, yc: float, radius: float, angle_deg: float, width: float, ox: float = 0.0,
                     oy: float = 0.0, scale: float = 1.0) -> tuple[Seg, Box]:
    """The line of a ⌀ / R dimension (edge -> centre) and the box of its number, on the sheet."""
    import math
    a = math.radians(angle_deg)
    cx, cy = ox + scale * xc, oy + scale * yc
    ex, ey = cx + scale * radius * math.cos(a), cy + scale * radius * math.sin(a)
    mx, my = (cx + ex) / 2, (cy + ey) / 2
    # the number turns with the line: its box is the bounding box of the turned rectangle
    hw = abs(math.cos(a)) * width / 2 + abs(math.sin(a)) * TEXT_H / 2
    hh = abs(math.sin(a)) * width / 2 + abs(math.cos(a)) * TEXT_H / 2
    return (cx, cy, ex, ey), (mx - hw, my - hh, mx + hw, my + hh)


def boxes_hit(a: Box, b: Box, margin: float = MARGIN) -> bool:
    return a[0] < b[2] + margin and b[0] < a[2] + margin and a[1] < b[3] + margin and b[1] < a[3] + margin


def segment_hits_box(s: Seg, b: Box, margin: float = 0.2) -> bool:
    """Does the segment pass through the box (shrunk by `margin`)? Liang–Barsky clipping."""
    x1, y1, x2, y2 = s
    xmin, ymin, xmax, ymax = b[0] + margin, b[1] + margin, b[2] - margin, b[3] - margin
    if xmin >= xmax or ymin >= ymax:
        return False
    t0, t1 = 0.0, 1.0
    dx, dy = x2 - x1, y2 - y1
    for p, q in ((-dx, x1 - xmin), (dx, xmax - x1), (-dy, y1 - ymin), (dy, ymax - y1)):
        if abs(p) < 1e-12:
            if q < 0:
                return False
            continue
        t = q / p
        if p < 0:
            t0 = max(t0, t)
        else:
            t1 = min(t1, t)
        if t0 > t1:
            return False
    return True


def clashes(mine: dict[str, Any], others: list[dict[str, Any]]) -> list[str]:
    """Labels of the `others` whose text or lines lie on `mine`'s text (or mine on theirs). An item:
    {label, boxes: [text or object boxes], segs: [lines]}."""
    out: list[str] = []
    for o in others:
        hit = any(boxes_hit(a, b) for a in mine["boxes"] for b in o["boxes"])
        hit = hit or any(segment_hits_box(s, b) for s in o.get("segs", ()) for b in mine["boxes"])
        hit = hit or any(segment_hits_box(s, b) for s in mine.get("segs", ()) for b in o["boxes"])
        if hit:
            out.append(o["label"])
    return out


def nearest_distance(mine: dict[str, Any], others: list[dict[str, Any]]) -> float:
    """Distance from the centre of mine's first box to the nearest centre of the others' boxes (a big number when
    there are none): of the free places for a number the farthest one reads best."""
    import math

    def centre(b: Box) -> tuple[float, float]:
        return (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
    cx, cy = centre(mine["boxes"][0])
    ds = [math.hypot(cx - centre(b)[0], cy - centre(b)[1]) for o in others for b in o["boxes"]]
    return min(ds) if ds else 1e9


def moved_anchor(orient: str, x1: float, y1: float, x2: float, y2: float, x3: float, y3: float,
                 k: int, scale: float = 1.0) -> tuple[float, float]:
    """(X3, Y3) of a linear dimension whose line moved k steps (7 sheet mm each) further from the part, to the side it
    is on already."""
    step = STEP * k / scale
    if orient == "horizontal":
        up = y3 >= (y1 + y2) / 2
        return x3, y3 + (1 if up else -1) * step
    if orient == "vertical":
        right = x3 >= (x1 + x2) / 2
        return x3 + (1 if right else -1) * step, y3
    return x3, y3
