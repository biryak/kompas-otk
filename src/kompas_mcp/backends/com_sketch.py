"""Sketch parametrics for the COM backend (research 04, gap 6; spikes s29, s29b, s29c).

What KOMPAS v25 needs, found live:
- constraints: IDrawingObject1.NewConstraint() -> IParametriticConstraint {ConstraintType, Index, Partner,
  PartnerIndex, Variable}.Create(); point index 0 = start / centre, 1 = end;
- a DRIVING dimension = dimension + IDrawingObject1.Associate() (binds its points to the geometry) + ksCFixedDim +
  ksCDimWithVariable (the variable appears on the sketch feature). Without ksCFixedDim a changed variable never moves
  the geometry (s29c variants A/B/C);
- changing a driving value: inside BeginEdit set the sketch feature's variable (Variables(False, InSource=True))
  .Expression, then IKompasDocument2D1.RebuildDocument() of the sketch fragment, EndEdit, RebuildModel. Inside the
  undo container this is ONE Ctrl+Z, variable included (s29c). Setting it outside the edit changes the value but
  not the geometry; a sketch variable tied to a part variable (Expression 'LH') follows a later change of LH only
  after the sketch is re-solved the same way.
"""

from __future__ import annotations

import math
import re
from typing import Any

import pythoncom

from ..errors import Code, KompasMcpError
from .com_base import as_list, cast, clean, flag, try_cast

# ksConstraintTypeEnum
ksCFixedPoint, ksCPointOnCurve, ksCHorizontal, ksCVertical = 1, 2, 3, 4
ksCMergePoints, ksCDimWithVariable, ksCFixedDim = 11, 13, 14
CONSTRAINTS: dict[str, tuple[int, str]] = {   # name -> (type, operands: c = curve, p = point)
    "horizontal": (ksCHorizontal, "c"), "vertical": (ksCVertical, "c"),
    "parallel": (5, "cc"), "perpendicular": (6, "cc"), "equal_length": (7, "cc"), "equal_radius": (8, "cc"),
    "tangent": (15, "cc"), "collinear": (17, "cc"), "concentric": (22, "cc"),
    "coincident": (ksCMergePoints, "pp"), "fix": (ksCFixedPoint, "p"), "point_on": (ksCPointOnCurve, "pc"),
    # plan 09 П.22 / gap В7 (s58): two points on one horizontal / vertical, two points symmetric about `axis` (a line)
    "h_align": (9, "pp"), "v_align": (10, "pp"), "symmetric": (16, "pp"),
    # s61: ksCPointOnCurveMiddle on the point, the segment its partner — held (s58 read the point before a rebuild)
    "midpoint": (20, "pc"),
}
# point index per entity kind (s29: an arc's index 0 is its CENTRE — joining a line end to arc index 0 moved the
# centre; 1 = start, 2 = end)
POINT_INDEX = {"line": {"start": 0, "end": 1}, "rect": {"start": 0, "end": 1}, "polyline": {"start": 0, "end": 1},
               "circle": {"center": 0}, "arc": {"center": 0, "start": 1, "end": 2},
               # backlog-next ПК1 (s127): the centre of an ellipse / a regular polygon takes constraints
               "ellipse": {"center": 0}, "polygon": {"center": 0},
               # plan 09 П.18: a vertex projected into the sketch is a point (any suffix names it); before the
               # projection is made its kind is not known, so the check lets the line / circle suffixes through
               "point": {"center": 0, "start": 0, "end": 0}, "projection": {"start": 0, "end": 1, "center": 0}}
# what AddProjectionOf gives -> the entity kind for references (s52: an edge -> ILineSegment, a vertex -> IPoint)
PROJECTED_KINDS = (("ILineSegment", "line"), ("IArc", "arc"), ("ICircle", "circle"), ("IPoint", "point"))
STATES = {0: "unknown", 1: "fully_defined", 2: "under_defined", 3: "over_defined"}
# the keys each entity / constraint / dimension takes (perf 729d3f8: {"ofset": 5} was dropped silently, a missing
# key ended in a bare KeyError): name -> (required, optional); keys starting with "_" are the server's own
_ANY = ("id", "axis")
def sketch_open_ends(ents: list[dict[str, Any]], tol: float = 1e-3) -> list[dict[str, Any]]:
    """Free ends of a sketch's contour (plan 09 П.35 / gap В15): the end points of its lines and arcs (axis objects
    and the self-closed circles, ellipses and polygons left out) that no other end meets within `tol` mm. A closed
    contour has none. Each: the point, the object that owns it and the nearest other free end (a 0.5 mm gap is
    the usual cause of «KOMPAS rejected the extrusion»)."""
    pts: list[tuple[float, float, str]] = []
    for e in ents:
        if e.get("axis"):
            continue
        ref = e.get("ref", "?")
        if e["type"] == "line":
            pts += [(e["x1"], e["y1"], ref), (e["x2"], e["y2"], ref)]
        elif e["type"] == "arc":
            for ang in (e["a1"], e["a2"]):
                r = math.radians(ang)
                pts.append((e["xc"] + e["r"] * math.cos(r), e["yc"] + e["r"] * math.sin(r), ref))
    free = []
    for i, (x, y, ref) in enumerate(pts):
        if not any(j != i and math.hypot(x - u, y - v) <= tol for j, (u, v, _) in enumerate(pts)):
            free.append((x, y, ref))
    out = []
    for i, (x, y, ref) in enumerate(free):
        near = min(((math.hypot(x - u, y - v), u, v) for j, (u, v, r2) in enumerate(free) if j != i and r2 != ref),
                   default=None)
        row: dict[str, Any] = {"x": round(x, 4), "y": round(y, 4), "of": ref}
        if near is not None:
            row["nearest_free_end"] = {"x": round(near[1], 4), "y": round(near[2], 4), "distance_mm": round(near[0], 4)}
        out.append(row)
    return out


ENTITY_KEYS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "line": (("x1", "y1", "x2", "y2"), _ANY), "rect": (("x", "y", "w", "h"), ("id", "fillet")),
    "circle": (("xc", "yc", "r"), _ANY), "arc": (("xc", "yc", "r", "a1", "a2"), (*_ANY, "ccw")),
    "ellipse": (("xc", "yc", "a", "b"), (*_ANY, "angle")),
    "polygon": (("xc", "yc", "r", "count"), (*_ANY, "angle", "outside")),
    "polyline": (("points",), ("id", "closed", "fillet")), "projection": (("of",), ("id", "contour")),
    "point": (("x", "y"), ("id",)),          # backlog-next ПК1: an auxiliary point (a stand for «origin», a centre)
}
CONSTRAINT_KEYS = {"type", "a", "b", "axis"}
# plan 09 П.22 / gap В8: what `edit` may change on a drawn object: key -> (interface, property)
EDIT_PROPS: dict[str, tuple[str, dict[str, str]]] = {
    "line": ("ILineSegment", {"x1": "X1", "y1": "Y1", "x2": "X2", "y2": "Y2"}),
    "circle": ("ICircle", {"xc": "Xc", "yc": "Yc", "r": "Radius"}),
    "arc": ("IArc", {"xc": "Xc", "yc": "Yc", "r": "Radius", "a1": "Angle1", "a2": "Angle2"}),
    "ellipse": ("IEllipse", {"xc": "Xc", "yc": "Yc", "a": "SemiAxisA", "b": "SemiAxisB", "angle": "Angle"}),
    "polygon": ("IRegularPolygon", {"xc": "Xc", "yc": "Yc", "r": "Radius", "angle": "Angle"}),
}


