"""Plan 09 item 2.5: typical elements built by the server's ГОСТ tables (gost.py) — pure geometry, no COM.

The groove and undercut profiles follow ASCON's own methods of the «Стандартные изделия» library (KOMPAS-3D v25,
Libs\\PolynomLib\\DATA\\vault\\methods\\kompas\\3d\\8820-69.vbs and 10549-80.vbs, read only): the same points, the
same radii. Their two steps (cut the profile, then add the shoulder fillet back) are one cut here: the region the
two leave removed. Local coordinates of a profile: a — along the axis from the chosen end of the face into it, rho —
the radius; arcs run counter-clockwise from a1 to a2 (degrees). The profile goes e mm above the surface so the cut
never shares a face with the part.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

from . import gost
from .errors import Code, KompasMcpError

C45 = math.cos(math.radians(45))
ABOVE = 1.0                                          # mm of the profile above the surface


def _line(p: tuple[float, float], q: tuple[float, float]) -> dict[str, Any]:
    return {"type": "line", "p": p, "q": q}


def _arc(c: tuple[float, float], r: float, a1: float, a2: float) -> dict[str, Any]:
    def at(a: float) -> tuple[float, float]:
        return (c[0] + r * math.cos(math.radians(a)), c[1] + r * math.sin(math.radians(a)))
    return {"type": "arc", "c": c, "r": r, "a1": a1, "a2": a2, "p": at(a1), "q": at(a2)}


def _shoulder(r: float, r1: float, rr: float) -> tuple[list[dict[str, Any]], tuple[float, float]]:
    """From the top of the profile at the shoulder (a = 0) down to the bottom: the fillet rr between the shoulder
    face and the bottom (POLYNOM adds it back as a boss). Returns the segments and the start point at the top."""
    h = r - r1
    if rr <= 0:
        return [_line((0.0, r + ABOVE), (0.0, r1))], (0.0, r + ABOVE)
    if rr <= h:                                      # the fillet ends on the shoulder face below the surface
        return [_line((0.0, r + ABOVE), (0.0, r1 + rr)), _arc((rr, r1 + rr), rr, 180.0, 270.0)], (0.0, r + ABOVE)
    # the fillet is taller than the groove is deep: it leaves the surface at a = xa
    xa = rr - math.sqrt(rr * rr - (rr - h) ** 2)
    a1 = math.degrees(math.atan2(r - (r1 + rr), xa - rr)) % 360.0
    return [_line((xa, r + ABOVE), (xa, r)), _arc((rr, r1 + rr), rr, a1, 270.0)], (xa, r + ABOVE)


def _close(segs: list[dict[str, Any]], start: tuple[float, float], end: tuple[float, float], r: float) -> None:
    top = r + ABOVE
    segs.append(_line(end, (end[0], top)))
    segs.append(_line((end[0], top), start))


def profile(shape: str, r: float, h: float, b: float, rr: float = 0.0, rr1: float = 0.0) -> list[dict[str, Any]]:
    """shape: 'flank' — ГОСТ 8820 исп. 1 / ГОСТ 10549 тип 1 (fillet rr at the shoulder, bottom, fillet rr1, a 45°
    flank out to a = b + h); 'tangent' — ГОСТ 8820 исп. 2 (one arc rr, a straight flank tangent to it out to a = b);
    'trapezoid' — ГОСТ 10549 тип 2 (fillet rr at the shoulder, bottom, a 45° flank out to a = b)."""
    r1 = r - h
    if not (0 < h < r and b > 0):
        raise KompasMcpError(Code.VALIDATION, f"no such profile: depth {h:g}, width {b:g} on Ø{2 * r:g}")
    if shape == "tangent":
        c = (rr, r1 + rr)
        p1 = (b, r)
        d = math.hypot(p1[0] - c[0], p1[1] - c[1])
        if rr <= 0 or d <= rr:
            raise KompasMcpError(Code.VALIDATION, f"the radius {rr:g} does not fit the groove width {b:g}")
        phi = math.degrees(math.atan2(p1[1] - c[1], p1[0] - c[0]))
        t = (phi - math.degrees(math.acos(rr / d))) % 360.0
        head, start = _shoulder(r, r1, rr)
        arc = head[-1]
        segs = head[:-1] + [_arc(c, rr, arc["a1"], t)]
        segs.append(_line(segs[-1]["q"], p1))
        _close(segs, start, p1, r)
        return segs
    segs, start = _shoulder(r, r1, rr)
    x_bottom = rr if rr > 0 else 0.0
    if shape == "flank":
        x0 = b + rr1 * (1 - C45)
        x4 = x0 - rr1 * C45
        if x4 < x_bottom - 1e-9 or rr1 * (1 - C45) > h + 1e-9:
            raise KompasMcpError(Code.VALIDATION, f"the radii {rr:g} / {rr1:g} do not fit the width {b:g} and "
                                 f"depth {h:g}")
        if x4 > x_bottom + 1e-9:
            segs.append(_line((x_bottom, r1), (x4, r1)))
        last = (x4, r1)
        if rr1 > 0:
            segs.append(_arc((x4, r1 + rr1), rr1, 270.0, 315.0))
            last = segs[-1]["q"]
        end = (b + h, r)
        segs.append(_line(last, end))
    elif shape == "trapezoid":
        x2 = b - h
        if x2 < x_bottom - 1e-9:
            raise KompasMcpError(Code.VALIDATION, f"the radius {rr:g} does not fit the width {b:g}")
        if x2 > x_bottom + 1e-9:
            segs.append(_line((x_bottom, r1), (x2, r1)))
        end = (b, r)
        segs.append(_line((x2, r1), end))
    else:
        raise KompasMcpError(Code.VALIDATION, f"unknown profile shape {shape!r}")
    _close(segs, start, end, r)
    return segs


def slot(xs: float, length: float, b: float) -> list[dict[str, Any]]:
    """A key slot with round ends (ГОСТ 23360, a key of исп. 1) in local (along the axis, across) coordinates."""
    if length <= b:
        raise KompasMcpError(Code.VALIDATION, f"the keyway length {length:g} must exceed its width {b:g}")
    w = b / 2
    x1, x2 = xs + w, xs + length - w
    return [_line((x1, -w), (x2, -w)), _arc((x2, 0.0), w, 270.0, 450.0), _line((x2, w), (x1, w)),
            _arc((x1, 0.0), w, 90.0, 270.0)]


def to_sketch(segs: list[dict[str, Any]], m: Callable[[float, float], tuple[float, float]]) -> list[dict[str, Any]]:
    """Map local segments into a sketch's 2D coordinates by m (rigid, maybe mirrored): sketch_create entities, every
    arc counter-clockwise in the sketch."""
    o, ex, ey = m(0.0, 0.0), m(1.0, 0.0), m(0.0, 1.0)
    det = (ex[0] - o[0]) * (ey[1] - o[1]) - (ex[1] - o[1]) * (ey[0] - o[0])
    out: list[dict[str, Any]] = []
    for s in segs:
        if s["type"] == "line":
            (x1, y1), (x2, y2) = m(*s["p"]), m(*s["q"])
            out.append({"type": "line", "x1": x1, "y1": y1, "x2": x2, "y2": y2})
            continue
        c = m(*s["c"])
        p, q = m(*s["p"]), m(*s["q"])
        if det < 0:                                  # a mirror turns the arc clockwise: draw it from q to p
            p, q = q, p
        a1 = math.degrees(math.atan2(p[1] - c[1], p[0] - c[0])) % 360.0
        a2 = math.degrees(math.atan2(q[1] - c[1], q[0] - c[0])) % 360.0
        if abs(s["a2"] - s["a1"]) >= 360.0 - 1e-9:
            raise KompasMcpError(Code.VALIDATION, "a full circle is not a profile arc")
        out.append({"type": "arc", "xc": c[0], "yc": c[1], "r": s["r"], "a1": a1, "a2": a2, "ccw": True})
    return out


# ------------------------------------------------------------------------------------------- sizes by the tables
def groove_sizes(d: float, version: int, width: float | None) -> dict[str, Any]:
    """ГОСТ 8820, outer grinding on the cylinder, исп. 1 or 2 (POLYNOM: «Канавки для наружного шлифования по
    цилиндру исп 1, 2»)."""
    t = gost.lookup("groove", f"{d:g} outer")
    rows = t["grooves"]
    if width is not None:
        rows = [g for g in rows if abs(float(g["b_isp_1_2"]) - width) < 1e-6]
        if not rows:
            raise KompasMcpError(Code.VALIDATION, f"ГОСТ 8820 gives no width {width:g} for Ø{d:g}",
                                 details={"widths": [g["b_isp_1_2"] for g in t["grooves"]]})
    if len(rows) > 1:
        raise KompasMcpError(Code.VALIDATION, f"ГОСТ 8820 gives several widths for Ø{d:g}: pick one (width)",
                             details={"widths": [g["b_isp_1_2"] for g in rows]})
    g = rows[0]
    return {"shape": "flank" if version == 1 else "tangent", "b": float(g["b_isp_1_2"]), "h": float(g["h"]),
            "rr": float(g["r"]), "rr1": float(g["r1"]), "d1": float(g["d1"]), "row": g, "source": t["source"],
            "name": f"Канавка ГОСТ 8820-69 исп.{version} b={g['b_isp_1_2']:g}"}


def undercut_sizes(thread: str, d_face: float, kind: str) -> dict[str, Any]:
    """ГОСТ 10549, external thread: type 1 normal / narrow, type 2 (POLYNOM: «Проточки для наружной резьбы»)."""
    t = gost.lookup("undercut", f"{thread} external")
    p = float(t["pitch_mm"])
    if abs(d_face - float(t["d_mm"])) > max(0.3 * p, 0.01):
        raise KompasMcpError(Code.VALIDATION, f"the face is Ø{d_face:g}, the thread {thread} needs a shaft "
                             f"Ø{t['d_mm']:g}", hint="pick the cylinder that carries the thread")
    row = t[{"1": "type1_normal", "1_narrow": "type1_narrow", "2": "type2"}[kind]]
    h = (d_face - float(row["df"])) / 2
    if kind == "2":
        sz = {"shape": "trapezoid", "b": float(row["f"]), "h": h, "rr": float(row["R2"]), "rr1": 0.0}
    else:
        sz = {"shape": "flank", "b": float(row["f"]), "h": h, "rr": float(row["R"]), "rr1": float(row["R1"])}
    label = {"1": "тип 1", "1_narrow": "тип 1 узкая", "2": "тип 2"}[kind]
    return {**sz, "df": float(row["df"]), "pitch": p, "row": row, "source": t["source"],
            "name": f"Проточка ГОСТ 10549-80 {label} {thread}"}


def keyway_sizes(d: float, length: float) -> dict[str, Any]:
    t = gost.lookup("keyway", f"{d:g}")
    k = t["key"]
    warn = []
    if not k["l_from"] <= length <= k["l_to"]:
        raise KompasMcpError(Code.VALIDATION, f"ГОСТ 23360 gives a key {k['b']}×{k['h']} lengths {k['l_from']}–"
                             f"{k['l_to']} mm, not {length:g}")
    if all(abs(length - x) > 1e-6 for x in t["key_lengths_mm"]):
        near = min(t["key_lengths_mm"], key=lambda x: abs(x - length))
        warn.append(f"the length {length:g} is not in the key length row of ГОСТ 23360 (nearest {near:g})")
    return {"b": float(k["b"]), "h": float(k["h"]), "t1": float(k["t1"]), "length": float(length), "key": k,
            "source": t["source"], "warnings": warn,
            "name": f"Паз шпоночный {k['b']}x{k['h']}x{length:g} ГОСТ 23360-78"}
