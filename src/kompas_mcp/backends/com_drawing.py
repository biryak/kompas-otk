"""Drawings: associative views, sections, detail views, dimensions, position leaders, technical requirements
and the rebuild after a model change."""

from __future__ import annotations

import math
import os
import re
from typing import Any

from ..errors import Code, KompasMcpError
from .com_layout import box_problem


def parse_metric_thread(des: str) -> dict[str, Any] | None:
    """«M10» / «M20x1,5» / «М12×1.25LH» -> {d, pitch, rest}; `rest` is what follows the diameter on the drawing
    (fine pitch and LH; a coarse pitch is not written, ГОСТ 2.311)."""
    m = re.fullmatch(r"\s*[MМ]\s*(\d+(?:[.,]\d+)?)\s*(?:[xх×]\s*(\d+(?:[.,]\d+)?))?\s*(LH)?\s*", des or "",
                     flags=re.IGNORECASE)
    if not m:
        return None
    pitch = m[2].replace(".", ",") if m[2] else ""
    rest = (f"×{pitch}" if pitch else "") + ("LH" if m[3] else "")
    return {"d": float(m[1].replace(",", ".")), "pitch": pitch or None, "rest": rest}


VIEW_TYPES = {"front": 1, "rear": 2, "top": 3, "bottom": 4, "left": 5, "right": 6, "iso": 7}
# the side of the model the main view shows (plan 09 П.25 / gap Е5, s-p25): AddStandartViews takes the projection
# name; an unknown name silently gives «Спереди», so the result is read back
MAIN_PROJECTIONS = {"front": "#Спереди", "rear": "#Сзади", "top": "#Сверху", "bottom": "#Снизу", "left": "#Слева",
                    "right": "#Справа"}
# the bits of API5 ksCreateSheetStandartViews, relative to the main view like VIEW_TYPES of AddStandartViews (s169c/d)
STANDARD_BITS = {"front": 1, "rear": 2, "top": 4, "bottom": 8, "left": 16, "right": 32, "iso": 64}
# a view on its own (plan 09 П.25 / gap Е5, s57): API5 ksCreateSheetArbitraryView takes the model's projection name
ALONE_PROJECTIONS = {**MAIN_PROJECTIONS, "iso": "#Изометрия", "dimetric": "#Диметрия"}


