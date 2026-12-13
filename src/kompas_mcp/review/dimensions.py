"""Dimension and GDT review findings (plan 11 G-1…G-4, plan 09 П.12)."""

from __future__ import annotations

import re
from typing import Any

_TOL = 0.01     # mm in view coordinates: two dimension ends closer than this are the same point


def _starred(dm: dict[str, Any]) -> bool:
    return "*" in ((dm.get("prefix") or "") + (dm.get("suffix") or "")
                   + (dm.get("typed_by_hand") if isinstance(dm.get("typed_by_hand"), str) else ""))


def _span(dm: dict[str, Any]) -> tuple[int, float, float] | None:
    """(0 horizontal / 1 vertical, low, high) of a linear dimension in view mm, or None (aligned, no points)."""
    o = {"horizontal": 0, "vertical": 1}.get(dm.get("orientation", ""))
    p = dm.get("points")
    if dm.get("kind") != "linear" or o is None or not p or _starred(dm):
        return None
    a, b = sorted((p[o], p[o + 2]))
    return (o, a, b) if b - a > _TOL else None


_DIM_LINE_MIN = 7.0        # ГОСТ 2.307 п. 5.11: the row of a dimension line is at least 7 mm from a parallel one
_DIM_CONTOUR_MIN = 10.0    # … and the first one at least 10 mm off the contour


def _seg_hits_box(seg: tuple, box: tuple) -> bool:
    """A horizontal or vertical segment crosses the inside of an axis-aligned box (a text's rough box)."""
    x1, y1, x2, y2 = seg
    bx1, by1, bx2, by2 = box
    if abs(y1 - y2) < 1e-9:                       # horizontal
        return by1 < y1 < by2 and max(min(x1, x2), bx1) < min(max(x1, x2), bx2)
    if abs(x1 - x2) < 1e-9:                       # vertical
        return bx1 < x1 < bx2 and max(min(y1, y2), by1) < min(max(y1, y2), by2)
    return False


