"""The RESULT of a replayed tutorial against ASCON's sample (owner's rule Р9: a lesson passes by its result — volume,
area, mass, centre of mass within 0.001 %). Pure comparison, no KOMPAS: the numbers come from inspect_model(mass) of
the document the replay built and of the sample opened in the same run."""

from __future__ import annotations

from typing import Any

TOL_PCT = 0.001


def _numbers(d: dict[str, Any]) -> dict[str, Any]:
    """The numeric leaves of a mass block: scalars and flat lists of numbers (centre of mass, box)."""
    out: dict[str, Any] = {}
    for k, v in d.items():
        if isinstance(v, bool):
            continue
        if isinstance(v, (int, float)):
            out[k] = float(v)
        elif isinstance(v, (list, tuple)) and v and all(isinstance(x, (int, float)) and not isinstance(x, bool)
                                                         for x in v):
            out[k] = [float(x) for x in v]
    return out


def compare_mass(built: dict[str, Any], sample: dict[str, Any], tol_pct: float = TOL_PCT,
                 keys: list[str] | None = None) -> list[dict[str, Any]]:
    """One row per number both blocks have (or per `keys`): {key, built, sample, diff_pct, ok}. A scalar differs
    relative to the sample's value; a list (a point, a box) relative to its largest coordinate, so a centre of mass
    near zero is not judged by a division by zero. A key of `keys` one side lacks is a row with ok=False."""
    a, b = _numbers(built), _numbers(sample)
    rows: list[dict[str, Any]] = []
    for k in (keys if keys is not None else sorted(set(a) & set(b))):
        if k not in a or k not in b:
            rows.append({"key": k, "built": a.get(k), "sample": b.get(k), "diff_pct": None, "ok": False})
            continue
        x, y = a[k], b[k]
        if isinstance(x, list) != isinstance(y, list) or (isinstance(x, list) and len(x) != len(y)):
            rows.append({"key": k, "built": x, "sample": y, "diff_pct": None, "ok": False})
            continue
        if isinstance(x, list):
            scale = max(max(abs(v) for v in y), 1e-9)
            diff = max(abs(p - q) for p, q in zip(x, y, strict=True)) / scale * 100.0
        elif y == 0.0:
            diff = 0.0 if x == 0.0 else float("inf")
        else:
            diff = (x - y) / abs(y) * 100.0
        rows.append({"key": k, "built": x, "sample": y, "diff_pct": round(diff, 6), "ok": abs(diff) <= tol_pct})
    return rows


def verdict(rows: list[dict[str, Any]]) -> str:
    """«passed» when every compared number is within the tolerance, «failed» otherwise; «nothing» with no rows."""
    if not rows:
        return "nothing"
    return "passed" if all(r["ok"] for r in rows) else "failed"
