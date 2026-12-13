"""Geometry for dimensions by model objects (plan 09 П.16, gaps Е2, Е3, Е26): the agent names a cylinder, a circle
edge or two faces, and the server finds the points itself. Pure functions; model vectors are 3-tuples in model mm,
view points are 2-tuples in view mm (= model mm, unscaled).

Spike s-p16: IAssociationView.GetProjectionObjects and IAssociationViewElements.ProjectDimensions gave nothing on a
temp part, so the points are taken from the model and projected (GetProjectionPoint, s18): a ⌀ on the side view put
on the two silhouette lines at mid-length binds (associative), and so does one on the end circle seen as a line."""

from __future__ import annotations

import math
from collections.abc import Sequence

Vec = tuple[float, float, float]
P2 = tuple[float, float]


def sub(a: Sequence[float], b: Sequence[float]) -> Vec:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def add(a: Sequence[float], b: Sequence[float], k: float = 1.0) -> Vec:
    return (a[0] + k * b[0], a[1] + k * b[1], a[2] + k * b[2])


def dot(a: Sequence[float], b: Sequence[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


def cross(a: Sequence[float], b: Sequence[float]) -> Vec:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def norm(a: Sequence[float]) -> float:
    return math.sqrt(dot(a, a))


def unit(a: Sequence[float]) -> Vec:
    n = norm(a)
    if n < 1e-12:
        raise ValueError("zero vector")
    return (a[0] / n, a[1] / n, a[2] / n)


def circle3(p1: Sequence[float], p2: Sequence[float], p3: Sequence[float]) -> tuple[Vec, float, Vec]:
    """The circle through three points: (centre, radius, unit normal)."""
    a, b = sub(p2, p1), sub(p3, p1)
    n = cross(a, b)
    nn = dot(n, n)
    if nn < 1e-18:
        raise ValueError("the points are on one line")
    # centre = p1 + (|a|²(b×n) + |b|²(n×a)) / (2|n|²)
    c = add(p1, add(cross(b, n), cross(n, a), dot(b, b) / dot(a, a)), dot(a, a) / (2 * nn))
    return c, norm(sub(p1, c)), unit(n)


def view_frame(o: P2, ex: P2, ey: P2, ez: P2) -> tuple[Vec, Vec, Vec]:
    """The view's axes in model space from the projections of the origin and the three unit points: (x, y, look),
    `look` = the direction the view looks along (its normal)."""
    r0 = (ex[0] - o[0], ey[0] - o[0], ez[0] - o[0])
    r1 = (ex[1] - o[1], ey[1] - o[1], ez[1] - o[1])
    return r0, r1, cross(r0, r1)


def in_view(v: Sequence[float], frame: tuple[Vec, Vec, Vec]) -> P2:
    """A model vector as seen in the view (view mm)."""
    return (dot(v, frame[0]), dot(v, frame[1]))


def side_orientation(axis2: P2) -> str:
    """The orientation of a dimension ACROSS a line seen in the view along `axis2`."""
    ax, ay = abs(axis2[0]), abs(axis2[1])
    if ay < 1e-6 * max(ax, 1e-12):
        return "vertical"
    if ax < 1e-6 * max(ay, 1e-12):
        return "horizontal"
    return "aligned"


def along_orientation(d2: P2) -> str:
    """The orientation of a dimension ALONG `d2`."""
    ax, ay = abs(d2[0]), abs(d2[1])
    if ay < 1e-6 * max(ax, 1e-12):
        return "horizontal"
    if ax < 1e-6 * max(ay, 1e-12):
        return "vertical"
    return "aligned"


def diameter_points(centre: Sequence[float], axis: Sequence[float], r: float,
                    frame: tuple[Vec, Vec, Vec]) -> tuple[Vec, Vec] | None:
    """⌀ of a cylinder seen from the side: the two silhouette points across `centre` (model). None when the axis
    looks at the viewer (the cylinder is a circle here)."""
    a2 = in_view(unit(axis), frame)
    if math.hypot(*a2) < 1e-6:
        return None
    m = unit(cross(axis, frame[2]))             # across the axis, in the view plane
    return add(centre, m, r), add(centre, m, -r)


def pick_pair(a: list[P2], b: list[P2], d2: P2 | None, side: P2) -> tuple[int, int]:
    """Indices of the points of A and B to dimension between. With a measuring direction `d2` (unit, view): the pair
    straight across (least offset perpendicular to d2), then the one nearest the side the dimension goes to
    (`side`, unit). Without: the closest pair."""
    best: tuple[float, float, int, int] | None = None
    for i, p in enumerate(a):
        for j, q in enumerate(b):
            dx, dy = q[0] - p[0], q[1] - p[1]
            if d2 is not None:
                across = abs(-dx * d2[1] + dy * d2[0])
                key = (round(across, 6), -round(((p[0] + q[0]) * side[0] + (p[1] + q[1]) * side[1]) / 2, 6))
            else:
                key = (round(math.hypot(dx, dy), 6), 0.0)
            if best is None or key < best[:2]:
                best = (*key, i, j)
    assert best is not None
    return best[2], best[3]


def contour_offset(orient: str, pts: list[P2], box: tuple[float, float, float, float], off_sheet: float,
                   scale: float) -> float:
    """The points-based offset (sheet mm, as plan_dimension takes it) that puts the dimension line `off_sheet` beyond
    the view's outline `box` (view mm: x1, y1, x2, y2) on the side of the sign of `off_sheet`."""
    if orient == "horizontal":                   # the line runs horizontally above / below
        ref = max(p[1] for p in pts) if off_sheet >= 0 else min(p[1] for p in pts)
        edge = box[3] if off_sheet >= 0 else box[1]
    elif orient == "vertical":
        ref = max(p[0] for p in pts) if off_sheet >= 0 else min(p[0] for p in pts)
        edge = box[2] if off_sheet >= 0 else box[0]
    else:
        return off_sheet
    return (edge - ref) * scale + off_sheet


def stack(items: list[tuple[int, str, float, float]], step: float = 8.0) -> dict[int, float]:
    """Parallel dimensions of one call on one side: (index, orientation, signed offset, value) -> the offset of
    each; the shortest nearest the outline, each next `step` sheet mm further (ГОСТ 2.307: ≥ 7 mm; 8 keeps the
    3,5 mm digits of neighbouring rows apart)."""
    out: dict[int, float] = {}
    groups: dict[tuple[str, bool], list[tuple[float, int, float]]] = {}
    for i, orient, off, val in items:
        groups.setdefault((orient, off >= 0), []).append((val, i, off))
    for (_, pos), rows in groups.items():
        for k, (_, i, off) in enumerate(sorted(rows)):
            out[i] = off + (k * step if pos else -k * step)
    return out


# ---------------------------------------------------------------- sections (plan 09 П.21, spike s51)
LOOK: dict[str, P2] = {"up": (0.0, 1.0), "down": (0.0, -1.0), "left": (-1.0, 0.0), "right": (1.0, 0.0)}


def check_cut_line(line: Sequence[float]) -> None:
    """A cutting line: 2 to 8 points [x1, y1, x2, y2, …], no two neighbours the same. ValueError says what."""
    if len(line) < 4 or len(line) % 2 or len(line) > 16:
        raise ValueError("line must be [x1, y1, x2, y2] or a stepped polyline [x1, y1, x2, y2, x3, y3, …] "
                         "(2 to 8 points)")
    if any(abs(line[k] - line[k + 2]) + abs(line[k + 1] - line[k + 3]) < 1e-6 for k in range(0, len(line) - 2, 2)):
        raise ValueError("two neighbouring points of the cutting line coincide")


def arrow_pos(line: Sequence[float], look: str | None) -> bool:
    """ICutLine.ArrowPos for a look direction on the sheet. s51: a line drawn left to right with ArrowPos=True
    looks DOWN, i.e. along the right-hand normal of its first segment (the SDK says «left»)."""
    if look is None:
        return True
    if look not in LOOK:
        raise ValueError("look: up | down | left | right (on the sheet)")
    dx, dy = line[2] - line[0], line[3] - line[1]
    lx, ly = LOOK[look]
    s = dy * lx - dx * ly                              # dot(look, right normal (dy, -dx))
    if abs(s) < 1e-9 * max(1.0, abs(dx) + abs(dy)):
        raise ValueError(f"look={look} runs along the first segment of the cutting line: look across it")
    return s > 0


def wavy(center: Sequence[float], radius: float) -> list[float]:
    """A closed wavy outline of a local section around a circle (ГОСТ 2.303: a solid wavy line): 12 knots, the
    radius ±7 % in turn, flat [x1, y1, x2, y2, …]."""
    pts: list[float] = []
    for k in range(12):
        a = 2 * math.pi * k / 12
        r = radius * (1.07 if k % 2 else 0.95)
        pts += [center[0] + r * math.cos(a), center[1] + r * math.sin(a)]
    return pts


def half_rect(axis: Sequence[float], side: str | None, box: tuple[float, float, float, float]
              ) -> tuple[tuple[float, float, float, float], str]:
    """The outline of a half section: from the symmetry axis [x1, y1, x2, y2] to beyond the view's outline `box`
    (x1, y1, x2, y2 in view mm) on `side` — by default below a horizontal axis, right of a vertical one (ГОСТ
    practice). Returns (x_min, y_min, x_max, y_max) and the side."""
    x1, y1, x2, y2 = (float(c) for c in axis)
    m = 0.05 * max(box[2] - box[0], box[3] - box[1]) + 2.0
    if abs(y1 - y2) < 1e-6:
        side = side or "below"
        if side not in ("below", "above"):
            raise ValueError("a horizontal axis: side below | above")
        return ((box[0] - m, box[1] - m, box[2] + m, y1) if side == "below" else
                (box[0] - m, y1, box[2] + m, box[3] + m)), side
    if abs(x1 - x2) < 1e-6:
        side = side or "right"
        if side not in ("left", "right"):
            raise ValueError("a vertical axis: side left | right")
        return ((x1, box[1] - m, box[2] + m, box[3] + m) if side == "right" else
                (box[0] - m, box[1] - m, x1, box[3] + m)), side
    raise ValueError("the symmetry axis of a half section is horizontal or vertical in the view")

def centres_circle(centres: Sequence[Sequence[float]], tol: float = 1e-3) -> tuple[Vec, float]:
    """The circle through the centres of ≥ 3 holes (plan 09 П.16 / Е2): (centre, radius); ValueError when they do
    not lie on one circle in one plane."""
    if len(centres) < 3:
        raise ValueError("three or more holes")
    c, r, n = circle3(centres[0], centres[1], centres[2])
    if not r > 1e-6:
        raise ValueError("the hole centres lie on a line")
    for k, p in enumerate(centres):
        d = sub(p, c)
        if abs(norm(d) - r) > tol * max(1.0, r) or abs(dot(d, n)) > tol * max(1.0, r):
            raise ValueError(f"hole {k} is not on the circle through the first three (R{r:g})")
    return c, r


# ---------------------------------------------------------------- model dimensions (plan 09 п. 1.1, spike s66)
def key2(a: P2, b: P2) -> tuple[tuple[float, float], ...]:
    return tuple(sorted(((round(a[0], 2), round(a[1], 2)), (round(b[0], 2), round(b[1], 2)))))


def same_size(a: P2, b: P2, c: P2, d: P2, tol: float = 1e-2) -> bool:
    """Do the dimension c-d and the size a-b measure the same span along a-b (view mm)? Where the extension lines
    stand across that direction does not matter: the width of a plate on its top or bottom edge is one size."""
    ux, uy = b[0] - a[0], b[1] - a[1]
    n = math.hypot(ux, uy)
    if n <= tol or any(math.isnan(v) for v in (*a, *b)):
        return False
    ux, uy = ux / n, uy / n
    lo, hi = sorted((a[0] * ux + a[1] * uy, b[0] * ux + b[1] * uy))
    lo2, hi2 = sorted((c[0] * ux + c[1] * uy, d[0] * ux + d[1] * uy))
    return abs(lo - lo2) <= tol and abs(hi - hi2) <= tol


def radius_as_diameter(r: dict, cyl: list[dict], tol: float = 1e-3) -> None:
    """A linear model dimension from the axis of a cylinder to its surface (a shaft step drawn as a radius in the
    revolved sketch) becomes the ⌀ across the axis (ГОСТ 2.307: a body of revolution is dimensioned by
    diameters): across the step at mid-length of its cylinder (the silhouette lines there bind, П.16), the value
    doubled, `diameter_sign`. In place."""
    v = float(r["value"])
    for c, q in ((r["p1"], r["p2"]), (r["p2"], r["p1"])):
        for cg in cyl:
            if abs(cg["r"] - v) > tol * max(1.0, v):
                continue
            a = unit(cg["axis"])
            off_c = sub(c, cg["centre"])
            if norm(cross(off_c, a)) > tol:                     # c is not on the axis
                continue
            d = sub(q, c)
            if abs(dot(d, a)) > tol or abs(norm(d) - v) > tol * max(1.0, v):   # q not square off the axis at r
                continue
            m = add(c, a, dot(sub(cg["centre"], c), a))          # mid-length of the step, on the axis
            r.update(p1=list(add(m, d)), p2=list(add(m, d, -1.0)), value=2 * v, diameter_sign=True,
                     radius_value=v)
            return


def model_dims_for_view(rows: list[dict], p2, frame: tuple[Vec, Vec, Vec],  # noqa: ANN001
                        have: list[tuple[P2, P2]] | None = None, tol: float = 1e-3,
                        offset: float = 10.0, have_rnd: list[tuple[P2, float]] | None = None,
                        elsewhere=None) -> tuple[list[dict], list[dict]]:  # noqa: ANN001
    """The model's sketch and operation dimensions (rows read by CreateGenerativeDimensions on a copy, s66) that
    this view shows in true length -> dimension specs for drw_add_dimension, and the rest with the reason. A linear
    one goes where its two points project `value` apart along the view's horizontal or vertical (or slanted, if
    its full length shows); a ⌀ goes where its cylinder is a circle (center/radius) or seen from the side (⌀ across
    the silhouette); R only where it is a circle. Points already dimensioned on the view (`have`, `have_rnd`: ⌀ / R
    centres and radii in view mm), on another view of the model (`elsewhere(row)` -> its number) and repeats are
    skipped: every size once (ГОСТ 2.307)."""
    specs: list[dict] = []
    skipped: list[dict] = []
    seen: set = set()
    have = list(have or [])
    for r in rows:
        v = float(r["value"])
        name = r.get("variable") or "?"
        what = f"{name} = {v:g} ({r.get('source', 'model')})"

        def skip(why: str, r: dict = r, v: float = v) -> None:
            skipped.append({"variable": r.get("variable"), "value": v, "kind": r["kind"], "why": why})
        if r["kind"] == "linear" and not (r.get("p1") and r.get("p2")):
            skip("KOMPAS gave no points for it")
            continue
        if r["kind"] in ("diameter", "radius") and not r.get("centre"):
            skip("KOMPAS gave no centre for it")
            continue
        if r["kind"] in ("linear", "diameter", "radius") and elsewhere is not None:
            n = elsewhere(r)
            if n is not None:
                skip(f"already dimensioned on view {n}")
                continue
        if r["kind"] == "linear":
            a, b = p2(r["p1"]), p2(r["p2"])
            dx, dy = abs(b[0] - a[0]), abs(b[1] - a[1])
            t = tol * max(1.0, v)
            if abs(dx - v) <= t and dy <= t:
                orient = "horizontal"
            elif abs(dy - v) <= t and dx <= t:
                orient = "vertical"
            elif abs(math.hypot(dx, dy) - v) <= t and v > t:
                orient = "aligned"
            else:
                skip("not in true length in this view")
                continue
            if any(same_size(a, b, x, y) for x, y in have):
                skip("already dimensioned in this view")
                continue
            have.append((a, b))
            spec = {"kind": "linear", "p1": list(r["p1"]), "p2": list(r["p2"]), "orientation": orient,
                    "offset": offset, "_contour": True, "_value": v, "_from": what}
            if r.get("diameter_sign"):              # across the image of its step, as a shaft is drawn
                spec.update(diameter_sign=True, offset=0.0, _contour=False,
                            _from=f"⌀{v:g} by {name} = {r['radius_value']:g} ({r.get('source')})")
            specs.append(spec)
        elif r["kind"] in ("diameter", "radius"):
            if r.get("axis") is None:
                skip("its cylinder was not found in the model")
                continue
            rad = v / 2 if r["kind"] == "diameter" else v
            side = diameter_points(r["centre"], r["axis"], rad, frame)
            c2 = p2(r["centre"])
            k = (r["kind"], round(c2[0], 2), round(c2[1], 2), round(rad, 3), side is None)
            if side is None and any(math.hypot(c2[0] - c[0], c2[1] - c[1]) < 1e-2 and abs(rr - rad) < 1e-3
                                    for c, rr in have_rnd or []):
                skip("already dimensioned in this view")
                continue
            if k in seen:
                skip("repeats another one in this view")
                continue
            seen.add(k)
            if side is None:
                specs.append({"kind": r["kind"], "center": list(r["centre"]), "radius": rad, "_from": what})
            elif r["kind"] == "radius" or abs(dot(unit(r["axis"]), frame[2])) > 1e-6:
                skip("its circle is not seen in true size in this view")
            else:
                specs.append({"kind": "linear", "p1": list(side[0]), "p2": list(side[1]), "diameter_sign": True,
                              "orientation": side_orientation(in_view(r["axis"], frame)), "offset": 0.0,
                              "_from": what + ", side view", "_drop_unbound": True,
                              "_row": {"variable": r.get("variable"), "value": v, "kind": r["kind"]}})
        else:
            skip("an angle: put it with kind=angle")
    return specs, skipped
