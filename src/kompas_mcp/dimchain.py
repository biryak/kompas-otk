"""Plan 09 item 4.1: the closing link of a dimension chain by maximum-minimum (complete interchangeability) — an
exact formula, so the server computes it (the customer's rule of 23.11.2026); the designer names the links and the
tolerances come from the model, the server assigns none.

A link: {"name", "nominal", "upper", "lower", "dir": +1 increasing / -1 decreasing}, deviations in mm.
A0 = ΣA+ − ΣA−; ES0 = ΣES+ − ΣEI−; EI0 = ΣEI+ − ΣES−; T0 = ΣT.
"""

from __future__ import annotations

from typing import Any


def closing_link(links: list[dict[str, Any]]) -> dict[str, Any]:
    if len(links) < 2:
        raise ValueError("a chain has at least two links")
    nominal = es = ei = 0.0
    rows = []
    for ln in links:
        d = 1 if ln["dir"] >= 0 else -1
        up, lo = float(ln.get("upper") or 0.0), float(ln.get("lower") or 0.0)
        if up < lo:
            raise ValueError(f"{ln.get('name')}: upper deviation {up:g} is below the lower {lo:g}")
        nominal += d * float(ln["nominal"])
        es += up if d > 0 else -lo
        ei += lo if d > 0 else -up
        rows.append({"name": ln.get("name"), "dir": "+" if d > 0 else "-", "nominal": float(ln["nominal"]),
                     "upper": up, "lower": lo, "tolerance": round(up - lo, 6),
                     **({"no_tolerance": True} if ln.get("no_tolerance") else {})})
    r6 = lambda x: round(x, 6) + 0.0                     # noqa: E731
    return {"method": "maximum-minimum (complete interchangeability)",
            "closing": {"nominal": r6(nominal), "upper": r6(es), "lower": r6(ei), "tolerance": r6(es - ei),
                        "max": r6(nominal + es), "min": r6(nominal + ei)},
            "links": rows,
            "check": "T0 = ΣT: " + str(r6(sum(r["tolerance"] for r in rows)))}