def plan_dimension(i: int, spec: dict[str, Any], scale: float,
                   proj: Any) -> tuple[str, dict[str, Any], tuple, float | None]:
    """Validate one dimension spec and turn it into view geometry: (kind, spec, geometry, expected value).
    `proj(point, what)` projects a model point onto the view (view mm); `scale` is the view scale, so sheet
    millimetres (offset, arc_radius) become view millimetres. Nothing is drawn here."""
    kind = spec.get("kind", "linear")
    off = float(spec.get("offset", 10.0)) / scale            # sheet mm -> view mm
    if kind == "linear":
        (x1, y1), (x2, y2) = proj(spec.get("p1"), f"dimensions[{i}].p1"), proj(spec.get("p2"),
                                                                            f"dimensions[{i}].p2")
        orient = spec.get("orientation", "auto")
        if orient == "auto":
            orient = "horizontal" if abs(x2 - x1) >= abs(y2 - y1) else "vertical"
        if orient == "horizontal":
            expect = abs(x2 - x1)
            x3, y3 = (x1 + x2) / 2, (max(y1, y2) + off if off >= 0 else min(y1, y2) + off)
        elif orient == "vertical":
            expect = abs(y2 - y1)
            x3, y3 = (max(x1, x2) + off if off >= 0 else min(x1, x2) + off), (y1 + y2) / 2
        elif orient == "aligned":
            expect = math.hypot(x2 - x1, y2 - y1)
            if expect < 1e-9:
                raise KompasMcpError(Code.VALIDATION, f"dimensions[{i}]: p1 and p2 project to one point")
            nx, ny = -(y2 - y1) / expect, (x2 - x1) / expect
            x3, y3 = (x1 + x2) / 2 + nx * off, (y1 + y2) / 2 + ny * off
        else:
            raise KompasMcpError(Code.VALIDATION, "orientation: auto | horizontal | vertical | aligned")
        if expect < 1e-6:
            raise KompasMcpError(Code.VALIDATION, f"dimensions[{i}]: zero length in this view",
                                 hint="the points coincide in this projection; pick another view")
        return ("linear", spec, (x1, y1, x2, y2, x3, y3, orient), expect)
    elif kind == "ordinate":
        # план 11 G-3 / ГОСТ 2.307 п. 5.50: координатный размер от общей базы. p2 — база, p1 — измеряемая точка;
        # КОМПАС считает ВЕРТИКАЛЬНОЕ расстояние y1 − y0 (s330/s331: DPar.type 0), линия стоит по x измеряемой точки
        bx, by = proj(spec.get("p2"), f"dimensions[{i}].p2 (the base)")
        px, py = proj(spec.get("p1"), f"dimensions[{i}].p1")
        if abs(py - by) < 1e-6:
            raise KompasMcpError(Code.VALIDATION, f"dimensions[{i}]: p1 and p2 are on one horizontal line in this "
                                                 "view — an ordinate measures the vertical distance")
        return ("ordinate", spec, (bx, by, px, py), py - by)
    elif kind == "roughness":
        if not spec.get("text"):
            raise KompasMcpError(Code.VALIDATION, f"dimensions[{i}]: roughness needs text, e.g. 'Ra 1,6'")
        x, y = proj(spec.get("p1"), f"dimensions[{i}].p1")
        return ("roughness", spec, (x, y), None)
    elif kind == "angle":
        if spec.get("prefix") or spec.get("suffix"):
            raise KompasMcpError(Code.VALIDATION, f"dimensions[{i}]: an angular dimension takes no "
                                                  "prefix/suffix here")
        vx, vy = proj(spec.get("vertex"), f"dimensions[{i}].vertex")
        ax, ay = proj(spec.get("p1"), f"dimensions[{i}].p1")
        bx, by = proj(spec.get("p2"), f"dimensions[{i}].p2")
        if math.hypot(ax - vx, ay - vy) < 1e-9 or math.hypot(bx - vx, by - vy) < 1e-9:
            raise KompasMcpError(Code.VALIDATION, f"dimensions[{i}]: p1/p2 coincide with the vertex in "
                                                  "this view")
        a1 = math.degrees(math.atan2(ay - vy, ax - vx)) % 360
        a2 = math.degrees(math.atan2(by - vy, bx - vx)) % 360
        sweep = (a2 - a1) % 360                       # dir=1: counter-clockwise from ang1 to ang2 (s30)
        if sweep > 180:
            a1, a2, sweep = a2, a1, 360 - sweep
        if sweep < 1e-6 or abs(sweep - 180) < 1e-6:
            raise KompasMcpError(Code.VALIDATION, f"dimensions[{i}]: the two lines are parallel in this view")
        rad = float(spec.get("arc_radius", 20.0)) / scale
        return ("angle", spec, (vx, vy, a1, a2, rad), sweep)
    elif kind in ("diameter", "radius"):
        xc, yc = proj(spec.get("center"), f"dimensions[{i}].center")
        r = float(spec.get("radius", 0))
        if r <= 0:
            raise KompasMcpError(Code.VALIDATION, f"dimensions[{i}].radius must be > 0 (model mm)")
        return (kind, spec, (xc, yc, r), 2 * r if kind == "diameter" else r)
    elif kind == "thread":
        xc, yc = proj(spec.get("center"), f"dimensions[{i}].center")
        th = parse_metric_thread(str(spec.get("thread") or ""))
        if th is None:
            raise KompasMcpError(Code.VALIDATION, f"dimensions[{i}].thread: a metric designation from the "
                                 "model, e.g. 'M10', 'M20x1,5', 'M12LH'",
                                 hint="inspect_model(sections=['holes']) or select(kind='thread')")
        return ("thread", spec, (xc, yc, th["d"] / 2), th["d"])
    else:
        raise KompasMcpError(Code.VALIDATION, "kind: linear | angle | diameter | radius | thread | roughness")


def reduce_leader_crossings(arrows: list[tuple[float, float]],
                            shelves: dict[int, tuple[float, float]],
                            locked: set[int] | None = None) -> dict[int, tuple[float, float]]:
    """Verification 88 / s344: 24 leaders of the Редуктор stood in one row and their lines crossed 20 times; swapping
    WHICH shelf belongs to which arrow — the set of shelf points stays, so the frame and the zones are untouched —
    brought it to 1 in three passes. `locked` shelves (given by the caller) never move."""
    locked = locked or set()
    ids = [i for i in sorted(shelves) if i not in locked]
    if len(ids) < 3:
        return shelves

    def count(sw: dict[int, tuple[float, float]]) -> int:
        return sum(1 for a in range(len(ids)) for b in range(a + 1, len(ids))
                   if segments_cross(arrows[ids[a]], sw[ids[a]], arrows[ids[b]], sw[ids[b]]))
    best = dict(shelves)
    best_n = count(best)
    improved, rounds = True, 0
    while improved and rounds < 10:
        improved, rounds = False, rounds + 1
        for a in range(len(ids)):
            for b in range(a + 1, len(ids)):
                cand = dict(best)
                cand[ids[a]], cand[ids[b]] = cand[ids[b]], cand[ids[a]]
                n = count(cand)
                if n < best_n:
                    best, best_n, improved = cand, n, True
    return best


