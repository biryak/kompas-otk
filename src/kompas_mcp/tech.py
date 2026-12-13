"""Plan 09 item 2.6: technology checks beyond holes (research 07, TK-10, TK-11, TK-21) — pure geometry over face
descriptors read by backends/com_tech.py; no COM here.

A face descriptor: {"kind": "plane", "n": outward unit normal, "p": a point, "pts": boundary points} or
{"kind": "cyl", "r", "axis": unit direction, "c": a point on the axis, "concave": bool, "full": bool, "pts"}.
KOMPAS's normal points out of the material (s72), so material lies behind every face. Thresholds come from the user
(a shop standard, the technologist) — without one a check does not run.
"""

from __future__ import annotations

import math
from typing import Any

Vec = tuple[float, float, float]
PAR = 1 - 1e-6                                       # |cos| of parallel normals / axes


def _sub(a: Vec, b: Vec) -> Vec:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _dot(a: Vec, b: Vec) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a: Vec, b: Vec) -> Vec:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _unit(a: Vec) -> Vec:
    n = math.sqrt(_dot(a, a)) or 1.0
    return (a[0] / n, a[1] / n, a[2] / n)


def _basis(n: Vec) -> tuple[Vec, Vec]:
    t = (1.0, 0.0, 0.0) if abs(n[0]) < 0.9 else (0.0, 1.0, 0.0)
    e1 = _unit(_cross(n, t))
    return e1, _cross(n, e1)


def _box(pts: list[Vec], e1: Vec, e2: Vec) -> tuple[float, float, float, float]:
    us = [_dot(p, e1) for p in pts]
    vs = [_dot(p, e2) for p in pts]
    return min(us), max(us), min(vs), max(vs)


def _overlap(a: dict[str, Any], b: dict[str, Any], n: Vec, tol: float = 1e-6) -> tuple[float, float] | None:
    """Overlap of two parallel faces' boxes seen along n: its two sizes, or None."""
    e1, e2 = _basis(n)
    a0, a1, a2, a3 = _box(a["pts"], e1, e2)
    b0, b1, b2, b3 = _box(b["pts"], e1, e2)
    w, h = min(a1, b1) - max(a0, b0), min(a3, b3) - max(a2, b2)
    return (w, h) if w > tol and h > tol else None


def _axis_span(f: dict[str, Any]) -> tuple[float, float]:
    ts = [_dot(_sub(p, f["c"]), f["axis"]) for p in f["pts"]]
    return min(ts), max(ts)


def inner_radii(faces: list[dict[str, Any]], r_min: float) -> list[dict[str, Any]]:
    """TK-10: a concave rounded inner corner (a partial cylinder with the material outside it) smaller than r_min —
    the cutter that makes it is thinner than the shop allows. Full cylinders are holes: not corners."""
    out = []
    for i, f in enumerate(faces):
        if f["kind"] == "cyl" and f["concave"] and not f["full"] and f["r"] < r_min - 1e-9:
            lo, hi = _axis_span(f)
            out.append({"face": i, "radius_mm": round(f["r"], 4), "depth_mm": round(hi - lo, 4)})
    return out


