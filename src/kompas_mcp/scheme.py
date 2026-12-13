"""A scheme drawn as a sheet (plan 10-И П7): УГО fragments inserted with an attribute of the server's own type (s258,
s271), wires as line segments and polylines. No KOMPAS here: the attribute's values, the pins of an insertion on the
sheet, the nets made of wires and pins.

The attribute (s271: its values and the object it sits on read in a fresh KOMPAS without the server's .lat, the type
itself does not — so the first column says whose it is):
  0 MARK, 1 designator, 2 name (for the ПЭ3), 3 pins «1:-8,0;2:8,0» (the fragment's own mm), 4 the УГО's name.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

MARK = "kompas_mcp УГО 1"
COLUMNS = ("mark", "ref", "name", "pins", "symbol")
TOL_MM = 0.05                     # a wire end this close to a pin or another wire is on it


def pins_text(pins: dict[str, tuple[float, float]]) -> str:
    return ";".join(f"{k}:{_num(x)},{_num(y)}" for k, (x, y) in pins.items())


def _num(v: float) -> str:
    return f"{float(v):.4f}".rstrip("0").rstrip(".")


def pins_parse(text: str) -> dict[str, tuple[float, float]]:
    """«1:-8,0;2:8,0» -> {"1": (-8, 0), "2": (8, 0)}; a malformed entry is a ValueError naming it."""
    out: dict[str, tuple[float, float]] = {}
    for part in (text or "").split(";"):
        if not part.strip():
            continue
        name, sep, xy = part.rpartition(":")
        xs, _, ys = xy.partition(",")
        if not sep or not name.strip():
            raise ValueError(f"pin {part!r}: «name:x,y»")
        out[name.strip()] = (float(xs), float(ys))
    return out


def check_pin_name(name: str) -> None:
    if not name or any(c in name for c in ":;,") or name != name.strip():
        raise ValueError(f"pin name {name!r}: no «:», «;», «,» or edge spaces")


def place(p: tuple[float, float], x: float, y: float, angle: float, mirror: bool, scale: float) -> tuple[float, float]:
    """A fragment point on the sheet: scaled, mirrored about the fragment's X axis, turned by angle (deg, counter-
    clockwise), moved to (x, y) — the order of IInsertionFragment.SetPlacement."""
    px, py = p[0] * scale, p[1] * scale
    if mirror:
        py = -py
    a = math.radians(angle)
    return x + px * math.cos(a) - py * math.sin(a), y + px * math.sin(a) + py * math.cos(a)


@dataclass
class Element:
    ref: str
    name: str
    symbol: str
    x: float
    y: float
    angle: float
    pins: dict[str, tuple[float, float]] = field(default_factory=dict)     # on the sheet


@dataclass
class Nets:
    nets: list[list[str]]               # each «R1:1», sorted; only nets with two or more pins
    unconnected: list[str]              # pins no wire reaches
    open_ends: list[tuple[float, float]]  # wire ends on no pin and no other wire
    single: list[str]                   # a wire from a pin that reaches no other pin


def _on_segment(p: tuple[float, float], a: tuple[float, float], b: tuple[float, float]) -> bool:
    (px, py), (ax, ay), (bx, by) = p, a, b
    dx, dy = bx - ax, by - ay
    ln2 = dx * dx + dy * dy
    if ln2 < 1e-12:
        return math.hypot(px - ax, py - ay) <= TOL_MM
    t = ((px - ax) * dx + (py - ay) * dy) / ln2
    t = min(1.0, max(0.0, t))       # pass 67 F-B67-4: a point just past an end (0.01 mm) is on it, as for open ends
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy)) <= TOL_MM


CELL_MM = 5.0                     # the grid of the wire index (perf 8a22422: pairs of all wires were quadratic)


class _Grid:
    """Wires by the grid cells their box (+ TOL_MM) covers: the wires near a point without walking them all."""

    def __init__(self, wires: list[tuple[tuple[float, float], tuple[float, float]]]) -> None:
        self.wires = wires
        self.cells: dict[tuple[int, int], list[int]] = {}
        for k, (a, b) in enumerate(wires):
            x0, x1 = sorted((a[0], b[0]))
            y0, y1 = sorted((a[1], b[1]))
            for cx in range(self._c(x0 - TOL_MM), self._c(x1 + TOL_MM) + 1):
                for cy in range(self._c(y0 - TOL_MM), self._c(y1 + TOL_MM) + 1):
                    self.cells.setdefault((cx, cy), []).append(k)

    @staticmethod
    def _c(v: float) -> int:
        return math.floor(v / CELL_MM)

    def on(self, p: tuple[float, float]) -> list[int]:
        """The wires the point lies on (an end or the middle), in index order."""
        ks = self.cells.get((self._c(p[0]), self._c(p[1])), [])
        return [k for k in ks if _on_segment(p, *self.wires[k])]


def _inside(p: tuple[float, float], box: tuple[float, float, float, float], eps: float) -> bool:
    return box[0] + eps < p[0] < box[2] - eps and box[1] + eps < p[1] < box[3] - eps


def segment_hits_box(a: tuple[float, float], b: tuple[float, float],
                     box: tuple[float, float, float, float], eps: float = 1.0) -> bool:
    """Does the OPEN segment a-b pass through the box's interior (the box shrunk by eps, so a wire that merely ends on
    the symbol's border — at its pin — is not a crossing)? Liang–Barsky: the parameter range of the segment inside
    the box; a non-empty range shorter than the segment means it went through."""
    x0, y0, x1, y1 = box
    x0, y0, x1, y1 = x0 + eps, y0 + eps, x1 - eps, y1 - eps
    if x1 <= x0 or y1 <= y0:
        return False
    dx, dy = b[0] - a[0], b[1] - a[1]
    t0, t1 = 0.0, 1.0
    for p, q in ((-dx, a[0] - x0), (dx, x1 - a[0]), (-dy, a[1] - y0), (dy, y1 - a[1])):
        if abs(p) < 1e-12:
            if q < 0:
                return False
            continue
        r = q / p
        if p < 0:
            t0 = max(t0, r)
        else:
            t1 = min(t1, r)
        if t0 >= t1:
            return False
    return t1 - t0 > 1e-6


def wires_through(wires: list[tuple[tuple[float, float], tuple[float, float]]],
                  boxes: dict[str, tuple[float, float, float, float]]) -> list[dict[str, Any]]:
    """Wires crossing the BODY of an element (ГОСТ 2.702: lines of connection must not pass through the symbol's
    outline): [{"ref": element, "wire": [[x1, y1], [x2, y2]]}], one entry per element and wire."""
    out: list[dict[str, Any]] = []
    for ref, box in boxes.items():
        for a, b in wires:
            if segment_hits_box(a, b, box):
                out.append({"ref": ref, "wire": [[round(a[0], 2), round(a[1], 2)],
                                                 [round(b[0], 2), round(b[1], 2)]]})
    return out


def nets(elements: list[Element], wires: list[tuple[tuple[float, float], tuple[float, float]]]) -> Nets:
    """Wires (segments, sheet mm) joined where an end meets another wire (its end or its middle — a junction) or a
    pin; pins joined through them. A wire crossing another without an end on it is not joined (ГОСТ 2.702)."""
    parent = list(range(len(wires)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(i: int, j: int) -> None:
        parent[find(i)] = find(j)

    grid = _Grid(wires)
    for i, (a, b) in enumerate(wires):
        for p in (a, b):                     # an end of i on j (any point of j) joins them; both ways are ends
            for j in grid.on(p):
                if j != i:
                    union(i, j)
    pin_of: dict[str, int | None] = {}
    pin_pts: dict[tuple[int, int], list[tuple[float, float]]] = {}
    for el in elements:
        for name, p in el.pins.items():
            hit = grid.on(p)
            pin_of[f"{el.ref}:{name}"] = hit[0] if hit else None
            pin_pts.setdefault((_Grid._c(p[0]), _Grid._c(p[1])), []).append(p)
    groups: dict[int, list[str]] = {}
    for pid, k in pin_of.items():
        if k is not None:
            groups.setdefault(find(k), []).append(pid)
    open_ends = []
    for i, (a, b) in enumerate(wires):
        for p in (a, b):
            near = pin_pts.get((_Grid._c(p[0]), _Grid._c(p[1])), [])
            on_pin = any(math.hypot(p[0] - q[0], p[1] - q[1]) <= TOL_MM for q in near) or any(
                math.hypot(p[0] - q[0], p[1] - q[1]) <= TOL_MM
                for dx in (-1, 0, 1) for dy in (-1, 0, 1) if dx or dy
                for q in pin_pts.get((_Grid._c(p[0]) + dx, _Grid._c(p[1]) + dy), []))
            if not on_pin and not any(j != i for j in grid.on(p)):
                open_ends.append((round(p[0], 3), round(p[1], 3)))
    key = _pin_key
    return Nets(sorted((sorted(g, key=key) for g in groups.values() if len(g) > 1), key=lambda g: key(g[0])),
                sorted((p for p, k in pin_of.items() if k is None), key=key), open_ends,
                sorted((g[0] for g in groups.values() if len(g) == 1), key=key))


def _pin_key(pid: str) -> tuple:
    from .ecad.refdes import split_refdes
    ref, _, pin = pid.partition(":")
    try:
        code, no = split_refdes(ref)
    except ValueError:
        code, no = ref, None
    return code, -1 if no is None else no, int(pin) if pin.isdigit() else 0, pin
