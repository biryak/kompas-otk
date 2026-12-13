"""Drawings: what is drawn by hand on a sheet, in a view or in a fragment - geometry, hatchings, texts, leaders,
datums and tolerance frames, inserted fragments, constraints and dimensions of the drawn geometry."""

from __future__ import annotations

import math
import re
from typing import Any

from ..errors import Code, KompasMcpError
from ..stamp_text import field_text
from .com_base import (
    as_list,
    cast,
    clean,
    flag,
    keeps_doc_front,
    ksHideMessageNo,
    ksHideMessageYes,
    pythoncom,
    try_cast,
)
from .com_drawing import (
    _to_sheet,
    view_coords,
)
from .com_scheme import fragment_name

_GDT_LETTER = re.compile(r"^[А-ЯЁA-Z]$")


def _gdt_point(v: Any, what: str) -> tuple[float, float]:
    """[x, y] sheet mm of a datum / a tolerance frame, checked before KOMPAS."""
    if not isinstance(v, (list, tuple)) or len(v) != 2:
        raise KompasMcpError(Code.VALIDATION, f"{what} = [x, y], sheet mm")
    try:
        x, y = float(v[0]), float(v[1])
    except (TypeError, ValueError):
        raise KompasMcpError(Code.VALIDATION, f"{what} = [x, y]: two numbers (mm)") from None
    if not (math.isfinite(x) and math.isfinite(y)):
        raise KompasMcpError(Code.VALIDATION, f"{what} = [x, y]: finite numbers (mm)")
    return x, y


def _gdt_letter(letter: str) -> str:
    """A datum's letter: one Cyrillic or Latin capital (ГОСТ 2.308 marks datums А, Б, В …)."""
    s = str(letter or "").strip()
    if not _GDT_LETTER.match(s):
        raise KompasMcpError(Code.VALIDATION, f"the datum's letter is one capital (А…Я, A…Z), not {s!r}")
    return s


def _gdt_cells(sign: str, value: str, bases: list[str] | None) -> list[str]:
    """The cells of a tolerance frame: the sign (⊥, ∥, ⌭ …), the value (a number, mm; «0,02/⌀» allowed) and the datum
    letters. Values come from the designer — the server assigns nothing."""
    s = str(sign or "").strip()
    if not s or len(s) > 3:
        raise KompasMcpError(Code.VALIDATION, "tolerance.sign: the sign of ГОСТ 2.308 (⊥, ∥, ⌭, ⌒, ⇾ …), from the "
                                             "designer")
    val = str(value or "").strip()
    if not val or len(val) > 12 or not any(ch.isdigit() for ch in val):
        raise KompasMcpError(Code.VALIDATION, f"tolerance.value: the number in mm as the designer writes it (0,1), "
                                             f"not {val!r}")
    out = [s, val]
    for b in bases or []:
        out.append(_gdt_letter(b))
    return out


