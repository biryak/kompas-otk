"""Plan 09 item 3.3 (research 06, п. 5.5): the degrees of freedom a component keeps after its mates — pure linear
algebra on 6 columns, no COM (the mate geometry is read in backends/com_dof.py, s74).

A small motion of a rigid component is a twist (v, ω): a point p moves by v + ω × p. A mate between geometry of two
components is a set of linear conditions on their RELATIVE twist; a condition c · (motion of p) = 0 is the row
[c, p × c]. Rows from every mate of a component, against its partners held still: rank = closed degrees of freedom,
the null space = what is left (relative to partners that may move themselves). KOMPAS has no API for this (s74:
«Degrees» only on arrays and parametric constraints).

Geometry: {"kind": "plane", "n", "p"} | {"kind": "line", "a", "p"} | {"kind": "point", "p"}.
"""

from __future__ import annotations

import math
from typing import Any

Vec = tuple[float, float, float]
EPS = 1e-6


def _cross(a: Vec, b: Vec) -> Vec:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _dot(a: Vec, b: Vec) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _unit(a: Vec) -> Vec:
    n = math.sqrt(_dot(a, a)) or 1.0
    return (a[0] / n, a[1] / n, a[2] / n)


def _perp(n: Vec) -> tuple[Vec, Vec]:
    t = (1.0, 0.0, 0.0) if abs(n[0]) < 0.9 else (0.0, 1.0, 0.0)
    t1 = _unit(_cross(n, t))
    return t1, _cross(n, t1)


def _move(c: Vec, p: Vec) -> list[float]:
    """p stays put along c."""
    return [*c, *_cross(p, c)]


def _turn(w: Vec) -> list[float]:
    """no rotation about w."""
    return [0.0, 0.0, 0.0, *w]


def mate_rows(kind: str, g1: dict[str, Any], g2: dict[str, Any]) -> list[list[float]] | None:
    """The conditions of one mate; None = a kind / geometry pair this does not model (then no verdict is given)."""
    a, b = sorted((g1, g2), key=lambda g: ("point", "line", "plane").index(g["kind"]))
    pair = (a["kind"], b["kind"])
    if kind in ("coincident", "distance"):
        if pair == ("plane", "plane"):
            n = b["n"]
            return [_move(n, b["p"]), *(_turn(_cross(n, t)) for t in _perp(n))]
        if pair == ("point", "plane"):
            return [_move(b["n"], a["p"])]
        if pair == ("line", "plane"):
            n = b["n"]
            return [_move(n, a["p"]), _turn(_cross(a["a"], n))]
        if pair == ("point", "point"):
            return [_move(e, a["p"]) for e in ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))]
        if pair == ("point", "line"):
            return [_move(t, a["p"]) for t in _perp(b["a"])]
        if pair == ("line", "line"):
            kind = "concentric" if kind == "coincident" else "distance_lines"
    if kind == "concentric" and pair == ("line", "line"):
        ax = b["a"]
        return [*(_move(t, b["p"]) for t in _perp(ax)), *(_turn(_cross(ax, t)) for t in _perp(ax))]
    if kind == "distance_lines":                     # parallel axes a given distance apart
        ax = b["a"]
        off = tuple(a["p"][k] - b["p"][k] for k in range(3))
        off = tuple(off[k] - _dot(off, ax) * ax[k] for k in range(3))
        rows = [_turn(_cross(ax, t)) for t in _perp(ax)]
        if math.sqrt(_dot(off, off)) > EPS:
            rows.append(_move(_unit(off), a["p"]))
        return rows
    if kind == "parallel":
        if pair == ("plane", "plane"):
            return [_turn(_cross(b["n"], t)) for t in _perp(b["n"])]
        if pair == ("line", "line"):
            return [_turn(_cross(b["a"], t)) for t in _perp(b["a"])]
        if pair == ("line", "plane"):
            return [_turn(_cross(a["a"], b["n"]))]
    if kind in ("perpendicular", "angle"):
        u = a.get("n") or a.get("a")
        w = b.get("n") or b.get("a")
        if pair in (("plane", "plane"), ("line", "line")) and u and w:
            x = _cross(u, w)
            if math.sqrt(_dot(x, x)) < EPS:
                if kind == "perpendicular":
                    return None                        # parallel faces cannot be perpendicular: a broken mate
                # an angle of 0° / 180°: n1·n2 = ±1 holds only with the normals together — two rotations, as parallel
                return [_turn(_cross(w, t)) for t in _perp(w)]
            return [_turn(_unit(x))]
        if pair == ("line", "plane") and kind == "perpendicular":
            return [_turn(_cross(a["a"], t)) for t in _perp(b["n"])]
    if kind == "tangent" and pair == ("line", "plane"):          # a cylinder (its axis) touching a plane
        return [_move(b["n"], a["p"]), _turn(_cross(a["a"], b["n"]))]
    return None


def _null(rows: list[list[float]]) -> list[list[float]]:
    return _null_n(rows, 6)


def free_motions(rows: list[list[float]]) -> list[dict[str, Any]]:
    """What is left free: pure translations first (directions), then rotations (axis direction and a point on it;
    a screw motion is named by its rotation)."""
    basis = _null(rows)
    if not basis:
        return []
    # translations: the part of the null space with ω = 0 — the null space of the ω-columns within the basis
    k = len(basis)
    w_rows = [[basis[j][3 + i] for j in range(k)] for i in range(3)]
    coefs = _null_n(w_rows, k)
    out: list[dict[str, Any]] = []
    for cf in coefs:
        v = [sum(cf[j] * basis[j][i] for j in range(k)) for i in range(3)]
        out.append({"move": "translate", "direction": [round(x, 6) + 0.0 for x in _unit(tuple(v))]})
    seen: list[Vec] = []                                  # independent rotation directions (Gram–Schmidt)
    for vec in basis:
        w = tuple(vec[3:])
        r = w
        for s_ in seen:
            r = tuple(r[k] - _dot(r, s_) * s_[k] for k in range(3))
        if math.sqrt(_dot(r, r)) < 1e-4 * max(1.0, math.sqrt(_dot(w, w))):
            continue
        seen.append(_unit(r))
        wl = math.sqrt(_dot(w, w))
        v = tuple(vec[:3])
        p = tuple(x / (wl * wl) for x in _cross(w, v))           # the point of the axis nearest the origin
        out.append({"move": "rotate", "axis": [round(x, 6) + 0.0 for x in _unit(w)],
                    "through": [round(x, 4) + 0.0 for x in p]})
    return out


def _null_n(rows: list[list[float]], n: int) -> list[list[float]]:
    """A basis of the null space of rows with n columns, by Gauss–Jordan with partial pivoting."""
    m = [list(r) for r in rows]
    piv: list[int] = []
    r = 0
    for c in range(n):
        best = max(range(r, len(m)), key=lambda i: abs(m[i][c]), default=None)
        if best is None or abs(m[best][c]) < EPS:
            continue
        m[r], m[best] = m[best], m[r]
        m[r] = [x / m[r][c] for x in m[r]]
        for i in range(len(m)):
            if i != r and abs(m[i][c]) > 0:
                f = m[i][c]
                m[i] = [x - f * y for x, y in zip(m[i], m[r], strict=True)]
        piv.append(c)
        r += 1
        if r == len(m):
            break
    out = []
    for fc in (c for c in range(n) if c not in piv):
        v = [0.0] * n
        v[fc] = 1.0
        for i, pc in enumerate(piv):
            v[pc] = -m[i][fc]
        out.append(v)
    return out