def check_edits(edits: list[dict[str, Any]], kinds: dict[str, str]) -> None:
    """Pure: each edit names a drawn object (x0 …) and only the sizes / places its kind has, as numbers."""
    for i, ed in enumerate(edits):
        ref = ed.get("ref")
        kind = kinds.get(str(ref))
        if kind is None:
            raise KompasMcpError(Code.VALIDATION, f"edit[{i}]: no drawn object {ref!r} in this sketch",
                                 hint="x0, x1 … in the order of the sketch definition (variables_list obj)")
        props = EDIT_PROPS[kind][1]
        keys = [k for k in ed if k != "ref"]
        bad = sorted(k for k in keys if k not in props)
        if bad or not keys:
            raise KompasMcpError(Code.VALIDATION, f"edit[{i}] ({kind} {ref}): " + (
                f"unknown {bad}" if bad else "nothing to change"), hint=f"a {kind} takes {', '.join(props)}")
        nan = [k for k in keys if isinstance(ed[k], bool) or not isinstance(ed[k], (int, float))]
        if nan:
            raise KompasMcpError(Code.VALIDATION, f"edit[{i}] ({kind} {ref}): {nan} must be numbers (mm, deg)")
DIMENSION_KEYS = {"type", "of", "a", "b", "var", "value", "expr", "offset", "angle", "reference"}


# perf 91f8657 P2: entities in MODEL coordinates (a sketch on a face has axes nobody chose): the keys each takes
MODEL_KEYS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "line": (("x1", "y1", "z1", "x2", "y2", "z2"), _ANY), "circle": (("xc", "yc", "zc", "r"), _ANY),
    "arc": (("x1", "y1", "z1", "xm", "ym", "zm", "x2", "y2", "z2"), _ANY),
    "polyline": (("points",), ("id", "closed", "fillet")),
    # protocol 52 (lesson 14, 8.32): a point and a model edge's projection were refused with model_points — a size
    # «4 from the edge» or a centre on a projected edge's middle had no object to refer to
    "point": (("x", "y", "z"), ("id",)), "projection": (("of",), ("id", "contour")),
}


def _centre(a: tuple[float, float], b: tuple[float, float],
            c: tuple[float, float]) -> tuple[float, float] | None:
    """The centre of the circle through three points of a plane (None: on one line)."""
    d = 2 * (a[0] * (b[1] - c[1]) + b[0] * (c[1] - a[1]) + c[0] * (a[1] - b[1]))
    if abs(d) < 1e-12:
        return None
    sa, sb, sc = (p[0] ** 2 + p[1] ** 2 for p in (a, b, c))
    return ((sa * (b[1] - c[1]) + sb * (c[1] - a[1]) + sc * (a[1] - b[1])) / d,
            (sa * (c[0] - b[0]) + sb * (a[0] - c[0]) + sc * (b[0] - a[0])) / d)


def check_model_keys(entities: list[dict[str, Any]]) -> None:
    """The types and keys of model_points entities — before a sketch is added (perf e8d11f7)."""
    for i, e in enumerate(entities):
        t = e.get("type")
        if t not in MODEL_KEYS:
            raise KompasMcpError(Code.VALIDATION, f"entity {i}: with model_points: {', '.join(MODEL_KEYS)}")
        need, opt = MODEL_KEYS[t]
        bad = sorted(set(e) - {"type", *need, *opt})
        miss = [k for k in need if k not in e]
        if bad or miss:
            raise KompasMcpError(Code.VALIDATION, f"entity {i} ({t}, model_points): unknown {bad}, missing {miss}")


def to_sketch(entities: list[dict[str, Any]], fr: dict[str, Any], tol: float = 0.01) -> list[dict[str, Any]]:
    """Entities given in model mm -> the sketch's own 2D (fr: sketch_frame with _o, _x, _y, _n). A point off the
    sketch's plane is refused; an arc goes from (x1, y1, z1) through (xm, ym, zm) to (x2, y2, z2) — three points, so
    its sense does not depend on which way the sketch's normal points (on a face nobody chose it)."""
    o, ex, ey, n = fr["_o"], fr["_x"], fr["_y"], fr["_n"]
    nn = math.sqrt(sum(c * c for c in n)) or 1.0

    def loc(p: Any, what: str) -> tuple[float, float]:
        if not isinstance(p, list | tuple) or len(p) != 3:
            raise KompasMcpError(Code.VALIDATION, f"{what}: [x, y, z] mm in the model")
        q = [float(a) - b for a, b in zip(p, o, strict=True)]
        off = sum(a * b for a, b in zip(q, n, strict=True)) / nn
        if abs(off) > tol:
            raise KompasMcpError(Code.VALIDATION, f"{what} {list(p)} lies {off:.3f} mm off the sketch's plane")
        return (sum(a * b for a, b in zip(q, ex, strict=True)), sum(a * b for a, b in zip(q, ey, strict=True)))

    check_model_keys(entities)
    out = []
    for i, e in enumerate(entities):
        t = e["type"]
        _need, opt = MODEL_KEYS[t]
        keep = {k: e[k] for k in opt if k in e}
        w = f"entity {i}"
        if t == "line":
            (x1, y1), (x2, y2) = loc([e["x1"], e["y1"], e["z1"]], w), loc([e["x2"], e["y2"], e["z2"]], w)
            out.append({"type": "line", "x1": x1, "y1": y1, "x2": x2, "y2": y2, **keep})
        elif t == "circle":
            xc, yc = loc([e["xc"], e["yc"], e["zc"]], w)
            out.append({"type": "circle", "xc": xc, "yc": yc, "r": e["r"], **keep})
        elif t == "polyline":
            out.append({"type": "polyline", "points": [list(loc(p, w)) for p in e["points"]], **keep})
        elif t == "point":
            x, y = loc([e["x"], e["y"], e["z"]], w)
            out.append({"type": "point", "x": x, "y": y, **keep})
        elif t == "projection":
            out.append({"type": "projection", "of": e["of"], **keep})       # a model object: no coordinates
        else:
            p1, pm, p2 = (loc([e[f"x{k}"], e[f"y{k}"], e[f"z{k}"]], w) for k in ("1", "m", "2"))
            c = _centre(p1, pm, p2)
            if c is None:
                raise KompasMcpError(Code.VALIDATION, f"{w}: the three points of the arc lie on one line")
            a1, am, a2 = (math.degrees(math.atan2(p[1] - c[1], p[0] - c[0])) % 360 for p in (p1, pm, p2))
            # protocol 60 (lesson 15, B53 / B55): a clockwise three-point arc was turned round (a1 <-> a2), so A:start
            # was the point given as x2 — a coincidence with it collapsed the arc, ok. The arc keeps its start and goes
            # clockwise (ccw=false)
            ccw = 0 < (am - a1) % 360 < (a2 - a1) % 360       # through the middle point when going ccw from a1
            out.append({"type": "arc", "xc": c[0], "yc": c[1], "r": math.dist(c, p1), "a1": a1, "a2": a2,
                        **({} if ccw else {"ccw": False}), **keep})
    return out