class DrawingDrawOps:
    """Mixin for ComBackend: drw_draw."""

    DRAW_TYPES = ("line", "rect", "circle", "arc", "polyline", "ellipse", "text")

    def drw_draw(self, doc: str, view: int, objects: list[dict[str, Any]]) -> dict[str, Any]:
        """drw_draw; an insert with `ugo` gets its fragment first (plan 10-И П7, s272: made in a window of its own,
        before the drawing is put in front)."""
        return self._drw_draw(doc, view, self._ugo_inserts(doc, self._lfr_inserts(objects)))

    @keeps_doc_front
    def _drw_draw(self, doc: str, view: int, objects: list[dict[str, Any]]) -> dict[str, Any]:
        """2D geometry and text on a drawing (plan 09 П.29 / gap Е7, 4 lessons: lines, circles, arcs, texts could not be
        put on a sheet; s103). Coordinates are SHEET mm (view 0 = the sheet itself); an associative view takes them
        turned into its own (÷ scale). One Ctrl+Z; all or nothing; an object off the frame is refused."""
        d, ref = self._resolve(doc)
        kd = cast(d, "IKompasDocument")
        fragment = kd.DocumentType == 2          # recipe 18: a fragment takes the same geometry, no frame, no sheet
        if not fragment:
            d, kd = self._drawing(doc)
        if kd.ReadOnly:              # lesson 33 re-pass: ok, and then doc_save refused — nothing could be kept
            raise KompasMcpError(Code.VALIDATION, "the document is open read-only",
                                 hint="ask the user to confirm editing, then doc_open with read_only=false",
                                 changed="no")
        self._guard_modal()
        self._guard_user_busy(d)
        if not objects:
            raise KompasMcpError(Code.VALIDATION, "objects is empty")
        coll = self._views(d)
        v = coll.ViewByNumber(int(view))
        if v is None:
            raise KompasMcpError(Code.NOT_FOUND, f"view {view} not found", hint="inspect_model lists the views")
        iv = cast(v, "IView")
        vx, vy, scale = (0.0, 0.0, 1.0) if iv.ViewType == 0 else (float(iv.X), float(iv.Y), float(iv.Scale) or 1.0)
        turn = 0.0 if iv.ViewType == 0 else float(iv.Angle or 0.0)     # protocol 60 (A53): a view turned 180°
        w, h, zones = (0.0, 0.0, []) if fragment else self._sheet_geometry(d, with_tt=True)
        layers = [str(o["layer"]) if o.get("layer") else None for o in objects]       # В9 recipe 6 / Г1
        objects = [{k: x for k, x in o.items() if k != "layer"} for o in objects]
        sheets = 1 if fragment else int(kd.LayoutSheets.Count)     # F25-E4-1: the sheets stand side by side
        plan = [view_coords(o, i, vx, vy, scale, w, h, zones, turn, sheets) for i, o in enumerate(objects)]
        from .com_sketch import check_keys
        check_keys([{k: x for k, x in e.items() if k != "style"} for e in plan
                    if e["type"] not in ("text", "leader", "hatch", "axis", "centre", "xline", "spline", "dim_linear",
                                          "dim_diameter", "dim_radius", "dim_angle", "constraint", "insert", "base",
                                          "tolerance", "detail", "rough", "marking", "table")], [], [])
        dc = cast(v, "IDrawingContainer")
        made: list[tuple[str, Any]] = []
        out: list[dict[str, Any]] = []
        view_refs: set[int] | None = None          # the view's objects, read once for marks bound to a circle
        with self._undo_2d(d):
            try:
                for i, e in enumerate(plan):
                    if e["type"] == "text":
                        self._draw_text(e, i, dc, made, out)
                        continue
                    if e["type"] == "hatch":
                        self._draw_hatch(d, dc, e, made, out, i)
                        continue
                    if e["type"] == "insert":                            # backlog-next В9 recipe 20
                        ins = self._insert_fragment(d, v, e, i)
                        made.append(("insert", ins))
                        row_i: dict[str, Any] = {"index": i, "type": "insert",
                                                 "ref": int(cast(ins, "IDrawingObject").Reference)}
                        if e.get("refdes"):                          # plan 10-И П7: an УГО with its data
                            self._ugo_attach(d, ins, e)
                            row_i["refdes"] = str(e["refdes"]).strip()
                        if e.get("variables"):
                            row_i["variables"] = {clean(cast(x, "IVariable7").Name): float(cast(x, "IVariable7").Value)
                                                  for x in as_list(ins.Variables)}
                        out.append(row_i)
                        continue
                    if e["type"] == "constraint":                        # backlog-next В9 recipe 11
                        bent = self._draw_constraint(d, v, e, i)
                        out.append({"index": i, "type": "constraint", "kind": e["kind"], "of": e["of"],
                                    **({"warning": bent} if bent else {})})
                        continue
                    if e["type"].startswith("dim_"):                     # backlog-next В9 recipes 7, 8, 12
                        dm = self._draw_dimension(v, e, i, scale, d)
                        made.append((e["type"], dm))
                        out.append({"index": i, "type": e["type"], **self._dim_read(dm, e["type"])})
                        continue
                    if e["type"] in ("xline", "spline"):                 # backlog-next В9 recipes 4, 5 (protocol 22)
                        ob = self._draw_curve(dc, e, i)
                        made.append((e["type"], ob))
                        out.append({"index": i, "type": e["type"], "ref": int(cast(ob, "IDrawingObject").Reference)})
                        continue
                    if e["type"] in ("axis", "centre"):                  # backlog-next 2D.3 (г, s143)
                        view_refs = self._draw_axis_centre(v, e, view_refs, dc, i, made, out)
                        continue
                    if e["type"] in ("base", "tolerance", "detail"):
                        out.append(self._draw_gdt(v, e, i, made))
                        continue
                    if e["type"] == "table":                  # lesson 8 «таблица исполнений»: a drawing table
                        out.append(self._draw_table(v, e, i))
                        continue
                    if e["type"] == "marking":
                        self._draw_marking(v, i, made, e, out)
                        continue
                    if e["type"] == "rough":
                        self._draw_rough_leader(v, made, e, i, out)
                        continue
                    if e["type"] == "leader":
                        self._draw_leader(v, i, made, e, out)
                        continue
                    for o in self._draw(dc, e):
                        made.append((e["type"], o))
                        out.append({"index": i, "type": e["type"], "ref": int(cast(o, "IDrawingObject").Reference)})
                for name in dict.fromkeys(n for n in layers if n):
                    self._to_layer(v, name, [x["ref"] for x in out if layers[x["index"]] == name])
                    for x in out:
                        if layers[x["index"]] == name:
                            x["layer"] = name
            except Exception:
                for _, o in made:
                    try:
                        if isinstance(o, int):      # a hatching made through API5: found again by its ref
                            o = next(x for x in as_list(dc.Objects(7)) if int(cast(x, "IDrawingObject").Reference) == o)
                        cast(o, "IDrawingObject").Delete()
                    except (pythoncom.com_error, StopIteration):
                        pass
                raise
        res: dict[str, Any] = {"backend": "com", "doc": doc, "view": int(view), "drawn": out,
                               "note": "delete / look: drw_view_edit(delete=[ref]); the picture: view_capture"}
        warns = [x["warning"] for x in out if x.get("warning")]
        if warns:
            res["warnings"] = warns
        return res

    def _draw_text(self, e: Any, i: Any, dc: Any, made: Any, out: Any) -> None:
        """drw_draw(type=text): a text on the sheet or the view."""
        extra = sorted(set(e) - {"type", "x", "y", "text", "height", "angle"})
        if extra:                       # live recheck Л4: «angle» was dropped silently
            raise KompasMcpError(Code.VALIDATION, f"objects[{i}] (text): unknown {extra}",
                                 hint="a text takes x, y, text, height, angle")
        t = dc.DrawingTexts.Add()
        made.append(("text", t))
        t.X, t.Y = e["x"], e["y"]
        if e.get("angle"):
            t.Angle = float(e["angle"])
        cast(t, "IText").Str = self._special_signs(str(e["text"]))
        if e.get("height"):
            # s264c (pass 66): IDrawingText.Height is the frame, the letters stayed 5 mm; the font height of each
            # item, then ITextItem.Update, gives them (sheet mm, in a view of any scale too)
            for ln in cast(t, "IText").TextLines or ():
                for it in cast(ln, "ITextLine").TextItems or ():
                    it = cast(it, "ITextItem")
                    cast(it, "ITextFont").Height = float(e["height"])
                    it.Update()
        if not t.Update():
            raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS did not draw objects[{i}]",
                                 details=self._kerr())
        out.append({"index": i, "type": "text", "ref": int(cast(t, "IDrawingObject").Reference)})

    def _draw_hatch(self, d: Any, dc: Any, e: Any, made: Any, out: Any, i: Any) -> None:
        """drw_draw(type=hatch): the hatching of a polygon and, unless outline=false, its outline."""
        ref = self._hatch_polygon(d, dc, e)
        made.append(("hatch", ref))
        out.append({"index": i, "type": "hatch", "ref": ref})
        if e.get("outline", True):      # s119: the hatching has no outline of its own on the sheet
            pts = e["points"]
            for k in range(len(pts)):
                (x1, y1), (x2, y2) = pts[k], pts[(k + 1) % len(pts)]
                for o in self._draw(dc, {"type": "line", "x1": x1, "y1": y1, "x2": x2, "y2": y2}):
                    made.append(("line", o))
                    out.append({"index": i, "type": "line",
                                "ref": int(cast(o, "IDrawingObject").Reference)})

    def _draw_axis_centre(self, v: Any, e: Any, view_refs: Any, dc: Any, i: Any, made: Any, out: Any) -> Any:
        """drw_draw(type=axis / centre): an axis line or a centre mark (at a point, or bound to a circle or an arc).
        Returns the view's object refs read so far (read once a call, perf 665edd9)."""
        sym = cast(v, "ISymbols2DContainer")
        if e["type"] == "axis":
            ob = cast(sym.AxisLines.Add(), "IAxisLine")
            ob.X1, ob.Y1, ob.X2, ob.Y2 = e["x1"], e["y1"], e["x2"], e["y2"]
        else:
            if e.get("of") is not None and view_refs is None:     # perf 665edd9 P3: once a call
                view_refs = {int(cast(x, "IDrawingObject").Reference) for x in as_list(dc.Objects(0))}
            ob = cast(sym.CentreMarkers.Add(), "ICentreMarker")
            if e.get("of") is not None:
                # R3 blocker 12 (lessons 33, 11; s182): bound to the circle, the mark sits at its
                # centre and follows it when the circle moves
                base = self._geometry_one(v, int(e["of"]), (2, 3))     # ksDrCircle, ksDrArc
                if base is None or not (try_cast(base, "ICircle") or try_cast(base, "IArc")):
                    raise KompasMcpError(Code.NOT_FOUND, f"objects[{i}] (centre): of={e['of']} is "
                                         "not a circle or an arc of this view",
                                         hint="the refs are in the answer of drw_draw")
                ob.BaseObject = base
            else:
                ob.X, ob.Y = e["x"], e["y"]
            ob.SignType = 0
        made.append((e["type"], ob))
        if not ob.Update():
            raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS did not draw objects[{i}]",
                                 details=self._kerr())
        row = {"index": i, "type": e["type"], "ref": int(cast(ob, "IDrawingObject").Reference)}
        if e["type"] == "centre" and e.get("of") is not None:
            row.update(of=int(e["of"]), at=[round(float(ob.X), 4), round(float(ob.Y), 4)])
            # s205 (protocol 57, A04 / A05): a mark bound to a circle is a NEW object after Update —
            # the ref read from ob was in no list of the view; the new object's ref is the one
            now_refs = {int(cast(x, "IDrawingObject").Reference) for x in as_list(dc.Objects(0))}
            fresh = now_refs - (view_refs or set())
            view_refs = now_refs
            if row["ref"] not in fresh and len(fresh) == 1:
                row["ref"] = next(iter(fresh))
        out.append(row)
        return view_refs

    def _draw_marking(self, v: Any, i: Any, made: Any, e: Any, out: Any) -> None:
        """drw_draw(type=marking): the marking sign."""
        # r3 cause 9 (lessons 9, 32/11; s240): the marking sign - a circle with the text («п.3») on a
        # leader line ending in a dot on the contour
        ml = cast(v, "ISymbols2DContainer").Leaders.Add(23)          # ksDrMarkerLeader
        if ml is None:
            raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS could not add objects[{i}]",
                                 details=self._kerr())
        made.append(("marking", ml))
        br = cast(ml, "IBranchs")
        br.X0, br.Y0 = e["x2"], e["y2"]
        br.AddBranchByPoint(0, e["x1"], e["y1"])
        cast(ml, "IMarkLeader").Designation.Str = str(e["text"])
        if not cast(ml, "IBaseLeader").Update():
            raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS did not draw objects[{i}]",
                                 details=self._kerr())
        out.append({"index": i, "type": "marking", "ref": int(cast(ml, "IBaseLeader").Reference)})

    def _draw_rough_leader(self, v: Any, made: Any, e: Any, i: Any, out: Any) -> None:
        """drw_draw(type=rough): the roughness sign on a leader line."""
        # r3 cause 4 (lessons 33/7, 32/13; s226): the sign on a leader line from a point of the
        # contour — IRough takes the branch through IBranchs
        ro = cast(cast(v, "ISymbols2DContainer").Roughs.Add(), "IRough")
        made.append(("rough", ro))
        rp = cast(ro, "IRoughParams")
        rp.SignType = self._rough_method(e.get("method"), f"objects[{i}] (rough)")
        rp.RoughParamText.Str = str(e["text"])
        ro.ShelfX, ro.ShelfY = e["x2"], e["y2"]
        br = cast(ro, "IBranchs")
        br.X0, br.Y0 = e["x2"], e["y2"]
        br.AddBranchByPoint(0, e["x1"], e["y1"])
        if not ro.Update():
            raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS did not draw objects[{i}]",
                                 details=self._kerr())
        out.append({"index": i, "type": "rough", "ref": int(cast(ro, "IDrawingObject").Reference)})

    TABLE_GRID_MM = 5.0    # the smallest cell KOMPAS combines reliably (a 1 mm grid stayed uncombined)

    def _draw_table(self, v: Any, e: dict[str, Any], i: int) -> dict[str, Any]:
        """drw_draw(type=table): a drawing table (IDrawingTable) on the sheet — a grid of 5 mm cells combined into the
        asked columns, as the ПЭ3 builder does (s263: CellsFormat.Width does nothing, combining left to right shifts
        the indexes of the last row, so the row is combined RIGHT to left; a 1 mm grid, tried in s369, stays
        uncombined). x, y = the top-left corner in sheet mm; the rows go down. A cell is a string, a line break
        inside a cell starts its next line; the widths are rounded to the 5 mm grid."""
        rows = e["rows"]
        spans = [max(1, int(round(float(w) / self.TABLE_GRID_MM))) for w in e["widths"]]
        total = sum(spans)
        tabs = cast(v, "ISymbols2DContainer").DrawingTables
        tab = tabs.Add(len(rows), total, float(e["row_h"]), self.TABLE_GRID_MM, 0)
        if tab is None:
            raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS did not make table objects[{i}]", details=self._kerr())
        dt, tb = cast(tab, "IDrawingTable"), cast(tab, "ITable")
        dt.X, dt.Y = float(e["x"]), float(e["y"])
        for r in range(len(rows)):
            c1 = total - 1
            for s in reversed(spans):
                if s > 1:
                    tb.Range(r, c1 - s + 1, r, c1).CombineCells()
                c1 -= s
        if int(tb.ColumnsCount) != len(spans):
            raise KompasMcpError(Code.KOMPAS_ERROR, f"table objects[{i}]: KOMPAS left {int(tb.ColumnsCount)} "
                                 f"columns after combining, not {len(spans)}", details=self._kerr())
        for r, vals in enumerate(rows):
            for c, val in enumerate(vals):
                if not val:
                    continue
                first, *more = str(val).split("\n")
                tx = cast(cast(tb.Cell(r, c), "ITableCell").Text, "IText")
                tx.Str = first
                for ln in more:
                    cast(tx.Add(), "ITextLine").Str = ln
        if not dt.Update():
            raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS did not draw table objects[{i}]", details=self._kerr())
        out = {"index": i, "type": "table", "ref": int(cast(tab, "IDrawingObject").Reference),
               "rows": len(rows), "cols": len(spans), "row_h": float(e["row_h"]),
               "x": round(float(e["x"]), 2), "y": round(float(e["y"]), 2)}
        got = [round(s * self.TABLE_GRID_MM, 2) for s in spans]
        if any(abs(a - b) > 1e-9 for a, b in zip(got, e["widths"], strict=True)):
            out["widths"] = got
        return out

    def _draw_leader(self, v: Any, i: Any, made: Any, e: Any, out: Any) -> None:
        """drw_draw(type=leader): a leader line with a text on its shelf (s116)."""
        ld = cast(v, "ISymbols2DContainer").Leaders.Add(20)         # ksDrLeader (s116)
        if ld is None:
            raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS could not add objects[{i}]",
                                 details=self._kerr())
        made.append(("leader", ld))
        br = cast(ld, "IBranchs")
        br.X0, br.Y0 = e["x2"], e["y2"]
        br.AddBranchByPoint(0, e["x1"], e["y1"])
        lead = cast(ld, "ILeader")
        if e.get("left"):
            lead.ShelfDirection = -1
        lead.TextOnShelf.Str = self._special_signs(str(e["text"]))
        if not cast(ld, "IBaseLeader").Update():
            raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS did not draw objects[{i}]",
                                 details=self._kerr())
        out.append({"index": i, "type": "leader",
                    "ref": int(cast(ld, "IBaseLeader").Reference)})

    def _draw_gdt(self, v: Any, e: dict[str, Any], i: int, made: list[tuple[str, Any]]) -> dict[str, Any]:
        """R3 blocker 11 (lessons 9, 32/11, 6, 11; s196 — s143 had written IBase.Text as a string and cast the frame
        to a leader): a datum («База», ISymbols2DContainer.Bases: Text.Str, the triangle X0/Y0, the letter's frame
        BranchX/Y — protocol 57; BaseObject = the line it stands on) and a tolerance frame («Допуск формы», .Tolerances:
        IToleranceParam.Table — a row of cells, each an ITextLine — and IBranchs: the frame X0/Y0, an arrow branch).
        Read back; on a view of a model or without one alike."""
        sym = cast(v, "ISymbols2DContainer")
        if e["type"] == "detail":
            # lesson 9 step 30 (protocols 44, 54): on a hand-drawn view KOMPAS makes no detail VIEW («Базовый вид
            # должен быть ассоциативным») — the mark is made here, the enlarged image is a view of its own with a
            # copy of the lines (drw_view_edit op=copy, scale), as by hand
            extra = sorted(set(e) - {"type", "xc", "yc", "r", "letter", "x2", "y2", "style"})
            if extra:
                raise KompasMcpError(Code.VALIDATION, f"objects[{i}] (detail): unknown {extra}")
            rem = sym.RemoteElements.Add()
            made.append(("detail", rem))
            sc = float(cast(v, "IView").Scale) or 1.0
            rem.Xc, rem.Yc, rem.Radius = e["xc"], e["yc"], e["r"] * sc      # Radius is SHEET mm (s34)
            rem.TextUp.Str = str(e["letter"]).strip()
            rem.ShelfX, rem.ShelfY = e["x2"], e["y2"]
            if not rem.Update():
                raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS did not draw objects[{i}] (detail)",
                                     details=self._kerr())
            got = field_text(clean(rem.TextUp.Str)).strip()
            return {"index": i, "type": "detail", "ref": int(cast(rem, "IDrawingObject").Reference), "letter": got}
        if e["type"] == "base":
            extra = sorted(set(e) - {"type", "x1", "y1", "x2", "y2", "letter", "of", "style"})
            if extra:
                raise KompasMcpError(Code.VALIDATION, f"objects[{i}] (base): unknown {extra}")
            b = cast(sym.Bases.Add(), "IBase")
            made.append(("base", b))
            # protocol 57 (lesson 9, A13 / A90): the frame stood at x1, y1 and the triangle at x2, y2 — IBase's X0/Y0
            # is the triangle's point on the edge, BranchX/Y the letter's frame
            b.X0, b.Y0 = e["x1"], e["y1"]
            b.BranchX, b.BranchY = e["x2"], e["y2"]
            b.AutoSorted = False          # KOMPAS letters the datums itself: «Б» asked, «А» drawn (live test)
            b.Text.Str = str(e["letter"]).strip()
            if e.get("of") is not None:
                line = self._geometry_one(v, int(e["of"]), (1,))                 # ksDrLineSeg
                if line is None:
                    # s372: «base of=<осевая>» was «not a line» — the datum triangle may stand on an axis line
                    # (ksDrAxisLine, 48) too, as a human puts it on a centre line; the base keeps it
                    line = self._geometry_one(v, int(e["of"]), (48,))
                if line is None:
                    raise KompasMcpError(Code.NOT_FOUND, f"objects[{i}] (base): of={e['of']} is not a line or an "
                                         "axis line of this view", hint="the refs are in the answer of drw_draw")
                b.BaseObject = line
            if not b.Update():
                raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS did not draw objects[{i}] (base)",
                                     details=self._kerr())
            got = field_text(clean(b.Text.Str)).strip()    # KOMPAS keeps it as a field of its letter numbering
            if got != str(e["letter"]).strip():
                raise KompasMcpError(Code.VERIFY_FAILED, f"objects[{i}] (base): the letter reads {ascii(got)}")
            return {"index": i, "type": "base", "ref": int(cast(b, "IDrawingObject").Reference), "letter": got,
                    "at": [round(float(b.X0), 4), round(float(b.Y0), 4)],
                    "letter_at": [round(float(b.BranchX), 4), round(float(b.BranchY), 4)]}
        extra = sorted(set(e) - {"type", "x", "y", "x1", "y1", "cells", "style"})
        if extra:
            raise KompasMcpError(Code.VALIDATION, f"objects[{i}] (tolerance): unknown {extra}")
        tl = sym.Tolerances.Add()
        made.append(("tolerance", tl))
        tb = cast(tl, "IToleranceParam").Table
        cells = [str(c) for c in e["cells"]]
        while int(tb.ColumnsCount) < len(cells):
            tb.AddColumn(int(tb.ColumnsCount) - 1, True)
        while int(tb.ColumnsCount) > len(cells):        # s196: the default frame has 4 cells, an empty one showed
            tb.DeleteColumn(int(tb.ColumnsCount) - 1)
        for c, txt in enumerate(cells):
            cast(tb.Cell(0, c).Text, "ITextLine").Str = txt
        br = cast(tl, "IBranchs")
        br.X0, br.Y0 = e["x"], e["y"]
        br.AddBranchByPoint(0, e["x1"], e["y1"])
        if not cast(tl, "ITolerance").Update():
            raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS did not draw objects[{i}] (tolerance)",
                                 details=self._kerr())
        tb = cast(tl, "IToleranceParam").Table
        got = [clean(cast(tb.Cell(0, c).Text, "ITextLine").Str) for c in range(int(tb.ColumnsCount))]
        if got != cells:
            raise KompasMcpError(Code.VERIFY_FAILED, f"objects[{i}] (tolerance): the cells read {got}")
        return {"index": i, "type": "tolerance", "ref": int(cast(tl, "IDrawingObject").Reference), "cells": got}

    @keeps_doc_front
    def drw_add_base(self, doc: str, view: int, letter: str, at: list[float],
                     letter_at: list[float] | None = None, of: int | None = None) -> dict[str, Any]:
        """A datum («база А», plan 11 G-4): the blackened triangle on the edge at `at` (SHEET mm) and the letter's
        frame at `letter_at` (default 8 mm below); `of` is a line of the view (a drw_draw ref) the mark stands on.
        Set and read back: the letter KOMPAS keeps (IBase.Text) and the triangle's point."""
        pt = _gdt_point(at, "at")
        fr = _gdt_point(letter_at, "letter_at") if letter_at is not None else (pt[0], pt[1] - 8.0)
        return self._add_gdt(doc, int(view), {"type": "base", "x1": pt[0], "y1": pt[1], "x2": fr[0], "y2": fr[1],
                                             "letter": _gdt_letter(letter),
                                             **({"of": int(of)} if of else {})})

    @keeps_doc_front
    def drw_add_geom_tolerance(self, doc: str, view: int, sign: str, value: str, bases: list[str] | None,
                               at: list[float], arrow_at: list[float]) -> dict[str, Any]:
        """A form / position tolerance frame (plan 11 G-4, ГОСТ 2.308): the cells [sign, value, *bases] — e.g. ⊥,
        «0,1», «В». The frame's corner at `at` and its arrow at `arrow_at` (SHEET mm). Read back: the cells as KOMPAS
        keeps them (IToleranceParam.Table)."""
        cells = _gdt_cells(sign, value, bases)
        pt = _gdt_point(at, "at")
        ar = _gdt_point(arrow_at, "arrow_at")
        return self._add_gdt(doc, int(view), {"type": "tolerance", "cells": cells, "x": pt[0], "y": pt[1],
                                             "x1": ar[0], "y1": ar[1]})

    @keeps_doc_front
    def _add_gdt(self, doc: str, view: int, e: dict[str, Any]) -> dict[str, Any]:
        """The shared plumbing of drw_add_base / drw_add_geom_tolerance: the sheet -> the view's own coordinates (as
        drw_draw), one Ctrl+Z, the object read back by _draw_gdt, the view's layout re-checked."""
        d, _ = self._resolve(doc)
        kd = cast(d, "IKompasDocument")
        if kd.DocumentType == 2:
            raise KompasMcpError(Code.VALIDATION, "a datum or a tolerance frame goes on a drawing, not on a fragment")
        d, kd = self._drawing(doc)
        if kd.ReadOnly:
            raise KompasMcpError(Code.VALIDATION, "the document is open read-only",
                                 hint="ask the user to confirm editing, then doc_open with read_only=false",
                                 changed="no")
        self._guard_modal()
        self._guard_user_busy(d)
        v = self._views(d).ViewByNumber(int(view))
        if v is None:
            raise KompasMcpError(Code.NOT_FOUND, f"view {view} not found", hint="inspect_model lists the views")
        iv = cast(v, "IView")
        vx, vy, scale = (0.0, 0.0, 1.0) if iv.ViewType == 0 else (float(iv.X), float(iv.Y), float(iv.Scale) or 1.0)
        turn = 0.0 if iv.ViewType == 0 else float(iv.Angle or 0.0)
        w, h, zones = self._sheet_geometry(d, with_tt=True)
        plan = view_coords(e, 0, vx, vy, scale, w, h, zones, turn, int(kd.LayoutSheets.Count))
        made: list[tuple[str, Any]] = []
        with self._undo_2d(d):
            row = self._draw_gdt(v, plan, 0, made)
        if iv.ViewType != 0:                     # the answer stays in SHEET mm, as the caller gave them
            for key in ("at", "letter_at"):
                if isinstance(row.get(key), list) and len(row[key]) == 2:
                    sx, sy = _to_sheet(float(row[key][0]), float(row[key][1]), vx, vy, scale, turn)
                    row[key] = [round(sx, 3), round(sy, 3)]
        res: dict[str, Any] = {"backend": "com", "doc": doc, "view": int(view), "created": [row]}
        warn = self._layout_warnings(d, [int(view)])
        if warn:
            res["warnings"] = warn
        return res

    def _insert_fragment(self, d: Any, v: Any, e: dict[str, Any], i: int) -> Any:
        """A fragment file inserted by reference into the view (recipe 20): IInsertionsManager.AddDefinition(
        ksTReferenceFragment) + InsertionObjects.Add + SetPlacement(x, y, angle, mirror) + Scale."""
        im = cast(d, "IInsertionsManager")
        name = fragment_name(str(e["file"]))
        # live run 01.12: a file that is no fragment made KOMPAS show «Ошибка открытия файла» — a modal box the whole
        # run then hung on; KOMPAS's messages are answered «Нет» while the fragment is read, the failure is the answer
        with self._answering(self.app(), ksHideMessageNo):
            df = im.AddDefinition(1, name, str(e["file"]))
            df = cast(df, "IInsertionDefinition") if df is not None else None
            ins = (cast(cast(v, "IDrawingContainer").InsertionObjects.Add(df), "IInsertionFragment")
                   if df is not None else None)
            if ins is not None:
                ins.SetPlacement(float(e["x"]), float(e["y"]), float(e.get("angle", 0.0)),
                                 flag(e, "mirror"))
                ins.Scale = float(e.get("scale", 1.0))
            ok_ins = ins is not None and ins.Update()
        if ins is None:
            raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS could not read objects[{i}] as a fragment",
                                 hint="file: a .frw fragment KOMPAS opens", details=self._kerr())
        if not ok_ins:
            try:
                cast(ins, "IDrawingObject").Delete()
            except pythoncom.com_error:
                pass
            raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS did not insert objects[{i}]", details=self._kerr())
        if e.get("variables"):
            # R3 blocker 8 (lessons 22/7 Ф14, 32/13, 33 Ф15; pass 33 probe ins_vars3): the external variables of THIS
            # insertion — IInsertionFragment.Variables[k].Value, then Update (Expression does nothing)
            try:
                self._insert_variables(ins, e["variables"], f"objects[{i}] (insert)")
            except KompasMcpError as err:
                if err.code == Code.VALIDATION:
                    cast(ins, "IDrawingObject").Delete()
                raise
        return ins

    @staticmethod
    def _insert_vars(ins: Any) -> dict[str, Any]:
        return {clean(cast(x, "IVariable7").Name): cast(x, "IVariable7") for x in as_list(ins.Variables)}

    def _insert_variables(self, ins: Any, values: dict[str, Any], what: str) -> dict[str, float]:
        """The external variables of ONE insertion: IInsertionFragment.Variables[k].Value, then Update (Expression
        does nothing; pass 33 probe ins_vars3). Read back."""
        own = self._insert_vars(ins)
        unknown = sorted(set(values) - set(own))
        if unknown:
            raise KompasMcpError(Code.VALIDATION, f"{what}: no external variable {unknown}",
                                 details={"external": sorted(own)}, changed="no")
        for k, val in values.items():
            own[k].Value = float(val)
        ins.Update()                       # its answer is not the test: the values read back are
        got = {k: float(own[k].Value) for k in values}
        wrong = {k: (values[k], g) for k, g in got.items() if abs(g - float(values[k])) > 1e-9}
        if wrong:
            raise KompasMcpError(Code.VERIFY_FAILED, f"{what}: variables did not read back",
                                 details={"wanted_vs_read": wrong})
        return got                         # perf f3544ed: the values read back, not read again

    def _draw_constraint(self, d: Any, v: Any, e: dict[str, Any], i: int) -> str | None:
        """A parametric relation between drawn objects (recipe 11: the sketch recipe works on a sheet unchanged).
        `of` = the refs (one for horizontal / vertical / fix, two otherwise), `index` = the point numbers of a point
        operand (line 0 start, 1 end; circle / arc 0 centre; default 0)."""
        from .com_sketch import CONSTRAINTS
        ctype, operands = CONSTRAINTS[e["kind"]]
        refs = [int(r) for r in e["of"]]
        idx = [int(k) for k in e.get("index", [])] if isinstance(e.get("index"), list) else [int(e.get("index", 0))]
        if len(refs) != len(operands):
            raise KompasMcpError(Code.VALIDATION, f"objects[{i}] (constraint {e['kind']}): of takes {len(operands)} "
                                 "ref(s)")
        objs = self._geometry_by_ref(v)
        gone = [r for r in refs if r not in objs]
        if gone:
            raise KompasMcpError(Code.NOT_FOUND, f"objects[{i}] (constraint): not a drawn object of this view: {gone}",
                                 hint="the refs are in the answer of drw_draw")
        cast(d, "IKompasDocument2D1").ParametricMode = True
        pidx = [idx[k] if k < len(idx) else 0 for k in range(2)]
        first = pidx[0] if operands[0] == "p" else -1
        second = pidx[1] if len(operands) > 1 and operands[1] == "p" else -1
        a, b = objs[refs[0]], (objs[refs[1]] if len(refs) > 1 else None)
        before = {r: self._sig_of(objs[r]) for r in refs}          # only the joined objects (perf f203355 P2)
        if not self._new_constraint(a, ctype, first, b, second):
            raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS refused objects[{i}] (constraint {e['kind']})",
                                 details=self._kerr())
        # pass 64 (group B, B91): a coincidence of points that were NOT together («index» [1, 1] where [2, 1] was meant)
        # was ok and the solver bent the figure — an arc R10 became R8,28. A circle / arc whose radius changed is named
        after = {r: self._sig_of(objs[r]) for r in refs}
        bent = []
        for r in refs:
            old, new = before.get(r, ()), after.get(r, ())
            if len(old) in (3, 5) and len(new) == len(old) and abs(old[2] - new[2]) > 1e-6:    # xc yc r (a1 a2)
                bent.append(f"ref {r}: radius {old[2]:g} -> {new[2]:g}")
        if bent:
            return (f"objects[{i}] (constraint {e['kind']}) bent the figure: {'; '.join(bent)} - the points it joined "
                    "were not together (check `index`: line 0 start, 1 end; circle / arc 0 centre). Ctrl+Z returns it")
        return None

    def _draw_dimension(self, v: Any, e: dict[str, Any], i: int, scale: float, d: Any = None) -> Any:
        """A dimension of what was drawn by hand (recipes 7, 8 of tutorials/22): linear by points, ⌀ / R of a circle
        or an arc by ref, an angle between two segments by refs (the ORDER of the segments picks the sector)."""
        sym = cast(v, "ISymbols2DContainer")
        t = e["type"]
        objs = self._geometry_by_ref(v) if t != "dim_linear" else {}
        for r in ([e["of"]] if t in ("dim_diameter", "dim_radius") else e.get("of", [])):
            if r not in objs and t != "dim_linear":
                raise KompasMcpError(Code.NOT_FOUND, f"objects[{i}] ({t}): ref {r} is not a drawn object of this view",
                                     hint="the refs are in the answer of drw_draw")
        if t == "dim_linear":
            dm = sym.LineDimensions.Add()
            dm.X1, dm.Y1, dm.X2, dm.Y2, dm.X3, dm.Y3 = e["x1"], e["y1"], e["x2"], e["y2"], e["x3"], e["y3"]
            dm.Orientation = {"aligned": 0, "horizontal": 1, "vertical": 2}[e.get("orientation", "aligned")]
        elif t == "dim_angle":
            dm = cast(sym.AngleDimensions.Add(10), "IAngleDimension")
            dm.BaseObject1, dm.BaseObject2 = objs[e["of"][0]], objs[e["of"][1]]
            dm.Radius = float(e.get("radius", 25.0)) / scale
        else:
            dm = sym.DiametralDimensions.Add() if t == "dim_diameter" else sym.RadialDimensions.Add()
            dm.BaseObject = objs[e["of"]]
            dm.Angle = float(e.get("angle", 45.0))
        tx = cast(dm, "IDimensionText")
        keys = ("prefix", "suffix", "text_under", "value_text")
        self._dim_text(tx, "linear", {k: e[k] for k in keys if e.get(k)}, i)
        if not dm.Update():
            try:
                dm.Delete()
            except pythoncom.com_error:
                pass
            raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS rejected objects[{i}] ({t})", details=self._kerr())
        cast(dm, "IDrawingObject1").Associate()
        if e.get("variable"):                       # recipe 12: a driving size — fixed + with a variable
            try:
                self._drive(d, dm, str(e["variable"]), e.get("value"), i)
            except KompasMcpError:
                # pass 64 (group B, B26 / B29): the refusal left the NON-driving dimension on the view while the answer
                # named a batch object — it goes with the refusal
                try:
                    dm.Delete()
                except pythoncom.com_error:
                    pass
                raise
        return dm

    def _drive(self, d: Any, dm: Any, name: str, value: Any, i: int) -> None:
        """The dimension drives the geometry: ksCFixedDim + ksCDimWithVariable, the variable's expression = `value`
        (a number or a formula; default: what the dimension reads now). The first constraint of a figure should be
        a `fix` of a corner, else the whole figure moves with the size."""
        from .com_sketch import ksCDimWithVariable, ksCFixedDim
        k1 = cast(d, "IKompasDocument2D1")
        k1.ParametricMode = True
        now = float(cast(dm, "IDimensionText").NominalValue)
        with self._answering(self.app(), ksHideMessageYes):
            made = self._new_constraint(dm, ksCFixedDim) and self._new_constraint(dm, ksCDimWithVariable, var=name)
        if not made:
            raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS did not make objects[{i}] driving (redundant or "
                                 f"conflicting with another dimension)", details=self._kerr())
        var = cast(k1.Variable(False, name), "IVariable7")
        var.Expression = str(value if value is not None else f"{now:g}")
        k1.UpdateVariables()
        if value is not None:
            k1.RebuildDocument()

    @staticmethod
    def _dim_read(dm: Any, t: str) -> dict[str, Any]:
        tx = cast(dm, "IDimensionText")
        out = {"ref": int(cast(dm, "IDrawingObject").Reference), "value": round(float(tx.NominalValue), 4)}
        if not tx.AutoNominalValue and t != "dim_angle":          # a number typed over the measured one
            out["typed_text"] = clean(tx.NominalText.Str)
        return out

    def _draw_curve(self, dc: Any, e: dict[str, Any], i: int) -> Any:
        """An infinite auxiliary line (ILine: X1, Y1 and the angle; it has no style of its own) or a spline by poles
        (INurbs: AddPoint(index, x, y, weight), Degree = order − 1) — recipes 4 and 5 of tutorials/22."""
        if e["type"] == "xline":
            ob = cast(dc.Lines.Add(), "ILine")
            ob.X1, ob.Y1, ob.Angle = e["x"], e["y"], e["angle"]
        else:
            ob = cast(dc.Nurbses.Add(), "INurbs")
            ws = e.get("weights") or [1.0] * len(e["points"])
            if len(ws) != len(e["points"]):
                raise KompasMcpError(Code.VALIDATION, f"objects[{i}] (spline): weights — one per pole")
            for k, ((x, y), wt) in enumerate(zip(e["points"], ws, strict=True)):
                ob.AddPoint(k, float(x), float(y), float(wt))
            ob.Degree = int(e.get("degree", 2))
            if e.get("style"):
                ob.Style = {"main": 1, "thin": 2, "axis": 3, "dashed": 4, "thick": 7}[e["style"]]
        if not ob.Update():
            raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS did not draw objects[{i}]", details=self._kerr())
        return ob

    def _hatch_polygon(self, d: Any, dc: Any, e: dict[str, Any]) -> int:
        """A hatching of a new closed area on the sheet (plan 09 П.29 / gap Е7, s118): API5 ksHatch + the boundary
        segments + ksEndObj (IHatch has no boundary in API7: Update() is False). The boundary is drawn too."""
        before = {int(cast(o, "IDrawingObject").Reference) for o in as_list(dc.Objects(7))}
        coll = self._views(d)
        current = coll.ActiveView
        cur_n = int(cast(current, "IView").Number) if current is not None else None
        prev = self.app().ActiveDocument      # backlog-next A6 (perf 514b26a): API5 draws in the active document
        cast(d, "IKompasDocument").Active = True
        doc2d = self._k5().ActiveDocument2D()
        ang, step = float(e.get("angle", 45.0)), float(e.get("step", 3.0))
        try:
            doc2d.ksOpenView(0)               # perf 514b26a P2: the hatching goes into the CURRENT view: the sheet's
            if not doc2d.ksHatch(0, ang, step, 0.0, 0.0, 0.0):
                raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS did not start the hatching")
            pts = e["points"]
            for k in range(len(pts)):
                (x1, y1), (x2, y2) = pts[k], pts[(k + 1) % len(pts)]
                doc2d.ksLineSeg(x1, y1, x2, y2, 1)
            doc2d.ksEndObj()
        finally:
            if cur_n not in (None, 0):
                try:
                    doc2d.ksOpenView(cur_n)
                except pythoncom.com_error:
                    pass
            self._reactivate(prev, d)
        new = [int(cast(o, "IDrawingObject").Reference) for o in as_list(dc.Objects(7))
               if int(cast(o, "IDrawingObject").Reference) not in before]
        if len(new) != 1:
            raise KompasMcpError(Code.VERIFY_FAILED, "the hatching did not appear (is the polygon closed and simple?)")
        return new[0]
