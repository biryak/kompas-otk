"""Drawings: the views - a blank view, associative views of a model (standard, alone, a flat pattern, with tangent
edges), the edit of a view (scale, turn, caption, hidden and tangent lines, destroying it into plain geometry) and
the activation of a drawing's window around an API5 edit."""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from ..errors import Code, KompasMcpError
from .com_base import (
    DOCS_3D,
    cast,
    clean,
    flag,
    keeps_doc_front,
    keeps_user_doc,
    pythoncom,
    same_file,
    try_cast,
)
from .com_drawing import (
    ALONE_PROJECTIONS,
    MAIN_PROJECTIONS,
    STANDARD_BITS,
    VIEW_TYPES,
)

ksViewStandard = 3          # IView.ViewType of a standard projection view (s266)


class DrawingViewOps:
    """Mixin for ComBackend: making and editing the views of a drawing. Sections: DrawingSectionOps."""

    @keeps_doc_front
    def drw_blank_view(self, doc: str, x: float | None = None, y: float | None = None, scale: float = 1.0,
                       name: str = "") -> dict[str, Any]:
        """A view WITHOUT a model (hand drafting, block 2D / lessons 10–12: «Новый вид»): IViews.Add(vt_Normal = 1),
        place and scale as given; draw into it with drw_draw(view=N) (sheet mm, divided by the scale about the view's
        origin). Recipe 1 of the lesson 10/12/13 pass."""
        d, kd = self._drawing(doc)
        if kd.ReadOnly:
            raise KompasMcpError(Code.VALIDATION, "the document is open read-only")
        self._guard_modal()
        self._guard_user_busy(d)
        if not (isinstance(scale, (int, float)) and 0 < float(scale) <= 1000):
            raise KompasMcpError(Code.VALIDATION, "scale: a number (0.5 = 1:2, 2 = 2:1)")
        w, h, _ = self._sheet_geometry(d)
        coll = self._views(d)
        with self._undo_2d(d):
            v = coll.Add(1)
            if v is None:
                raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS did not add a view", details=self._kerr())
            iv = cast(v, "IView")
            iv.X = float(x) if x is not None else w / 2
            iv.Y = float(y) if y is not None else h / 2
            iv.Scale = float(scale)
            if name:
                iv.Name = name
            if not iv.Update():
                raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS rejected the view", details=self._kerr())
        return {"backend": "com", "doc": doc, "view": int(iv.Number), "name": clean(iv.Name), "x": iv.X, "y": iv.Y,
                "scale": iv.Scale, "note": "draw into it: drw_draw(view=N, objects=[…]) — sheet mm"}

    @keeps_doc_front
    def drw_create_views(self, doc: str, model_path: str, views: list[str], scale: float | str = 1.0,
                         x: float | None = None, y: float | None = None, gap: float = 25.0,
                         centerlines: bool = True, main: str = "front", alone: bool = False,
                         tangent_edges: bool = False, hidden_lines: bool = False) -> dict[str, Any]:
        """x/y None: the group of views is centred in the free field of the sheet (plan 08, item 2.4; s47: moving
        the main view drags its projection views). scale «auto»: 1:1 if the group with room for dimensions fits,
        else the nearest smaller ГОСТ 2.302 scale; an enlargement only for a part tiny on the sheet."""
        d, kd = self._drawing(doc)
        if kd.ReadOnly:
            raise KompasMcpError(Code.VALIDATION, "the document is open read-only")
        self._guard_modal()
        self._guard_user_busy(d)
        if not os.path.isfile(model_path):
            raise KompasMcpError(Code.NOT_FOUND, f"{model_path} does not exist (the model must be saved)")
        # Т.6 (lesson 6): views of a model open with unsaved changes — KOMPAS asked «Сохранить изменения в
        # документе …?» inside the call and it hung until a human answered; the views show the saved file anyway
        for m in self._iter_docs():
            if m.DocumentType in DOCS_3D and m.Changed and \
                    os.path.normcase(m.PathName or "") == os.path.normcase(model_path):
                raise KompasMcpError(Code.CONFIRMATION_REQUIRED, f"{os.path.basename(model_path)} is open with "
                                     "unsaved changes: the views would show the saved file",
                                     hint="ask the user, then doc_save the model and call again")
        if "flat" in views and not alone:
            raise KompasMcpError(Code.VALIDATION, "flat (the flat pattern) is a view of its own: alone=true")
        bad = [v for v in views if v not in (ALONE_PROJECTIONS if alone else VIEW_TYPES) and v != "flat"]
        if alone and (bad or not views):
            raise KompasMcpError(Code.VALIDATION, f"views (alone): any of {', '.join(ALONE_PROJECTIONS)}")
        if not alone and (bad or "front" not in views):
            raise KompasMcpError(Code.VALIDATION, "views: front (= the main view, required) + top/left/right/"
                                 "bottom/rear/iso around it", hint="a main view of another side: main='bottom' …")
        if main not in MAIN_PROJECTIONS:
            raise KompasMcpError(Code.VALIDATION, f"main: one of {', '.join(MAIN_PROJECTIONS)}")
        if alone and main != "front" and any(v != "flat" for v in views):
            # protocol 37 / false success: views=[front], main=top, alone drew «Спереди» and said ok — in alone mode
            # `main` is the side of the flat pattern only; every other view is named by its own side
            raise KompasMcpError(Code.VALIDATION, f"main={main!r} applies to the flat pattern only (alone=true): a "
                                 "view of another side is named in views", hint=f"views=[{main!r}], alone=true")
        auto_scale = scale == "auto"
        if not auto_scale and not (isinstance(scale, (int, float)) and 0 < float(scale) <= 1000):
            raise KompasMcpError(Code.VALIDATION, "scale: a number (0.5 = 1:2, 2 = 2:1) or 'auto'")
        place = x is None or y is None
        coll = self._views(d)
        n0 = coll.Count
        layout: dict[str, Any] = {}
        with self._undo_2d(d):
            s0 = 1.0 if auto_scale else float(scale)
            x0, y0 = (80.0, 180.0) if place else (float(x), float(y))
            # s214 (protocol 54, lesson 11 step 14): KOMPAS draws hidden lines only in a view MADE with them —
            # HiddenLinesVisible written later reads back True and draws nothing (4 objects, 10 when made so)
            if alone:
                nums = self._add_alone_views(d, coll, model_path, views, x0, y0, s0, gap, main, tangent_edges,
                                             hidden_lines)
            elif tangent_edges or hidden_lines:
                nums = self._add_views_tangent(d, coll, n0, model_path, views, x0, y0, s0, gap, MAIN_PROJECTIONS[main],
                                               tangent_edges, hidden_lines)
            else:
                nums = self._add_views(coll, n0, model_path, views, x0, y0, s0, gap, MAIN_PROJECTIONS[main])
            if auto_scale or place:
                box = self._group_box(d, nums)
                fields = self._free_fields(d)
                field = max(fields, key=lambda f: self._fit(box, f)) if box else fields[0]
                if auto_scale and box:
                    s1 = self._auto_scale(box, field, s0)
                    if abs(s1 - s0) > 1e-9:
                        # rescale in place: deleting and re-adding the views left KOMPAS asking «Изменена модель …
                        # Перестроить чертеж?» when the drawing was activated again (live)
                        for n in nums:
                            iv = cast(coll.ViewByNumber(n), "IView")
                            iv.Scale = s1
                            iv.Update()
                        if alone:
                            self._row(d, coll, nums, x0, gap)
                        else:
                            self._restack(d, coll, views, nums, gap)
                        box = self._group_box(d, nums)
                    layout["scale_chosen"] = self._scale_text(s1)
                if place and box:
                    fx = (field[0] + field[2]) / 2 - (box[0] + box[2]) / 2
                    fy = (field[1] + field[3]) / 2 - (box[1] + box[3]) / 2
                    for n in nums if alone else nums[:1]:       # the main view drags its projection views
                        iv = cast(coll.ViewByNumber(n), "IView")
                        iv.X, iv.Y = iv.X + fx, iv.Y + fy
                        iv.Update()
                    box = self._group_box(d, nums)
                if box:
                    fw, fh = field[2] - field[0], field[3] - field[1]
                    layout.update({"field_mm": [round(v) for v in field],
                                   "views_box_mm": [round(v) for v in box],
                                   "fill": round((box[2] - box[0]) * (box[3] - box[1]) / (fw * fh), 2)})
            made = []
            for n in nums:
                v = coll.ViewByNumber(n)
                av = try_cast(v, "IAssociationView")
                if av is not None and not same_file(clean(av.SourceFileName), model_path):
                    # protocol 39 / false success: the views came from another file of the same name that KOMPAS
                    # still knew (a different part, its stamp and mass), ok
                    got = clean(av.SourceFileName)
                    self._drop_new_views(coll, set(self._view_numbers(coll)) - set(nums))
                    raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS made the views from another file than asked: "
                                         f"{got} instead of {model_path}", hint="a file of the same name is known "
                                         "to KOMPAS from earlier work: restart KOMPAS (scripts/restart_kompas.py) "
                                         "or give the model a unique name; the views were removed",
                                         details={"asked": model_path, "got": got})
                if av is not None and centerlines:
                    av.CenterLinesVisible = True
                    av.Update()
                iv = cast(v, "IView")
                made.append({"number": iv.Number, "name": clean(iv.Name), "x": iv.X, "y": iv.Y,
                             "scale": iv.Scale, "objects": iv.ObjectCount})
        if any(m["objects"] == 0 for m in made):
            # two full runs under load (27.11.2026) read ObjectCount 0 right after the views were made: KOMPAS
            # draws them a moment later — read again for up to 5 s before calling a view empty
            import time
            end = time.monotonic() + 5.0
            while time.monotonic() < end and any(m["objects"] == 0 for m in made):
                time.sleep(0.5)  # perf-ok: the views are drawn by KOMPAS a moment after they are made
                for m in made:
                    m["objects"] = int(cast(coll.ViewByNumber(int(m["number"])), "IView").ObjectCount)
        if any(m["objects"] == 0 for m in made):
            raise KompasMcpError(Code.VERIFY_FAILED, "a view came out empty", details={"views": made})
        res = {"backend": "com", "doc": doc, "views": made,
               "note": "check the layout with view_capture; the stamp mass/scale come from the model/views"}
        if layout:
            res["layout"] = layout
        warn = self._layout_warnings(d, [m["number"] for m in made])
        if tangent_edges:
            # read at the end, after the scale, the placement and the centre lines were applied (s169: KOMPAS drops
            # what it does not take silently)
            flags = self._tangent_flags(d, [int(m["number"]) for m in made])
            for m in made:
                m["tangent_edges"] = flags[int(m["number"])]
            off = [m["number"] for m in made if not m["tangent_edges"]]
            if off:
                warn.append(f"«Линии переходов» are NOT on in view(s) {off}: KOMPAS did not keep the flag")
        try:                       # live recheck Л3 (lesson 8): the views always show the base embodiment, silently
            for m in self._iter_docs():
                if m.DocumentType in DOCS_3D and os.path.normcase(m.PathName or "") == os.path.normcase(model_path):
                    em = try_cast(cast(m, "IKompasDocument3D").TopPart, "IEmbodimentsManager")
                    if em is not None and em.EmbodimentCount > 1:
                        warn.append(f"the model has {em.EmbodimentCount} embodiments: these views show the base "
                                    "one (the view's embodiment is not settable through the API)")
        except pythoncom.com_error:
            pass
        if layout.get("fill", 0) > 0.85:
            warn.append(f"the views fill {layout['fill']:.0%} of the free field: little room for dimensions and "
                        "sections - suggest a larger format or a smaller scale to the user")
        if alone and "flat" in views:
            fb = self._flat_box(d, made[views.index("flat")]["number"])
            if fb and min(fb[2] - fb[0], fb[3] - fb[1]) < 6:
                warn.append("the flat pattern came out a thin strip: the blank is seen edge-on — main = the side "
                            "the blank faces")
        hint = self._revolved_hint(d, views, made)
        if hint:
            warn.append(hint)
        if warn:
            res["warnings"] = warn
        return res

    @keeps_user_doc
    def _add_alone_views(self, d: Any, coll: Any, model_path: str, views: list[str], x: float, y: float,
                         scale: float, gap: float, main: str = "front", tangent: bool = False,
                         hidden: bool = False) -> list[int]:
        """Views on their own, without a projection link (s57: API5 ksCreateSheetArbitraryView; Init() of the
        ksAssociationViewParam clears projBodies and the line styles, and the view comes out empty, so they are set),
        then laid out in a row from x."""
        cast(d, "IKompasDocument").Active = True
        k5 = self._k5()
        doc2d = k5.ActiveDocument2D()
        nums: list[int] = []
        first = set(self._view_numbers(coll))
        try:
            self._alone_each(coll, doc2d, k5, model_path, views, x, y, scale, main, nums, tangent, hidden)
        except BaseException:
            # perf 486a497: a refused flat pattern (or any view) after others were made leaves none of them
            self._drop_new_views(coll, first)
            raise
        self._row(d, coll, nums, x, gap)
        return nums

    def _alone_each(self, coll: Any, doc2d: Any, k5: Any, model_path: str, views: list[str], x: float, y: float,
                    scale: float, main: str, nums: list[int], tangent: bool = False, hidden: bool = False) -> None:
        for v in views:
            before = set(self._view_numbers(coll))
            avp = k5.GetParamStruct(122)                       # ko_AssociationViewParam
            avp.Init()
            avp.fileName = model_path
            proj = ALONE_PROJECTIONS[main if v == "flat" else v]
            avp.projectionName = proj
            avp.projectionLink = False
            avp.projBodies = avp.projThreads = True
            avp.visibleLinesStyle, avp.hiddenLinesStyle, avp.tangentEdgesStyle = 1, 4, 2
            avp.tangentEdgesShow = tangent                     # «Линии переходов — Показывать» (s169)
            avp.hiddenLinesShow = hidden                       # s214: only at creation
            vp = avp.GetViewParam()
            vp.Init()
            vp.x, vp.y, vp.scale_ = float(x), float(y), float(scale)
            if not doc2d.ksCreateSheetArbitraryView(avp, 0):
                raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS did not create the view {v}",
                                     details={"kompas": k5.ksStrResult()})
            new = [n for n in self._view_numbers(coll) if n not in before]
            if len(new) != 1:
                raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS did not create the view {v}")
            got = clean(cast(coll.ViewByNumber(new[0]), "IAssociationView").ProjectionName)
            if got != proj:                                    # an unknown name silently gives «Спереди»
                raise KompasMcpError(Code.VERIFY_FAILED, f"the view {v} came out {got!r}")
            # vp.Init() cleared the name: KOMPAS headed the view «(1:2)»; like the standard views — named by the side,
            # no heading (ЕСКД: a view other than the main one gets its letter from drw_add_section look / the user)
            iv = cast(coll.ViewByNumber(new[0]), "IView")
            if v == "flat":
                self._flat_view(coll.ViewByNumber(new[0]))
                nums.append(new[0])
                continue
            iv.Name = ALONE_PROJECTIONS[v].lstrip("#")
            try:
                des = cast(iv, "IViewDesignation")
                des.ShowName = des.ShowScale = False
            except pythoncom.com_error:
                pass
            nums.append(new[0])                              # one Update per view: in _row (perf 341e5f9 P3)

    def _flat_view(self, v: Any) -> None:
        """Plan 09 Л.7, s84: the flat pattern of a sheet part — IAssociationView.Unfold + bend lines, then Rebuild
        (Update alone keeps the bent outline). KOMPAS unfolds the view only when the MODEL has its unfold
        parameters (the fixed face): without them Unfold reads back False — the server does not add them to the
        user's model."""
        av = cast(v, "IAssociationView")
        av.Unfold = True
        av.BendLinesVisible = True
        av.Update()
        if not av.Unfold:
            raise KompasMcpError(Code.VALIDATION, "the model has no unfold parameters: KOMPAS draws no flat pattern",
                                 hint="part_sheet_metal(kind=unfold, face=…) then (kind=unfold, unfold=false) set "
                                      "the fixed face; doc_save the model, then the flat view")
        av.Rebuild()
        iv = cast(v, "IView")
        iv.Name = "Развертка"                       # ГОСТ 2.109: the flat pattern is headed «Развертка»
        try:
            des = cast(iv, "IViewDesignation")
            des.ShowName, des.ShowScale = True, False
        except pythoncom.com_error:
            pass
        iv.Update()

    def _flat_box(self, d: Any, n: int) -> Any:
        """The box of a flat pattern view's geometry: the «развернуто» sign and the heading hidden for the reading
        (protocol 52, ЮЗГУ: the sign above a blank seen edge-on made the box 17.8 mm tall and the thin-strip
        warning never came), then put back."""
        iv = cast(self._views(d).ViewByNumber(n), "IView")
        des = try_cast(iv, "IViewDesignation")
        if des is None:
            return self._group_box(d, [n])
        was = (des.ShowName, des.ShowUnfold)
        des.ShowName = des.ShowUnfold = False
        iv.Update()
        try:
            return self._group_box(d, [n])
        finally:
            des.ShowName, des.ShowUnfold = was
            iv.Update()

    def _row(self, d: Any, coll: Any, nums: list[int], x: float, gap: float) -> None:
        """Views on their own side by side: the first one's ORIGIN at x (protocol 60, lesson 8, A50: x=70 put its
        left edge at 70 and the origin at 100 — x is the view's point as in a human's «точка привязки»), the next
        ones to its right, `gap` between their outlines; the one Update of each view also applies its name and
        heading set before."""
        cursor: float | None = None
        for n in nums:
            box = self._group_box(d, [n])
            iv = cast(coll.ViewByNumber(n), "IView")
            if cursor is None:
                dx = float(x) - float(iv.X)
                iv.X = float(x)
                cursor = box[2] + dx + gap if box else float(x) + gap
            elif box:
                iv.X = iv.X + cursor - box[0]
                cursor += box[2] - box[0] + gap
            iv.Update()

    @staticmethod
    def _view_numbers(coll: Any) -> list[int]:
        """The numbers of the views in collection order. A new view is the one whose number was not there before:
        the collection is not in creation order once a view was made current (live: a section after a circle of
        centres took the system view as «the last one», scale 1)."""
        return [cast(coll.View(i), "IView").Number for i in range(coll.Count)]

    @classmethod
    def _drop_new_views(cls, coll: Any, before: set[int]) -> None:
        for n in cls._view_numbers(coll):
            if n not in before:
                try:
                    cast(coll.ViewByNumber(n), "IView").Delete()
                except pythoncom.com_error:
                    pass

    def _add_views_tangent(self, d: Any, coll: Any, n0: int, model_path: str, views: list[str], x: float, y: float,
                           scale: float, gap: float, main: str, tangent: bool = True,
                           hidden: bool = False) -> list[int]:
        """The standard views with «Линии переходов» on EVERY view (s169b-d): KOMPAS takes the flag of a
        projection-linked or iso view only at creation, so the set is made by API5 ksCreateSheetStandartViews (the
        same layout and names as AddStandartViews, the bits are relative to the main view)."""
        before = set(self._view_numbers(coll))
        with self._activated(d):
            k5 = self._k5()
            doc2d = k5.ActiveDocument2D()
            avp = k5.GetParamStruct(122)                   # ko_AssociationViewParam
            avp.Init()
            avp.fileName = model_path
            avp.projectionName = main
            avp.projectionLink = True
            avp.projBodies = avp.projThreads = True
            avp.visibleLinesStyle, avp.hiddenLinesStyle, avp.tangentEdgesStyle = 1, 4, 2
            avp.tangentEdgesShow = bool(tangent)
            avp.hiddenLinesShow = bool(hidden)
            vp = avp.GetViewParam()
            vp.Init()
            vp.x, vp.y, vp.scale_ = float(x), float(y), float(scale)
            bits = sum(STANDARD_BITS[v] for v in set(views))
            if not doc2d.ksCreateSheetStandartViews(avp, bits, float(gap), float(gap)):
                self._drop_new_views(coll, before)
                raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS did not create the views",
                                     details={"kompas": k5.ksStrResult()})
        new = [n for n in self._view_numbers(coll) if n not in before]
        new.sort()          # KOMPAS numbers a set in the order of the bits (main first), like AddStandartViews does
        if len(new) != len(set(views)) or coll.Count < n0 + len(new):
            self._drop_new_views(coll, before)
            raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS made {len(new)} views, {len(set(views))} asked")
        got = clean(cast(coll.ViewByNumber(new[0]), "IAssociationView").ProjectionName)
        if got != main:
            self._drop_new_views(coll, before)
            raise KompasMcpError(Code.VERIFY_FAILED, f"the main view came out {got!r}, not {main!r}")
        return new

    def _tangent_flags(self, d: Any, numbers: list[int]) -> dict[int, bool | None]:
        """«Линии переходов — Показывать» of the views, API5 ksAssociationViewParam.tangentEdgesShow (API7 has no
        such property, s169); None = KOMPAS gave no parameters of the view."""
        out: dict[int, bool | None] = {}
        with self._activated(d):
            k5 = self._k5()
            doc2d = k5.ActiveDocument2D()
            for n in numbers:
                avp = k5.GetParamStruct(122)
                avp.Init()
                got = doc2d.ksGetObjParam(doc2d.ksGetViewReference(int(n)), avp, 0)
                out[n] = bool(avp.tangentEdgesShow) if got else None
        return out

    @classmethod
    def _add_views(cls, coll: Any, n0: int, model_path: str, views: list[str], x: float, y: float, scale: float,
                   gap: float, main: str = "#Спереди", before: set[int] | None = None) -> list[int]:
        before = set(cls._view_numbers(coll)) if before is None else before
        ok = coll.AddStandartViews(model_path, main, [VIEW_TYPES[v] for v in views], float(x), float(y),
                                   float(scale), float(gap), float(gap))
        if not ok or coll.Count < n0 + len(views):
            raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS did not create the views")
        nums = [n for n in cls._view_numbers(coll) if n not in before]
        got = clean(cast(coll.ViewByNumber(nums[0]), "IAssociationView").ProjectionName)
        if got != main:
            raise KompasMcpError(Code.VERIFY_FAILED, f"the main view came out {got!r}, not {main!r}")
        return nums

    @keeps_doc_front
    def drw_view_edit(self, doc: str, view: int, scale: float | None = None, x: float | None = None,
                      y: float | None = None, angle: float | None = None, name: str | None = None,
                      breaks: list[list[float]] | None = None, delete: list[int] | None = None,
                      delete_view: bool = False, hidden_lines: bool | None = None,
                      projection_link: bool | None = None, edit: list[dict[str, Any]] | None = None,
                      tangent_edges: bool | None = None, parametric: bool | None = None,
                      caption: bool | None = None, rotated_sign: bool | None = None,
                      destroy: bool = False) -> dict[str, Any]:
        """Scale / position / rotation / name of a view (s30): one Ctrl+Z; associative dimensions keep their
        model values (they are drawn in view coordinates)."""
        d, ref0 = self._resolve(doc)
        kd = cast(d, "IKompasDocument")
        if kd.DocumentType != 2:                # a fragment takes the geometry edits too (no title block needed)
            d, kd = self._drawing(doc)
        if kd.ReadOnly:
            raise KompasMcpError(Code.VALIDATION, "the document is open read-only")
        self._guard_modal()
        self._guard_user_busy(d)
        # ProjectionLink first: a view taken out of the link can then be moved and rotated freely (s-p25)
        want = {k: v for k, v in (("ProjectionLink", projection_link), ("HiddenLinesVisible", hidden_lines),
                                  ("Scale", scale), ("X", x), ("Y", y), ("Angle", angle), ("Name", name))
                if v is not None}
        if destroy:
            if (want or edit or breaks is not None or delete or delete_view or tangent_edges is not None
                    or parametric is not None or caption is not None or rotated_sign is not None):
                raise KompasMcpError(Code.VALIDATION, "destroy goes alone")
            return self._destroy_view(doc, d, int(view))
        if caption is not None or rotated_sign is not None:
            if (want or edit or breaks is not None or delete or delete_view or tangent_edges is not None
                    or parametric is not None or (caption is not None and rotated_sign is not None)):
                raise KompasMcpError(Code.VALIDATION, "caption and rotated_sign go alone, each by itself")
            if rotated_sign is not None:
                return self._view_caption(doc, d, int(view), bool(rotated_sign), turn=True)
            return self._view_caption(doc, d, int(view), bool(caption))
        if tangent_edges is not None or parametric is not None:
            if want or edit or breaks is not None or delete or delete_view or (
                    tangent_edges is not None and parametric is not None):
                raise KompasMcpError(Code.VALIDATION, "tangent_edges and parametric go alone, each by itself")
            if parametric is not None:
                if int(view) != 0:
                    raise KompasMcpError(Code.VALIDATION, "parametric is the switch of the whole sheet: view=0")
                return self._parametric_mode(doc, d, bool(parametric))
            return self._tangent_edges_set(doc, d, int(view), bool(tangent_edges))
        if edit:
            if want or breaks is not None or delete or delete_view:
                raise KompasMcpError(Code.VALIDATION, "edit goes alone, without the view's own changes or delete")
            return self._drw_edit(doc, d, int(view), list(edit))
        if delete or delete_view:
            if want or breaks is not None:
                raise KompasMcpError(Code.VALIDATION, "delete / delete_view go alone, without scale, x, y, angle, "
                                     "name or breaks")
            return self._drw_delete(doc, d, int(view), list(delete or []), delete_view)
        if breaks is not None:
            return self._view_breaks(doc, d, int(view), breaks)
        if not want:
            raise KompasMcpError(Code.VALIDATION, "nothing to change: give scale, x, y, angle, name, hidden_lines, "
                                 "projection_link, tangent_edges, parametric, breaks or delete")
        return self._view_set_params(scale, d, view, want, doc)

    def _view_set_params(self, scale: float | None, d: Any, view: int, want: Any, doc: str) -> dict[str, Any]:
        """drw_view_edit for scale, x, y, angle, name, hidden_lines, projection_link: written in one undo step, read
        back, and put back as it was when KOMPAS took only a part (all or nothing)."""
        if scale is not None and not 0 < scale <= 1000:
            raise KompasMcpError(Code.VALIDATION, "scale must be > 0 (e.g. 0.5 for 1:2, 2 for 2:1)")
        coll = self._views(d)
        v = coll.ViewByNumber(int(view))
        if v is None:
            raise KompasMcpError(Code.NOT_FOUND, f"view {view} not found", hint="inspect_model lists the views")
        iv = cast(v, "IView")
        if iv.ViewType == 0:
            raise KompasMcpError(Code.VALIDATION, "the system view (0) cannot be moved or scaled")
        assoc = {"ProjectionLink", "HiddenLinesVisible"}
        if assoc & set(want) and try_cast(v, "IAssociationView") is None:
            raise KompasMcpError(Code.VALIDATION, f"view {view} is not an associative view: hidden_lines and "
                                 "projection_link are for views of a model")

        def read(n: int) -> dict[str, Any]:
            w0 = coll.ViewByNumber(n)
            w = cast(w0, "IView")
            r = {"scale": w.Scale, "x": w.X, "y": w.Y, "angle_deg": w.Angle, "name": clean(w.Name),
                 "objects": int(w.ObjectCount)}
            a = try_cast(w0, "IAssociationView") if assoc & set(want) else None
            if a is not None:
                r.update(projection_link=bool(a.ProjectionLink), hidden_lines=bool(a.HiddenLinesVisible))
            return r

        def put(n: int, k: str, val: Any) -> None:
            w0 = coll.ViewByNumber(n)
            tgt = cast(w0, "IAssociationView") if k in assoc else cast(w0, "IView")
            setattr(tgt, k, str(val) if k == "Name" else flag({k: val}, k) if k in assoc else float(val))

        def same(f: str, a: Any, b: Any) -> bool:
            return a == b if f in ("name", "projection_link", "hidden_lines") else abs(float(a) - float(b)) <= 1e-6

        def places() -> dict[int, tuple[float, float]]:
            out_ = {}
            for i in range(coll.Count):
                w = cast(coll.View(i), "IView")
                if w.ViewType != 0:
                    out_[int(w.Number)] = (round(w.X, 6), round(w.Y, 6))
            return out_
        keys = {"Scale": "scale", "X": "x", "Y": "y", "Angle": "angle_deg", "Name": "name",
                "ProjectionLink": "projection_link", "HiddenLinesVisible": "hidden_lines"}

        def wrong_of(now: dict[str, Any]) -> dict[str, Any]:
            return {keys[k]: (val, now[keys[k]]) for k, val in want.items() if not same(keys[k], now[keys[k]], val)}
        before = read(int(view))
        where_before = places()

        def heading() -> tuple[bool, bool, bool] | None:
            des = try_cast(coll.ViewByNumber(int(view)), "IViewDesignation")
            return None if des is None else (bool(des.ShowName), bool(des.ShowScale), bool(des.ShowAngle))
        head0 = heading() if assoc & set(want) else None
        refused = False
        with self._undo_2d(d):
            for k, val in want.items():
                put(int(view), k, val)
            refused = not cast(coll.ViewByNumber(int(view)), "IView").Update()
        after = read(int(view))
        if refused and wrong_of(after):
            kerr = self._kerr()
            raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS rejected the view parameters",
                                 details=None if "успешн" in str(kerr).lower() else kerr)
        # protocol 55 (lesson 31, B27 / B28): Update said False on a section view, the answer was KOMPAS_ERROR
        # «Успешное завершение» — and the view HAD changed (58 objects of 71): the read-back decides
        if head0 is not None and heading() != head0:
            # protocol 38 / side effect: the API5 rewrite of the view's parameters turned its «(1:2)» caption on
            des = cast(coll.ViewByNumber(int(view)), "IViewDesignation")
            with self._undo_2d(d):
                des.ShowName, des.ShowScale, des.ShowAngle = head0
                cast(coll.ViewByNumber(int(view)), "IView").Update()
        angle_kept = None
        turned = abs(float(after["angle_deg"]) - float(before["angle_deg"])) > 1e-6
        if "Angle" not in want and turned:
            # live recheck Л2 (lessons 8, 11): writing the name or the scale made KOMPAS rebuild the view's
            # designation and drop its rotation (180° -> 0.05°) — the angle is put back
            with self._undo_2d(d):
                put(int(view), "Angle", before["angle_deg"])
                cast(coll.ViewByNumber(int(view)), "IView").Update()
            angle_kept = (before["angle_deg"], after["angle_deg"])
            after = read(int(view))
        wrong = wrong_of(after)
        if wrong:
            # Plan 09 П.5 / gap А12: KOMPAS took a part (y but not x of a view in projection link, the name but
            # not the angle) and the answer was an error with changed=unknown. Put the view back as it was, so the
            # call is all-or-nothing, and say what KOMPAS refused and what it would have taken.
            taken = {keys[k]: val for k, val in want.items() if keys[k] not in wrong}
            with self._undo_2d(d):
                for k in reversed(list(want)):
                    put(int(view), k, before[keys[k]])
                cast(coll.ViewByNumber(int(view)), "IView").Update()
            now = read(int(view))
            restored = all(same(f, now[f], before[f]) for f in before)
            moved_back = places() == where_before
            raise KompasMcpError(
                Code.VERIFY_FAILED,
                f"view {view}: KOMPAS did not take {sorted(wrong)}"
                + (f" (it would have taken {sorted(taken)})" if taken else "")
                + ("; the view was put back as it was" if restored and moved_back else
                   "; the view could NOT be put back fully — compare 'before' and 'now'"),
                hint=("a view in projection link moves only along the link (a view under the front view: y only, "
                      "beside it: x only) and is not rotated on its own; move the base view instead, or give "
                      "projection_link=false with the move"
                      if {"x", "y", "angle_deg"} & set(wrong) else "inspect_model lists the views"),
                details={"wanted_vs_read": wrong, "would_take": taken, "before": before, "now": now},
                changed="no" if restored and moved_back else "yes")
        where_after = places()
        moved = sorted(n for n, p in where_after.items() if n != int(view) and where_before.get(n) != p)
        res = {"backend": "com", "doc": doc, "view": int(view), "before": before, "after": after}
        if moved:
            # gap А13: moving the main view drags the views in projection link with it — say so
            res["also_moved"] = [{"view": n, "before": list(where_before.get(n, ())), "after": list(where_after[n])}
                                 for n in moved]
        warn = self._view_set_warnings(d, view, angle_kept, want, coll, before, iv)
        if warn:
            res["warnings"] = warn
        return res

    def _view_set_warnings(self, d: Any, view: int, angle_kept: Any, want: Any, coll: Any, before: Any, iv: Any) -> Any:
        """What the answer of a change of view parameters warns about: the layout, an angle KOMPAS reset, hidden lines
        that drew nothing, the name of a view with no model, the origin of a detail view."""
        warn = self._layout_warnings(d, [int(view)])
        if angle_kept:
            warn.append(f"KOMPAS reset the view's angle ({angle_kept[0]:g}° -> {angle_kept[1]:g}°) when the view was "
                        "changed; it was put back")
        if want.get("HiddenLinesVisible") and int(cast(coll.ViewByNumber(int(view)), "IView").ObjectCount) == int(
                before.get("objects", -1)):
            warn.append("hidden_lines reads back as set, but the view has no more objects: KOMPAS drew no hidden "
                        "lines here — it draws them only in a view MADE with them: delete the view and make it "
                        "again with drw_create_views(hidden_lines=true) (a section view is made by "
                        "drw_add_section: it has no such switch — its hidden lines are not reachable)")
        if "Name" in want and int(iv.ViewType) == 1:
            # pass 65 (group B, B15 / B90): the name of a plain view is no text on the sheet
            warn.append("the name of a view with no model is only its label in the tree: no heading is drawn on the "
                        "sheet — write it with drw_draw(type=text)")
        if {"X", "Y"} & set(want) and int(iv.ViewType) in (6, 100):
            warn.append("x, y of a remote element (detail view) are the view's ORIGIN — its content shifts with "
                        "it; drw_add_section(kind='detail', x, y) places the CENTRE of the element")
        return warn

    def _parametric_mode(self, doc: str, d: Any, value: bool) -> dict[str, Any]:
        """The sheet's (or fragment's) «Параметризация» switch, IKompasDocument2D1.ParametricMode (s170): written and
        read back. Through the API it gates nothing — relations and driving sizes are made and solved with it off —
        so the answer says what is proven and no more."""
        k1 = cast(d, "IKompasDocument2D1")
        before = bool(k1.ParametricMode)
        k1.ParametricMode = value
        after = bool(k1.ParametricMode)
        if after != value:
            k1.ParametricMode = before
            raise KompasMcpError(Code.VERIFY_FAILED, f"KOMPAS did not take ParametricMode={value} (it reads {after})",
                                 changed="no")
        return {"backend": "com", "doc": doc, "view": 0, "parametric": {"before": before, "after": after},
                "note": "relations and driving sizes of drw_draw / sketch_create work with the switch off as well "
                        "(checked); it is read back by inspect_model (parametric_mode)"}

    def _destroy_view(self, doc: str, d: Any, view: int) -> dict[str, Any]:
        """«Разрушить» a view (lesson 11, Втулка / Гайка; s249): IKompasDocument2D1.DestroyObjects on the view turns an
        associative view into a plain one — its lines, arcs and dimensions stay as drawn objects, the link to the model
        and to the projection is gone. One Ctrl+Z."""
        coll = self._views(d)
        v = coll.ViewByNumber(int(view))
        if v is None or int(cast(v, "IView").ViewType) == 0:
            raise KompasMcpError(Code.VALIDATION, f"view {view} is not a view of a model", changed="no",
                                 hint="inspect_model lists the views; the sheet's own view (0) cannot be destroyed")
        if self._model_view(v) is None:
            raise KompasMcpError(Code.VALIDATION, f"view {view} is already a plain view (no model)", changed="no")
        was = {"type": int(cast(v, "IView").ViewType), "objects": int(cast(v, "IView").ObjectCount)}
        with self._undo_2d(d):
            if not cast(d, "IKompasDocument2D1").DestroyObjects((v,)):
                raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS did not destroy view {view}", details=self._kerr(),
                                     changed="no")
        w2 = self._views(d).ViewByNumber(int(view))
        # the view reads type 1 («normal», no model) afterwards, its SourceFileName stays as a stale label (s249)
        if w2 is None or int(cast(w2, "IView").ViewType) != 1:
            raise KompasMcpError(Code.VERIFY_FAILED, f"view {view} is still linked to its model", changed="unknown")
        return {"backend": "com", "doc": doc, "view": view, "destroyed": True, "before": was,
                "after": {"type": int(cast(w2, "IView").ViewType), "objects": int(cast(w2, "IView").ObjectCount)},
                "note": "the view is plain geometry now: it no longer follows the model or drw_rebuild"}

    def _view_caption(self, doc: str, d: Any, view: int, value: bool, turn: bool = False) -> dict[str, Any]:
        """Lesson 11 (protocol 54): «отключить обозначение разреза» — the heading «Разрез А-А» / «А (1:2)» under a view.
        Deleting its text brought it back at the next move; IViewDesignation.ShowName / ShowScale stay off through a
        move and a rebuild (s217)."""
        coll = self._views(d)
        v = coll.ViewByNumber(int(view))
        des = try_cast(v, "IViewDesignation") if v is not None else None
        if des is None or int(cast(v, "IView").ViewType) == 0:
            raise KompasMcpError(Code.VALIDATION, f"view {view} has no heading to show or hide",
                                 hint="inspect_model lists the views; the sheet's system view (0) has none")
        if value and not turn and int(cast(v, "IView").ViewType) == 1:
            # pass 65 (group B, B90): caption=true on a plain view answered ok and drew nothing — it has no heading
            raise KompasMcpError(Code.VALIDATION, f"view {view} is a plain view (no model): it has no heading object",
                                 changed="no", hint="write the heading with drw_draw(type=text) next to the view")
        if value and not turn and int(cast(v, "IView").ViewType) == ksViewStandard:
            # pass 66 C-9 (s266): on a standard view («Сзади», «Сверху») ShowName became true, the heading object
            # was there and the sheet showed nothing — a standard view has no letter, its heading is empty
            raise KompasMcpError(Code.VALIDATION, f"view {view} is a standard projection: its heading has no letter "
                                 "and KOMPAS draws it empty", changed="no",
                                 hint="a heading of words («Вид снизу»): drw_draw(type=text) above the view; a "
                                      "lettered view («А») is an additional view by an arrow")
        if turn:
            # r3 cause 10 (lesson 8 step 36, s244): the «⟲180°» sign of a turned view = ShowTurn (the arrow) + ShowAngle
            before_t = (bool(des.ShowTurn), bool(des.ShowAngle))
            with self._undo_2d(d):
                des.ShowTurn = des.ShowAngle = value
                cast(v, "IView").Update()
            now_t = cast(coll.ViewByNumber(int(view)), "IViewDesignation")
            if (bool(now_t.ShowTurn), bool(now_t.ShowAngle)) != (value, value):
                raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS kept the sign of the turn as it was", changed="no",
                                     hint="the sign exists only on a view turned by an angle")
            return {"backend": "com", "doc": doc, "view": int(view), "rotated_sign": value,
                    "before": {"arrow": before_t[0], "angle": before_t[1]},
                    "after": {"arrow": bool(now_t.ShowTurn), "angle": bool(now_t.ShowAngle)}}
        before = (bool(des.ShowName), bool(des.ShowScale))
        with self._undo_2d(d):
            des.ShowName = value
            if not value:
                des.ShowScale = False
            cast(v, "IView").Update()
        now = cast(coll.ViewByNumber(int(view)), "IViewDesignation")
        if bool(now.ShowName) != value:
            raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS kept the heading as it was", changed="no")
        return {"backend": "com", "doc": doc, "view": int(view), "caption": value,
                "before": {"name": before[0], "scale": before[1]},
                "after": {"name": bool(now.ShowName), "scale": bool(now.ShowScale)}}

    def _tangent_edges_set(self, doc: str, d: Any, view: int, value: bool) -> dict[str, Any]:
        with self._activated(d):         # API5 reads and writes in the active document for the whole edit
            return self._tangent_edges_write(doc, d, view, value)

    def _tangent_edges_write(self, doc: str, d: Any, view: int, value: bool) -> dict[str, Any]:
        """«Линии переходов — Показывать» of an existing view: API5 ksSetObjParam (s169). KOMPAS takes it on the main
        view of a standard set and on views on their own; on the other views of a set (projection-linked, iso) it
        answers 1 and keeps the old value — that is read back and refused. What the rewrite of the parameters
        disturbs (the flat pattern, the heading, the angle, hidden / centre lines) is put back."""
        coll = self._views(d)
        v = coll.ViewByNumber(view)
        if v is None:
            raise KompasMcpError(Code.NOT_FOUND, f"view {view} not found", hint="inspect_model lists the views")
        iv = cast(v, "IView")
        av = try_cast(v, "IAssociationView")
        if iv.ViewType == 0 or av is None:
            raise KompasMcpError(Code.VALIDATION, f"view {view} is not a view of a model: tangent_edges is for "
                                 "associative views")
        was = self._tangent_flags(d, [view])[view]
        if was is None:
            raise KompasMcpError(Code.KOMPAS_ERROR, f"could not read the parameters of view {view}")

        def snap() -> dict[str, Any]:
            w = coll.ViewByNumber(view)
            a = cast(w, "IAssociationView")
            des = try_cast(w, "IViewDesignation")
            return {"Angle": cast(w, "IView").Angle, "Name": clean(cast(w, "IView").Name),
                    "HiddenLinesVisible": bool(a.HiddenLinesVisible), "CenterLinesVisible": bool(a.CenterLinesVisible),
                    "Unfold": bool(a.Unfold), "BendLinesVisible": bool(a.BendLinesVisible),
                    "heading": None if des is None else (bool(des.ShowName), bool(des.ShowScale), bool(des.ShowAngle))}
        before = snap()
        objects0 = int(iv.ObjectCount)
        k5 = self._k5()
        doc2d = k5.ActiveDocument2D()
        ref = doc2d.ksGetViewReference(view)
        avp = k5.GetParamStruct(122)
        avp.Init()
        if not doc2d.ksGetObjParam(ref, avp, 0):
            raise KompasMcpError(Code.KOMPAS_ERROR, "could not read the view parameters")
        avp.tangentEdgesShow = value
        with self._undo_2d(d):
            if not doc2d.ksSetObjParam(ref, avp, 0):
                raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS rejected the view parameters", details=self._kerr(),
                                     changed="unknown")
            now = self._tangent_flags(d, [view])[view]
            fixed: list[str] = []
            after = snap()
            if before["Unfold"] and not after["Unfold"]:      # the rewrite drops the flat pattern (s169, protocol 34)
                a = cast(coll.ViewByNumber(view), "IAssociationView")
                a.Unfold = True
                a.BendLinesVisible = before["BendLinesVisible"]
                a.Update()
                a.Rebuild()
                fixed.append("flat pattern")
                after = snap()
            back = {k: before[k] for k in ("Angle", "Name", "HiddenLinesVisible", "CenterLinesVisible")
                    if before[k] != after[k]}
            if back:
                w = coll.ViewByNumber(view)
                for k, val in back.items():
                    setattr(cast(w, "IView") if k in ("Angle", "Name") else cast(w, "IAssociationView"), k, val)
                cast(w, "IView").Update()
                fixed += sorted(back)
            if before["heading"] is not None and after["heading"] != before["heading"]:
                des = cast(coll.ViewByNumber(view), "IViewDesignation")
                des.ShowName, des.ShowScale, des.ShowAngle = before["heading"]
                cast(coll.ViewByNumber(view), "IView").Update()
                fixed.append("heading")
        if now != value:
            raise KompasMcpError(
                Code.VERIFY_FAILED, f"view {view}: KOMPAS did not take tangent_edges={value} (it reads {now})",
                hint="it takes the flag on the main view of a standard set and on views made with alone=true; the "
                     "projection-linked and iso views of a set keep it from creation: drw_create_views("
                     f"tangent_edges={value}) again (the dimensions of the old views are lost), or alone=true",
                details={"view": view, "before": was, "now": now}, changed="yes" if fixed else "no")
        res: dict[str, Any] = {"backend": "com", "doc": doc, "view": view,
                               "tangent_edges": {"before": was, "after": now},
                               "objects": {"before": objects0, "after": int(iv.ObjectCount)}}
        warn = []
        if fixed:
            warn.append(f"KOMPAS reset {', '.join(fixed)} when it rewrote the view parameters; put back")
        if int(iv.ObjectCount) == objects0:
            warn.append("the view has as many objects as before: KOMPAS drew no tangent lines here (a face-on view "
                        "of a rounded block has none) - check the picture")
        if warn:
            res["warnings"] = warn
        return res

    @contextmanager
    def _activated(self, d: Any) -> Iterator[None]:
        """`d` is the active document for the body (API5 works in the active one only); the document the user had in
        front goes back after it, also when the body raises (perf 7201765 P3, the third forgotten _reactivate)."""
        prev = self.app().ActiveDocument
        try:
            front = prev is not None and prev.Reference == d.Reference
        except pythoncom.com_error:
            front = False
        if front:                  # already in front: nothing to write, nothing to put back
            yield
            return
        cast(d, "IKompasDocument").Active = True
        try:
            yield
        finally:
            self._reactivate(prev, d)

    @staticmethod
    def _reactivate(prev: Any, d: Any) -> None:
        """The document the user had in front goes back to the front (a read or a drawing call of ours made `d`
        active: API5 works in the active document only)."""
        if prev is None:
            return
        try:
            if prev.Reference != d.Reference:
                cast(prev, "IKompasDocument").Active = True
        except pythoncom.com_error:
            pass