def check_keys(entities: list[dict[str, Any]], constraints: list[dict[str, Any]],
               dimensions: list[dict[str, Any]]) -> None:
    """Pure: every entity has its type's keys and no others; constraints and dimensions no unknown key."""
    for i, e in enumerate(entities):
        t = e.get("type")
        if t not in ENTITY_KEYS:
            raise KompasMcpError(Code.VALIDATION, f"entities[{i}]: unknown type {t!r}",
                                 hint=" | ".join(ENTITY_KEYS))
        need, may = ENTITY_KEYS[t]
        miss = [k for k in need if k not in e]
        extra = sorted(k for k in e if k != "type" and not k.startswith("_") and k not in need and k not in may)
        if miss or extra:
            raise KompasMcpError(Code.VALIDATION, f"entities[{i}] ({t}): " + "; ".join(
                ([f"missing {miss}"] if miss else []) + ([f"unknown {extra}"] if extra else [])),
                hint=f"a {t} takes {', '.join(need)}" + (f" (and {', '.join(may)})" if may else ""))
    for what, rows, keys in (("constraints", constraints, CONSTRAINT_KEYS), ("dimensions", dimensions,
                                                                               DIMENSION_KEYS)):
        for i, r in enumerate(rows):
            extra = sorted(set(r) - keys)
            if extra:
                raise KompasMcpError(Code.VALIDATION, f"{what}[{i}]: unknown {extra}",
                                     hint="keys: " + ", ".join(sorted(keys)))
            if what == "dimensions" and r.get("reference") and {"value", "var", "expr"} & set(r):
                raise KompasMcpError(Code.VALIDATION, f"dimensions[{i}]: a reference size holds nothing, so it takes "
                                     "no value / var / expr", hint="drop reference to make it a driving size")


ORIGIN_ID = "_origin"


def expand_origin(entities: list[dict[str, Any]], constraints: list[dict[str, Any]],
                  dimensions: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]],
                                                              list[dict[str, Any]]]:
    """Pure (backlog-next ПК1, lessons 1–2: «Вилка», «Вкладыш»): `origin` as an operand of h_align / v_align /
    symmetric and of a horizontal / vertical / angle dimension. The sketch's origin is no object, so a FIXED auxiliary
    point at (0, 0) stands for it: entity `_origin` is added after the user's (their ids keep their places) and
    a `fix` constraint in front; `origin` becomes `_origin:center`. `coincident … origin` keeps its own way (a fixed
    point at (0, 0), no helper)."""
    def uses(rows: list[dict[str, Any]], skip: tuple[str, ...] = ()) -> bool:
        return any(r.get("type") not in skip and "origin" in (r.get("a"), r.get("b")) for r in rows)
    if not (uses(constraints, ("coincident",)) or uses(dimensions)):
        return entities, constraints, dimensions
    if any(e.get("id") == ORIGIN_ID for e in entities):
        raise KompasMcpError(Code.VALIDATION, f"the entity id {ORIGIN_ID!r} is reserved for the sketch origin")

    def swap(r: dict[str, Any]) -> dict[str, Any]:
        if r.get("type") == "coincident":
            return r
        return {k: (f"{ORIGIN_ID}:center" if v == "origin" and k in ("a", "b") else v) for k, v in r.items()}
    # the helper goes LAST: default ids are e<position>, and one in front shifted every id of the user (lesson 32 pass)
    return ([*entities, {"type": "point", "id": ORIGIN_ID, "x": 0.0, "y": 0.0}],
            [{"type": "fix", "a": f"{ORIGIN_ID}:center"}, *(swap(c) for c in constraints)],
            [swap(d) for d in dimensions])


def outline(e: dict[str, Any]) -> tuple[list[tuple[float, float]], bool]:
    """The corner points of a rect / polyline and whether it is closed."""
    if e.get("type") == "rect":
        x, y, w, h = e["x"], e["y"], e["w"], e["h"]
        return [(x, y), (x + w, y), (x + w, y + h), (x, y + h)], True
    return [(float(p[0]), float(p[1])) for p in e["points"]], flag(e, "closed", True)


