"""Drawings: views made from another view - sections and cuts, a view by an arrow, a detail view, a local cut, a
view with a break."""

from __future__ import annotations

import math
import os
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from .. import dim_geometry as g
from ..errors import Code, KompasMcpError
from .com_base import (
    cast,
    clean,
    keeps_doc_front,
    ksHideMessageNo,
    ksHideMessageYes,
    pythoncom,
    try_cast,
)
from .com_layout import box_problem


class DrawingSectionOps:
    """Mixin for ComBackend: sections, arrow views, detail views and local cuts."""

    def _view_breaks(self, doc: str, d: Any, view: int, breaks: list[list[float]]) -> dict[str, Any]:
        """Breaks of a long view (разрыв, ГОСТ 2.305) - spike s48: IBreakViewParam.AddBreakLine(x1, y1, x2, y2,
        angle) takes the REGION removed, from (x1, y1) to (x2, y2) in the view's model mm, not one line; KOMPAS
        draws the wavy break lines at its ends. IView.Update() answers false yet keeps the breaks (live). An empty
        list removes all breaks."""
        coll = self._views(d)
        v = coll.ViewByNumber(view)
        if v is None or try_cast(v, "IAssociationView") is None:
            raise KompasMcpError(Code.VALIDATION, f"view {view} is not an associative view")
        for b in breaks:
            if len(b) != 4:
                raise KompasMcpError(Code.VALIDATION, "each break is [x1, y1, x2, y2]: the region removed")
        bvp = cast(v, "IBreakViewParam")
        before = bvp.BreaksCount
        with self._undo_2d(d):
            bvp.DeleteAllBreakLines()
            for b in breaks:
                bvp.AddBreakLine(*(float(c) for c in b), 0.0)
            bvp.BreaksVisible = True
            cast(v, "IView").Update()
        after = cast(coll.ViewByNumber(view), "IBreakViewParam").BreaksCount
        if after != len(breaks):
            raise KompasMcpError(Code.VERIFY_FAILED, f"the view keeps {after} break(s), {len(breaks)} were given",
                                 hint="a break must cross the part in this view")
        return {"backend": "com", "doc": doc, "view": view, "breaks_before": before, "breaks": after}

    @contextmanager
    def _hidden_for_section(self, coll: Any, view: int, lifted: list[bool]) -> Iterator[None]:
        """Protocols 51, 54 (lesson 31, ЛУ-4; s199): a section of an ASSEMBLY view drawn without hidden lines leaves
        out the components covered by others (2 hatchings of 3: a plate gone), ok and a general warning. The base
        view's hidden lines are on while the cut is made and off again after — the section keeps them all (also
        through drw_rebuild, s199); the view's caption flags are put back (the API5 rewrite turns «(1:2)» on)."""
        av = try_cast(coll.ViewByNumber(view), "IAssociationView")
        if av is None or not clean(av.SourceFileName).lower().endswith(".a3d") or av.HiddenLinesVisible:
            yield
            return
        des = try_cast(coll.ViewByNumber(view), "IViewDesignation")
        head0 = None if des is None else (bool(des.ShowName), bool(des.ShowScale), bool(des.ShowAngle))
        try:
            av.HiddenLinesVisible = True
            lifted.append(bool(cast(coll.ViewByNumber(view), "IView").Update()))
        except pythoncom.com_error:
            lifted.append(False)
        try:
            yield
        finally:
            try:      # perf 48f816e P3: hidden lines off and the caption flags back in ONE Update
                cast(coll.ViewByNumber(view), "IAssociationView").HiddenLinesVisible = False
                if head0 is not None:
                    des = cast(coll.ViewByNumber(view), "IViewDesignation")
                    des.ShowName, des.ShowScale, des.ShowAngle = head0
                cast(coll.ViewByNumber(view), "IView").Update()
                if head0 is not None:
                    des = cast(coll.ViewByNumber(view), "IViewDesignation")
                    if (bool(des.ShowName), bool(des.ShowScale), bool(des.ShowAngle)) != head0:
                        des.ShowName, des.ShowScale, des.ShowAngle = head0      # KOMPAS turned them on in it
                        cast(coll.ViewByNumber(view), "IView").Update()
            except pythoncom.com_error:
                pass

    @keeps_doc_front
    def drw_add_section(self, doc: str, base_view: int, line: list[float], letter: str = "А",
                        kind: str = "section", x: float | None = None, y: float | None = None,
                        look: str | None = None, hidden_lines: bool | None = None) -> dict[str, Any]:
        """Cutting line in an associative view + section view (spikes s17c; SDK samples Step3_API7_2D/Step9).
        API7 ICutLine needs Points besides X1..Y2; the view comes from API5 ksCreateSheetSectionView with the
        BASE view's own ksAssociationViewParam (an Init()ed one yields an EMPTY view); section=False -> разрез,
        True -> сечение. `line` is [x1, y1, x2, y2, …] in the base view's model coordinates (mm, model origin):
        more than two points make a stepped (ступенчатый) section (s51: ICutLine.Points takes the polyline)."""
        d, kd = self._drawing(doc)
        self._guard_modal()
        self._guard_user_busy(d)
        if kind not in ("section", "cut"):
            raise KompasMcpError(Code.VALIDATION, "kind: section (разрез) | cut (сечение)")
        try:
            g.check_cut_line(line)
            arrow_pos = g.arrow_pos(line, look)
        except ValueError as e:
            raise KompasMcpError(Code.VALIDATION, str(e)) from None
        coll = self._views(d)
        base = coll.ViewByNumber(int(base_view))
        if base is None or try_cast(base, "IAssociationView") is None:
            raise KompasMcpError(Code.VALIDATION, f"view {base_view} is not an associative view",
                                 hint="use a view number from drw_create_views")
        bv = cast(base, "IView")
        n0 = coll.Count
        before = set(self._view_numbers(coll))
        cl = None
        lifted: list[bool] = []
        with self._hidden_for_section(coll, int(base_view), lifted), self._undo_2d(d):
            try:
                cl = cast(base, "ISymbols2DContainer").CutLines.Add()
                cl.X1, cl.Y1, cl.X2, cl.Y2 = (float(v) for v in (*line[:2], *line[-2:]))
                cl.Points = [float(v) for v in line]
                cl.ArrowPos = arrow_pos
                cl.Text.Str = str(letter)
                if not cl.Update():
                    raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS rejected the cutting line", details=self._kerr())
                cast(d, "IKompasDocument").Active = True
                k5 = self._k5()
                doc2d = k5.ActiveDocument2D()
                avp = k5.GetParamStruct(122)                       # ko_AssociationViewParam
                avp.Init()
                if not doc2d.ksGetObjParam(doc2d.ksGetViewReference(bv.Number), avp, 0):
                    raise KompasMcpError(Code.KOMPAS_ERROR, "could not read the base view parameters")
                avp.section = kind == "cut"
                # projection link keeps the view aligned with its base along the cut direction and IGNORES the other
                # coordinate (live G9: a vertical cut kept the base y). Free placement when both x and y are given.
                avp.projectionLink = not (x is not None and y is not None)
                # lesson 11: hidden lines of a section — the flag lives on the ASSOCIATION view param (struct 122),
                # as drw_create_views sets it; KOMPAS draws hidden lines only of a view MADE with them (s214)
                if hidden_lines is not None:
                    avp.hiddenLinesShow = bool(hidden_lines)
                vp = avp.GetViewParam()
                vp.x = float(x if x is not None else bv.X)
                vp.y = float(y if y is not None else bv.Y - 100.0)
                vp.scale_ = bv.Scale
                vp.name = f"{'Разрез' if kind == 'section' else 'Сечение'} {letter}-{letter}"
                ref = doc2d.ksCreateSheetSectionView(avp, 0, cl.Reference)
                if not ref or coll.Count != n0 + 1:
                    raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS did not create the section view",
                                         details={"kompas": k5.ksStrResult()})
                sv = cast(coll.ViewByNumber(next(n for n in self._view_numbers(coll) if n not in before)), "IView")
                if sv.ObjectCount == 0:
                    raise KompasMcpError(Code.VERIFY_FAILED, "the section view came out empty",
                                         hint="the cutting line probably misses the part; check `line`")
                try:
                    des = cast(sv, "IViewDesignation")
                    des.ShowScale = False      # ЕСКД: no scale in the designation when equal to the main scale
                    sv.Update()
                except pythoncom.com_error:
                    pass
                if x is None and y is None:
                    self._clear_of_base(d, bv, sv)
                out = {"number": sv.Number, "name": clean(sv.Name), "x": sv.X, "y": sv.Y, "scale": sv.Scale,
                       "hidden_lines": bool(hidden_lines) if hidden_lines is not None else None,
                       "objects": sv.ObjectCount, "kind": "разрез" if kind == "section" else "сечение",
                       "letter": letter}
                if len(line) > 4:
                    out["stepped"] = len(line) // 2
                if look is not None:
                    out["look"] = look
            except BaseException:
                if coll.Count > n0:
                    self._drop_new_views(coll, before)
                if cl is not None:
                    try:
                        cl.Delete()
                    except pythoncom.com_error:
                        pass
                raise
        res = {"backend": "com", "doc": doc, "section_view": out}
        warn = self._layout_warnings(d, [out["number"]])
        # the base view too: its new cutting line with arrows and letters may stick out of the frame (gap 04#21);
        # only off the sheet / on the title block — its box overlapping a neighbour is the coarse check protocol
        # 09 #15 found false (live G9: the arrows «touched» the top view's box)
        warn += [i["message"] for i in self._layout_issues(d, [int(base_view)])
                 if i["code"] in ("VIEW_OFF_SHEET", "VIEW_ON_TITLE_BLOCK") and i["message"] not in warn]
        if lifted and not lifted[0]:
            warn.append("the base view draws no hidden lines and they could not be turned on for the cut: components "
                        "covered by others may be missing from the section (and their hatching)")
        hidden = self._hidden_components_of(d, int(base_view))
        if hidden:       # recheck E, Л2: «ok» and a section without the plate and the nut that were hidden in the model
            warn.append(f"{len(hidden)} component(s) are hidden in the model ({', '.join(hidden[:4])}"
                        f"{'…' if len(hidden) > 4 else ''}): the section view may not show them or their hatching — "
                        "show them in the model (and drw_rebuild) if the cut must cross them")
        if warn:
            res["warnings"] = warn
        return res

    def _hidden_components_of(self, d: Any, view_number: int) -> list[str]:
        """Names of the top-level components hidden in the ASSEMBLY a view shows (the model is read hidden and
        read-only when it is not open). Empty for a part, an unreadable model or none hidden. Best effort."""
        try:
            av = try_cast(self._views(d).ViewByNumber(view_number), "IAssociationView")
            path = clean(av.SourceFileName) if av is not None else ""
            if not path or not path.lower().endswith(".a3d"):
                return []
            kd = self._open_by_path(path)
            opened = False
            if kd is None:
                with self._answering(self.app(), ksHideMessageNo):
                    kd = self.app().Documents.Open(path, False, True)
                opened = kd is not None
            if kd is None:
                return []
            try:
                _, top = self._top_part(kd)
                parts = top.Parts
                out = []
                for i in range(parts.Count):
                    p7 = cast(parts.Part(i), "IPart7")
                    if cast(p7, "IModelObject").Hidden:
                        out.append(clean(p7.Name))
                return out
            finally:
                if opened:
                    kd.Close(0)
        except Exception:  # noqa: BLE001
            return []

    @keeps_doc_front
    def drw_add_arrow_view(self, doc: str, base_view: int, line: list[float], letter: str = "А",
                           x: float | None = None, y: float | None = None) -> dict[str, Any]:
        """View by an arrow («Стрелка взгляда» + «Вид по стрелке», ГОСТ 2.305) — protocol 54 (lesson 11 step 13,
        ТУСУР), s213: an IViewPointer on the base view (line = [tail x, y, tip x, y], model mm of the base view; the
        arrow looks from the tail to the tip) and API5 ksCreateSheetArrowView with the base view's
        ksAssociationViewParam; KOMPAS names it «Вид по стрелке А» and heads it «А». One Ctrl+Z."""
        d, kd = self._drawing(doc)
        if kd.ReadOnly:
            raise KompasMcpError(Code.VALIDATION, "the document is open read-only")
        self._guard_modal()
        self._guard_user_busy(d)
        if len(line) != 4 or (line[0], line[1]) == (line[2], line[3]):
            raise KompasMcpError(Code.VALIDATION, "line = [tail x, tail y, tip x, tip y] of the arrow, model mm in "
                                 "the base view, two different points", changed="no")
        coll = self._views(d)
        base = coll.ViewByNumber(int(base_view))
        if base is None or try_cast(base, "IAssociationView") is None:
            raise KompasMcpError(Code.VALIDATION, f"view {base_view} is not an associative view")
        bv = cast(base, "IView")
        if x is None or y is None:
            box = self._group_box(d, [bv.Number])
            x = (box[2] if box else bv.X + 100) + 60
            y = bv.Y
        n0 = coll.Count
        before = set(self._view_numbers(coll))
        ptr = None
        with self._undo_2d(d):
            try:
                ptr = cast(cast(base, "ISymbols2DContainer").ViewPointers.Add(), "IViewPointer")
                # pass 65 (group A, F8; s250): KOMPAS puts the arrowhead on the FIRST point (X1, Y1) — the line is given
                # tail -> tip, so the points go in swapped; the picture and the view built follow the given direction
                ptr.X1, ptr.Y1, ptr.X2, ptr.Y2 = (float(c) for c in (line[2], line[3], line[0], line[1]))
                ptr.Text.Str = str(letter)
                if not ptr.Update():
                    raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS rejected the view arrow", details=self._kerr())
                cast(d, "IKompasDocument").Active = True
                k5 = self._k5()
                doc2d = k5.ActiveDocument2D()
                avp = k5.GetParamStruct(122)                       # ko_AssociationViewParam
                avp.Init()
                if not doc2d.ksGetObjParam(doc2d.ksGetViewReference(bv.Number), avp, 0):
                    raise KompasMcpError(Code.KOMPAS_ERROR, "could not read the base view parameters")
                avp.projectionLink = False
                vp = avp.GetViewParam()
                vp.x, vp.y, vp.scale_ = float(x), float(y), float(bv.Scale)
                if not doc2d.ksCreateSheetArrowView(avp, 0, ptr.Reference) or coll.Count != n0 + 1:
                    raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS did not create the view by the arrow",
                                         details={"kompas": k5.ksStrResult()})
                av = cast(coll.ViewByNumber(next(n for n in self._view_numbers(coll) if n not in before)), "IView")
                if av.ObjectCount == 0:
                    raise KompasMcpError(Code.VERIFY_FAILED, "the view by the arrow came out empty",
                                         hint="the arrow probably looks past the part; check `line`")
                try:
                    des = cast(av, "IViewDesignation")
                    des.ShowScale = False      # ЕСКД: no scale in the designation when equal to the main scale
                    av.Update()
                except pythoncom.com_error:
                    pass
                out = {"number": av.Number, "name": clean(av.Name), "x": av.X, "y": av.Y, "scale": av.Scale,
                       "objects": av.ObjectCount, "letter": letter, "kind": "вид по стрелке",
                       "arrow_ref": int(ptr.Reference)}
            except BaseException:
                if coll.Count > n0:
                    self._drop_new_views(coll, before)
                if ptr is not None:
                    try:
                        cast(ptr, "IDrawingObject").Delete()
                    except pythoncom.com_error:
                        pass
                raise
        res = {"backend": "com", "doc": doc, "arrow_view": out}
        warn = self._layout_warnings(d, [out["number"]])
        if warn:
            res["warnings"] = warn
        return res

    @keeps_doc_front
    def drw_add_detail(self, doc: str, base_view: int, center: list[float], radius: float, scale: float,
                       letter: str = "А", x: float | None = None, y: float | None = None) -> dict[str, Any]:
        """Detail view (выносной элемент, ГОСТ 2.305) - spike s48: an IRemoteElement (circle + letter on a shelf) on
        the base view, then API5 ksCreateSheetRemoteView with the BASE view's ksAssociationViewParam and a larger
        scale; KOMPAS names it «Выносной элемент А» and heads it «А (4:1)». center / radius: model mm in the base
        view (like a section line); x / y: where the CENTRE of the detail lands on the sheet (default: right of
        the base view). One Ctrl+Z."""
        d, kd = self._drawing(doc)
        if kd.ReadOnly:
            raise KompasMcpError(Code.VALIDATION, "the document is open read-only")
        self._guard_modal()
        self._guard_user_busy(d)
        if len(center) != 2 or radius <= 0:
            raise KompasMcpError(Code.VALIDATION, "center = [x, y] model mm in the base view, radius > 0")
        coll = self._views(d)
        base = coll.ViewByNumber(int(base_view))
        if base is None or try_cast(base, "IAssociationView") is None:
            raise KompasMcpError(Code.VALIDATION, f"view {base_view} is not an associative view")
        bv = cast(base, "IView")
        if not any(abs(scale - s) <= 1e-6 * max(1, s) for s in self.STD_SCALES) or scale <= bv.Scale:
            raise KompasMcpError(Code.VALIDATION, f"scale must be a ГОСТ 2.302 scale larger than the base view's "
                                 f"{bv.Scale:g} (2, 2.5, 4, 5, 10 …)")
        cx, cy = float(center[0]), float(center[1])
        if x is None or y is None:
            box = self._group_box(d, [bv.Number])
            x = (box[2] if box else bv.X + 100) + radius * scale + 25
            y = (box[1] + box[3]) / 2 if box else bv.Y
        # s210 (protocols 52, 59, 62): a detail of a FLAT PATTERN view left the sheet model «changed» (KOMPAS
        # unfolds it to draw the detail) — a later close asked «Сохранить изменения?» about a model nobody edited
        model = self._open_by_path(clean(cast(base, "IAssociationView").SourceFileName or ""))
        model_was = bool(cast(model, "IKompasDocument").Changed) if model is not None else True
        n0 = coll.Count
        before = set(self._view_numbers(coll))
        rem = None
        with self._undo_2d(d):
            try:
                rem = cast(base, "ISymbols2DContainer").RemoteElements.Add()
                # Xc, Yc are in the view's units (model mm), Radius is SHEET mm (live s34: 22 on a 1:4 view drew a 22 mm
                # circle) - the tool takes model mm, so the radius is scaled
                rem.Xc, rem.Yc, rem.Radius = cx, cy, float(radius) * bv.Scale
                rem.TextUp.Str = str(letter)
                rem.ShelfX, rem.ShelfY = cx + radius * 1.5, cy + radius * 2.5
                if not rem.Update():
                    raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS rejected the detail circle", details=self._kerr())
                cast(d, "IKompasDocument").Active = True
                k5 = self._k5()
                doc2d = k5.ActiveDocument2D()
                avp = k5.GetParamStruct(122)                       # ko_AssociationViewParam
                avp.Init()
                if not doc2d.ksGetObjParam(doc2d.ksGetViewReference(bv.Number), avp, 0):
                    raise KompasMcpError(Code.KOMPAS_ERROR, "could not read the base view parameters")
                avp.projectionLink = False
                vp = avp.GetViewParam()
                # the view's origin is the model origin: put the detail's centre at (x, y)
                vp.x, vp.y, vp.scale_ = float(x) - cx * scale, float(y) - cy * scale, float(scale)
                ref = doc2d.ksCreateSheetRemoteView(avp, 0, rem.Reference)
                if not ref or coll.Count != n0 + 1:
                    raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS did not create the detail view",
                                         details={"kompas": k5.ksStrResult()})
                dv = cast(coll.ViewByNumber(next(n for n in self._view_numbers(coll) if n not in before)), "IView")
                if dv.ObjectCount == 0:
                    raise KompasMcpError(Code.VERIFY_FAILED, "the detail view came out empty",
                                         hint="the circle probably misses the part; check center / radius")
                # protocols 52, 60 (B62): x 209, y −68 for the given 200, 60 read as a misplaced view — x, y are the
                # view's ORIGIN (the model's origin); where the detail's centre landed is said beside it
                out = {"number": dv.Number, "name": clean(dv.Name), "x": dv.X, "y": dv.Y, "scale": dv.Scale,
                       "objects": dv.ObjectCount, "letter": letter,
                       "centre_on_sheet": [round(dv.X + cx * dv.Scale, 3), round(dv.Y + cy * dv.Scale, 3)],
                       "xy_is": "the view's origin (the model's origin); the detail's centre is centre_on_sheet"}
            except BaseException:
                if coll.Count > n0:
                    self._drop_new_views(coll, before)
                if rem is not None:
                    try:
                        rem.Delete()
                    except pythoncom.com_error:
                        pass
                raise
        if not model_was and bool(cast(model, "IKompasDocument").Changed):
            cast(model, "IKompasDocument1").SetChanged(False)
        res = {"backend": "com", "doc": doc, "detail_view": out}
        warn = self._layout_warnings(d, [out["number"]])
        if warn:
            res["warnings"] = warn
        return res

    @keeps_doc_front
    def drw_add_local_cut(self, doc: str, base_view: int, mode: str = "local", through: list[float] | None = None,
                          contour: list[list[float]] | None = None, center: list[float] | None = None,
                          radius: float | None = None, line: list[float] | None = None, side: str | None = None,
                          axes: list[list[float]] | None = None,
                          contour_model: list[list[float]] | None = None) -> dict[str, Any]:
        """A section made IN the base view (spike s51, ASCON's own drawings read by s51b): ICutViewParam.AddCut on
        the view with a closed contour drawn in it (style 11, thin «included in hatching», like ASCON's) and a point
        of the cutting plane in a projection view of the same model — in SHEET coordinates (view coordinates give
        -1). ModelCut=False is a разрез (what lies behind is drawn), True an сечение; the SDK says the opposite.
        mode local: a wavy closed spline (contour points, or a wavy circle around center/radius); half: the view's
        half on one side of its symmetry axis `line`; in_place: the whole view (a frontal section in place of the
        view, no designation). KOMPAS keeps the view's own centre lines only where the view is not cut: axes are
        drawn as axis lines. One Ctrl+Z."""
        d, kd = self._drawing(doc)
        if kd.ReadOnly:
            raise KompasMcpError(Code.VALIDATION, "the document is open read-only")
        self._guard_modal()
        self._guard_user_busy(d)
        if mode not in ("local", "half", "in_place"):
            raise KompasMcpError(Code.VALIDATION, "mode: local | half | in_place")
        reopened = False
        if not kd.Visible:
            d, kd = self._with_window(doc, kd)
            reopened = True
        coll = self._views(d)
        base = coll.ViewByNumber(int(base_view))
        av = try_cast(base, "IAssociationView") if base is not None else None
        if av is None:
            raise KompasMcpError(Code.VALIDATION, f"view {base_view} is not an associative view",
                                 hint="use a view number from drw_create_views")
        bv = cast(base, "IView")
        if abs(float(bv.Angle or 0.0)) > 1e-6:
            raise KompasMcpError(Code.VALIDATION, f"view {base_view} is turned: a section in a turned view is not "
                                 "supported", hint="make it in a view that is not turned")
        through = [float(c) for c in (through or (0.0, 0.0, 0.0))]
        if len(through) != 3:
            raise KompasMcpError(Code.VALIDATION, "through = [x, y, z], a MODEL point the cutting plane goes through")
        for i, a in enumerate(axes or []):
            if len(a) != 4:
                raise KompasMcpError(Code.VALIDATION, f"axes[{i}] = [x1, y1, x2, y2] in the view, model mm")

        ref, sheet_pt = self._cut_plane_point(av, coll, bv, base_view, through)
        coords_note = None
        if contour_model:
            # F76-2 (pass 76): the view's own axes are not obvious — «y≈55−z» hatched the plate. A contour given in
            # MODEL points goes through the view's own projection (IAssociationView.GetProjectionPoint), which is
            # exact whatever the view's plane is
            if contour:
                raise KompasMcpError(Code.VALIDATION, "give contour (view mm) or contour_model (model points), "
                                     "not both")
            mapped: list[list[float]] = []
            for i, pt in enumerate(contour_model):
                if not (isinstance(pt, (list, tuple)) and len(pt) == 3):
                    raise KompasMcpError(Code.VALIDATION, f"contour_model[{i}] = [x, y, z], a MODEL point")
                got = av.GetProjectionPoint(float(pt[0]), float(pt[1]), float(pt[2]))
                if not got or not got[0]:
                    raise KompasMcpError(Code.VERIFY_FAILED, f"the view {base_view} does not project contour_model"
                                                             f"[{i}]", changed="no")
                mapped.append([round(float(got[1]), 6), round(float(got[2]), 6)])
            contour = mapped
            coords_note = {"contour": "model -> view", "points": len(mapped)}

        rect, pts, split, side = self._cut_outline_shape(d, bv, base_view, mode, contour, center, radius, line, side)

        cvp = cast(base, "ICutViewParam")
        n0 = int(cvp.CutsCount)
        h0 = int(cast(base, "IDrawingContainer").Hatches.Count)       # perf c606c7d P3: growth, not any hatching
        obj = None
        idx = -1
        added_axes: list[Any] = []
        with self._undo_2d(d):
            try:
                dc = cast(base, "IDrawingContainer")
                if pts is not None and contour:
                    # protocol 54 (lesson 11, A14 / A16 / A17): the 4 corners of a rectangle through a Bézier made a
                    # spline bulging ~20 mm past the axis, ok and no word — the points are a polyline's vertices
                    obj = dc.PolyLines2D.Add()
                    for k in range(0, len(pts), 2):
                        obj.AddPoint(k // 2, pts[k], pts[k + 1])
                    obj.Closed = True
                elif pts is not None:
                    obj = dc.Beziers.Add()
                    obj.Closed = True
                    obj.SetPoints(False, pts)
                else:
                    assert rect is not None
                    obj = dc.Rectangles.Add()
                    obj.X, obj.Y = rect[0], rect[1]
                    obj.Width, obj.Height = rect[2] - rect[0], rect[3] - rect[1]
                obj.Style = 11                                   # thin, included in hatching (as ASCON's)
                if not obj.Update():
                    raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS rejected the outline of the section",
                                         details=self._kerr())
                # s287 (cause 16, lesson 12 steps 56-57): AddCut's 2nd argument is the cut's NUMBER — a second cut
                # numbered 0 like the first was refused with no reason (ASCON's own view: «Местный разрез 1», 2)
                no = 1 + max((int(cvp.GetCutParams(k)[2]) for k in range(n0)), default=-1)
                idx = int(cvp.AddCut("", no, sheet_pt[0], sheet_pt[1], False, obj, ref[1]))
                if idx < 0 or int(cvp.CutsCount) != n0 + 1:
                    kerr = self._kerr()
                    # protocol 54 (lesson 12, A51–A53): a second cut in the view — the hint spoke of the outline
                    # alone and the details were KOMPAS's «Успешное завершение»
                    hint = ("the outline must cover part of the view and `through` lie within the part" if not n0 else
                            f"the view already has {n0} cut(s): KOMPAS refused another here — an outline apart "
                            "from the earlier cut's, or `through` on the part inside it; or one cut covering both")
                    raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS did not make the section in the view",
                                         details=None if "успешн" in str(kerr).lower() else kerr, hint=hint)
                bv.Update()
                sc = cast(base, "ISymbols2DContainer").AxisLines
                for a in axes or []:
                    al = sc.Add()
                    al.X1, al.Y1, al.X2, al.Y2 = (float(c) for c in a)
                    if not al.Update():
                        raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS rejected the axis line {list(a)}",
                                             details=self._kerr())
                    added_axes.append(al)
            except BaseException:
                self._cut_rollback(added_axes, cvp, n0, obj)
                raise
        hatches = self._new_hatches(coll, base_view, h0)
        out: dict[str, Any] = {"view": int(base_view), "mode": mode, "index": idx, "through": through,
                               "depth_from_view": ref[1].Number, "cuts_in_view": n0 + 1, "hatches": max(hatches, 0)}
        if split:
            out["axis"], out["side"] = split, side
        if axes:
            out["axes_drawn"] = len(axes)
        if coords_note:
            out["contour_model"] = coords_note
        res: dict[str, Any] = {"backend": "com", "doc": doc, "cut": out}
        warn = self._local_cut_warnings(hatches, mode, axes, av)
        if warn:
            res["warnings"] = warn
        if reopened:
            res["note"] = ("the drawing was open without a window (doc_open of an own KOMPAS): it was closed and "
                           "opened again with one - KOMPAS cuts a view only there; the handle is the same")
        return res

    def _with_window(self, doc: str, kd: Any) -> tuple[Any, Any]:
        """s287: a drawing opened without a window (doc_open of an own KOMPAS, perf 665edd9) takes no cut in a view -
        ICutViewParam.AddCut answers -1 for every one, local, half or whole. Its window cannot be shown (Visible is
        read-only): a saved, unchanged drawing is closed and opened again with one; the handle is its path."""
        path = kd.PathName
        if not path or kd.Changed:
            raise KompasMcpError(Code.VALIDATION, "the drawing is open without a window and KOMPAS cuts a view only "
                                 "in one", changed="no",
                                 hint="doc_save it, then repeat: the saved drawing is reopened with a window")
        kd.Close(0)
        try:
            with self._answering(self.app(), ksHideMessageYes):
                nd = self.app().Documents.Open(path, True, False)
        except pythoncom.com_error as e:
            # perf 94ac682 P2: an open WITH a window is the path of crash B (OnMDIActivate → DrawViewFromCache);
            # answer as doc_open does on it — the drawing is closed, its file untouched
            code = e.args[0] & 0xFFFFFFFF
            raise KompasMcpError(
                Code.KOMPAS_ERROR, f"KOMPAS failed while opening {path} again with a window: COM error {code:#x}",
                details={"path": path, **({"kompas": self._kerr()} if code != 0x80010105 else {})},
                changed="unknown",
                hint=("an exception inside KOMPAS (RPC_E_SERVERFAULT): its state may be damaged - restart it, then "
                      "doc_open the file again (it was saved and closed unchanged)" if code == 0x80010105 else
                      "doc_list: if the drawing is not open, doc_open it again")) from None
        if nd is None:
            raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS did not open {path} again", details=self._kerr(),
                                 changed="unknown", hint="doc_open it again")
        return self._drawing(doc)

    @staticmethod
    def _cut_plane_point(av: Any, coll: Any, bv: Any, base_view: int, through: list[float] | None) -> tuple[Any, Any]:
        """The view of the same model that shows the depth of the base view, and the sheet point of the cutting plane
        in it (the model point through, projected)."""
        def p2(v: Any, p: Any) -> tuple[float, float]:
            ok_, x, y = v.GetProjectionPoint(*(float(c) for c in p))
            if not ok_:
                raise KompasMcpError(Code.KOMPAS_ERROR, "could not project a model point onto a view")
            return float(x), float(y)

        # the base view's normal in the model: the direction whose image in the view is zero
        o = p2(av, (0, 0, 0))
        img = [p2(av, e) for e in ((1, 0, 0), (0, 1, 0), (0, 0, 1))]
        rx = [img[k][0] - o[0] for k in range(3)]
        ry = [img[k][1] - o[1] for k in range(3)]
        n = (rx[1] * ry[2] - rx[2] * ry[1], rx[2] * ry[0] - rx[0] * ry[2], rx[0] * ry[1] - rx[1] * ry[0])
        src = os.path.normcase(os.path.abspath(av.SourceFileName or ""))
        ref = None
        for i in range(coll.Count):
            v = coll.View(i)
            rv = try_cast(v, "IAssociationView")
            iv = cast(v, "IView")
            if rv is None or iv.Number == bv.Number or abs(float(iv.Angle or 0.0)) > 1e-6 or \
                    os.path.normcase(os.path.abspath(rv.SourceFileName or "")) != src:
                continue
            a0 = p2(rv, (0, 0, 0))
            a1 = p2(rv, n)
            if math.hypot(a1[0] - a0[0], a1[1] - a0[1]) > 0.5:  # the depth is seen in this view
                ref = (rv, iv)
                break
        if ref is None:
            raise KompasMcpError(Code.VALIDATION, f"no view of this model shows the depth of view {base_view}",
                                 hint="the cutting plane is set by a point in a projection view (e.g. the top view "
                                 "for the front one): add it with drw_create_views first")
        tx, ty = p2(ref[0], through)
        sheet_pt = (ref[1].X + tx * ref[1].Scale, ref[1].Y + ty * ref[1].Scale)
        return ref, sheet_pt

    def _cut_outline_shape(self, d: Any, bv: Any, base_view: int, mode: str, contour: list[list[float]] | None,
                           center: list[float] | None, radius: float | None, line: list[float] | None,
                           side: str | None) -> tuple[Any, Any, Any, Any]:
        """The outline of a cut in the view, model mm: the points of a local one, the rectangle of a half (with its
        side and axis) or of the whole view."""
        # the view's outline in its model mm (the sheet box of the view, back by its origin and scale)
        box = self._group_box(d, [bv.Number])
        if box is None:
            raise KompasMcpError(Code.KOMPAS_ERROR, f"could not read the outline of view {base_view}")
        s = float(bv.Scale)
        vb = ((box[0] - bv.X) / s, (box[1] - bv.Y) / s, (box[2] - bv.X) / s, (box[3] - bv.Y) / s)
        rect: tuple[float, float, float, float] | None = None
        pts: list[float] | None = None
        split = None
        if mode == "local":
            if contour:
                if len(contour) < 3 or any(len(p) != 2 for p in contour):
                    raise KompasMcpError(Code.VALIDATION, "contour: at least 3 points [x, y] in the view, model mm")
                pts = [float(c) for p in contour for c in p]
            elif center is not None and radius:
                if len(center) != 2:
                    raise KompasMcpError(Code.VALIDATION, "center = [x, y] in the view, model mm")
                pts = g.wavy([float(c) for c in center], float(radius))
            else:
                raise KompasMcpError(Code.VALIDATION, "a local section needs contour (points) or center + radius")
            xs, ys = pts[0::2], pts[1::2]
            if max(xs) < vb[0] or min(xs) > vb[2] or max(ys) < vb[1] or min(ys) > vb[3]:
                # s287: with its own number a cut whose outline misses the view went in - ok, an empty cut in the
                # view and no hatching (the repeated number 0 had refused it)
                raise KompasMcpError(Code.VALIDATION, f"the outline lies outside view {base_view} (its outline is "
                                     f"x {vb[0]:.1f}…{vb[2]:.1f}, y {vb[1]:.1f}…{vb[3]:.1f} model mm)", changed="no",
                                     hint="contour / center are model mm in the view, as drw_read gives its objects")
        elif mode == "half":
            if line is None or len(line) != 4:
                raise KompasMcpError(Code.VALIDATION, "a half section needs line = [x1, y1, x2, y2]: the symmetry "
                                     "axis of the view, model mm")
            try:
                rect, side = g.half_rect(line, side, vb)
            except ValueError as e:
                raise KompasMcpError(Code.VALIDATION, str(e)) from None
            split = [float(c) for c in line]
        else:
            m = 0.05 * max(vb[2] - vb[0], vb[3] - vb[1]) + 2.0
            rect = (vb[0] - m, vb[1] - m, vb[2] + m, vb[3] + m)
        return rect, pts, split, side

    @staticmethod
    def _cut_rollback(added_axes: Any, cvp: Any, n0: Any, obj: Any) -> None:
        """A failed drw_add_local_cut leaves nothing: the axis lines, the cuts this call added (past n0) and the
        outline go."""
        for al in added_axes:
            try:
                al.Delete()
            except pythoncom.com_error:
                pass
        # protocol 38 / false success: a refused AddCut answers an index too (0) — DeleteCut(idx) took the
        # EARLIER section of the view with its hatching. Only the cuts this call added (past n0) go.
        try:
            for k in range(int(cvp.CutsCount) - 1, n0 - 1, -1):
                cvp.DeleteCut(k)
        except pythoncom.com_error:
            pass
        if obj is not None:
            try:
                obj.Delete()
            except pythoncom.com_error:
                pass

    @staticmethod
    def _new_hatches(coll: Any, base_view: int, h0: Any) -> Any:
        """How many hatchings the view has got since the count h0; waits up to 2.5 s for the first (KOMPAS draws
        the cut a moment after the update, perf 3c88f40)."""
        hc = cast(coll.ViewByNumber(int(base_view)), "IDrawingContainer").Hatches
        hatches = int(hc.Count) - h0
        end = time.monotonic() + 2.5
        while hatches <= 0 and time.monotonic() < end:
            # perf 3c88f40 P2 (flaky test_sections_in_the_view_stepped_and_look): under load KOMPAS draws the cut a
            # moment after bv.Update() — 0 read at once made a false «no hatching appeared»
            time.sleep(0.15)  # perf-ok: only while no NEW hatching is read, at most 2.5 s
            hatches = int(hc.Count) - h0
        return hatches

    def _local_cut_warnings(self, hatches: Any, mode: str, axes: list[list[float]] | None, av: Any) -> Any:
        """What the answer of drw_add_local_cut warns about: no hatching, the boundary of a half section, the centre
        lines dropped by KOMPAS, components marked «Не разрезать»."""
        warn = []
        if hatches <= 0:
            warn.append("no hatching appeared: the cutting plane probably misses the material inside the outline "
                        "(check `through` and the outline with view_capture)")
        if mode == "half":
            warn.append("KOMPAS draws the boundary on the axis as a thin solid line (an edge of the cut model); ГОСТ "
                        "2.305 wants the dash-dot axis there — check with view_capture and tell the user")
        if mode == "in_place" and not axes:
            warn.append("KOMPAS drops the view's centre lines where the view is cut: give the axes of the bodies of "
                        "revolution as axes=[[x1, y1, x2, y2], …]")
        uncut = self._not_cut_components(av)
        if uncut:
            # protocol 59 (lesson 25, B52): a cut IN a view hatched a bolt marked «Не разрезать» (asm_edit no_cut) —
            # KOMPAS keeps that mark for section views only
            # pass 71 (lesson 12, B32-B36): «anyway» was wrong for the bolts - the Ось was hatched, the bolts were not
            warn.append(f"components marked «Не разрезать» ({', '.join(uncut[:5])}) may still be hatched by a cut made "
                        "in the view (KOMPAS keeps the mark for section views; in a local cut one component was "
                        "hatched, others not): check each with view_capture")
        return warn

    def _not_cut_components(self, av: Any) -> list[str]:
        """Names of the components of the view's OPEN assembly whose «Рассекать на разрезах» (property 50) is «Нет»
        (s200). Empty when the model is a part, is not open, or cannot be read."""
        try:
            src = clean(av.SourceFileName or "") if av is not None else ""
            if not src.lower().endswith(".a3d"):
                return []
            kd = self._open_by_path(src) if hasattr(self, "_open_by_path") else None
            if kd is None:
                return []
            pm = cast(self.app(), "IPropertyMng")
            prop = next((p for p in (pm.GetProperty(kd, i) for i in range(pm.PropertyCount(kd))) if int(p.Id) == 50),
                        None)
            if prop is None:
                return []
            top = cast(kd, "IKompasDocument3D").TopPart
            out = []
            for i in range(top.Parts.Count):
                p7 = cast(top.Parts.Part(i), "IPart7")
                if str(cast(p7, "IPropertyKeeper").GetPropertyValue(prop, None, True, True)[1]) == "Нет":
                    out.append(clean(p7.Name))
            return out
        except (pythoncom.com_error, TypeError, IndexError):
            return []

    SECTION_GAP = 25.0      # mm between a new section view and its base view (room for dimensions, as MIN_VIEW_GAP)

    def _clear_of_base(self, d: Any, bv: Any, sv: Any) -> None:
        """A section view made without x/y lay on its base view (s92: a vertical cutting line put it at the base's own
        x and y; wave 0: «sections land on the base view»). Moved to the right of the base, else below it: the first
        place that clears the base AND lies in the frame off the title block (perf de37715 P3). The projection link
        decides which coordinate is free; when neither place is good the view is left where the first move put it and
        the receipt's layout warnings say what is wrong."""
        try:
            w, h, zones = self._sheet_geometry(d, with_tt=True)
        except pythoncom.com_error:
            w, h, zones = 0.0, 0.0, []

        def state() -> tuple[bool, bool]:
            a, b = self._group_box(d, [int(bv.Number)]), self._group_box(d, [int(sv.Number)])
            if a is None or b is None:
                return False, True
            over = a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]
            return over, not w or box_problem(b, w, h, zones) is None

        a, b = self._group_box(d, [int(bv.Number)]), self._group_box(d, [int(sv.Number)])
        if a is None or b is None or not state()[0]:
            return
        x0, y0 = sv.X, sv.Y
        moves = ((x0 + (a[2] + self.SECTION_GAP - b[0]), y0), (x0, y0 + (a[1] - self.SECTION_GAP - b[3])))
        for k, (nx, ny) in enumerate(moves):
            sv.X, sv.Y = nx, ny
            sv.Update()
            over, inside = state()
            if not over and inside:
                return
            if k == 0:
                first = (sv.X, sv.Y)
            sv.X, sv.Y = x0, y0
            sv.Update()
        sv.X, sv.Y = first
        sv.Update()