def _cross(a: Any, b: Any) -> bool:
    """Two segments cross in their interiors (a shared end or a touch does not count)."""
    (x1, y1, x2, y2), (x3, y3, x4, y4) = a, b

    def side(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:
        return (bx - ax) * (py - ay) - (by - ay) * (px - ax)
    d1 = side(x3, y3, x1, y1, x2, y2)
    d2 = side(x4, y4, x1, y1, x2, y2)
    d3 = side(x1, y1, x3, y3, x4, y4)
    d4 = side(x2, y2, x3, y3, x4, y4)
    return (d1 > 1e-9 and d2 < -1e-9 or d1 < -1e-9 and d2 > 1e-9) and \
           (d3 > 1e-9 and d4 < -1e-9 or d3 < -1e-9 and d4 > 1e-9)


def dimension_layout_findings(rep: dict[str, Any]) -> list[dict[str, Any]]:
    """Plan 11 G-1 / ГОСТ 2.307: the layout of the dimension lines themselves. Two parallel dimension lines closer
    than 7 mm (the height a 3,5–5 mm text needs with its gaps) are named (DIM_LINES_LT_7, warning); a dimension line
    closer than 10 mm to a parallel contour line of its view (DIM_TO_CONTOUR_LT_10) or crossing such a line
    (DIM_LINE_CROSSES_LINE) are named too. drw_read(geometry=true) gives the dimension line anchors, the linear
    dimensions' ends and the view's straight lines (`lines`); a pair on one line (≤ 0,5 mm) is a duplicate, told
    elsewhere."""
    out: list[dict[str, Any]] = []
    for row in rep.get("views") or []:
        if row.get("system"):
            continue
        n = row["number"]
        rows: list[tuple[str, float, dict[str, Any]]] = []
        for dm in row.get("dimensions") or []:
            if dm.get("kind") != "linear" or not dm.get("line"):
                continue
            orient = dm.get("orientation")
            if orient == "horizontal":
                rows.append(("horizontal", float(dm["line"][1]), dm))
            elif orient == "vertical":
                rows.append(("vertical", float(dm["line"][0]), dm))
        lines_box = None
        if row.get("lines"):
            try:
                xs = [float(c) for ln in row["lines"] if len(ln) == 4 for c in (ln[0], ln[2])]
                ys = [float(c) for ln in row["lines"] if len(ln) == 4 for c in (ln[1], ln[3])]
                lines_box = (min(xs), min(ys), max(xs), max(ys)) if xs else None
            except (TypeError, ValueError):
                lines_box = None
        for orient in ("horizontal", "vertical"):
            here = sorted(((c, dm) for o, c, dm in rows if o == orient), key=lambda t: t[0])
            for (c1, a), (c2, b) in zip(here, here[1:], strict=False):
                gap = c2 - c1
                if 0.5 < gap < _DIM_LINE_MIN - 1e-6:
                    out.append({"severity": "warning", "code": "DIM_LINES_LT_7",
                                "message": f"view {n}: two {orient} dimension lines are only {gap:g} mm apart "
                                           "(ГОСТ 2.307: at least 7 mm between parallel dimension lines, the first "
                                           "one 10 mm off the contour)", "view": n, "gap_mm": round(gap, 3),
                                "refs": [a.get("ref"), b.get("ref")]})
        # ГОСТ 2.307 п. 5.26: of two parallel rows the SHORTER dimension stands nearer the outline (a longer one
        # nearer the contour makes the reader follow the wrong line) — info, the author may have had a reason
        if lines_box is not None:
            for orient in ("horizontal", "vertical"):
                here = sorted(((c, dm) for o, c, dm in rows if o == orient), key=lambda t: t[0])
                near: list[tuple[float, float, dict[str, Any]]] = []
                lo, hi = (lines_box[1], lines_box[3]) if orient == "horizontal" else (lines_box[0], lines_box[2])
                for c, dm in here:
                    p = dm.get("points")
                    if not p:
                        continue
                    span = (abs(float(p[0]) - float(p[2])) if orient == "horizontal"
                            else abs(float(p[1]) - float(p[3])))
                    near.append((min(abs(c - lo), abs(c - hi)), span, dm))
                near.sort(key=lambda t: t[0])
                for (d1, s1, a), (d2, s2, b) in zip(near, near[1:], strict=False):
                    if d2 - d1 >= 1.0 and s1 > s2 + 0.5:
                        out.append({"severity": "info", "code": "DIM_ROW_ORDER",
                                    "message": f"view {n}: the row nearer the outline carries the {s1:g} mm "
                                               f"dimension and the next one the shorter {s2:g} mm (ГОСТ 2.307 п. 5.26: "
                                               "the short dimension goes nearer the contour)", "view": n,
                                    "refs": [a.get("ref"), b.get("ref")]})
                        break
        dims: list[tuple[dict[str, Any], tuple, list[tuple]]] = []
        for dm in row.get("dimensions") or []:
            if dm.get("kind") != "linear" or not dm.get("line") or not dm.get("points"):
                continue
            p = [float(c) for c in dm["points"]]
            lx, ly = float(dm["line"][0]), float(dm["line"][1])
            orient = dm.get("orientation")
            if orient == "horizontal":
                dims.append((dm, (min(p[0], p[2]), ly, max(p[0], p[2]), ly),
                             [(p[0], p[1], p[0], ly), (p[2], p[3], p[2], ly)]))
            elif orient == "vertical":
                dims.append((dm, (lx, min(p[1], p[3]), lx, max(p[1], p[3])),
                             [(p[0], p[1], lx, p[1]), (p[2], p[3], lx, p[3])]))
        # ГОСТ 2.307 п. 5.24 / 5.31: the number stands near the middle of its line and is not crossed by a line
        for dm, seg, _exts in dims:
            pt = dm.get("text_pt")
            size = dm.get("text_size")
            if not pt or not size:
                continue
            tx_, ty_ = float(pt[0]), float(pt[1])
            w, h = float(size[0]), float(size[1])
            orient = dm.get("orientation")
            mid = (seg[0] + seg[2]) / 2 if orient == "horizontal" else (seg[1] + seg[3]) / 2
            pos = tx_ if orient == "horizontal" else ty_
            if abs(pos - mid) > max(w, h) / 2 + 1e-6:
                out.append({"severity": "info", "code": "DIM_TEXT_OFF_MIDDLE",
                            "message": f"view {n}: the number of the dimension {dm.get('value'):g} stands "
                                       f"{abs(pos - mid):g} mm off the middle of its line (ГОСТ 2.307: by the "
                                       "middle, unless the place is taken)", "view": n,
                            "offset_mm": round(abs(pos - mid), 3), "refs": [dm.get("ref")]})
            if orient == "horizontal":
                box = (tx_ - w / 2, ty_ - h / 2, tx_ + w / 2, ty_ + h / 2)
            else:
                box = (tx_ - h / 2, ty_ - w / 2, tx_ + h / 2, ty_ + w / 2)
            for x1, y1, x2, y2 in [tuple(float(c) for c in ln) for ln in (row.get("lines") or []) if len(ln) == 4]:
                if _seg_hits_box((x1, y1, x2, y2), box):
                    out.append({"severity": "warning", "code": "DIM_TEXT_ON_LINE",
                                "message": f"view {n}: the number of the dimension {dm.get('value'):g} lies on a "
                                           "line of the drawing (ГОСТ 2.307: the number must stay clear of the "
                                           "lines)", "view": n, "refs": [dm.get("ref")]})
                    break
        # ГОСТ 2.307: no two dimension lines cross each other (an extension line of a nested dimension passing
        # under another dimension's line is normal and is not reported)
        for i, (a, sa, _ea) in enumerate(dims):
            for b, sb, _eb in dims[i + 1:]:
                if _cross(sa, sb):
                    out.append({"severity": "warning", "code": "DIM_CROSSES_OTHER_DIM",
                                "message": f"view {n}: the dimension {a.get('value'):g} line crosses the dimension "
                                           f"{b.get('value'):g} line (ГОСТ 2.307: dimension lines do not cross)",
                                "view": n, "refs": [a.get("ref"), b.get("ref")]})
        lines = [tuple(float(c) for c in ln) for ln in (row.get("lines") or []) if len(ln) == 4]
        if not lines:
            continue
        for dm in row.get("dimensions") or []:
            if dm.get("kind") != "linear" or not dm.get("line") or not dm.get("points"):
                continue
            p = [float(c) for c in dm["points"]]
            lx, ly = float(dm["line"][0]), float(dm["line"][1])
            orient = dm.get("orientation")
            if orient == "horizontal":
                seg = (min(p[0], p[2]), ly, max(p[0], p[2]), ly)
                near = [(abs(ly - y1) if abs(y1 - y2) < 1e-6 and max(x1, x2) >= seg[0] - 1e-6
                         and min(x1, x2) <= seg[2] + 1e-6 else None) for x1, y1, x2, y2 in lines]
            elif orient == "vertical":
                seg = (lx, min(p[1], p[3]), lx, max(p[1], p[3]))
                near = [(abs(lx - x1) if abs(x1 - x2) < 1e-6 and max(y1, y2) >= seg[1] - 1e-6
                         and min(y1, y2) <= seg[3] + 1e-6 else None) for x1, y1, x2, y2 in lines]
            else:
                continue
            gaps = [g for g in near if g is not None and 0.5 < g < _DIM_CONTOUR_MIN - 1e-6]
            if gaps:
                out.append({"severity": "warning", "code": "DIM_TO_CONTOUR_LT_10",
                            "message": f"view {n}: the dimension {dm.get('value'):g} line is only {min(gaps):g} mm "
                                       "from the contour (ГОСТ 2.307: at least 10 mm)", "view": n,
                            "gap_mm": round(min(gaps), 3), "refs": [dm.get("ref")]})
            for ln in lines:
                if _cross(seg, ln):
                    out.append({"severity": "warning", "code": "DIM_LINE_CROSSES_LINE",
                                "message": f"view {n}: the dimension {dm.get('value'):g} line crosses a line of the "
                                           "drawing (ГОСТ 2.307: dimension lines do not cross the contour)",
                                "view": n, "refs": [dm.get("ref")]})
                    break
    return out


_GDT_LETTER = re.compile(r"^[А-ЯЁA-Z]$")
# plan 11 G-4: the signs of ГОСТ 2.308 that need a datum — perpendicularity, parallelism, angularity, position,
# coaxiality, symmetry (a frame of these without a datum is incomplete; profile ⌒/⌓ and form signs may stand alone)
_GDT_NEEDS_DATUM = {"⊥", "∥", "∠", "⇾", "⌖", "◎", "⌯", "↗"}


def parse_tolerance_cells(cells: list[str]) -> dict[str, Any]:
    """A frame of ГОСТ 2.308 read as its parts: the sign (⊥, ∥, ⌭, ⇾ …), the value (a number, mm) and the datum
    letters the frame names (each a Cyrillic or Latin capital; a cell like «А» after the value). A cell that is none
    of them is kept in `other` — the frame may carry «Ⓜ» or a note this parser does not know."""
    sign = cells[0].strip() if cells else ""
    rest = [c.strip() for c in cells[1:] if c.strip()]
    value = rest[0] if rest else ""
    bases, other = [], []
    for c in rest[1:]:
        if _GDT_LETTER.match(c):
            bases.append(c)
        else:
            other.append(c)
    return {"sign": sign, "value": value, "bases": bases, "other": other}


def gdt_findings(rep: dict[str, Any]) -> list[dict[str, Any]]:
    """Plan 11 G-4 / ГОСТ 2.308: the datums of a drawing. Two base marks with the same letter in one view are wrong —
    each datum gets its own letter (a repeated one makes the tolerance frames ambiguous)."""
    out: list[dict[str, Any]] = []
    for row in rep.get("views") or []:
        if row.get("system"):
            continue
        seen: dict[str, dict[str, Any]] = {}
        for b in row.get("bases") or []:
            letter = (b.get("letter") or "").strip()
            if not letter:
                continue
            if letter in seen:
                out.append({"severity": "warning", "code": "GDT_BASE_DUP",
                            "message": f"view {row['number']}: the datum «{letter}» is marked twice — each base has "
                                       "its own letter (ГОСТ 2.308)", "view": row["number"], "letter": letter,
                            "refs": [seen[letter].get("ref"), b.get("ref")]})
            else:
                seen[letter] = b
        # a frame names datum letters: each must be marked as a base somewhere on the drawing (2.308); a base whose
        # letter no frame of the view names is reported as info — it may be used on another view
        marked = {(b2.get("letter") or "").strip() for v2 in (rep.get("views") or [])
                  for b2 in (v2.get("bases") or [])}
        marked.discard("")
        used: set[str] = set()
        for tl in row.get("tolerances") or []:
            parts = parse_tolerance_cells(tl.get("cells") or [])
            if parts["sign"] in _GDT_NEEDS_DATUM and not parts["bases"]:
                out.append({"severity": "warning", "code": "GDT_TOL_NO_BASE",
                            "message": f"view {row['number']}: the tolerance frame «{parts['sign']}"
                                       f"{parts['value']}» names no datum — a {parts['sign']} tolerance of ГОСТ "
                                       "2.308 is given relative to a base", "view": row["number"],
                            "refs": [tl.get("ref")]})
            for letter in parts["bases"]:
                used.add(letter)
                if letter not in marked:
                    out.append({"severity": "warning", "code": "GDT_BASE_MISSING",
                                "message": f"view {row['number']}: the tolerance frame «{parts['sign']}"
                                           f"{parts['value']}» names the datum «{letter}», but no base «{letter}» "
                                           "is marked on the drawing (ГОСТ 2.308)", "view": row["number"],
                                "letter": letter, "refs": [tl.get("ref")]})
        for letter, b in (seen or {}).items():
            if letter not in used:
                out.append({"severity": "info", "code": "GDT_BASE_UNUSED",
                            "message": f"view {row['number']}: the base «{letter}» is not named by any tolerance "
                                       "frame of this view (it may be used on another one)", "view": row["number"],
                            "letter": letter, "refs": [b.get("ref")]})
    return out


def dimension_findings(rep: dict[str, Any]) -> list[dict[str, Any]]:
    """Plan 09 п. 1.3 (plan 08 §2.6): a size given twice and a closed chain (ГОСТ 2.307 — every size once, no
    closed chains except with a reference link «*»). Only horizontal and vertical linear dimensions with their
    ends read (drw_read `points`), «*» left out. One view: two dimensions between the same points (DIM_DUPLICATE,
    warning) and a cycle — the overall size and all its links (DIM_CHAIN_CLOSED, warning). Two views of one
    model: the same value between the same model coordinates along the same model axis (DIM_DUPLICATE, info:
    only that axis is compared — the view's `axes` from drw_read turn view mm into model mm)."""
    out: list[dict[str, Any]] = []
    seen: list[tuple[str, str, float, float, float, int]] = []
    for row in rep.get("views") or []:
        if row.get("system"):
            continue
        n = row["number"]
        axes = row.get("axes") or [None, None]
        for o in (0, 1):
            spans = [(s[1], s[2], dm) for dm in row.get("dimensions") or [] if (s := _span(dm)) and s[0] == o]
            keys: list[float] = []

            def key(x: float, keys: list[float] = keys) -> int:
                for i, k in enumerate(keys):
                    if abs(k - x) <= _TOL:
                        return i
                keys.append(x)
                return len(keys) - 1
            parent: dict[int, int] = {}
            adj: dict[int, list[tuple[int, dict[str, Any]]]] = {}
            pairs: dict[tuple[int, int], dict[str, Any]] = {}

            def find(i: int, parent: dict[int, int] = parent) -> int:
                while parent.setdefault(i, i) != i:
                    parent[i] = parent[parent[i]]
                    i = parent[i]
                return i
            for a, b, dm in spans:
                u, v = key(a), key(b)
                if (u, v) in pairs:
                    out.append({"severity": "warning", "code": "DIM_DUPLICATE", "message": f"view {n}: the size "
                                f"{dm['value']:g} is given twice between the same points", "view": n,
                                "value": dm["value"], "refs": [pairs[(u, v)].get("ref"), dm.get("ref")]})
                    continue
                pairs[(u, v)] = dm
                if find(u) == find(v):
                    path = _path(adj, u, v)
                    links = [d["value"] for d in path]
                    out.append({"severity": "warning", "code": "DIM_CHAIN_CLOSED", "message": f"view {n}: the "
                                f"chain {' + '.join(f'{x:g}' for x in links)} closes on {dm['value']:g} — one "
                                "link should be a reference size «*» or go", "view": n, "value": dm["value"],
                                "links": links, "refs": [dm.get("ref")] + [d.get("ref") for d in path]})
                    continue
                parent[find(u)] = find(v)
                adj.setdefault(u, []).append((v, dm))
                adj.setdefault(v, []).append((u, dm))
            if axes[o]:
                ax, sign, org = axes[o]
                for a, b, dm in spans:
                    lo, hi = sorted(((a - org) * sign, (b - org) * sign))
                    seen.append((row.get("model") or "", ax, round(dm["value"], 3), lo, hi, n))
    told: set[tuple[int, int, float]] = set()
    for i, (m1, ax1, v1, a1, b1, n1) in enumerate(seen):
        for m2, ax2, v2, a2, b2, n2 in seen[i + 1:]:
            if n1 == n2 or m1 != m2 or ax1 != ax2 or v1 != v2 or (n1, n2, v1) in told:
                continue
            if abs(a1 - a2) <= _TOL and abs(b1 - b2) <= _TOL:
                told.add((n1, n2, v1))
                out.append({"severity": "info", "code": "DIM_DUPLICATE", "message": f"the size {v1:g} along the "
                            f"model's {ax1} is given on views {n1} and {n2} between the same {ax1} coordinates "
                            f"({a1:g}…{b1:g}; the other coordinates are not compared — it may be another feature "
                            "of that width): check it yourself, one of them may go",
                            "views": [n1, n2], "value": v1, "axis": ax1})
    return out


def _path(adj: dict[int, list[tuple[int, dict[str, Any]]]], u: int, v: int) -> list[dict[str, Any]]:
    """The dimensions on the way from point u to point v of a forest (breadth first)."""
    prev: dict[int, tuple[int, dict[str, Any]] | None] = {u: None}
    todo = [u]
    while todo:
        x = todo.pop(0)
        if x == v:
            break
        for y, dm in adj.get(x, []):
            if y not in prev:
                prev[y] = (x, dm)
                todo.append(y)
    out = []
    while prev.get(v):
        x, dm = prev[v]                      # type: ignore[misc]
        out.append(dm)
        v = x
    return out[::-1]


_HOLES_PREFIX = re.compile(r"(\d+)\s*отв", re.IGNORECASE)


def hole_count_findings(rep: dict[str, Any], counts: dict[float, int]) -> list[dict[str, Any]]:
    """Plan 09 п. 1.3 (plan 08 §2.6): «6 отв. ⌀10» against the hole features of ⌀10 in the model with their pattern
    copies (`counts`: diameter -> number). A ⌀ the model has no hole feature of (holes cut by sketch circles) is
    not checked. Threads («4 отв. M6») are left out: the hole there is the drill, not the thread."""
    out: list[dict[str, Any]] = []
    for row in rep.get("views") or []:
        for dm in row.get("dimensions") or []:
            m = _HOLES_PREFIX.search(dm.get("prefix") or "")
            if not m or dm.get("kind") not in ("diameter", "linear") or dm.get("thread_sign"):
                continue
            want = int(m[1])
            have = next((c for d, c in counts.items() if abs(d - dm["value"]) <= 1e-3), None)
            if have is not None and have != want:
                out.append({"severity": "warning", "code": "HOLE_COUNT_MISMATCH", "message": f"view "
                            f"{row['number']}: the drawing says {want} holes ⌀{dm['value']:g}, the model has {have}",
                            "view": row["number"], "value": dm["value"], "on_drawing": want, "in_model": have,
                            "ref": dm.get("ref")})
    return out


def tol_vs_model_findings(pairs: list[tuple[int, dict[str, Any], dict[str, Any]]]) -> list[dict[str, Any]]:
    """Plan 09 п. 1.5 (research 06 № 7.2, 07 D8 / TK-6): the tolerance of a drawing dimension against the tolerance
    of the model variable that drives the same size. `pairs`: (view, the drawing dimension of drw_read, the model
    row of _model_dims_read with "tol"). A field (k6 / H7) differs, or the limit deviations differ by more than
    0,5 µm, or the sheet gives none for a toleranced variable — warning. A tolerance only on the sheet is not named:
    the model is often kept at its nominal."""
    out: list[dict[str, Any]] = []
    for view, dm, row in pairs:
        mt = row.get("tol") or {}
        if not mt:
            continue
        name = row.get("variable") or "?"
        field = (dm.get("tolerance") or "").strip() if isinstance(dm.get("tolerance"), str) else ""
        up, lo = dm.get("upper_mm"), dm.get("lower_mm")
        why = None
        if not field and up is None and lo is None:
            why = "the drawing gives no tolerance"
        elif mt.get("field") and field and mt["field"].replace(" ", "") != field.replace(" ", ""):
            why = f"the field differs: {field} on the drawing"
        elif up is not None and lo is not None and (
                abs(float(up) - float(mt.get("upper_mm") or 0)) > 5e-4
                or abs(float(lo) - float(mt.get("lower_mm") or 0)) > 5e-4):
            why = f"the deviations differ: {float(up):+g} / {float(lo):+g} on the drawing"
        if why is None:
            continue
        model = mt.get("field") or ""
        model += f" ({float(mt.get('upper_mm') or 0):+g} / {float(mt.get('lower_mm') or 0):+g})"
        out.append({"severity": "warning", "code": "DIM_TOL_VS_MODEL", "message": f"view {view}: "
                    f"{dm.get('value'):g} — {why}; the model variable {name} has {model.strip()}",
                    "view": view, "ref": dm.get("ref"), "value": dm.get("value"), "variable": name,
                    "on_drawing": {"field": field or None, "upper_mm": up, "lower_mm": lo}, "in_model": mt})
    return out
