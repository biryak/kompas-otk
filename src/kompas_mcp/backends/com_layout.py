"""Where drawing views go on the sheet: free fields, automatic scale, stacking of projection views and the
layout findings of the drawing review (views off the sheet, over the title block, overlapping)."""

from __future__ import annotations

from typing import Any

from ..errors import Code, KompasMcpError
from .com_base import (
    MODS,
    cast,
    clean,
    keeps_user_doc,
    pythoncom,
    try_cast,
)


def view_gap_findings(rects: dict[int, tuple[float, float, float, float, str]], given: set[int],
                      min_gap: float) -> list[dict[str, Any]]:
    """Views over each other or too close (plan 08, 2.6). rects: view number -> (x1, y1, x2, y2, name), sheet mm,
    the view with its annotations; only pairs with at least one of the `given` views are reported."""
    out: list[dict[str, Any]] = []
    nums = sorted(rects)
    for a_i, a in enumerate(nums):
        for b_n in nums[a_i + 1:]:
            if a not in given and b_n not in given:
                continue
            ra, rb = rects[a], rects[b_n]
            gx = max(rb[0] - ra[2], ra[0] - rb[2])     # > 0: apart along x
            gy = max(rb[1] - ra[3], ra[1] - rb[3])
            if gx < -1e-6 and gy < -1e-6:
                out.append({"code": "VIEW_OVERLAP", "view": a, "view_name": ra[4], "other": b_n,
                            "message": f"views «{ra[4]}» and «{rb[4]}» overlap (with their dimensions): "
                                       "move one (x/y) or reduce the scale"})
            elif max(gx, gy) < min_gap:
                out.append({"code": "VIEWS_TOO_CLOSE", "view": a, "view_name": ra[4], "other": b_n,
                            "message": f"views «{ra[4]}» and «{rb[4]}» are {max(gx, gy):.0f} mm apart: "
                                       f"less than {min_gap:g} mm leaves no room for "
                                       "dimensions between them"})
    return out


LINE_STYLE_NAMES = ("main", "thin", "axis", "dashed", "thick")   # = com_part.LINE_STYLES, without the import cycle
FRAME_LEFT, FRAME_OTHER = 20.0, 5.0      # ГОСТ Р 2.104: the frame is 20 mm from the left edge, 5 mm from the others


def box_problem(box: tuple[float, float, float, float], w: float, h: float,
                zones: list[tuple[str, str, tuple]], tol: float = 0.5) -> str | None:
    """Why a box (sheet mm) does not lie in the field of a w x h sheet: «3 mm right of the frame, 2 mm above the
    frame» / «on the title block (x1,y1)-(x2,y2)»; None when it does. `zones` = what the field leaves out."""
    x1, y1, x2, y2 = box
    out = [s for s, bad in ((f"{FRAME_LEFT - x1:.0f} mm left of the frame", x1 < FRAME_LEFT - tol),
                            (f"{x2 - (w - FRAME_OTHER):.0f} mm right of the frame", x2 > w - FRAME_OTHER + tol),
                            (f"{FRAME_OTHER - y1:.0f} mm below the frame", y1 < FRAME_OTHER - tol),
                            (f"{y2 - (h - FRAME_OTHER):.0f} mm above the frame", y2 > h - FRAME_OTHER + tol)) if bad]
    if out:
        return "is " + ", ".join(out)
    for _, what, z in zones:
        if x1 < z[2] - tol and x2 > z[0] + tol and y1 < z[3] - tol and y2 > z[1] + tol:
            return f"lies on {what} ({z[0]:.0f},{z[1]:.0f})-({z[2]:.0f},{z[3]:.0f})"
    return None


def _shows_model(view_type: int, av: Any) -> bool:
    """A view already cast shows a model: not the sheet's own (type 0), not a plain one (type 1 — drawn by hand or
    destroyed, s249), and it names a source file. The one rule of _model_view and _model_views."""
    return view_type not in (0, 1) and bool(clean(av.SourceFileName or ""))


