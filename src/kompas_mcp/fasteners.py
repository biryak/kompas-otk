"""Plan 09 item 3.2 (research 06 № 15 / 4.2): a fastener audit of an assembly — pure logic, the reading is in
backends/com_fasteners.py (s73).

A fastener is a component named like a standard product: «Болт М12x40 ГОСТ 15589-70», «Винт М12-6gx40 ГОСТ
11738-84», «Шпилька М10x1,25x60 …». Its shank axis runs from the head (t = 0) to the tip (t = shank length); the
holes of the other components coaxial with it are spans [t0, t1] on that axis. Geometry is nominal; norms (the
least thread engagement in diameters, the least protrusion past a nut in pitches) come from the user.
"""

from __future__ import annotations

import re
from typing import Any

_NAME = re.compile(r"^\s*(Болт|Винт|Шпилька|Bolt|Screw|Stud)\b(.*)$", re.IGNORECASE)
# М12x40 · М12-6gx40 · А2.М8-6gx25 · М10x1,25x60 · М20x1.5-6gx80
_SIZE = re.compile(r"[MМ]\s*(\d+(?:[.,]\d+)?)(?:\s*[xх×]\s*(\d+(?:[.,]\d+)?)(?=\s*(?:-|[xх×])))?(?:-\s*\d+[gh])?"
                   r"\s*[xх×]\s*(\d+(?:[.,]\d+)?)", re.IGNORECASE)
_NUT = re.compile(r"^\s*(Гайка|Nut)\b", re.IGNORECASE)
TOL = 0.05                                            # mm: a hole «of» a diameter


def _f(s: str | None) -> float | None:
    return float(s.replace(",", ".")) if s else None


def parse(name: str) -> dict[str, Any] | None:
    """{kind, d, pitch (None = coarse), length} of a fastener's name, None for anything else."""
    m = _NAME.match(name or "")
    if not m:
        return None
    s = _SIZE.search(m.group(2))
    if not s:
        return None
    kind = m.group(1).lower()
    kind = {"bolt": "болт", "screw": "винт", "stud": "шпилька"}.get(kind, kind)
    return {"kind": kind, "d": _f(s.group(1)), "pitch": _f(s.group(2)), "length": _f(s.group(3))}


def is_nut(name: str) -> bool:
    return bool(_NUT.match(name or ""))


def audit(f: dict[str, Any], holes: list[dict[str, Any]], d1: float, pitch: float,
          engage_min_d: float | None = None, protrusion_min_p: float | None = None) -> dict[str, Any]:
    """One fastener: f = {name, d, shank_mm, headed}; holes = [{component, diameter, t0, t1, nut}] coaxial with it
    (t along the shank from the head); d1 — the minor diameter of its thread (KOMPAS thread table).
    Returns the row of the report with its findings."""
    d, shank = f["d"], f["shank_mm"]
    rows, findings = [], []
    engaged = 0.0
    nut_far: float | None = None
    for h in sorted(holes, key=lambda h: h["t0"]):
        lo, hi = max(h["t0"], 0.0), min(h["t1"], shank)
        on = hi - lo > 1e-6
        dia = h["diameter"]
        kind = ("clearance" if dia > d + TOL else "threaded" if dia >= d1 - TOL else "too_small")
        rows.append({"component": h["component"], "diameter": round(dia, 3), "from_mm": round(h["t0"], 3),
                     "to_mm": round(h["t1"], 3), "kind": kind, **({"nut": True} if h.get("nut") else {}),
                     **({} if on else {"off_shank": True})})
        if not on:
            continue
        if kind == "too_small":
            findings.append(("FASTENER_HOLE_TOO_SMALL", f"⌀{dia:g} in {h['component']} is smaller than the "
                             f"thread's minor diameter {d1:g}"))
        if kind == "threaded":
            engaged += hi - lo
            if h.get("nut"):
                nut_far = h["t1"] if nut_far is None else max(nut_far, h["t1"])
    on_shank = [r for r in rows if not r.get("off_shank")]
    if not on_shank:
        findings.append(("FASTENER_NO_HOLE", "no hole of another component on its shank: it is not where its "
                         "holes are" if rows else "no hole of another component on its axis"))
    elif engaged <= 1e-6:
        findings.append(("FASTENER_NOT_ENGAGED", "its thread engages no threaded hole and no nut"))
    elif engage_min_d and engaged < engage_min_d * d - 1e-6 and nut_far is None:
        findings.append(("FASTENER_ENGAGEMENT_SHORT", f"thread engagement {engaged:.4g} mm is under "
                         f"{engage_min_d:g}·d = {engage_min_d * d:.4g} mm"))
    protrusion = None
    if nut_far is not None:
        protrusion = shank - nut_far
        if protrusion < -1e-6:
            findings.append(("FASTENER_SHORT_FOR_NUT", f"the tip ends {-protrusion:.4g} mm inside the nut"))
        elif protrusion_min_p and protrusion < protrusion_min_p * pitch - 1e-6:
            findings.append(("FASTENER_PROTRUSION_SHORT", f"protrudes {protrusion:.4g} mm past the nut, under "
                             f"{protrusion_min_p:g}·P = {protrusion_min_p * pitch:.4g} mm"))
    out = {"name": f["name"], "d": d, "pitch": pitch, "shank_mm": round(shank, 3), "holes": rows,
           "engagement_mm": round(engaged, 3)}
    if protrusion is not None:
        out["protrusion_mm"] = round(protrusion, 3)
    out["findings"] = [{"code": c, "message": m} for c, m in findings]
    return out