def wall_candidates(faces: list[dict[str, Any]], t_min: float) -> list[dict[str, Any]]:
    """TK-11: material thinner than t_min between two faces: parallel planes with opposite normals and the
    material between them; a hole near a face (a concave full cylinder whose axis lies behind a plane); a tube
    (coaxial outer and inner cylinders). Candidates by geometry; the backend confirms each with a measurement."""
    out = []
    planes = [(i, f) for i, f in enumerate(faces) if f["kind"] == "plane"]
    cyls = [(i, f) for i, f in enumerate(faces) if f["kind"] == "cyl"]
    for k, (i, a) in enumerate(planes):
        for j, b in planes[k + 1:]:
            if _dot(a["n"], b["n"]) > -PAR:
                continue
            t = -_dot(_sub(b["p"], a["p"]), a["n"])           # b behind a: material between
            if 1e-6 < t < t_min - 1e-9 and _overlap(a, b, a["n"]):
                out.append({"faces": [i, j], "thickness_mm": round(t, 4), "what": "wall"})
        for j, c in cyls:
            if not (c["concave"] and c["full"]) or abs(_dot(c["axis"], a["n"])) > 1e-6:
                continue
            dist = -_dot(_sub(c["c"], a["p"]), a["n"])        # the axis behind the face, inside the material
            t = dist - c["r"]
            if dist > 0 and 0 < t < t_min - 1e-9:
                e1, e2 = _basis(a["n"])
                b0, b1, b2, b3 = _box(a["pts"], e1, e2)
                if any(b0 - 1e-6 <= _dot(p, e1) <= b1 + 1e-6 and b2 - 1e-6 <= _dot(p, e2) <= b3 + 1e-6
                       for p in c["pts"]):
                    out.append({"faces": [i, j], "thickness_mm": round(t, 4), "what": "hole_to_face"})
    for k, (i, a) in enumerate(cyls):
        for j, b in cyls[k + 1:]:
            if a["concave"] == b["concave"] or abs(_dot(a["axis"], b["axis"])) < PAR:
                continue
            off = _sub(b["c"], a["c"])
            along = _dot(off, a["axis"])
            radial = math.sqrt(max(_dot(off, off) - along * along, 0.0))
            if radial > 1e-4:
                continue                                       # not coaxial
            outer, inner = (a, b) if not a["concave"] else (b, a)
            t = outer["r"] - inner["r"]
            lo1, hi1 = _axis_span(outer)
            lo2, hi2 = _axis_span({**inner, "c": outer["c"], "axis": outer["axis"]})
            if 0 < t < t_min - 1e-9 and min(hi1, hi2) - max(lo1, lo2) > 1e-6:
                out.append({"faces": [i, j], "thickness_mm": round(t, 4), "what": "tube"})
    return out


def slot_candidates(faces: list[dict[str, Any]], ratio_max: float) -> list[dict[str, Any]]:
    """TK-12 / research 06: a slot deeper than ratio_max × its width — two parallel walls facing each other across
    air. The depth needs the floor (a face joined to both walls); the backend finds it and calls slot_depth."""
    out = []
    planes = [(i, f) for i, f in enumerate(faces) if f["kind"] == "plane"]
    for k, (i, a) in enumerate(planes):
        for j, b in planes[k + 1:]:
            if _dot(a["n"], b["n"]) > -PAR:
                continue
            w = _dot(_sub(b["p"], a["p"]), a["n"])            # b in front of a: air between
            if w > 1e-6 and _overlap(a, b, a["n"]):
                out.append({"faces": [i, j], "width_mm": w})
    return out


def neighbours(faces: list[dict[str, Any]]) -> dict[int, set[int]]:
    """Faces that share an edge, from the edge end points already read (perf 3919e27: IsConnectedWith over every
    plane for every slot candidate took the whole budget): two common points (rounded to 1e-4 mm) = a common edge."""
    at: dict[tuple[float, ...], set[int]] = {}
    for i, f in enumerate(faces):
        for p in {tuple(round(c, 4) for c in p) for p in f["pts"]}:
            at.setdefault(p, set()).add(i)
    common: dict[tuple[int, int], int] = {}
    for idx in at.values():
        for a in idx:
            for b in idx:
                if a < b:
                    common[(a, b)] = common.get((a, b), 0) + 1
    out: dict[int, set[int]] = {}
    for (a, b), n in common.items():
        if n >= 2:
            out.setdefault(a, set()).add(b)
            out.setdefault(b, set()).add(a)
    return out


def pick_floor(joined: list[dict[str, Any]]) -> list[int]:
    """Of the faces joined to both walls of a slot, the floor candidates: a face with an opposite partner among
    them is an end wall (the slot is closed both ways along it); the floor faces the open side."""
    return [k for k, f in enumerate(joined)
            if not any(_dot(f["n"], g["n"]) < -PAR for g in joined if g is not f)]


def slot_depth(a: dict[str, Any], b: dict[str, Any], floor: dict[str, Any]) -> float | None:
    """How far the shorter of the two walls rises from the floor (along the floor's normal, which points into the
    slot); None when the floor is not across both walls."""
    m = floor["n"]
    if abs(_dot(m, a["n"])) > 1e-6:
        return None
    d = [max(_dot(_sub(p, floor["p"]), m) for p in w["pts"]) for w in (a, b)]
    return min(d) if min(d) > 1e-6 else None