class LayoutOps:
    """Mixin for ComBackend: view layout on a sheet (used by the Drawing…Ops mixins and ReviewOps)."""

    DIM_ROOM = 25.0          # mm around the views for two rows of dimensions (10 + 7 + text), ux.md A-4

    @staticmethod
    def _tt_off_sheet(d: Any, td: Any) -> str | None:
        """Where the technical requirements stick out of the frame (20 mm left, 5 mm elsewhere), by the box KOMPAS
        gives (ITechnicalDemand.BlocksGabarits, sheet mm); None when inside or unknown. Plan 09 П.5 / gap А10."""
        try:
            gx = [float(v) for v in (td.BlocksGabarits or ())]
            if len(gx) < 4:
                return None
            f = cast(d, "IKompasDocument").LayoutSheets.Item(0).Format
            w, h = float(f.FormatWidth), float(f.FormatHeight)
            if f.VerticalOrientation and w > h or not f.VerticalOrientation and h > w:
                w, h = h, w
        except pythoncom.com_error:
            return None
        # protocol 62 (lesson 32, A22 / A26 / A82): a TT too tall for its place goes on in a SECOND block (four
        # more numbers) — here off the sheet left of an A4's title block, and only the first block was checked
        out: list[str] = []
        blocks = [gx[k:k + 4] for k in range(0, len(gx) - 3, 4)]
        for n, b in enumerate(blocks):
            x1, y1, x2, y2 = min(b[0], b[2]), min(b[1], b[3]), max(b[0], b[2]), max(b[1], b[3])
            where = [s for s, bad in ((f"{20 - x1:.0f} mm left of the frame", x1 < 20 - 1),
                                      (f"{x2 - (w - 5):.0f} mm right of the frame", x2 > w - 5 + 1),
                                      (f"{5 - y1:.0f} mm below the frame", y1 < 5 - 1),
                                      (f"{y2 - (h - 5):.0f} mm above the frame", y2 > h - 5 + 1)) if bad]
            if where:
                out.append((f"block {n + 1} of {len(blocks)}: " if len(blocks) > 1 else "") + ", ".join(where))
        return "; ".join(out) or None

    def _free_fields(self, d: Any) -> list[tuple[float, float, float, float]]:
        """Frame rectangles free of the title block and a TT reserve (40 mm above it, kept even with no TT yet: it
        is almost always added later - designer-critique): above that band, or left of it."""
        kd = cast(d, "IKompasDocument")
        ls = kd.LayoutSheets.Item(0)
        f = ls.Format
        w, h = float(f.FormatWidth), float(f.FormatHeight)
        if f.VerticalOrientation and w > h or not f.VerticalOrientation and h > w:
            w, h = h, w
        th = 15.0 if int(round(float(ls.LayoutStyleNumber or 1))) == 2 else 55.0
        above = (20.0, 5 + th + 40, w - 5, h - 5)
        left = (20.0, 5.0, w - 5 - 185, h - 5)
        return [r for r in (above, left) if r[2] - r[0] > 2 * self.DIM_ROOM and r[3] - r[1] > 2 * self.DIM_ROOM]

    @classmethod
    def _fit(cls, box: tuple[float, float, float, float], f: tuple[float, float, float, float]) -> float:
        """How many times the group (with DIM_ROOM) fits the field: the field where the views come out largest."""
        gw, gh = max(box[2] - box[0], 1e-6), max(box[3] - box[1], 1e-6)
        return min((f[2] - f[0] - 2 * cls.DIM_ROOM) / gw, (f[3] - f[1] - 2 * cls.DIM_ROOM) / gh)

    # where a projection view stands against the main one (ЕСКД layout), and which coordinate it may move along
    _STACK = {"top": ("below", "Y"), "bottom": ("above", "Y"), "left": ("right_of", "X"), "right": ("left_of", "X")}

    def _restack(self, d: Any, coll: Any, views: list[str], nums: list[int], gap: float) -> None:
        """After a change of scale every view scales about its own origin, so the projection views drift off the
        main one (live). Put each back `gap` mm from the main view's box along its free coordinate (the projection
        link keeps the other)."""
        front = self._group_box(d, [nums[views.index("front")]])
        if front is None:
            return
        for v, n in zip(views, nums, strict=False):
            if v not in self._STACK:
                continue
            r = self._group_box(d, [n])
            if r is None:
                continue
            side, axis = self._STACK[v]
            delta = {"below": (front[1] - gap) - r[3], "above": (front[3] + gap) - r[1],
                     "right_of": (front[2] + gap) - r[0], "left_of": (front[0] - gap) - r[2]}[side]
            iv = cast(coll.ViewByNumber(n), "IView")
            if axis == "X":
                iv.X = iv.X + delta
            else:
                iv.Y = iv.Y + delta
            iv.Update()

    @keeps_user_doc
    def _group_box(self, d: Any, nums: list[int]) -> tuple[float, float, float, float] | None:
        cast(d, "IKompasDocument").Active = True
        k5 = self._k5()
        doc2d = k5.ActiveDocument2D()
        box = None
        for n in nums:
            rp = k5.GetParamStruct(15)
            if not doc2d.ksGetObjGabaritRect(doc2d.ksGetViewReference(n), rp):
                continue
            b, t = rp.GetpBot(), rp.GetpTop()
            r = (b.x, b.y, t.x, t.y)
            box = r if box is None else (min(box[0], r[0]), min(box[1], r[1]), max(box[2], r[2]), max(box[3], r[3]))
        return box

    REDUCTIONS = (1, 0.5, 0.4, 0.25, 0.2, 0.1, 0.05, 0.04, 0.025, 0.02, 0.01)

    ENLARGEMENTS = (2, 2.5, 4, 5, 10)         # ГОСТ 2.302 enlargement series

    @classmethod
    def _auto_scale(cls, box: tuple[float, float, float, float], field: tuple[float, float, float, float],
                    s0: float) -> float:
        """1:1 if the group with DIM_ROOM fits; else the largest reduction that fits; an enlargement when the group
        would still fit with a quarter of the room to spare (plan 09 П.29 / gap Е22: «twice that scale» left a part
        filling 8 % of the sheet at 1:1). Gaps do not scale - close enough for a coarse series."""
        gw, gh = box[2] - box[0], box[3] - box[1]
        fw, fh = field[2] - field[0] - 2 * cls.DIM_ROOM, field[3] - field[1] - 2 * cls.DIM_ROOM
        if gw <= 0 or gh <= 0 or fw <= 0 or fh <= 0:
            return s0
        k = s0 * min(fw / gw, fh / gh)                 # the largest scale that still fits
        if k >= 1:
            big = [s for s in cls.ENLARGEMENTS if 1.25 * s <= k]
            return float(big[-1]) if big else 1.0
        fit = [s for s in cls.REDUCTIONS if s <= k]
        return float(fit[0]) if fit else cls.REDUCTIONS[-1]

    @staticmethod
    def _scale_text(s: float) -> str:
        return f"{s:g}:1".replace(".", ",") if s >= 1 else f"1:{1 / s:g}".replace(".", ",")

    @keeps_user_doc
    def _revolved_hint(self, d: Any, views: list[str], made: list[dict[str, Any]]) -> str | None:
        """A shaft drawn in three views (plan 08, item 1.1): the side view is a circle (square box) and the front
        and top views are the same long rectangle -> a body of revolution with nothing off its axis; ГОСТ 2.305
        practice is the main view with the axis horizontal plus cross-sections. A flange (holes on a circle) has
        a front and top view of different shapes or a short body, and gets no hint. Advice only."""
        if not {"front", "top", "left"} <= set(views) or len(made) < len(views):
            return None
        try:
            k5 = self._k5()
            cast(d, "IKompasDocument").Active = True
            doc2d = k5.ActiveDocument2D()
            box = {}
            for v, m in zip(views, made, strict=False):
                rp = k5.GetParamStruct(15)
                if not doc2d.ksGetObjGabaritRect(doc2d.ksGetViewReference(m["number"]), rp):
                    return None
                b, t = rp.GetpBot(), rp.GetpTop()
                box[v] = (t.x - b.x, t.y - b.y)
            (fw, fh), (tw, th), (lw, lh) = box["front"], box["top"], box["left"]
            near = lambda a, b: abs(a - b) <= 0.03 * max(a, b, 1e-6)  # noqa: E731
            if near(lw, lh) and near(fw, tw) and near(fh, th) and fw >= 1.5 * fh:
                return ("this looks like a shaft (a body of revolution with nothing off its axis): ГОСТ 2.305 practice "
                        "is the main view with the axis horizontal plus cross-sections (drw_add_section kind="
                        "cross_section) for keyways and flats; the top and left views add nothing — ask the user")
            return None
        except Exception:  # noqa: BLE001
            return None

    def _k5(self) -> Any:
        """API5 KompasObject, early-bound, cached per attached KOMPAS (perf 6aae7e9 P3: no ROT lookup and no
        late-bound GetIDsOfNames round trips on every drawing call)."""
        app = self.app()
        c = self._k5_cache
        if c is None or c[0] is not app:
            import win32com.client
            raw = win32com.client.GetActiveObject("KOMPAS.Application.5")
            try:
                cls = MODS["api5"].KompasObject
                k5 = cls(raw._oleobj_.QueryInterface(cls.CLSID, pythoncom.IID_IDispatch))
            except Exception:  # noqa: BLE001
                k5 = raw
            c = self._k5_cache = (app, k5)
        return c[1]

    def _objects_in(self, doc2d: Any, k5: Any, v: Any, hit: Any) -> list[str]:
        """Plan 09 П.27 / gap Е10 (5 lessons): «view … sticks out» / «overlap» said nothing of WHAT — on the sheets
        it was the letter of a cutting line, a dimension number, a heading. The objects of view `v` whose box
        (ksGetObjGabaritRect of IDrawingObject.Reference, sheet mm) satisfies hit(box), named for a person. Only
        called when a layout finding is already there."""
        out: list[str] = []
        dc = cast(v, "IDrawingContainer")

        def box(o: Any) -> tuple[float, float, float, float] | None:
            rp = k5.GetParamStruct(15)
            if not doc2d.ksGetObjGabaritRect(int(cast(o, "IDrawingObject").Reference), rp):
                return None
            b, t = rp.GetpBot(), rp.GetpTop()
            return b.x, b.y, t.x, t.y
        try:
            for t, kind in ((9, "dimension"), (10, "dimension"), (13, "dimension"), (14, "dimension"),
                            (21, "position")):
                for o in dc.Objects(t) or ():
                    r = box(o)
                    if r is None or not hit(r):
                        continue
                    if kind == "dimension":
                        out.append(f"dimension {cast(o, 'IDimensionText').NominalValue:g}")
                    else:
                        out.append(f"position {clean(cast(o, 'IPositionLeader').Positions.Str)}")
            cls = cast(v, "ISymbols2DContainer").CutLines
            for k in range(cls.Count):
                cl = cls.CutLine(k)
                r = box(cl)
                if r is not None and hit(r):
                    out.append(f"cutting line {clean(cl.Text.Str)} (its arrows and letters)")
            # the view's own heading («А-А», «Б (2:1)»): s54 — IViewDesignation.DrawingText has a box; the heading of a
            # section was what lay on a dimension in lessons 03, 04, 06, 09, 11 (gap Е3)
            des = try_cast(v, "IViewDesignation")
            ht = des.DrawingText if des is not None else None
            if ht is not None:
                r = box(ht)
                if r is not None and hit(r):
                    out.append(f"heading «{clean(cast(v, 'IView').Name)}»")
        except pythoncom.com_error:
            pass
        return out[:8]

    def _layout_warnings(self, d: Any, view_numbers: list[int]) -> list[str]:
        return [i["message"] for i in self._layout_issues(d, view_numbers)]

    # ГОСТ 2.302 series (scale as a number, 1:2 -> 0.5); 1:3 and 3:1 are not in it
    STD_SCALES = (1, 0.5, 0.4, 0.25, 0.2, 0.1, 1 / 15, 0.05, 0.04, 0.025, 0.02, 1 / 75, 0.01, 0.005, 0.004,
                  0.0025, 0.002, 0.001, 2, 2.5, 4, 5, 10, 20, 40, 50, 100)

    MIN_VIEW_GAP = 10.0               # mm between two views' boxes (with dimensions): one row of dimensions (ux.md M4)

    TITLE_BLOCK = (185.0, 55.0)       # form 1 (ГОСТ Р 2.104-2023), right bottom corner inside the frame

    TT_RESERVE = 40.0         # mm above the title block kept for a TT nobody has written yet (as _free_fields)

    def _sheet_geometry(self, d: Any, with_tt: bool = False, reserve_tt: bool = False
                        ) -> tuple[float, float, list[tuple[str, str, tuple]]]:
        """Sheet width, height (mm, landscape as drawn) and the zones inside the frame that belong to the title block:
        [(finding code, what, (x1, y1, x2, y2))]; with_tt adds the estimated box of the technical requirements,
        reserve_tt (with it) a TT_RESERVE band above the title block while there is no TT yet — what is put there now
        would lie under the TT written later."""
        kd = cast(d, "IKompasDocument")
        ls = kd.LayoutSheets.Item(0)
        fmt = ls.Format
        w, h = float(fmt.FormatWidth), float(fmt.FormatHeight)
        if fmt.VerticalOrientation and w > h or not fmt.VerticalOrientation and h > w:
            w, h = h, w
        # s45: LayoutStyleNumber 1 = form 1 (185x55, graph 26 70x14 in the top left corner), 2 = form 2a
        # (subsequent sheets, 185x15) in GRAPHIC_2023.LYT and Graphic.lyt alike
        style = int(round(float(ls.LayoutStyleNumber or 1)))
        tw, th = self.TITLE_BLOCK if style != 2 else (185.0, 15.0)
        zones = [("VIEW_ON_TITLE_BLOCK", "the title block", (w - 5 - tw, 5.0, w - 5, 5 + th))]
        if style == 1:
            zones.append(("VIEW_ON_TITLE_BLOCK", "graph 26 of the title block", (20.0, h - 19, 90.0, h - 5)))
        if with_tt:
            td = cast(d, "IDrawingDocument").TechnicalDemand
            if td.IsCreated:
                # s45: no box of the text itself (BlocksGabarits is the zone it may occupy, its bottom where the
                # text starts). s278 (pass 66 F-B10, raster of A3 sheets): the text's top = that bottom + 1.47 × the
                # letters' height a line (7.36 mm at 5 mm: 1, 3, 7, 12 lines -> 6.7, 21.5, 51, 87.7 mm), a wrapped
                # line being lines of its own in IText; it was 20 + 10 mm a line from the title block — 24 mm too
                # high at 7 lines
                gx = list(td.BlocksGabarits or ()) or [w - 5 - 185, 5 + th + 15, w - 5, 0]
                txt = cast(td.Text, "IText")
                n = int(txt.Count or 0)
                hgt = 5.0
                try:
                    if n:
                        ln0 = cast(txt.TextLine(0), "ITextLine")
                        hgt = float(cast(ln0.TextItem(0), "ITextFont").Height) if int(ln0.Count) else hgt
                except pythoncom.com_error:
                    pass
                zones.append(("VIEW_ON_TECH_REQUIREMENTS", "the technical requirements (their lines' box)",
                              (gx[0], 5 + th, gx[2], max(float(gx[1]), 5 + th) + 1.48 * hgt * n + 1.0)))
            elif reserve_tt:
                zones.append(("VIEW_ON_TECH_REQUIREMENTS", "the place kept for the technical requirements",
                              (w - 5 - 185, 5 + th, w - 5, 5 + th + self.TT_RESERVE)))
        return w, h, zones

    # drawing objects that are not the view's geometry: leaders, signs, texts, dimensions (ksConstants.h
    # DrawingObjectTypeEnum). Their boxes (ksGetObjGabaritRect) are what must lie inside the frame (В.2/В.3)
    ANNOTATION_TYPES = {4: "text", 9: "dimension", 10: "dimension", 13: "dimension", 14: "dimension",
                        15: "dimension", 16: "roughness sign", 18: "view arrow", 20: "leader line",
                        21: "position", 22: "brand leader", 23: "marker leader", 24: "tolerance frame",
                        38: "dimension", 39: "dimension", 40: "dimension"}

    # what a call that places dimensions / position leaders creates (the receipt checks only these types)
    DIM_TYPES = (9, 10, 13, 14, 15, 16, 20, 38, 39, 40)
    POS_TYPES = (21,)

    def _annotation_refs(self, d: Any, view: int, counted: tuple[int, ...], full: tuple[int, ...] = ()
                         ) -> dict[int, set[int] | int]:
        """What a view had before a call that places annotations, so that its receipt checks only what the call made
        (perf 78eb17e P2: all objects in every receipt is quadratic). `full` types: the set of References (a replaced
        object keeps the count: positions); `counted` types: only the count — a call that only ADDS objects (dimensions)
        finds them after the old ones, and _annotation_issues checks that order on one Reference (perf 69e00db P3:
        reading every Reference cost +0.3 s per call at 61 objects)."""
        dc = cast(self._views(d).ViewByNumber(int(view)), "IDrawingContainer")
        out: dict[int, set[int] | int] = {t: len(dc.Objects(t) or ()) for t in counted}
        for t in full:
            out[t] = {int(cast(o, "IDrawingObject").Reference) for o in dc.Objects(t) or ()}
        return out

    @keeps_user_doc
    def _annotation_issues(self, d: Any, view_numbers: list[int] | None = None,
                           since: dict[int, set[int] | int] | None = None) -> list[dict[str, Any]]:
        """Plan 09 «Выноски за рамкой» В.2/В.3: every leader, sign, text and dimension of the given views (None = all
        views of the sheet, the system one with its free texts included) whose box leaves the frame (20 mm left,
        5 mm elsewhere) or lies on the title block. `since` (_annotation_refs before a call, one view): only the
        types in it, and only the objects the call made — those after the first n of a counted type (all of them
        when the order does not hold), those whose Reference the set lacks. Best effort: a failure reads as
        «nothing found»."""
        try:
            kd = cast(d, "IKompasDocument")
            w, h, zones = self._sheet_geometry(d)
            _, _, zones_tt = self._sheet_geometry(d, with_tt=True)     # positions must not lie on a TT that exists
            coll = self._views(d)
            kd.Active = True
            k5 = self._k5()
            doc2d = k5.ActiveDocument2D()
            views = ([coll.ViewByNumber(n) for n in view_numbers] if view_numbers is not None
                     else [coll.View(i) for i in range(coll.Count)])
            out: list[dict[str, Any]] = []
            rp = k5.GetParamStruct(15)                                  # one box for every object (perf 78eb17e P2)
            for v in views:
                iv = cast(v, "IView")
                dc = cast(v, "IDrawingContainer")
                vname = clean(iv.Name) or f"вид {iv.Number}"
                for t, kind in self.ANNOTATION_TYPES.items():
                    if since is not None and t not in since:
                        continue
                    objs = list(dc.Objects(t) or ())
                    prior = since[t] if since is not None else None
                    if isinstance(prior, int):       # counted: the new ones come last (one Reference proves it)
                        if len(objs) <= prior:
                            continue
                        try:
                            ordered = prior == 0 or (int(cast(objs[prior], "IDrawingObject").Reference)
                                                     > int(cast(objs[prior - 1], "IDrawingObject").Reference))
                        except pythoncom.com_error:
                            ordered = False
                        objs = objs[prior:] if ordered else objs
                        prior = None
                    for o in objs:
                        try:                     # one object that cannot be read must not silence the others
                            ref = int(cast(o, "IDrawingObject").Reference)
                            if prior is not None and ref in prior:
                                continue
                            if not doc2d.ksGetObjGabaritRect(ref, rp):
                                continue
                            b, tp = rp.GetpBot(), rp.GetpTop()
                            box = (b.x, b.y, tp.x, tp.y)
                            if not any(abs(c) > 1e-9 for c in box):     # a box KOMPAS did not compute (live: texts)
                                continue
                            why = box_problem(box, w, h, zones_tt if t == 21 else zones)
                            if why is None:
                                continue
                            label = kind
                            try:
                                if kind == "dimension":
                                    label = f"dimension {cast(o, 'IDimensionText').NominalValue:g}"
                                elif kind == "position":
                                    label = f"position {clean(cast(o, 'IPositionLeader').Positions.Str)}"
                            except pythoncom.com_error:
                                pass
                        except pythoncom.com_error:
                            continue
                        out.append({"code": "LEADER_OFF_SHEET", "view": int(iv.Number), "view_name": vname,
                                    "box_mm": [round(c, 1) for c in box],
                                    "message": f"{label} in «{vname}» {why}: move it (the leader's shelf or the "
                                               "dimension line) inside the frame or move/reduce the view"})
            return out
        except Exception:  # noqa: BLE001
            return []

    @keeps_user_doc
    def _layout_issues(self, d: Any, view_numbers: list[int]) -> list[dict[str, Any]]:
        """Sheet layout of the given views (API5 ksGetObjGabaritRect, the view with its annotations): off the
        frame (20/5 mm margins), on the title block (form 1, 185x55 in the right bottom corner of the first sheet;
        forms 2a and the extra columns — after spike 0.5 of plan 08), scale out of the ГОСТ 2.302 series.
        Best effort: a failure reads as «nothing found»."""
        try:
            kd = cast(d, "IKompasDocument")
            w, h, zones = self._sheet_geometry(d, with_tt=True)
            coll = self._views(d)
            kd.Active = True
            k5 = self._k5()
            doc2d = k5.ActiveDocument2D()
            out: list[dict[str, Any]] = []
            rects: dict[int, tuple[float, float, float, float, str]] = {}

            def rect_of(n: int) -> tuple[float, float, float, float] | None:
                rp = k5.GetParamStruct(15)                         # ko_RectParam
                if not doc2d.ksGetObjGabaritRect(doc2d.ksGetViewReference(n), rp):
                    return None
                b, t = rp.GetpBot(), rp.GetpTop()
                return b.x, b.y, t.x, t.y
            for n in view_numbers:
                iv = cast(coll.ViewByNumber(n), "IView")
                name = clean(iv.Name) or f"вид {n}"
                # Scale reads 0 on a view fetched right after drw_add_dimension (live): unknown, not wrong
                if iv.Scale > 0 and not any(abs(iv.Scale - s) <= 1e-6 * max(1, s) for s in self.STD_SCALES):
                    out.append({"code": "VIEW_SCALE_NONSTANDARD", "view": n, "view_name": name,
                                "message": f"view {n} «{name}» is drawn at {iv.Scale:g}, not a ГОСТ 2.302 scale "
                                           "(1:2, 1:2.5, 1:4, 1:5, 2:1, 2.5:1, 4:1, 5:1 …)"})
                r = rect_of(n)
                if r is None or max(abs(c) for c in r) < 1e-6:
                    # protocol 54 (A10): an EMPTY view has the box (0,0)-(0,0) — it «stuck out 20 mm left» while it
                    # stood in the middle of the sheet
                    continue
                rects[n] = (*r, name)
                bx, by, tx, ty = r
                box = f"({bx:.0f},{by:.0f})-({tx:.0f},{ty:.0f}) mm"
                if bx < 20 - 1e-6 or by < 5 - 1e-6 or tx > w - 5 + 1e-6 or ty > h - 5 + 1e-6:
                    by_mm = ", ".join(s for s, bad in ((f"{20 - bx:.0f} mm left", bx < 20 - 1e-6),
                                                       (f"{tx - (w - 5):.0f} mm right", tx > w - 5 + 1e-6),
                                                       (f"{5 - by:.0f} mm below", by < 5 - 1e-6),
                                                       (f"{ty - (h - 5):.0f} mm above", ty > h - 5 + 1e-6)) if bad)
                    culprits = self._objects_in(doc2d, k5, coll.ViewByNumber(n), lambda r: (
                        r[0] < 20 - 1e-6 or r[1] < 5 - 1e-6 or r[2] > w - 5 + 1e-6 or r[3] > h - 5 + 1e-6))
                    out.append({"code": "VIEW_OFF_SHEET", "view": n, "view_name": name, "objects": culprits,
                                "message": f"view {n} «{name}» {box} sticks out of the {w:.0f}x{h:.0f} sheet "
                                           f"frame ({by_mm}): "
                                           + (f"out of it — {', '.join(culprits)}; " if culprits else
                                              "the view itself or its heading; ")
                                           + "move it (x/y) or reduce the scale"})
                    continue
                for code, what, z in zones:
                    if bx < z[2] - 1e-6 and tx > z[0] + 1e-6 and by < z[3] - 1e-6 and ty > z[1] + 1e-6:
                        out.append({"code": code, "view": n, "view_name": name,
                                    "message": f"view {n} «{name}» {box} overlaps {what} "
                                               f"({z[0]:.0f},{z[1]:.0f})-({z[2]:.0f},{z[3]:.0f}): move it (x/y) or "
                                               "reduce the scale"})
                        break
            # views over each other (plan 08, 2.6): the given views against every view of the sheet
            if rects:
                for i in range(coll.Count):
                    ov = cast(coll.View(i), "IView")
                    if ov.ViewType == 0:
                        continue
                    num = ov.Number                       # once a view (perf 07ed37c P3)
                    if num not in rects:
                        r = rect_of(num)
                        if r is not None:
                            rects[num] = (*r, clean(ov.Name) or f"вид {num}")
                gaps = view_gap_findings(rects, set(view_numbers), self.MIN_VIEW_GAP)
                for g in gaps:
                    if g["code"] != "VIEW_OVERLAP":
                        continue
                    ra, rb = rects[g["view"]], rects[g["other"]]
                    zone = (max(ra[0], rb[0]), max(ra[1], rb[1]), min(ra[2], rb[2]), min(ra[3], rb[3]))

                    def inside(r: tuple[float, float, float, float], z=zone) -> bool:
                        return r[0] < z[2] and r[2] > z[0] and r[1] < z[3] and r[3] > z[1]
                    names = []
                    for vn in (g["view"], g["other"]):
                        names += [f"{x} of «{rects[vn][4]}»" for x in
                                  self._objects_in(doc2d, k5, coll.ViewByNumber(vn), inside)]
                    g["zone_mm"] = [round(c) for c in zone]
                    g["objects"] = names
                    g["message"] = (f"views «{ra[4]}» and «{rb[4]}» overlap in ({zone[0]:.0f},{zone[1]:.0f})-"
                                    f"({zone[2]:.0f},{zone[3]:.0f}) mm (boxes with their dimensions and headings): "
                                    + (f"there — {', '.join(names)}; " if names else
                                       "only the views' geometry or headings, check view_capture; ")
                                    + "move one (x/y) or reduce the scale")
                out += gaps
            return out
        except Exception:  # noqa: BLE001
            return []

    @keeps_user_doc
    def _view_box(self, d: Any, v: Any) -> tuple[float, float, float, float] | None:
        """Bounding box of a view in VIEW coordinates (model mm), from API5 ksGetObjGabaritRect (sheet mm)."""
        try:
            cast(d, "IKompasDocument").Active = True
            k5 = self._k5()
            doc2d = k5.ActiveDocument2D()
            rp = k5.GetParamStruct(15)                             # ko_RectParam
            if not doc2d.ksGetObjGabaritRect(doc2d.ksGetViewReference(v.Number), rp):
                return None
            b, t = rp.GetpBot(), rp.GetpTop()
            s = float(v.Scale) or 1.0
            return ((b.x - v.X) / s, (b.y - v.Y) / s, (t.x - v.X) / s, (t.y - v.Y) / s)
        except Exception:  # noqa: BLE001
            return None

    # ---------------------------------------------------------------- model changed -> drawing
    @staticmethod
    def _model_view(v: Any, iv: Any = None) -> Any:
        """The IAssociationView of a view that shows a model, else None. Not a view of a model: the sheet's own view
        (type 0) and a plain view (type 1) — one drawn by hand (drw_blank_view: an IAssociationView with no source
        file) or a destroyed one, whose SourceFileName stays as a stale label (s249; perf be908e5, 16093a8)."""
        if v is None:
            return None
        iv = iv if iv is not None else cast(v, "IView")
        t = int(iv.ViewType)
        if t in (0, 1):
            return None
        av = try_cast(v, "IAssociationView")
        return av if av is not None and _shows_model(t, av) else None

    def _typed_views(self, d: Any) -> list[tuple[int, int, Any]]:
        """(number, view type, IAssociationView) of every view but the sheet's own: the two casts of a view are made
        once here (perf 37c7421, 1cf36bf P3: _model_views cast each view four times)."""
        views = self._views(d)
        out = []
        for i in range(views.Count):
            av = try_cast(views.View(i), "IAssociationView")
            if av is not None:
                iv = cast(av, "IView")                    # one QI per view (perf 37c7421)
                t = int(iv.ViewType)
                if t != 0:
                    out.append((iv.Number, t, av))
        return out

    def _assoc_views(self, d: Any) -> list[tuple[int, Any]]:
        """(number, IAssociationView) of every view but the sheet's own — hand-drawn and destroyed ones too (their
        dimensions are read by drw_rebuild like the rest). The views of a model: _model_views."""
        return [(n, av) for n, _, av in self._typed_views(d)]

    def _model_views(self, d: Any) -> list[tuple[int, Any]]:
        """(number, IAssociationView) of the views that show a model (the rule of _model_view)."""
        return [(n, av) for n, t, av in self._typed_views(d) if _shows_model(t, av)]

    # ---------------------------------------------------------------- findings on the snapshot (plan 09 п. 1.6)
    MARK_STYLE = 9          # thick dashed (s67): not mistaken for the part's own lines on the raster
    MARK_PAD = 2.0          # sheet mm around the marked box

    def _finding_boxes(self, d: Any, findings: list[dict[str, Any]]) -> list[tuple[dict[str, Any], tuple]]:
        """Each finding that has a place on the sheet and its box (sheet mm): its own box_mm / zone_mm, the
        objects it names by ref(s) (ksGetObjGabaritRect), else its view. Findings of the whole sheet (no TT, no
        roughness) have no place and are left out."""
        kd = cast(d, "IKompasDocument")
        app = self.app()
        prev = app.ActiveDocument
        kd.Active = True
        try:
            return self._finding_boxes_in(kd, findings)
        finally:              # view_capture is a READ: the user's active document comes back (perf 03198e4)
            if prev is not None:
                try:
                    if int(cast(prev, "IKompasDocument").Reference) != int(kd.Reference):
                        prev.Active = True
                except pythoncom.com_error:
                    pass

    def _finding_boxes_in(self, kd: Any, findings: list[dict[str, Any]]) -> list[tuple[dict[str, Any], tuple]]:
        k5 = self._k5()
        doc2d = k5.ActiveDocument2D()

        def rect(ref: int) -> tuple[float, float, float, float] | None:
            rp = k5.GetParamStruct(15)                    # ko_RectParam
            try:
                if not doc2d.ksGetObjGabaritRect(int(ref), rp):
                    return None
            except pythoncom.com_error:
                return None
            b, t = rp.GetpBot(), rp.GetpTop()
            return b.x, b.y, t.x, t.y

        def union(rs: list[Any]) -> tuple | None:
            rs = [r for r in rs if r]
            if not rs:
                return None
            return (min(r[0] for r in rs), min(r[1] for r in rs), max(r[2] for r in rs), max(r[3] for r in rs))
        views: dict[int, Any] = {}
        out = []
        for f in findings:
            box = None
            if f.get("box_mm") and len(f["box_mm"]) == 4:
                box = tuple(float(c) for c in f["box_mm"])
            elif f.get("zone_mm"):
                box = tuple(float(c) for c in f["zone_mm"])
            elif f.get("refs") or f.get("ref"):
                box = union([rect(r) for r in (f.get("refs") or [f.get("ref")]) if r])
            if box is None and isinstance(f.get("view"), int):
                n = f["view"]
                if n not in views:
                    try:
                        views[n] = rect(doc2d.ksGetViewReference(n))
                    except pythoncom.com_error:
                        views[n] = None
                box = views[n]
            if box is not None:
                out.append((f, box))
        return out

    def _marks_left_over(self, dc: Any) -> int:
        """Marks a killed worker left in the system view (Undo was off, Ctrl+Z will not take them; perf 03198e4):
        a style-9 rectangle with a number text exactly MARK_PAD + 1 mm over its top left corner — the shape only the
        marks have. Deleted; the count."""
        n = 0
        try:
            dt, rc = dc.DrawingTexts, dc.Rectangles
            tx = [(t, float(t.X), float(t.Y)) for t in (cast(dt.Item(i), "IDrawingText") for i in range(dt.Count))
                  if clean(cast(t, "IText").Str).strip().isdigit()]
            for r in [cast(rc.Item(i), "IRectangle") for i in range(rc.Count)]:
                if int(r.Style) != self.MARK_STYLE:
                    continue
                x, top = float(r.X), float(r.Y) + float(r.Height)
                hit = next((t for t in tx if abs(t[1] - x) < 1e-6 and abs(t[2] - (top + 1.0)) < 1e-6), None)
                if hit is not None:
                    hit[0].Delete()
                    r.Delete()
                    tx.remove(hit)
                    n += 1
        except pythoncom.com_error:
            pass
        return n

    def _capture_marked(self, d: Any, size: int, findings: list[dict[str, Any]]) -> dict[str, Any]:
        """The snapshot with the findings drawn on it by KOMPAS (s67): a thick dashed box and its number in the
        system view, Undo off; the objects are deleted right after the raster and Changed is put back — the drawing
        is as it was. Read-only drawings and a failure to draw give the plain snapshot and `marks_error`."""
        placed = self._finding_boxes(d, findings)
        kd = cast(d, "IKompasDocument")
        was_changed = bool(kd.Changed)
        made: list[Any] = []
        marks = []
        d21 = cast(d, "IKompasDocument2D1")
        err = None
        d21.EnableUndo = False
        try:
            try:
                if kd.ReadOnly:
                    raise KompasMcpError(Code.VALIDATION, "the drawing is open read-only")
                dc = cast(self._views(d).ViewByNumber(0), "IDrawingContainer")
                self._marks_left_over(dc)
                for k, (f, (x1, y1, x2, y2)) in enumerate(placed, 1):
                    p = self.MARK_PAD
                    r = dc.Rectangles.Add()
                    made.append(r)
                    r.X, r.Y, r.Width, r.Height = x1 - p, y1 - p, (x2 - x1) + 2 * p, (y2 - y1) + 2 * p
                    r.Style = self.MARK_STYLE
                    t = dc.DrawingTexts.Add()
                    made.append(t)
                    t.X, t.Y = x1 - p, y2 + p + 1.0
                    cast(t, "IText").Str = str(k)
                    if not (r.Update() and t.Update()):
                        raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS did not draw a mark")
                    marks.append({"n": k, "code": f.get("code"), "severity": f.get("severity"),
                                  "box_mm": [round(c, 1) for c in (x1, y1, x2, y2)]})
            except (KompasMcpError, pythoncom.com_error) as e:
                err = str(e)[:200]
                marks = []
            res = self._capture(d, size)
        finally:
            for o in made:
                try:
                    o.Delete()
                except pythoncom.com_error:
                    pass
            d21.EnableUndo = True
            if not was_changed and kd.Changed:
                cast(d, "IKompasDocument1").SetChanged(False)
        res["marks"] = marks
        unplaced = len(findings) - len(placed)
        if unplaced:
            res["not_marked"] = unplaced
        if err:
            res["marks_error"] = err
        return res
