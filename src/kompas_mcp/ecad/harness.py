"""Harness geometry without KOMPAS (plan 10-И П8): connection points («Точка подключения») of the connector parts
in the frame of an assembly, and their addresses.

s274: a point [x, y, z] of a part goes to the assembly as the row vector [x, y, z, 1] · M_part · M_sub · … (M =
IPlacement3D.GetMatrix3D of each component up the tree: rows 0..2 are the axes, 12..14 the origin).

The address of a point is «<component designator>:<point name>» (designator = the component's «Обозначение»,
IPart7.Marking, the same refdes П1 writes and the scheme's pins «X1:1» use); a point already named «X1:1» in its
part keeps its name."""

from __future__ import annotations

import math
from collections.abc import Sequence

Matrix = Sequence[float]


def to_parent(p: Sequence[float], m: Matrix) -> tuple[float, float, float]:
    x, y, z = p
    return (x * m[0] + y * m[4] + z * m[8] + m[12], x * m[1] + y * m[5] + z * m[9] + m[13],
            x * m[2] + y * m[6] + z * m[10] + m[14])


def to_assembly(p: Sequence[float], chain: Sequence[Matrix]) -> tuple[float, float, float]:
    """`chain`: the placements from the component itself up to the top assembly's direct child."""
    q = (float(p[0]), float(p[1]), float(p[2]))
    for m in chain:
        q = to_parent(q, m)
    return q


def address(designator: str, name: str) -> str | None:
    """«X1» + «1» -> «X1:1»; a name with «:» is an address already; no designator, no address."""
    name = name.strip()
    if ":" in name:
        return name
    return f"{designator.strip()}:{name}" if designator.strip() and name else None


def check_point_name(name: str) -> str:
    n = (name or "").strip()
    if not n or "|" in n or any(ord(c) < 32 for c in n):
        raise ValueError("a connection point needs a name: the pin («1») or the address «X1:1»")
    return n


def from_parent(p: Sequence[float], m: Matrix) -> tuple[float, float, float]:
    """The inverse of to_parent for a placement without scale: (p − origin) · Rᵀ."""
    d = (p[0] - m[12], p[1] - m[13], p[2] - m[14])
    return (d[0] * m[0] + d[1] * m[1] + d[2] * m[2], d[0] * m[4] + d[1] * m[5] + d[2] * m[6],
            d[0] * m[8] + d[1] * m[9] + d[2] * m[10])


def from_assembly(p: Sequence[float], chain: Sequence[Matrix]) -> tuple[float, float, float]:
    """A point of the assembly in the frame of the component whose placements up the tree are `chain`."""
    q = (float(p[0]), float(p[1]), float(p[2]))
    for m in reversed(chain):
        q = from_parent(q, m)
    return q


def route_points(route: Sequence[object], where: dict[str, tuple[float, float, float]],
                 ambiguous: Sequence[str] = ()) -> list[tuple[float, ...]]:
    """A wire's route: addresses «XS1:1» (looked up in `where`, the assembly's connection points) and [x, y, z]
    points of the assembly, in order; both ends must be addresses, none of `ambiguous` (on several components or
    without a designator). ValueError naming what is wrong."""
    if len(route) < 2:
        raise ValueError("a wire's route: at least its two ends, «XS1:1» … «XS2:3»")
    for k, end in ((0, route[0]), (len(route) - 1, route[-1])):
        if not isinstance(end, str):
            some = ", ".join(sorted(where)[:4]) or "none in the assembly"
            raise ValueError(f"route[{k}] {end} is a point: a wire starts and ends at a connection point given by "
                             f"its address (this assembly's: {some})")
    out: list[tuple[float, ...]] = []
    for k, r in enumerate(route):
        if isinstance(r, str):
            if r.strip() in ambiguous or r.strip().startswith("?:"):
                raise ValueError(f"the address {r!r} is not one point: give the connectors distinct designators "
                                 "(asm_add_component refdes)")
            if r.strip() not in where:
                near = sorted(a for a in where if a.split(":")[0] == r.split(":")[0])[:8]
                raise ValueError(f"no connection point {r!r} in the assembly" + (f" (there: {near})" if near else ""))
            out.append(tuple(where[r.strip()]))
        elif isinstance(r, (list, tuple)) and len(r) == 3 and all(isinstance(c, (int, float)) for c in r):
            out.append(tuple(float(c) for c in r))
        else:
            raise ValueError(f"route[{k}]: «XS1:1» or [x, y, z] mm")
    for a, b in zip(out, out[1:], strict=False):
        if sum((x - y) ** 2 for x, y in zip(a, b, strict=True)) < 1e-6:
            raise ValueError("two points of the route are the same")
    return out