def shelf_layout(arrows: list[tuple[float, float]], auto: list[int], box: tuple[float, float, float, float],
                 side: str, off: float, step: float) -> dict[int, tuple[float, float]]:
    """Shelf points of position leaders, view mm: one column (side right / left) or row (top / bottom) `off` outside
    the view box, `step` apart, ordered like the arrows so the leader lines do not cross. `auto` = indices of the
    arrows that get a shelf here."""
    vertical = side in ("right", "left")
    order = sorted(auto, key=lambda i: -arrows[i][1] if vertical else arrows[i][0])
    shelves: dict[int, tuple[float, float]] = {}
    if order:
        mid = sum(arrows[i][1 if vertical else 0] for i in order) / len(order)
        first = mid + step * (len(order) - 1) / 2 if vertical else mid - step * (len(order) - 1) / 2
        fixed = {"right": box[2] + off, "left": box[0] - off, "top": box[3] + off, "bottom": box[1] - off}[side]
        ax = 1 if vertical else 0
        runs = [first - k * step if vertical else first + k * step for k in range(len(order))]
        # a leader in line with its shelf reads as one long shelf: shift the whole column/row so every
        # leader gets a slope (largest smallest offset between arrow and shelf; ties -> smallest shift)
        shift = max((q * step / 4 for q in range(-4, 5)),
                    key=lambda sh: (round(min(abs(r + sh - arrows[i][ax]) for r, i in zip(runs, order,
                                                                                           strict=True)), 6),
                                    -abs(sh)))
        for r, i in zip(runs, order, strict=True):
            shelves[i] = (fixed, r + shift) if vertical else (r + shift, fixed)
    return shelves


DRAW_COORDS = {"x": 1, "y": 1, "x1": 1, "y1": 1, "x2": 1, "y2": 1, "x3": 1, "y3": 1, "xc": 1,
               "yc": 1}                                      # sheet mm -> view mm
DRAW_SIZES = ("r", "w", "h", "a", "b")                                                # lengths: only ÷ scale


class _Refused(ValueError):
    """A field given but not accepted: its message is the answer (not «a field is missing»)."""


def _check_ugo(e: dict[str, Any]) -> None:
    """An УГО insertion (plan 10-И П7): refdes «letter code + number», pins {name: [x, y]} in the fragment's mm."""
    if not any(k in e for k in ("refdes", "name", "pins", "symbol")):
        return
    from ..ecad.refdes import split_refdes
    from ..scheme import check_pin_name
    ref = str(e.get("refdes") or "").strip()
    if not ref:
        raise KeyError("refdes: an УГО insertion (name / pins / symbol given) needs its designator")
    try:
        split_refdes(ref.rstrip("*"))
    except ValueError as err:
        raise _Refused(f"refdes: {err}" + ("; each part of an element drawn apart (a relay's coil and contacts) "
                       "takes the element's own designator «K1» — the same refdes on every part" if "." in ref
                       else "")) from None
    pins = e.get("pins") or {}
    if not isinstance(pins, dict) or not all(
            isinstance(v, list | tuple) and len(v) == 2 and all(isinstance(c, int | float) and not isinstance(c, bool)
                                                              for c in v) for v in pins.values()):
        raise KeyError("pins: {name: [x, y]} — the pin ends in the fragment's own mm")
    for k in pins:
        try:
            check_pin_name(str(k))
        except ValueError as err:
            raise KeyError(str(err)) from None