def fillet_corners(pts: list[tuple[float, float]], closed: bool, r: float) -> tuple[
        list[tuple[float, float, float, float]], list[dict[str, Any]]]:
    """Pure, plan 09 П.22 / gap В11: a rect / polyline with its corners rounded by r. There is no 2D fillet in API7
    (IDrawingContainer) or API5 (ksDocument2D) (s61), so the sides are shortened and an arc is drawn at each corner.
    Returns the sides (side k from point k, as without a fillet) and the arcs, arc j at the end of side `in` (the
    corners in order): {xc, yc, r, a1, a2, in, out, left}. An arc always runs counter-clockwise from a1 to a2: at a
    left turn it starts on side `in`, at a right turn on side `out`. A straight corner gets no arc."""
    n = len(pts)
    sides = list(range(n if closed else n - 1))
    cut = [[0.0, 0.0] for _ in sides]                  # trimmed at the start / end of each side
    arcs: list[dict[str, Any]] = []
    for si in sides if closed else sides[:-1]:
        so = (si + 1) % len(sides)
        q, p, s = pts[si], pts[(si + 1) % n], pts[(si + 2) % n]
        lu, lv = math.hypot(p[0] - q[0], p[1] - q[1]), math.hypot(s[0] - p[0], s[1] - p[1])
        if lu < 1e-9 or lv < 1e-9:
            raise KompasMcpError(Code.VALIDATION, f"fillet: side {si if lu < 1e-9 else so} has zero length")
        u = ((p[0] - q[0]) / lu, (p[1] - q[1]) / lu)
        v = ((s[0] - p[0]) / lv, (s[1] - p[1]) / lv)
        cross, dot = u[0] * v[1] - u[1] * v[0], u[0] * v[0] + u[1] * v[1]
        if abs(cross) < 1e-9:
            if dot < 0:
                raise KompasMcpError(Code.VALIDATION, f"fillet: the outline turns back at point {(si + 1) % n}")
            continue                                    # straight on: nothing to round
        t = r * math.tan(math.atan2(abs(cross), dot) / 2)
        t1, t2 = (p[0] - u[0] * t, p[1] - u[1] * t), (p[0] + v[0] * t, p[1] + v[1] * t)
        nx, ny = (-u[1], u[0]) if cross > 0 else (u[1], -u[0])
        c = (t1[0] + nx * r, t1[1] + ny * r)
        a_in = math.degrees(math.atan2(t1[1] - c[1], t1[0] - c[0])) % 360
        a_out = math.degrees(math.atan2(t2[1] - c[1], t2[0] - c[0])) % 360
        left = cross > 0
        arcs.append({"xc": c[0], "yc": c[1], "r": r, "a1": a_in if left else a_out, "a2": a_out if left else a_in,
                     "in": si, "out": so, "left": left})
        cut[si][1] += t
        cut[so][0] += t
    segs = []
    for k in sides:
        (x1, y1), (x2, y2) = pts[k], pts[(k + 1) % n]
        ln = math.hypot(x2 - x1, y2 - y1)
        if cut[k][0] + cut[k][1] > ln - 1e-6:
            raise KompasMcpError(Code.VALIDATION, f"fillet r={r:g} does not fit: side {k} is {ln:g} mm, the "
                                 f"rounding takes {cut[k][0] + cut[k][1]:g} mm of it", hint="a smaller fillet")
        ux, uy = (x2 - x1) / ln, (y2 - y1) / ln
        segs.append((x1 + ux * cut[k][0], y1 + uy * cut[k][0], x2 - ux * cut[k][1], y2 - uy * cut[k][1]))
    return segs, arcs


def entity_fillet(e: dict[str, Any]) -> tuple[list[tuple[float, float, float, float]], list[dict[str, Any]]] | None:
    """fillet_corners for a rect / polyline with `fillet`, else None (a bad value is a VALIDATION error)."""
    r = e.get("fillet")
    if r is None or e.get("type") not in ("rect", "polyline"):
        return None
    if isinstance(r, bool) or not isinstance(r, (int, float)) or r <= 0:
        raise KompasMcpError(Code.VALIDATION, f"fillet must be a radius > 0 mm, got {r!r}")
    return fillet_corners(*outline(e), float(r))
# plan 09 П.22 / gap В8: what is drawn already, as the sketch definition lists it (lines, circles, arcs, ellipses,
# polygons): `into` refers to it as x0, x1 … and `remove` deletes it
DRAWN_KINDS = ((1, "line"), (2, "circle"), (3, "arc"), (32, "ellipse"), (36, "polygon"))
_DRAWN_ID = re.compile(r"^x\d+$")
_CONS_ID = re.compile(r"^c\d+$")


def drawn_objects(dc: Any) -> list[tuple[str, Any]]:
    """[(kind, object)] of a sketch's drawing container in the order of the sketch definition."""
    return [(kind, o) for t, kind in DRAWN_KINDS for o in as_list(dc.Objects(t))]


def _partner(c: Any) -> Any:
    p = c.Partner                       # s59: a tuple (partner, …) for a two-object constraint, else None
    return (p[0] if p else None) if isinstance(p, tuple) else p


def constraint_rows(drawn: list[tuple[str, Any]]) -> list[dict[str, Any]]:
    """The constraints between drawn objects, once each (s59: a two-object one is listed on both): c0, c1 … in the
    order of the objects. Each row keeps what is needed to make it again (type, index, partner, axis)."""
    by_ref = {cast(o, "IDrawingObject").Reference: k for k, (_, o) in enumerate(drawn)}
    rows: list[dict[str, Any]] = []
    seen: set[Any] = set()
    for k, (_, o) in enumerate(drawn):
        for c in as_list(cast(o, "IDrawingObject1").Constraints):
            c = cast(c, "IParametriticConstraint")
            p = _partner(c)
            pk = by_ref.get(cast(p, "IDrawingObject").Reference) if p is not None else None
            if (p is not None and pk is None) or c.ConstraintType in (ksCDimWithVariable, ksCFixedDim):
                continue                    # a dimension's (or a projection's): not a constraint between drawn objects
            key = (c.ConstraintType, frozenset({(k, c.Index), (pk, c.PartnerIndex)}))
            if key in seen:
                continue
            seen.add(key)
            ax = c.Axis if c.ConstraintType == 16 else None
            rows.append({"on": k, "type": c.ConstraintType, "index": c.Index, "partner": p, "pk": pk,
                         "pindex": c.PartnerIndex, "axis": ax})
    return rows


def bind_dimension_vars(frag: Any) -> None:
    """Call inside BeginEdit/BeginEditEx, before EndEdit. Plan 09 П.14 / gap В1 (7 lessons): a sketch opened and
    closed without reading its dimensions' variables is saved as under_defined — its driving dimensions count as
    free until IParametriticConstraint.Variable is read (s-p14b: neither reading the objects, their constraints,
    nor RebuildDocument restores it; reading Variable does). The cut-sketch walk of the review did exactly that,
    so a fully defined cut sketch read under_defined everywhere after the first review."""
    dc = cast(cast(frag, "IKompasDocument2D").ViewsAndLayersManager.Views.ActiveView, "IDrawingContainer")
    for t in (9, 10, 13, 14):                          # linear, angular, diametral, radial dimensions
        for o in as_list(dc.Objects(t)):
            for c in as_list(cast(o, "IDrawingObject1").Constraints):
                c = cast(c, "IParametriticConstraint")
                if c.ConstraintType == ksCDimWithVariable:
                    c.Variable  # noqa: B018  (the read itself re-binds the variable)
DIM_PREFIX = {"length": "L", "horizontal": "X", "vertical": "Y", "diameter": "D", "radius": "R", "angle": "A"}
_NAMEISH = re.compile(r"[A-Za-z_\u0400-\u04FF]")  # an expression that names a variable, not a number
_REF = re.compile(r"^([A-Za-z_][\w]*)(?:\.(\d+))?(?::(start|end|center))?$")