# Таблица присоединений of a harness drawing, ГОСТ 2.414-75 п. 16: «Проводник», «Поз.» (the wire's material by
# the specification), «Присоединения» (the addresses of both ends), «Длина» (when the picture does not give it),
# «Примечание»; «Размеры граф таблицы в настоящем стандарте не устанавливаются» — the widths are the server's, on the
# 5 mm grid, 185 mm: the field of an A4 sheet (п. 14: the table goes on the drawing's first or following sheets).
CONN_COLUMNS = (("Проводник", 20.0), ("Поз.", 10.0), ("Присоединения", 95.0), ("Длина", 20.0), ("Примечание", 40.0))
END_TOL_MM = 0.01


def corner_cuts(pts: Sequence[Sequence[float]], radius: float) -> list[tuple[float, float]]:
    """A route as a polyline with its inner corners rounded at `radius` (s277): per vertex (tangent cut t = r·tan(θ/2),
    arc r·θ), θ the turn there; the ends have none. ValueError when two rounds do not fit on one segment."""
    n = len(pts)
    cuts = [(0.0, 0.0)] * n
    for k in range(1, n - 1):
        u = [b - a for a, b in zip(pts[k - 1], pts[k], strict=True)]
        v = [b - a for a, b in zip(pts[k], pts[k + 1], strict=True)]
        lu, lv = math.hypot(*u), math.hypot(*v)
        if lu < 1e-9 or lv < 1e-9:
            raise ValueError(f"route points {k} and {k + 1 if lv < 1e-9 else k - 1} coincide")
        c = max(-1.0, min(1.0, sum(a * b for a, b in zip(u, v, strict=True)) / (lu * lv)))
        th = math.acos(c)
        if th > math.radians(179):
            raise ValueError(f"the route turns back at point {k}")
        cuts[k] = (radius * math.tan(th / 2), radius * th)
    for k in range(1, n):
        if cuts[k - 1][0] + cuts[k][0] > math.dist(pts[k - 1], pts[k]) + 1e-6:
            raise ValueError(f"the bend radius {radius:g} mm does not fit between route points {k - 1} and {k} "
                             f"({math.dist(pts[k - 1], pts[k]):.1f} mm apart): a smaller radius or points farther "
                             "apart")
    return cuts


def polyline_segments(pts: Sequence[Sequence[float]], radii: Sequence[float]) -> list[float]:
    """The length along a rounded polyline between each two vertices: the straight part between the tangent points
    plus half of each corner's arc (s277: KOMPAS's edges are lines and arcs, their sum is the path)."""
    cuts = [(0.0, 0.0)] * len(pts)
    for k in range(1, len(pts) - 1):
        if radii[k] > 0:
            cuts[k] = corner_cuts(pts[k - 1:k + 2], float(radii[k]))[1]
    return [math.dist(pts[k - 1], pts[k]) - cuts[k - 1][0] - cuts[k][0] + (cuts[k - 1][1] + cuts[k][1]) / 2
            for k in range(1, len(pts))]


def nearest(p: Sequence[float], where: dict[str, tuple[float, float, float]], tol: float = END_TOL_MM) -> str | None:
    """The connection point a wire's end stands on (within tol), or None."""
    best, dist = None, tol
    for a, q in where.items():
        dd = sum((x - y) ** 2 for x, y in zip(p, q, strict=True)) ** 0.5
        if dd <= dist:
            best, dist = a, dd
    return best


def _natural(s: str) -> list:
    import re
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", s)]


def conn_rows(wires: Sequence[dict]) -> list[tuple[str, str, str, str, str]]:
    """One row per wire in the order of their designations: «XS1:1, XS2:3», the length in whole mm."""
    rows = []
    for w in sorted(wires, key=lambda w: _natural(str(w["name"]))):
        ends = ", ".join(e or "?" for e in (w.get("from"), w.get("to")))
        length = math.ceil(float(w["length_mm"]) - 1e-6)       # whole mm, never shorter than the route
        rows.append((str(w["name"]), str(w.get("pos") or ""), ends, f"{length:d}", ""))
    return rows