def view_coords(o: dict[str, Any], i: int, vx: float, vy: float, scale: float, w: float, h: float,
                zones: list[tuple[str, str, tuple]] | None = None, turn: float = 0.0,
                sheets: int = 1) -> dict[str, Any]:
    """One object of drw_draw: SHEET mm -> the view's own (÷ scale about its origin); validated before KOMPAS. The box
    of the object must lie in the frame (20 mm left, 5 mm elsewhere) and off the title block and the technical
    requirements (`zones`) — the customer's rule: nothing on the margins (perf a75c897 P2)."""
    from .com_layout import LINE_STYLE_NAMES
    t = o.get("type")
    if o.get("style") is not None and o["style"] not in LINE_STYLE_NAMES:
        raise KompasMcpError(Code.VALIDATION, f"objects[{i}].style: {' | '.join(LINE_STYLE_NAMES)}")
    if t not in ("line", "rect", "circle", "arc", "polyline", "ellipse", "polygon", "point", "text", "leader",
                 "hatch", "axis", "centre", "xline", "spline", "dim_linear", "dim_diameter", "dim_radius",
                 "dim_angle", "constraint", "insert", "base", "tolerance", "detail", "rough", "marking", "table"):
        raise KompasMcpError(Code.VALIDATION, f"objects[{i}].type: line | rect | circle | arc | polyline | ellipse "
                                              "| polygon | point | axis | centre | xline | spline | text | leader "
                                              "| hatch | dim_linear | dim_diameter | dim_radius | dim_angle "
                                              "| constraint | insert | base | tolerance | detail | rough | marking "
                                              "| table")
    if t in ("text", "leader", "rough", "marking") and not str(o.get("text", "")).strip():
        raise KompasMcpError(Code.VALIDATION, f"objects[{i}]: a {t} needs text" + (", x, y" if t == "text" else
                                                                                   ", x1, y1 (the arrow), x2, y2 "
                                                                                   "(the shelf)"))
    e: dict[str, Any] = dict(o)
    xs: list[float] = []
    ys: list[float] = []
    try:
        for k in DRAW_COORDS:
            if k in e:
                e[k] = float(e[k])
        if t == "hatch" and (len(e.get("points") or ()) < 3 or abs(vx) + abs(vy) > 0 or scale != 1.0):
            raise KompasMcpError(Code.VALIDATION, f"objects[{i}] (hatch): points = a closed polygon of 3+ corners on "
                                                  "the SHEET (view 0), sheet mm", hint="angle and step are optional")
        if t == "hatch" and not (0 <= float(e.get("angle", 45.0)) < 360 and 0.5 <= float(e.get("step", 3.0)) <= 50):
            raise KompasMcpError(Code.VALIDATION, f"objects[{i}] (hatch): angle 0…360°, step 0.5…50 mm")
        if t == "table":              # a drawing table (IDrawingTable) on the SHEET: lesson 8 «таблица исполнений»
            if abs(vx) + abs(vy) > 0 or scale != 1.0:
                raise KompasMcpError(Code.VALIDATION, f"objects[{i}] (table): on the SHEET (view 0), sheet mm")
            rows, widths = e.get("rows"), e.get("widths")
            ok = (isinstance(rows, list) and rows and isinstance(widths, list) and widths
                  and all(isinstance(r, list) and len(r) == len(widths) for r in rows)
                  and all(isinstance(w, (int, float)) and not isinstance(w, bool) and 5 <= float(w) <= 200
                          for w in widths))
            if not ok:
                raise KompasMcpError(Code.VALIDATION, f"objects[{i}] (table): rows = a list of rows, every row as "
                                     "many cells as widths; widths = column widths 5…200 mm",
                                     hint="a cell is a string, «{a|b}» gives a fraction, \\n a line break")
            e["rows"] = [[str(c) for c in r] for r in rows]
            e["widths"] = [float(w) for w in widths]
            e["row_h"] = float(e.get("row_h", 8.0))
            if not 4.0 <= e["row_h"] <= 30.0:
                raise KompasMcpError(Code.VALIDATION, f"objects[{i}] (table): row_h 4…30 mm")
        if t == "spline" and not (3 <= len(e.get("points") or ()) <= 200
                                  and 1 <= int(e.get("degree", 2)) <= min(8, len(e["points"]) - 1)):
            raise KompasMcpError(Code.VALIDATION, f"objects[{i}] (spline): points = 3+ poles [[x, y], …], degree "
                                                  "(2 = cubic-like order 3) 1…8 and below the number of poles",
                                 hint="weights? = one number per pole (default 1)")
        if t in ("polyline", "hatch", "spline"):
            pts = [(float(p[0]), float(p[1])) for p in e["points"]]
            if t == "polyline" and "closed" not in e:
                # protocol 57 (lesson 9, A02 / A90): 3 points drew a triangle — a polyline on a drawing is open as a
                # human draws it, closed when its last point is its first (or closed=true)
                e["closed"] = len(pts) > 2 and abs(pts[0][0] - pts[-1][0]) + abs(pts[0][1] - pts[-1][1]) < 1e-9
                if e["closed"]:
                    pts = pts[:-1]
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            e["points"] = [list(_to_view(x, y, vx, vy, scale, turn)) for x, y in pts]
        else:
            if t in ("line", "axis"):
                xs, ys = [e["x1"], e["x2"]], [e["y1"], e["y2"]]
            elif t == "rect":
                xs, ys = [e["x"], e["x"] + float(e["w"])], [e["y"], e["y"] + float(e["h"])]
            elif t == "table":           # x, y = the top-left corner; the rows go down
                xs = [float(e["x"]), float(e["x"]) + sum(e["widths"])]
                ys = [float(e["y"]) - e["row_h"] * len(e["rows"]), float(e["y"])]
            elif t in ("circle", "arc", "ellipse", "polygon"):
                r = float(e["r"]) if t != "ellipse" else max(float(e["a"]), float(e["b"]))
                xs, ys = [e["xc"] - r, e["xc"] + r], [e["yc"] - r, e["yc"] + r]
            elif t == "centre" and e.get("of") is not None:    # bound to a drawn circle / arc: its centre (s182)
                if isinstance(e["of"], bool) or not isinstance(e["of"], int):
                    raise KeyError("of: the ref of a circle or an arc drawn on this view (the answer of drw_draw)")
            elif t in ("point", "centre"):
                xs, ys = [e["x"]], [e["y"]]
            elif t == "dim_linear":                  # the measured points and the line's place must be in the frame
                xs, ys = [e["x1"], e["x2"], e["x3"]], [e["y1"], e["y2"], e["y3"]]
            elif t == "insert":                      # a fragment file put on the sheet: its point, no box known
                f = str(e.get("file", ""))
                lib = f.split("|", 1)[0]        # «lib.lfr|folder|name»: a fragment of a library (s273)
                if not ((f.lower().endswith(".frw") and os.path.isfile(f))
                        or ("|" in f and lib.lower().endswith(".lfr") and os.path.isfile(lib))):
                    raise KeyError("file: an existing .frw fragment (or fragment: «library.lfr|folder|name»)")
                extra = sorted(set(e) - {"type", "file", "x", "y", "angle", "mirror", "scale", "variables", "refdes",
                                         "name", "pins", "symbol"})
                if extra:         # protocol 51 (lesson 32): variables={diameter: 44} went ok and changed nothing
                    raise KeyError(f"unknown {extra} (an insert takes file, x, y, angle, mirror, scale, variables, "
                                   "refdes, name, pins, symbol)")
                _check_ugo(e)
                vs = e.get("variables")
                if vs is not None and (not isinstance(vs, dict) or not all(
                        isinstance(x, int | float) and not isinstance(x, bool) for x in vs.values())):
                    raise KeyError("variables: {name: number} — the fragment's external variables")
                xs, ys = [e["x"]], [e["y"]]
            elif t == "constraint":                  # a relation between drawn objects: no place of its own
                from .com_sketch import CONSTRAINTS
                if e.get("kind") not in CONSTRAINTS or not isinstance(e.get("of"), list) or not e["of"]:
                    raise KeyError(f"kind ({' | '.join(CONSTRAINTS)}) and of: [ref, …]")
                extra = sorted(set(e) - {"type", "kind", "of", "index"})
                if extra:
                    raise KeyError(f"unknown {extra} (a constraint takes kind, of, index)")
            elif t in ("dim_diameter", "dim_radius", "dim_angle"):
                ok_of = len(e.get("of") or ()) == 2 if t == "dim_angle" else isinstance(e.get("of"), int)
                if not ok_of:
                    raise KeyError("of: " + ("[ref, ref]" if t == "dim_angle" else "a ref"))
            elif t == "xline":                       # an infinite auxiliary line: no box, a point and an angle
                e["angle"] = float(e.get("angle", 0.0))
            elif t == "base":            # R3 blocker 11 (s196): the triangle on the edge, the letter's box
                if not str(e.get("letter", "")).strip() or "x1" not in e or "y1" not in e:
                    raise KeyError("base: x1, y1 (the triangle, on the edge), letter; x2, y2 (the letter's box)?, "
                                   "of? (ref of the line it stands on)")
                e.setdefault("x2", e["x1"])
                e.setdefault("y2", e["y1"] - 8.0)
                xs, ys = [e["x1"], e["x2"] - 4, e["x2"] + 4], [e["y1"], e["y2"] - 4, e["y2"] + 4]
            elif t == "detail":          # R3 blocker 11 (lesson 9 step 30): the mark of a detail on a hand view
                if not str(e.get("letter", "")).strip() or not all(k in e for k in ("xc", "yc", "r")):
                    raise KeyError("detail: xc, yc, r (the circle), letter; x2, y2 (the shelf)?")
                e["r"] = float(e["r"])
                e.setdefault("x2", e["xc"] + 1.5 * e["r"])
                e.setdefault("y2", e["yc"] + 2.5 * e["r"])
                xs = [e["xc"] - e["r"], e["xc"] + e["r"], e["x2"], e["x2"] + 8]
                ys = [e["yc"] - e["r"], e["yc"] + e["r"], e["y2"], e["y2"] + 6]
            elif t == "tolerance":       # R3 blocker 11 (s196): «допуск формы и расположения», a frame + an arrow
                cells = e.get("cells")
                if (not isinstance(cells, list) or not 2 <= len(cells) <= 5 or "x" not in e or "y" not in e
                        or "x1" not in e or "y1" not in e):
                    raise KeyError("tolerance: cells [sign, value, datum…] (2–5), x, y (the frame), x1, y1 (the "
                                   "arrow's point)")
                xs, ys = [e["x"], e["x"] + 10.0 * len(cells), e["x1"]], [e["y"] - 4, e["y"] + 4, e["y1"]]
            elif t in ("leader", "rough", "marking"):   # plan 09 П.29 / gap Е8: the arrow point, the shelf and its text
                sb = shelf_box(e["x2"], e["y2"], str(e["text"]), bool(e.get("left")))
                xs, ys = [e["x1"], sb[0], sb[2]], [e["y1"], sb[1], sb[3]]
            else:                                                    # a text: its point and ≈ 3.5 mm per character
                hh = float(e.get("height") or 3.5)       # a character is ≈ 0.7 of the height wide
                xs, ys = [e["x"], e["x"] + 0.7 * hh * len(str(e["text"]))], [e["y"], e["y"] + hh]
            if turn and t == "rect":
                # protocol 60 (lesson 8, A53 / A54): a rect on a turned view — its corners, a closed polyline
                if e.get("rounded"):
                    raise KeyError("rounded: a rounded rect on a turned view — draw it on view 0 or as lines + arcs")
                x0, y0, x1, y1 = e["x"], e["y"], e["x"] + float(e["w"]), e["y"] + float(e["h"])
                e = {k: x for k, x in e.items() if k not in ("x", "y", "w", "h")}
                e.update(type="polyline", closed=True, points=[list(_to_view(x, y, vx, vy, scale, turn))
                                                               for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))])
            for kx, ky in (("x", "y"), ("x1", "y1"), ("x2", "y2"), ("x3", "y3"), ("xc", "yc")):
                if kx in e and ky in e:
                    e[kx], e[ky] = _to_view(e[kx], e[ky], vx, vy, scale, turn)
            if turn:
                # angles on the sheet -> the view's own; a text stays level on the sheet, a shelf on its side
                for k in ("angle", "a1", "a2"):
                    if k in e or (k == "angle" and t == "text"):
                        e[k] = (float(e.get(k, 0.0)) - turn) % 360.0
                if t == "leader" and math.cos(math.radians(turn)) < 0:
                    e["left"] = not bool(e.get("left"))
            for k in DRAW_SIZES:
                if k in e and t != "text":
                    e[k] = float(e[k]) / scale
    except _Refused as ex:
        raise KompasMcpError(Code.VALIDATION, f"objects[{i}] ({t}): {ex}") from None
    except (KeyError, TypeError, ValueError, IndexError) as ex:
        raise KompasMcpError(Code.VALIDATION, f"objects[{i}] ({t}): a number or a field is missing — {ex!r}") from None
    if xs and w:                  # a fragment has no frame (w = 0)
        # a multi-sheet drawing keeps its sheets SIDE BY SIDE: sheet N's objects are shifted by (N-1) x w
        # (pass E3–E5, F25-E4-1: the row number of a ВП at x 445 on sheet 2 was refused as «50 mm right of the frame»)
        page = max(0, int(min(xs) // w)) if sheets > 1 else 0
        if page >= sheets:
            raise KompasMcpError(Code.VALIDATION, f"objects[{i}] ({t}): x {min(xs):.0f} mm is on sheet "
                                 f"{page + 1} but the drawing has only {sheets}",
                                 hint="the sheets stand side by side: (N-1) x the sheet width - draw on an "
                                      "existing sheet or add one")
        off = page * w
        why = box_problem((min(xs) - off, min(ys), max(xs) - off, max(ys)), w, h, zones or [])
        if why:
            raise KompasMcpError(Code.VALIDATION,
                                 f"objects[{i}] ({t}) {why}" + (f" (sheet {page + 1})" if page else "") +
                                 f": its box is ({min(xs) - off:.0f},{min(ys):.0f})-"
                                 f"({max(xs) - off:.0f},{max(ys):.0f}) mm (the frame: x 20…{w - 5:g}, y 5…{h - 5:g})",
                                 hint="nothing may lie on the margins, the title block or the technical "
                                      "requirements: move or shorten it (the points are SHEET mm with a view "
                                      "number too - the server moves them into the view)")
    return e


def _turn(p: tuple[float, float], deg: float) -> tuple[float, float]:
    """A point turned about the origin by deg (counter-clockwise)."""
    if not deg:
        return p[0], p[1]
    c, s_ = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return p[0] * c - p[1] * s_, p[0] * s_ + p[1] * c


def _to_view(x: float, y: float, vx: float, vy: float, scale: float, turn: float) -> tuple[float, float]:
    """A sheet point -> the view's own: about the view's origin, ÷ scale, turned back by the view's angle (deg)."""
    dx, dy = (x - vx) / scale, (y - vy) / scale
    if not turn:
        return dx, dy
    c, s_ = math.cos(math.radians(turn)), math.sin(math.radians(turn))
    return dx * c + dy * s_, -dx * s_ + dy * c


def _to_sheet(x: float, y: float, vx: float, vy: float, scale: float, turn: float) -> tuple[float, float]:
    """The view's own point -> a sheet point (the inverse of _to_view): × scale about the view's origin, turned by the
    view's angle. Used for the answers of the semantic datum / tolerance tools (they take SHEET mm)."""
    if turn:
        c, s_ = math.cos(math.radians(turn)), math.sin(math.radians(turn))
        x, y = x * c - y * s_, x * s_ + y * c
    return vx + x * scale, vy + y * scale


SHELF_STEP_MIN = 9.0       # mm between shelves in a column: a 5 mm text + 1 mm clear + the shelf line (s87, ux review)
SHELF_MARGIN = 2.0         # mm kept between a shelf and the frame when there is room (the frame is a thick line)


def _ccw(a: tuple[float, float], b: tuple[float, float], c: tuple[float, float]) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def segments_cross(p1: tuple[float, float], p2: tuple[float, float], q1: tuple[float, float],
                   q2: tuple[float, float]) -> bool:
    """Do the segments p1p2 and q1q2 cross properly (an end point on the other one or a shared end is not a
    crossing: two leaders may start from the same point of a component)."""
    d1, d2 = _ccw(q1, q2, p1), _ccw(q1, q2, p2)
    d3, d4 = _ccw(p1, p2, q1), _ccw(p1, p2, q2)
    return d1 * d2 < -1e-9 and d3 * d4 < -1e-9


def leader_problems(leaders: list[dict[str, Any]], left: set[int] | None = None) -> list[str]:
    """Plan 09 UX review M7 / ANNOTATION_OVERLAP: of position leaders given as {position, arrow: [x, y], shelf: [x, y]}
    (sheet mm), the pairs whose leader LINES cross and the pairs whose SHELF boxes (text included) lie on each other.
    Pure; indices in `left` have the shelf to the left."""
    out: list[str] = []
    left = left or set()
    for i in range(len(leaders)):
        for j in range(i + 1, len(leaders)):
            a, b = leaders[i], leaders[j]
            if segments_cross(tuple(a["arrow"]), tuple(a["shelf"]), tuple(b["arrow"]), tuple(b["shelf"])):
                out.append(f"the lines of positions {a['position']} and {b['position']} cross: swap their shelves "
                           "(item.shelf) or move one")
            ba = shelf_box(*a["shelf"], str(a["position"]), i in left)
            bb = shelf_box(*b["shelf"], str(b["position"]), j in left)
            if ba[0] < bb[2] and bb[0] < ba[2] and ba[1] < bb[3] and bb[1] < ba[3]:
                out.append(f"the shelves of positions {a['position']} and {b['position']} lie on each other: "
                           "move one (item.shelf) or raise `gap`")
    return out if len(out) <= 8 else [*out[:8], f"… and {len(out) - 8} more leader problems of this kind"]


def deg_text(value: float) -> str:
    """An angle as ГОСТ 2.307 writes it: degrees and minutes, rounded to the minute («116°34'», «30°»); KOMPAS keeps
    the value to two decimals, seconds would be noise."""
    d, m = divmod(round(abs(value) * 60), 60)
    return f"{d}°" + (f"{m}'" if m else "")


def shelf_box(sx: float, sy: float, label: str, left: bool) -> tuple[float, float, float, float]:
    """Box of a position's shelf with its text, sheet mm (s87, s90: a shelf reaches 9.5 mm beyond its point for «1»,
    14 for «12», 18 for «123», 35.3 for 7 characters, 1.2 mm below it; the text stands ≈7 mm above it)."""
    ext = 6.5 + 4.5 * max(len(label), 1)
    return (sx - ext, sy - 1.5, sx, sy + 8.0) if left else (sx, sy - 1.5, sx + ext, sy + 8.0)


def leader_issues_count(arrows: list[tuple[float, float]], labels: list[str],
                        shelves: dict[int, tuple[float, float]], left: set[int]) -> int:
    """How many leader problems a shelf layout has (crossing lines + overlapping shelf boxes) — the same two kinds
    leader_problems names, counted for the auto side's choice (pass 89: side="auto" gave 96 ANNOTATION_OVERLAP while
    side="right" gave 1)."""
    ids = sorted(shelves)
    n = 0
    for a in range(len(ids)):
        for b in range(a + 1, len(ids)):
            i, j = ids[a], ids[b]
            if segments_cross(arrows[i], shelves[i], arrows[j], shelves[j]):
                n += 1
            ba = shelf_box(*shelves[i], str(labels[i]), i in left)
            bb = shelf_box(*shelves[j], str(labels[j]), j in left)
            if ba[0] < bb[2] and bb[0] < ba[2] and ba[1] < bb[3] and bb[1] < ba[3]:
                n += 1
    return n


def place_shelves_sides(arrows: list[tuple[float, float]], labels: list[str], fixed: dict[int, tuple[float, float]],
                        box: tuple[float, float, float, float], side: str, off: float, step: float,
                        view_xy: tuple[float, float], scale: float, w: float, h: float,
                        zones: list[tuple[str, str, tuple]]
                        ) -> tuple[dict[int, tuple[float, float]], set[int], str | None]:
    """place_shelves for one side, or side="auto" (pass 68 F68-C3: on a harness the leader of the connector at the
    left end went to a shelf on the right along the whole trunk): each shelf on the side of the view its arrow is
    nearer to — a column on the left, one on the right, the second checked against the first. Returns (shelves in
    view mm, indices whose shelf is to the left, note or None); raises ValueError like place_shelves."""
    if side != "auto":
        used, shelves, note = place_shelves(arrows, labels, fixed, box, side, off, step, view_xy, scale, w, h, zones)
        return shelves, (set(shelves) if used == "left" else set()), note
    # pass 89: side="auto" promises lines that do not cross, so it PLACES the layout four ways (one column/row on
    # each side) plus the old nearest-side split and keeps the one with the fewest leader problems
    candidates: list[tuple[dict[int, tuple[float, float]], set[int], list[str]]] = []
    cx = (box[0] + box[2]) / 2
    auto = [i for i in range(len(arrows)) if i not in fixed]
    placed: dict[int, tuple[float, float]] = {}
    left: set[int] = set()
    notes: list[str] = []
    split = (("left", [i for i in auto if arrows[i][0] < cx]),
             ("right", [i for i in auto if arrows[i][0] >= cx]))
    for s, ids in split:
        if not ids:
            continue
        others = {**fixed, **placed}
        keys = ids + list(others)
        used, shelves, note = place_shelves([arrows[i] for i in keys], [labels[i] for i in keys],
                                            {k: others[i] for k, i in enumerate(keys) if i in others}, box, s, off,
                                            step, view_xy, scale, w, h, zones)
        for k, pt in shelves.items():
            placed[keys[k]] = pt
            if used == "left":
                left.add(keys[k])
        if note:
            notes.append(note)
    if placed:
        candidates.append((placed, left, notes))
    for cand_side in ("right", "left", "top", "bottom"):
        try:
            used, shelves, note = place_shelves(arrows, labels, fixed, box, cand_side, off, step, view_xy, scale,
                                                w, h, zones)
        except ValueError:
            continue
        left_ids = set(shelves) if used == "left" else set()
        candidates.append((shelves, left_ids, [note] if note else []))
    if not candidates:
        raise ValueError("no room on any side")
    best = min(candidates, key=lambda c: leader_issues_count(arrows, labels, c[0], c[1]))
    issues = leader_issues_count(arrows, labels, best[0], best[1])
    note = "; ".join(best[2]) or None
    if issues:
        note = ((note + "; ") if note else "") + (f"{issues} leader problem(s) remain on the best side "
                                                  "(move a view or give item.shelf)")
    return best[0], best[1], note


def place_shelves(arrows: list[tuple[float, float]], labels: list[str], fixed: dict[int, tuple[float, float]],
                  box: tuple[float, float, float, float], side: str, off: float, step: float,
                  view_xy: tuple[float, float], scale: float, w: float, h: float,
                  zones: list[tuple[str, str, tuple]]) -> tuple[str, dict[int, tuple[float, float]], str | None]:
    """Shelves of the auto leaders inside the field of the sheet (plan 09 В.1): the asked `side` first, then the
    others; each with its column/row slid along the view (5 mm steps, at most half the view and 80 mm) and, failing
    that, the step between shelves squeezed to SHELF_STEP_MIN. A shelf keeps SHELF_MARGIN from the frame when it
    can, else just inside it; shelves never overlap each other nor the `zones` (title block, other views …).
    Returns (side used, shelves in view mm, note on what had to change or None); raises ValueError(what each side
    lacked) when nothing fits. `fixed` (indices -> view mm) are the shelves the caller placed itself: checked, not
    moved."""
    auto = [i for i in range(len(arrows)) if i not in fixed]
    vx, vy = view_xy

    def problems(shelves: dict[int, tuple[float, float]], left_of: dict[int, bool], tol: float) -> list[str]:
        out, boxes = [], {}
        for i, p in shelves.items():
            boxes[i] = shelf_box(vx + p[0] * scale, vy + p[1] * scale, labels[i], left_of[i])
            why = box_problem(boxes[i], w, h, zones, tol)
            if why:
                out.append(f"the shelf of position {labels[i]} {why}")
        ids = sorted(boxes)
        for k, i in enumerate(ids):
            for j in ids[k + 1:]:
                a, b = boxes[i], boxes[j]
                if a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]:
                    out.append(f"the shelves of positions {labels[i]} and {labels[j]} overlap")
        return out

    reasons: dict[str, str] = {}
    tried: list[str] = []
    for tol in (-SHELF_MARGIN, 0.5):
        for k, s in enumerate((side, *[x for x in ("right", "left", "top", "bottom") if x != side])):
            vertical = s in ("right", "left")
            if vertical:
                lo = SHELF_STEP_MIN / scale
                steps = (step,) if step <= lo else (step, lo)
            else:      # a row: a shelf is as wide as its label, so the step is at least the widest + 3 mm
                steps = (max(step, (max(shelf_box(0, 0, labels[i], False)[2] for i in auto) + 3.0) / scale
                             ) if auto else step,)
            span = (box[3] - box[1]) if vertical else (box[2] - box[0])
            reach = int(min(80.0, span * scale / 2) / 5.0)
            shifts = sorted((q * 5.0 / scale for q in range(-reach, reach + 1)), key=abs)
            for st in steps:
                base = shelf_layout(arrows, auto, box, s, off, st)
                for shift in shifts:
                    cand = {i: ((p[0], p[1] + shift) if vertical else (p[0] + shift, p[1])) for i, p in base.items()}
                    cand.update(fixed)
                    bad = problems(cand, {i: s == "left" and i not in fixed for i in cand}, tol)
                    if not bad:
                        better = reduce_leader_crossings(arrows, cand, locked=set(fixed))
                        if better != cand and not problems(better, {i: s == "left" and i not in fixed
                                                                    for i in better}, tol):
                            cand = better
                        note = None
                        if k or st != step or shift or tol > 0:
                            why = ("; ".join(tried) if k and tried else reasons.get(side) or "no room")
                            note = (f"shelves put {s}"
                                    + (f" (not on the asked side {side!r}: it did not fit — {why})" if k else "")
                                    + (f", {shift * scale:+.0f} mm along the view" if shift else "")
                                    + (f", step squeezed to {SHELF_STEP_MIN:g} mm" if vertical and st != step else "")
                                    + (", closer than 2 mm to the frame" if tol > 0 else ""))
                        return s, {i: cand[i] for i in auto}, note
                    if shift == 0 and st == steps[0] and tol > 0:
                        reasons.setdefault(s, bad[0])
            tried.append(f"{s}: " + (reasons.get(s) or "no room"))
    raise ValueError("; ".join(f"{s}: {r}" for s, r in reasons.items()) or "no room")