class TakenNames:
    """Variable names a new sketch dimension may not use: `in` checks the given set first, then asks the part
    (IPart7.IsVariableNameValid — KOMPAS's own rule, one call per name, cached). Spike 2026-11-21: it refuses a D1
    taken in another sketch and a part variable, accepts the internal v7… of operations — exactly the names that pop
    up «Недопустимое имя переменной». Replaces the walk over every variable of the part (perf ea2b340 P2: ≈0,7 s
    on G14 per sketch_create)."""

    def __init__(self, part: Any = None, known: set[str] | None = None, free: set[str] | None = None) -> None:
        self.part, self.known, self._asked = part, set(known or ()), {}
        self.free = set(free or ())       # names that go with what this edit removes: checked again after it

    def __contains__(self, name: object) -> bool:
        if name in self.free:
            return False
        if name in self.known:
            return True
        if self.part is None or not isinstance(name, str):
            return False
        if name not in self._asked:
            self._asked[name] = not bool(self.part.IsVariableNameValid(name))
        return self._asked[name]


def _seg_xy(o: Any) -> tuple[float, float, float, float]:
    s = cast(o, "ILineSegment")
    return s.X1, s.Y1, s.X2, s.Y2


class SketchOps:
    """Mixin for ComBackend: the entities of a sketch and their check (PartSketchOps provides _draw; StageOps _find_obj
    and _stage). Constraints: SketchConstraintOps; the definition state: SketchStateOps."""

    SKETCH_ENTITIES = 200  # entities listed by inspect_model(obj=sketch); entity_count tells the total

    # ---------------------------------------------------------------- references inside one sketch
    @staticmethod
    def _sk_ref(objs: dict[str, list[Any]], ref: str, want: str, kinds: dict[str, str]) -> tuple[Any, int]:
        """'id' | 'id.k' (k-th segment of a rect/polyline) | ':start|end|center' point suffix.
        want: 'c' curve or 'p' point -> (object, point index or -1)."""
        m = _REF.match(str(ref))
        if not m or m.group(1) not in objs:
            raise KompasMcpError(Code.VALIDATION, f"unknown sketch reference {ref!r}",
                                 hint="entity id (or e<N> by position), 'id.k' for the k-th side of a rect/polyline, "
                                      "':start'/':end'/':center' for a point", details={"ids": sorted(objs)})
        parts = objs[m.group(1)]
        k = int(m.group(2)) if m.group(2) is not None else None
        if k is None and len(parts) > 1:
            raise KompasMcpError(Code.VALIDATION, f"{ref!r} has {len(parts)} sides: use '{m.group(1)}.0'…")
        if k is not None and not 0 <= k < len(parts):
            raise KompasMcpError(Code.VALIDATION, f"{ref!r}: side index out of range 0..{len(parts) - 1}")
        obj = parts[k or 0]
        pt = m.group(3)
        if want == "p" and pt is None:
            raise KompasMcpError(Code.VALIDATION, f"{ref!r} must name a point (':start', ':end' or ':center')")
        if want == "c" and pt is not None:
            raise KompasMcpError(Code.VALIDATION, f"{ref!r} must name a curve, not a point")
        if pt is None:
            return obj, -1
        idx = POINT_INDEX.get(kinds.get(m.group(1), ""), {}).get(pt)
        if idx is None:
            raise KompasMcpError(Code.VALIDATION, f"{ref!r}: a {kinds.get(m.group(1))} has no {pt} point")
        return obj, idx

    # ---------------------------------------------------------------- build / append (inside a stage)
    def _sketch_fill(self, sk: Any, entities: list[dict[str, Any]], constraints: list[dict[str, Any]],
                     dimensions: list[dict[str, Any]], parametric: bool,
                     auto_dimensions: bool = False, part: Any = None,
                     remove: list[str] | None = None, edit: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        """Draw entities into an open-able sketch, then constraints and driving dimensions. Validates every
        reference BEFORE drawing (a half-drawn sketch does not change the volume, so rollback would not see it)."""
        # KOMPAS wants a variable name free in the WHOLE part: a D1 taken in another sketch pops up
        # «Недопустимое имя переменной» and leaves the dimension non-driving (plan 09, П.7 / gap В10)
        own = {clean(cast(v, "IVariable7").Name) for v in as_list(cast(sk, "IFeature7").Variables(False, False))}
        # protocol 60 (lesson 15, B56 [4]): remove + the same dimension names again — «already used», the names of
        # the removed entities' dimensions were still counted. With remove they are checked after the removal
        existing = TakenNames(part if (dimensions or auto_dimensions) else None, own,
                              free=own if remove and dimensions else None)
        frag = sk.BeginEdit()
        try:
            k2 = cast(frag, "IKompasDocument2D")
            k1 = cast(frag, "IKompasDocument2D1")
            view = k2.ViewsAndLayersManager.Views.ActiveView
            dc = cast(view, "IDrawingContainer")
            # validated inside the edit, before anything is drawn: references may name what is drawn (x0 …)
            drawn = (drawn_objects(dc) if (remove or edit or self._names_drawn(constraints, dimensions))
                     else [])
            pre = {f"x{k}": kind for k, (kind, _) in enumerate(drawn)}
            ids, kinds, names = self._sketch_validate(entities, constraints, dimensions, existing, pre)
            check_edits(edit or [], pre)
            cgone = sorted({x for x in remove or [] if _CONS_ID.match(x)}, key=lambda v: int(v[1:]))
            gone = set(remove or []) - set(cgone)
            if gone & {str(ed.get("ref")) for ed in edit or []}:
                raise KompasMcpError(Code.VALIDATION, "an object cannot be removed and edited at once")
            bad = sorted(gone - set(pre))
            rows = constraint_rows(drawn) if cgone else []
            bad += [x for x in cgone if int(x[1:]) >= len(rows)]
            if bad:
                raise KompasMcpError(Code.VALIDATION, f"remove: no drawn object {bad} in this sketch",
                                     hint="x0, x1 … in the order of the sketch definition (variables_list obj)",
                                     details={"drawn": len(drawn)})
            used = {str(r).split(".")[0].split(":")[0] for c in constraints for r in (c.get("a"), c.get("b"),
                                                                                      c.get("axis"))}
            used |= {str(dspec.get(k) or "").split(".")[0].split(":")[0] for dspec in dimensions
                     for k in ("of", "a", "b")}
            if gone & used:
                raise KompasMcpError(Code.VALIDATION, f"{sorted(gone & used)} are removed and referenced at once")
            if parametric or constraints or dimensions:
                k1.ParametricMode = True
            edited = []
            for ed in edit or []:      # in place: its constraints and dimensions stay bound to it (В8)
                kind, obj = drawn[int(str(ed["ref"])[1:])]
                itf, props = EDIT_PROPS[kind]
                o = cast(obj, itf)
                for k, v in ed.items():
                    if k != "ref":
                        setattr(o, props[k], float(v))
                if not o.Update():
                    raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS did not take the edit of {ed['ref']}",
                                         details=self._kerr())
                edited.append((ed, o, props))
            if cgone:
                self._remove_constraints(dc, drawn, [rows[int(x[1:])] for x in cgone])
            for x in sorted(gone, key=lambda v: -int(v[1:])):
                cast(drawn[int(x[1:])][1], "IDrawingObject").Delete()   # its constraints and dimensions go too
            if existing.free:
                left = {clean(cast(v, "IVariable7").Name) for v in as_list(cast(sk, "IFeature7").Variables(False,
                                                                                                         False))}
                still = sorted(n for n in names if n in left or n in TakenNames(part, left))
                if still:
                    raise KompasMcpError(Code.VALIDATION, f"dimension variable(s) {still} are still used after the "
                                         "removal (by what stays in the sketch or elsewhere in the part)",
                                         hint="give other names, or remove what holds them too")
            objs = {f"x{k}": [o] for k, (_, o) in enumerate(drawn) if f"x{k}" not in gone}
            objs.update({i: self._draw_entity(sk, dc, e) for i, e in zip(ids, entities, strict=True)})
            for i, e in zip(ids, entities, strict=True):
                if e.get("type") == "projection":
                    kinds[i] = e.get("_kind", "projection")
            try:
                res = self._sketch_fill_drawn(sk, frag, view, objs, ids, kinds, names, entities, constraints,
                                              dimensions, parametric, auto_dimensions, existing)
            except KompasMcpError as err:
                # lesson 1 re-pass: a refusal after the drawing (a point not at the origin …) answered «changed:
                # no» but the new objects and their constraints stayed in the sketch — they are taken out again
                gone_new = 0
                for i in ids:
                    for o in objs.get(i, []):
                        try:
                            gone_new += bool(cast(o, "IDrawingObject").Delete())
                        except pythoncom.com_error:
                            pass
                mutated = bool(edited or gone or cgone) or gone_new < len(ids)
                raise KompasMcpError(err.code, err.message, err.hint,
                                     {**(err.details or {}), "new_objects_removed": gone_new},
                                     changed="yes" if mutated else "no") from None
            if edited:
                # perf 95d6d49: a size held by a driving dimension or a place held by a constraint comes back as it
                # was (live: a circle concentric with another and one with a driving ⌀ did not move) — say so
                rows, held = [], []
                for ed, o, props in edited:
                    want = {k: float(v) for k, v in ed.items() if k != "ref"}
                    got = {k: round(float(getattr(o, props[k])), 6) for k in want}
                    rows.append({"ref": ed["ref"], "set": want, "got": got})
                    if any(abs(got[k] - want[k]) > 1e-6 for k in want):
                        held.append(str(ed["ref"]))
                res["edited"] = rows
                if held:
                    res.setdefault("notes", []).append(
                        f"{', '.join(held)}: KOMPAS kept the old value — a driving dimension or a constraint holds "
                        "it; change the dimension's variable (variables_set) or remove the constraint")
            return res
        finally:
            sk.EndEdit()

    @staticmethod
    def _names_drawn(constraints: list[dict[str, Any]], dimensions: list[dict[str, Any]]) -> bool:
        refs = [c.get(k) for c in constraints for k in ("a", "b", "axis")]
        refs += [dspec.get(k) for dspec in dimensions for k in ("of", "a", "b")]
        return any(_DRAWN_ID.match(str(r or "").split(".")[0].split(":")[0]) for r in refs)

    def _draw_entity(self, sk: Any, dc: Any, e: dict[str, Any]) -> list[Any]:
        """One entity; a `projection` is the model object in e['_model'] projected by ISketch.AddProjectionOf (s52:
        it follows the model on rebuild, and constraints to it hold). Auxiliary style unless `contour`, so a
        projection does not become part of the profile of an extrusion."""
        if e.get("type") != "projection":
            return self._draw(dc, e)
        mo = try_cast(e.get("_model"), "IModelObject")
        if mo is None:
            raise KompasMcpError(Code.VALIDATION, f"projection of {e.get('of')!r}: not a model object")
        if try_cast(mo, "IPlane3D") is not None:      # lesson 24 re-pass: ok, and the sketch stayed empty
            raise KompasMcpError(Code.VALIDATION, f"projection of {e.get('of')!r}: a plane has no outline to project",
                                 hint="project an edge, a vertex or an axis; for the plane's trace in this sketch "
                                      "draw a line by coordinates", changed="no")
        got = [o for o in as_list(cast(sk, "ISketch").AddProjectionOf(mo)) if o is not None]
        if not got:
            raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS made no projection of {e.get('of')} in this sketch",
                                 details=self._kerr(), hint="an edge or vertex of the model")
        for k, o in enumerate(got):
            for itf, kind in PROJECTED_KINDS:
                x = try_cast(o, itf)
                if x is not None:
                    if k == 0:
                        e["_kind"] = kind                 # the reference kind, cast once (perf 32d0977)
                    if not e.get("contour"):
                        x.Style = 6                       # вспомогательная (ksCSConstruction)
                        x.Update()
                    break
        return got

    def _sketch_validate(self, entities: list[dict[str, Any]], constraints: list[dict[str, Any]],
                         dimensions: list[dict[str, Any]], existing: TakenNames,
                         pre: dict[str, str] | None = None) -> tuple[list[str], dict[str, str], list[str]]:
        """Pure check of a sketch spec, no COM: entity ids, constraint and dimension kinds and references, variable
        names (free in `existing`). Returns ids, kinds by id, dimension variable names. Plan 09 П.2: called before
        a new sketch is added, so a bad spec never leaves an empty sketch behind."""
        check_keys(entities, constraints, dimensions)
        ids = [str(e.get("id") or f"e{i}") for i, e in enumerate(entities)]
        if len(set(ids)) != len(ids):
            raise KompasMcpError(Code.VALIDATION, "entity ids must be unique")
        if any(_DRAWN_ID.match(i) for i, e in zip(ids, entities, strict=True) if e.get("id")):
            raise KompasMcpError(Code.VALIDATION, "ids x0, x1 … name what is drawn in the sketch already",
                                 hint="give new entities other ids")
        sizes = {i: (4 if e.get("type") == "rect" else
                     (len(e.get("points", [])) - (0 if e.get("closed", True) else 1)) if e.get("type") == "polyline"
                     else 1) for i, e in zip(ids, entities, strict=True)}
        # a fillet (s61) adds its corner arcs after the sides: id.<sides>, id.<sides + 1> … — curves only (a
        # point suffix would take the side's point numbers, not the arc's)
        arc_parts: dict[str, int] = {}
        for i, e in zip(ids, entities, strict=True):
            rounded = entity_fillet(e)
            if rounded is not None:
                arc_parts[i] = sizes[i]
                sizes[i] += len(rounded[1])
        fake = {i: [None] * n for i, n in sizes.items()}
        for row in (*constraints, *dimensions):
            for key in ("a", "b", "of", "axis"):
                m = _REF.match(str(row.get(key, "")))
                if m and m.group(1) in arc_parts and m.group(3) and int(m.group(2) or 0) >= arc_parts[m.group(1)]:
                    raise KompasMcpError(Code.VALIDATION, f"{row[key]!r}: a corner arc of a fillet is referred to "
                                         "as a curve only (radius, tangent, equal_radius)",
                                         hint=f"the sides' points: {m.group(1)}.0:start …")
        kinds = {i: str(e.get("type")) for i, e in zip(ids, entities, strict=True)}
        for i, kind in (pre or {}).items():     # drawn already (В8): one object each
            fake.setdefault(i, [None])
            kinds.setdefault(i, kind)
        for c in constraints:
            if c.get("type") not in CONSTRAINTS:
                raise KompasMcpError(Code.VALIDATION, f"unknown constraint {c.get('type')!r}",
                                     hint=" | ".join(CONSTRAINTS))
            for key, want in zip(("a", "b"), CONSTRAINTS[c["type"]][1], strict=False):
                if key == "b" and c.get("b") == "origin":
                    # plan 09 П.18 / gap В2: the sketch origin as the other end of a coincidence
                    if c["type"] != "coincident":
                        raise KompasMcpError(Code.VALIDATION, "'origin' goes with a coincident constraint",
                                             hint="{type: 'coincident', a: 'e0:start', b: 'origin'}")
                    continue
                self._sk_ref(fake, c.get(key, ""), want, kinds)
            if c["type"] == "symmetric":
                if not c.get("axis"):
                    raise KompasMcpError(Code.VALIDATION, "symmetric needs axis: the line the points are symmetric "
                                         "about", hint="{type: 'symmetric', a: 'p:center', b: 'q:center', axis: 'ax'}")
                self._sk_ref(fake, c["axis"], "c", kinds)
        names: list[str] = []
        counters: dict[str, int] = {}
        for dspec in dimensions:
            t = dspec.get("type")
            if t not in DIM_PREFIX:
                raise KompasMcpError(Code.VALIDATION, f"unknown dimension type {t!r}",
                                     hint="length | horizontal | vertical | diameter | radius | angle")
            for key in ("of",) if t in ("length", "diameter", "radius") else ("a", "b"):
                self._sk_ref(fake, dspec.get(key, ""), "c" if key == "of" or t == "angle" else "p", kinds)
            # protocol 36 / false success: a negative size moved the drawn part to the other side of the point
            # (X −250…−20 became 20…250, the variable said 20 while the expression said '-20'): a size is a distance
            val, ex = dspec.get("value"), dspec.get("expr")
            if t != "angle" and ((isinstance(val, (int, float)) and not isinstance(val, bool) and val < 0)
                                 or (isinstance(ex, str) and ex.lstrip().startswith("-"))):
                raise KompasMcpError(Code.VALIDATION, f"a {t} dimension cannot be negative ({ex or val})",
                                     hint="a size is a distance: give it positive and draw the part on the other "
                                          "side of the point (swap a and b, or place the entity there)")
            var = dspec.get("var")
            if not var:
                while True:
                    counters[t] = counters.get(t, 0) + 1
                    var = f"{DIM_PREFIX[t]}{counters[t]}"
                    if var not in existing and var not in names:
                        break
            if not re.fullmatch(r"[A-Za-z_\u0400-\u04FF][\w]*", var):
                raise KompasMcpError(Code.VALIDATION, f"dimension variable {var!r} is not a valid name",
                                     hint="a letter or _, then letters, digits, _")
            if var in existing or var in names:
                raise KompasMcpError(Code.VALIDATION, f"dimension variable {var!r} is already used in this part",
                                     hint="variable names are shared by all sketches and operations of the part")
            names.append(var)
        return ids, kinds, names

    def _sketch_fill_drawn(self, sk: Any, frag: Any, view: Any, objs: dict[str, list[Any]], ids: list[str],
                           kinds: dict[str, str], names: list[str], entities: list[dict[str, Any]],
                           constraints: list[dict[str, Any]], dimensions: list[dict[str, Any]], parametric: bool,
                           auto_dimensions: bool, existing: TakenNames) -> dict[str, Any]:
        """Inside BeginEdit, after drawing: constraints, driving dimensions, automatic dimensions."""
        n_auto = (self._auto_constraints(objs, dict(zip(ids, entities, strict=True)))
                  if (parametric or constraints or dimensions) else 0)
        failed = []
        for c in constraints:
            ctype, ops = CONSTRAINTS[c["type"]]
            a, ia = self._sk_ref(objs, c.get("a", ""), ops[0], kinds)
            if c.get("b") == "origin":
                # the sketch's coordinate system is fixed: a point on its origin is a fixed point at (0, 0)
                x, y = self._point_xy(a, ia)
                if abs(x) > 1e-6 or abs(y) > 1e-6:
                    raise KompasMcpError(Code.VALIDATION, f"{c.get('a')} is drawn at ({x:g}, {y:g}), not at the "
                                         "sketch origin",
                                         hint="draw it at 0, 0, or pin the point with h_align + v_align to "
                                         "the origin, or drop the constraint")
                if not self._new_constraint(a, ksCFixedPoint, ia):
                    failed.append(c)
                continue
            b, ib = self._sk_ref(objs, c["b"], ops[1], kinds) if len(ops) > 1 else (None, -1)
            axis = self._sk_ref(objs, c["axis"], "c", kinds)[0] if c["type"] == "symmetric" else None
            if not self._new_constraint(a, ctype, ia, b, ib, axis=axis):
                failed.append(c)
        if failed:
            raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS rejected constraints (conflicting or redundant?)",
                                 details={"rejected": failed})
        for dspec, var in zip(dimensions, names, strict=True):
            self._dimension(view, objs, dspec, var, kinds)
        exprs: dict[str, Any] = {var: str(d["expr"]) for d, var in zip(dimensions, names, strict=True)
                                 if d.get("expr") is not None}
        # plan 09 П.22 / gap В12: `value` was silently skipped — the size stayed as drawn
        exprs.update({var: float(d["value"]) for d, var in zip(dimensions, names, strict=True)
                      if d.get("expr") is None and isinstance(d.get("value"), (int, float))
                      and not isinstance(d.get("value"), bool)})
        if exprs:
            self._set_sketch_vars(sk, frag, exprs)
        auto_names: list[str] = []
        auto_notes: list[str] = []
        if auto_dimensions:
            # a rectangle / circle / arc nobody dimensioned gets driving dimensions and a fixed anchor, so the
            # simple sketch is fully defined and its sizes are variables (video review: "blue sketches")
            def base(ref: Any) -> str:
                return str(ref or "").split(".")[0].split(":")[0]
            # generalization test 30.11 (Т7): a dimension that only PLACES an entity (from its centre / corner to
            # something else) counted as sizing it — four holes positioned by expressions got no diameter and no
            # anchor, the sketch stayed under-defined and a later variables_set broke it. A dimension sizes an entity
            # when it measures the entity itself (`of`) or two of its own points / sides; one that places it adds the
            # size dimensions but no fixed anchor (the anchor would fight the placing dimensions).
            sized: set[str] = set()
            placed: set[str] = set()
            for dspec in dimensions:
                if dspec.get("of"):
                    sized.add(base(dspec["of"]))
                ab = [base(dspec.get(k)) for k in ("a", "b") if dspec.get(k)]
                if len(ab) == 2 and ab[0] == ab[1]:
                    sized.add(ab[0])
                placed.update(ab)
            # a point of it held by a constraint (aligned / coincident centres) places it too: a fixed anchor there
            # froze h3 while the dimensions moved h2 and h4 — «the change breaks» on the next variables_set
            placed |= {base(c.get(k)) for c in constraints for k in ("a", "b") if ":" in str(c.get(k) or "")}
            fixed = {base(c.get("a")) for c in constraints if c.get("type") == "fix" or c.get("b") == "origin"}
            fixed |= placed
            for eid, e in zip(ids, entities, strict=True):
                t = e.get("type")
                if eid in sized or t not in ("rect", "circle", "arc"):
                    continue
                if t == "rect" and e.get("fillet") is not None:
                    # s61: the sides are shorter than w and h — width between the left and right sides, height
                    # between the bottom and top ones, and the radius of the first corner arc (the others equal it)
                    extra = [({"type": "horizontal", "a": f"{eid}.3:start", "b": f"{eid}.1:start"}, "L"),
                             ({"type": "vertical", "a": f"{eid}.0:start", "b": f"{eid}.2:start"}, "L"),
                             ({"type": "radius", "of": f"{eid}.4"}, "R")]
                    anchor = f"{eid}.0:start"
                elif t == "rect":
                    extra = [({"type": "length", "of": f"{eid}.0"}, "L"),
                             ({"type": "length", "of": f"{eid}.1"}, "L")]
                    anchor = f"{eid}.0:start"
                else:
                    extra = [({"type": "diameter" if t == "circle" else "radius", "of": eid},
                              "D" if t == "circle" else "R")]
                    anchor = f"{eid}:center"
                try:
                    for dspec, prefix in extra:
                        n = 1
                        while any(f"{prefix}{n}" in x for x in (existing, names, auto_names)):
                            n += 1
                        self._dimension(view, objs, dspec, f"{prefix}{n}", kinds)
                        auto_names.append(f"{prefix}{n}")
                    if eid not in fixed:
                        o, idx = self._sk_ref(objs, anchor, "p", kinds)
                        self._new_constraint(o, ksCFixedPoint, idx)
                except KompasMcpError as err:
                    held = (err.details or {}).get("constraints_on_it")
                    # not a failure: the size already follows from the constraints (plan 09 П.23 / gap В4)
                    auto_notes.append(f"{eid}: no automatic dimension — its size already follows from {', '.join(held)}"
                                      if held else f"{eid}: automatic dimensions not added ({err.message})")
        # protocol 53 (lesson 1, V09 / V70 [18]–[21]): a wrong alignment (h_align for v_align on a face's axes)
        # collapsed two lines to points and the R20 arc to R34 — ok, fully_defined. A line drawn with a length and
        # solved to none is refused (the stage takes the sketch back)
        collapsed = []
        for i in ids if (constraints or dimensions) else ():      # perf c606c7d P3: only what was solved can collapse
            for o in objs.get(i, []):
                seg = try_cast(o, "ILineSegment")
                if seg is not None and math.hypot(seg.X2 - seg.X1, seg.Y2 - seg.Y1) < 1e-6:
                    collapsed.append(i)
        drawn_zero = {i for i, e in zip(ids, entities, strict=True)
                      if e.get("type") == "line" and math.hypot(float(e.get("x2", 0)) - float(e.get("x1", 0)),
                                                                float(e.get("y2", 0)) - float(e.get("y1", 0))) < 1e-6}
        collapsed = sorted(set(collapsed) - drawn_zero)
        # protocol 57 (lesson 10 step 33, B17 / B21): «parallel» to a side of a regular polygon shrank it (r 9 → 4.5)
        # and moved its centre 6.75 mm, ok and fully_defined — a polygon the constraints changed is refused unless a
        # dimension of the call drives it
        moved_poly = []
        for i, e in zip(ids, entities, strict=True) if (constraints or dimensions) else ():
            if e.get("type") != "polygon":
                continue
            for o in objs.get(i, []):
                q = try_cast(o, "IRegularPolygon")
                if q is None:
                    continue
                dr = abs(float(q.Radius) - float(e.get("r", q.Radius)))
                dc_ = math.hypot(float(q.Xc) - float(e.get("xc", q.Xc)), float(q.Yc) - float(e.get("yc", q.Yc)))
                driven = any(str(dm.get(k, "")).split(":")[0].split(".")[0] == i for k in ("of", "a", "b")
                             for dm in dimensions)
                if (dr > 1e-6 or dc_ > 1e-6) and not driven:
                    moved_poly.append(f"{i} (r {e.get('r')} → {float(q.Radius):g}, centre moved {dc_:.3g} mm)")
        if moved_poly:
            raise KompasMcpError(Code.VERIFY_FAILED, f"the constraints changed the regular polygon {moved_poly}: "
                                 "the sketch is not what was drawn", hint="a side of a regular polygon is no segment "
                                 "of its own: turn the polygon by its angle instead of «parallel» to a side",
                                 changed="no")
        if collapsed:
            raise KompasMcpError(Code.VERIFY_FAILED, f"the constraints / dimensions collapsed {collapsed} to a point "
                                 "(zero length): the sketch is not what was drawn",
                                 hint="check h_align / v_align against the sketch's own axes (sketch_axes in the "
                                      "answer of a sketch on a face) and the dimensions", changed="no")
        state = STATES.get(sk.ConstraintsState, sk.ConstraintsState)
        if state == "fully_defined":
            # protocols 42, 53 (lesson 2, K27): this read said fully_defined and inspect_model (dimension variables
            # bound) said under_defined — bound here, in this edit (perf c606c7d P2: not a second BeginEdit)
            bind_dimension_vars(frag)
            state = STATES.get(sk.ConstraintsState, sk.ConstraintsState)
        res = {"ids": ids, "auto_constraints": n_auto, "dimension_vars": names + auto_names,
               "constraints_state": state}
        if auto_names:
            res["auto_dimension_vars"] = auto_names
        if auto_notes:
            res["notes"] = auto_notes
        return res
