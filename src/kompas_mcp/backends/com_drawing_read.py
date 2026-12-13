"""Drawings: reading a drawing (views, dimensions, annotations, positions, axes) and the rebuild after a model
change, with what the rebuild moved."""

from __future__ import annotations

import os
from typing import Any

from ..errors import Code, KompasMcpError
from ..stamp_text import field_text
from .com_base import (
    DOCS_3D,
    as_list,
    cast,
    clean,
    ksDocumentDrawing,
    ksHideMessageYes,
    pythoncom,
    try_cast,
)
from .com_drawing import (
    deg_text,
)
from .com_layout import _shows_model


class DrawingReadOps:
    """Mixin for ComBackend: drw_read and drw_rebuild."""

    DIM_KINDS = (("linear", 9), ("angle", 10), ("diameter", 13), ("radius", 14))  # DrawingObjectTypeEnum

    DIMS_PER_VIEW = 200

    PROBE_MM = (0.3, 0.8, 1.5)      # sheet mm around a leader's arrow: it often sits on a contour line, not a face

    def _positions_read(self, iv: Any, av: Any, dc: Any, parts: bool = False,
                        only: set[int] | None = None) -> list[dict[str, Any]]:
        """Position leaders of a view (plan 09 П.12 / gaps Ж4, 07#21: they were not read at all, the review compared
        numbers only — swapping «1» and «2» went unnoticed). Each: its text, the arrow on the sheet and, when the
        view's model is open, the component under the arrow: IAssociationView.FindFace(x, y, doc3D) in view
        coordinates (s-p12: works on sections too; on a contour line it finds nothing, so a few points around are
        tried). `points_at` lists the part and the assemblies it is in, innermost first — only with `parts`: the
        search costs up to 25 FindFace per leader, and only the position review against the specification needs it
        (perf 1d49309 P2)."""
        leaders = as_list(dc.Objects(21))                 # ksDrPosLeader
        if not leaders:
            return []
        # spike s356: on a SECTION view IAssociationView.FindFace answers the part the projection direction hits in the
        # 3D model (the housing, not the cut face) — the part-under-arrow check is skipped there instead of naming a
        # wrong part
        if parts and int(iv.ViewType) == 7:
            parts = False
        a3 = None
        if parts and av is not None and av.SourceFileName:
            m = self._open_by_path(av.SourceFileName) if hasattr(self, "_open_by_path") else None
            a3 = cast(m, "IKompasDocument3D") if m is not None else None
        scale = float(iv.Scale) or 1.0
        vx, vy = float(iv.X), float(iv.Y)
        out = []
        for ld in leaders:
            if only is not None and int(cast(ld, "IDrawingObject").Reference) not in only:
                continue                     # perf 32334da P2: no FindFace for the view's other leaders
            try:
                pl = cast(ld, "IPositionLeader")
                br = cast(ld, "IBranchs")
                # ASCON's leaders hold the number as a field linked to the part («^(#1~1)key=…;prop=position…~»)
                item: dict[str, Any] = {"text": field_text(clean(pl.Positions.Str)).strip(),
                                        "ref": int(cast(ld, "IDrawingObject").Reference)}
                if not br.BranchCount:
                    out.append(item)
                    continue
                x, y = float(br.BranchX(0)), float(br.BranchY(0))
                item["arrow"] = [round(vx + x * scale, 2), round(vy + y * scale, 2)]
                # the shelf point (the leader's own X0/Y0) — the review compares leader lines and shelf boxes, and
                # verification 88 found the layout could not be measured without it
                try:
                    item["shelf"] = [round(vx + float(br.X0) * scale, 2), round(vy + float(br.Y0) * scale, 2)]
                except pythoncom.com_error:
                    pass
                if a3 is not None:
                    item["points_at"] = self._part_under(av, a3, x, y, scale)
                out.append(item)
            except pythoncom.com_error:
                continue
        return out

    def _part_under(self, av: Any, a3: Any, x: float, y: float, scale: float) -> list[dict[str, str]] | None:
        f = av.FindFace(x, y, a3)
        if f is None:
            for r in self.PROBE_MM:
                hits: dict[tuple[str, str], Any] = {}
                # the axes first, then the diagonals (perf 1d49309 P2)
                for dx, dy in ((r, 0), (-r, 0), (0, r), (0, -r), (r, r), (-r, -r), (r, -r), (-r, r)):
                    g = av.FindFace(x + dx / scale, y + dy / scale, a3)
                    if g is not None:
                        p = cast(cast(g, "IModelObject").Part, "IPart7")
                        hits.setdefault((clean(p.Marking), clean(p.Name)), g)
                        if len(hits) > 1:                  # the arrow is on a border between parts: stop here
                            return None
                if hits:                                   # one part around the arrow: that one
                    f = next(iter(hits.values()))
                    break
            if f is None:
                return None
        chain = []
        p = cast(cast(f, "IModelObject").Part, "IPart7")
        for _ in range(8):                                 # the part, then the assemblies it is in
            chain.append({"designation": clean(p.Marking).strip(), "name": clean(p.Name).strip()})
            par = p.Parent
            nxt = try_cast(par, "IPart7") if par is not None else None
            if nxt is None:                                # the top part's parent is not a part (live)
                break
            p = nxt
        return chain

    def drw_read(self, doc: str, geometry: bool = False) -> dict[str, Any]:
        """Read-only report on a drawing (s30): sheets, views (scale, position, angle, source model, section flag)
        with their dimensions (kind, value, prefix/suffix, tolerance, associative), technical requirements.
        geometry=True (the review): linear dimensions' orientation and ends, the views' model axes (perf a451deb:
        +6 calls per dimension and ≈70 B of answer each, needed by no one else)."""
        d, ref0 = self._resolve(doc)
        kd = cast(d, "IKompasDocument")
        fragment = kd.DocumentType == 2         # recheck 10/12/13: a fragment is read too (no sheets, no stamp)
        if not fragment:
            d, kd = self._drawing(doc)
        sheets = []
        for i in range(0 if fragment else kd.LayoutSheets.Count):
            ls = kd.LayoutSheets.Item(i)
            f = ls.Format
            sh: dict[str, Any] = {"format": f"A{f.Format}" if 0 <= f.Format <= 5 else f.Format,
                                  "multiplicity": f.FormatMultiplicity, "width_mm": f.FormatWidth,
                                  "height_mm": f.FormatHeight, "vertical": bool(f.VerticalOrientation)}
            # plan 11 G-8: the stamp's form is the sheet's layout style (GRAPHIC_2023.LYT: 1 = форма 1,
            # 2 = форма 2а, 3/4 = forms 2/2а of a text document) — the review tells a form 2а on the first sheet
            sh["layout_style"] = int(round(float(ls.LayoutStyleNumber or 1)))
            sh["layout_library"] = clean(ls.LayoutLibraryFileName or "").rsplit("\\", 1)[-1]
            sheets.append(sh)
        coll = self._views(d)
        views = []
        for i in range(coll.Count):
            v = coll.View(i)
            iv = cast(v, "IView")
            row: dict[str, Any] = {"number": iv.Number, "name": clean(iv.Name), "scale": iv.Scale, "x": iv.X,
                                   "y": iv.Y, "angle_deg": round(iv.Angle, 9), "visible": bool(iv.Visible),
                                   "objects": iv.ObjectCount}
            if iv.ViewType == 0:
                row["system"] = True                      # the sheet's own "system view"
            # type 1 = a plain view, also a destroyed one (its SourceFileName stays as a stale label, s249)
            av = try_cast(v, "IAssociationView") if iv.ViewType not in (0, 1) else None
            if iv.ViewType == 1:
                row["kind"] = self.VIEW_KINDS.get(1, "normal")
            if av is not None:
                row["model"] = clean(av.SourceFileName)
                row["projection"] = clean(av.ProjectionName).lstrip("#") or None
                # plan 09 П.34 / gap Д2: IAssociationView.Section reads False on ASCON's own sections; the view
                # type is what says it (LtViewType 7)
                row["kind"] = self.VIEW_KINDS.get(int(iv.ViewType), f"type {iv.ViewType}")
                row["section"] = bool(av.Section) or int(iv.ViewType) == 7
            if av is None or not clean(av.SourceFileName):
                # recheck 10/12/13: what was drawn by hand could not be read back — «verified by numbers» were the
                # numbers typed in. A view with no model lists its geometry (≤ 80 objects): ref, kind, numbers.
                drawn = self._drawn_rows(v, 80)
                if drawn:
                    row["drawn"] = drawn
            dims = []
            n_dims = 0
            dc = cast(v, "IDrawingContainer")
            for kind, t in self.DIM_KINDS:
                objs = as_list(dc.Objects(t))
                n_dims += len(objs)
                # only the first DIMS_PER_VIEW are read; the total from the list lengths (perf 1560ad5 P3)
                for o in objs[:max(0, self.DIMS_PER_VIEW - len(dims))]:
                    tx = cast(o, "IDimensionText")
                    # ref: what drw_view_edit(delete=…) takes (plan 09 П.13 / gap Е1)
                    item: dict[str, Any] = {"kind": kind, "value": round(tx.NominalValue, 6),
                                            "ref": int(cast(o, "IDrawingObject").Reference)}
                    item.update(self._tolerance_read(tx))
                    for key in ("Prefix", "Suffix"):
                        try:
                            val = getattr(tx, key)
                            val = clean(val.Str)
                        except pythoncom.com_error:
                            continue
                        if val:
                            item[key.lower()] = val
                    sign = tx.Sign
                    if sign == 1:
                        item["diameter_sign"] = True
                    elif sign == 4:                            # «M» of a metric thread as KOMPAS's sign, not a
                        item["thread_sign"] = True             # prefix (ASCON «Стержень»: «M6-7h», plan 09 П.9)
                    if t == 9 and geometry:   # plan 09 п. 1.3: ends and direction for the duplicate / chain checks
                        ld = cast(o, "ILineDimension")
                        item["orientation"] = {0: "aligned", 1: "horizontal", 2: "vertical"}.get(ld.Orientation,
                                                                                              "aligned")
                        item["points"] = [round(ld.X1, 3), round(ld.Y1, 3), round(ld.X2, 3), round(ld.Y2, 3)]
                        # plan 11 G-1: the dimension line itself (its anchor, view mm) — the 2.307 spacing check
                        item["line"] = [round(ld.X3, 3), round(ld.Y3, 3)]
                        # plan 11 G-1: the number itself — its point (out-style GetTextPosition) and the box size,
                        # for the layout checks DIM_TEXT_ON_LINE / DIM_TEXT_OFF_MIDDLE (s323)
                        try:
                            pos = cast(o, "IDimension2D").GetTextPosition()
                            if pos and pos[0]:
                                item["text_pt"] = [round(float(pos[1]), 3), round(float(pos[2]), 3)]
                                item["text_size"] = [round(float(tx.Width), 3), round(float(tx.Height), 3)]
                        except pythoncom.com_error:
                            pass
                    item["associative"] = bool(as_list(cast(o, "IDrawingObject1").Constraints))
                    if not tx.AutoNominalValue:               # a value typed over the measured one
                        try:
                            shown = clean(tx.NominalText.Str)
                            # an angle's number drw_add_dimension wrote (deg_text of its own value) is not a typed one
                            if not (t == 10 and shown == deg_text(tx.NominalValue)):
                                item["typed_by_hand"] = shown or True
                        except pythoncom.com_error:
                            item["typed_by_hand"] = True
                    dims.append(item)
            # plan 11 G-4: the datums («база А») and the form-tolerance frames of the view. IBase answers its letter
            # (Text.Str), its draw type and the object it stands on; a tolerance frame's cells are NOT readable in
            # API7 (IBase/ITolerance have no cell getters, the API5 branch array needs a struct the gen_py wrapper
            # does not hand over), so only its place is read.
            bases, tol = [], []
            for o in as_list(dc.Objects(17)):
                try:
                    b = cast(o, "IBase")
                    bases.append({"ref": int(cast(o, "IDrawingObject").Reference),
                                  # a datum's letter is a KOMPAS FIELD («^(#1~В)objid=…~»): field_text gives «В»
                                  "letter": field_text(clean(b.Text.Str)).strip() if b.Text else "",
                                  "draw_type": bool(b.DrawType), "at": [round(float(b.X0), 3),
                                                                        round(float(b.Y0), 3)],
                                  "attached": b.BaseObject is not None})
                except pythoncom.com_error:
                    continue
            for o in as_list(dc.Objects(24)):
                try:
                    tb = cast(o, "IToleranceParam").Table
                    # cells are fields too («^(#1~В)brackets=0;…~» -> «В»); a sign stays KOMPAS's own «@25~» code
                    cells = [field_text(clean(cast(tb.Cell(0, c).Text, "ITextLine").Str)).strip()
                             for c in range(int(tb.ColumnsCount))]
                    tol.append({"ref": int(cast(o, "IDrawingObject").Reference), "cells": cells})
                except pythoncom.com_error:
                    tol.append({"ref": int(cast(o, "IDrawingObject").Reference)})
            if bases:
                row["bases"] = bases
            if tol:
                row["tolerances"] = tol
            if geometry:
                # plan 11 G-1: the view's straight lines — the contour the dimension lines must keep their distance
                # from and must not cross (the 2.307 layout checks); at most 300, the rest is not read
                lines: list[list[float]] = []
                for o in as_list(cast(v, "IDrawingContainer").Objects(1)):
                    if len(lines) >= 300:
                        break
                    q = cast(o, "ILineSegment")
                    lines.append([round(q.X1, 3), round(q.Y1, 3), round(q.X2, 3), round(q.Y2, 3)])
                if lines:
                    row["lines"] = lines
                # verification 87 (lesson 33): the arcs with their DIRECTION — a drawing or fragment arc drawn
                # counter-clockwise vs clockwise is different geometry, and reading only a1/a2 hides it
                arcs: list[dict[str, Any]] = []
                for o in as_list(cast(v, "IDrawingContainer").Objects(3)):
                    if len(arcs) >= 100:
                        break
                    q = try_cast(o, "IArc")
                    if q is None:
                        continue
                    arcs.append({"xc": round(float(q.Xc), 3), "yc": round(float(q.Yc), 3),
                                 "r": round(float(q.Radius), 3), "a1": round(float(q.Angle1), 4),
                                 "a2": round(float(q.Angle2), 4),
                                 "ccw": not bool(q.Direction),      # IArc.Direction=True is CLOCKWISE (dbg_arc_dir)
                                 "ref": int(cast(o, "IDrawingObject").Reference)})
                if arcs:
                    row["arcs"] = arcs
            for o in as_list(dc.Objects(40)):        # plan 11 G-3: coordinate dimensions (ГОСТ 2.307 п. 5.50)
                try:
                    tx = cast(o, "IDimensionText")
                    item: dict[str, Any] = {"kind": "ordinate", "value": round(float(tx.NominalValue), 6),
                                            "ref": int(cast(o, "IDrawingObject").Reference),
                                            "orientation": "vertical", "associative": False}
                    pos = cast(o, "IDimension2D").GetTextPosition()
                    if pos and pos[0]:
                        item["text_pt"] = [round(float(pos[1]), 3), round(float(pos[2]), 3)]
                        item["text_size"] = [round(float(tx.Width), 3), round(float(tx.Height), 3)]
                    dims.append(item)
                    n_dims += 1
                except pythoncom.com_error:
                    continue
            row["dimensions"] = dims
            # plan 11 G-6: the roughness signs themselves — the text («Ra 6,3»), the sign type of ГОСТ 2.309
            # (any / removal / no removal), the «(√)» brackets and the shelf's place (IRoughParams, s333)
            roughs: list[dict[str, Any]] = []
            for o in as_list(dc.Objects(16)):            # ksDrRough
                try:
                    ro = cast(o, "IRough")
                    rp = cast(o, "IRoughParams")
                    sign = {"ref": int(cast(o, "IDrawingObject").Reference),
                            "text": clean(rp.RoughParamText.Str).strip() if rp.RoughParamText else "",
                            "method": {0: "any", 1: "removal", 2: "no_removal"}.get(int(rp.SignType),
                                                                                     int(rp.SignType)),
                            "shelf": [round(float(ro.ShelfX), 3), round(float(ro.ShelfY), 3)]}
                    trend = clean(rp.TrendText.Str).strip() if rp.TrendText else ""
                    if trend:
                        sign["trend"] = trend
                    if bool(rp.ShowBrackets):
                        sign["brackets"] = True
                    roughs.append(sign)
                except pythoncom.com_error:
                    continue
            if roughs:
                # the plain list of texts stays under "roughness" (one live test and the review use it); the sign
                # type, the place and the (√) of each sign come here
                row["roughness_signs"] = roughs
            if av is not None and any("points" in dm for dm in dims):
                row["axes"] = self._view_axes(av)
            if n_dims > len(dims):
                row["dimensions_total"] = n_dims
            roughs = cast(v, "ISymbols2DContainer").Roughs
            if roughs.Count:
                row["roughness"] = [clean(cast(roughs.Rough(k), "IRoughParams").RoughParamText.Str)
                                    for k in range(min(roughs.Count, self.DIMS_PER_VIEW))]
            pos = self._positions_read(iv, av, dc)
            if pos:
                row["positions"] = pos
            row.update(self._annotations_read(dc))
            cls = cast(v, "ISymbols2DContainer").CutLines
            if cls.Count:
                row["cut_lines"] = []
                for k in range(cls.Count):
                    cl = cls.CutLine(k)
                    # s372 (backlog open item of pass 54): KOMPAS keeps the requested polyline in Points but DRAWS
                    # a longer arrow line (X1…Y2 run past the outline, ГОСТ 2.305) — so line_in_view is the given
                    # line in model mm, and line_drawn is what KOMPAS put on the sheet's view
                    pts = [round(float(x), 3) for x in list(cl.Points)]
                    row["cut_lines"].append({
                        "letter": clean(cl.Text.Str),
                        "line_in_view": pts,
                        "line_drawn": [round(cl.X1, 3), round(cl.Y1, 3), round(cl.X2, 3), round(cl.Y2, 3)],
                        "ref": int(cast(cl, "IDrawingObject").Reference)})
            views.append(row)
        pm = bool(cast(d, "IKompasDocument2D1").ParametricMode)        # R3 blocker 3 (s170)
        scheme = self.scheme_read(d)                    # plan 10-И П7: УГО with the server's attribute, nets
        if fragment:
            fr = {"backend": "com", "doc": doc, "type": "fragment", "views": views, "parametric_mode": pm,
                  "note": "a fragment: no sheet, no title block; what is drawn by hand is in views[].drawn"}
            if scheme:
                fr["scheme"] = scheme
            return fr
        td = cast(d, "IDrawingDocument").TechnicalDemand
        tt = [ln for ln in clean(td.Text.Str).split("\n") if ln] if td.IsCreated else []
        sr = cast(cast(d, "IDrawingDocument").SpecRough, "ISpecRough")
        rep = {"backend": "com", "doc": doc, "type": "drawing", "sheets": sheets, "views": views,
               "parametric_mode": pm, "technical_requirements": tt,
               "general_roughness": clean(sr.Text) if sr.IsCreated else None,
               "note": "title block: stamp_get / kompas://doc/{doc}/stamp; view numbers go to drw_add_dimension, "
                       "drw_add_section, drw_view_edit"}
        if scheme:
            rep["scheme"] = scheme
        return rep

    VIEW_KINDS = {1: "normal", 2: "arbitrary", 3: "standard", 4: "projection", 5: "arrow view", 6: "remote element",
                  7: "section", 100: "remote element"}

    @staticmethod
    def _annotations_read(dc: Any) -> dict[str, Any]:
        """What else a view carries (plan 09 П.34 / gap Д2: datums, form tolerances, leaders, marking leaders, texts and
        tables were not read at all): datum letters (ksDrBase 17), the count of form-tolerance frames (24), marking
        leaders' text (23), simple and brand leaders (20, 22), free texts (4) and tables (25). Only what exists is
        listed."""
        out: dict[str, Any] = {}
        try:
            datums = [field_text(clean(cast(o, "IBase").Text.Str)).strip() for o in as_list(dc.Objects(17))]
            if datums:
                out["datums"] = datums
            n = len(as_list(dc.Objects(24)))
            if n:
                out["form_tolerances"] = n
            marks = [clean(cast(o, "IMarkLeader").Designation.Str) for o in as_list(dc.Objects(23))]
            if marks:
                out["marker_leaders"] = marks
            for key, types in (("leaders", (20, 22)), ("tables", (25,))):
                n = sum(len(as_list(dc.Objects(t))) for t in types)
                if n:
                    out[key] = n
            texts = [{"ref": int(cast(o, "IDrawingObject").Reference), "text": clean(cast(o, "IText").Str)[:60]}
                     for o in as_list(dc.Objects(4))[:20]]
            if texts:
                out["texts"] = texts
            # R3 cause 8 (s239): the axis lines (type 48; the automatic ones of a view too) with their ends, in the
            # view's own mm — what edit[{ref, extend}] lengthens
            axl = as_list(dc.Objects(48))
            if axl:
                axes_rows = []
                for o in axl[:20]:
                    a_ = cast(o, "IAxisLine")
                    axes_rows.append({"ref": int(cast(o, "IDrawingObject").Reference), "x1": round(a_.X1, 3),
                                      "y1": round(a_.Y1, 3), "x2": round(a_.X2, 3), "y2": round(a_.Y2, 3)})
                out["axis_lines"] = axes_rows
                if len(axl) > 20:
                    out["axis_lines_total"] = len(axl)
            # R3 cause 2 (lesson 11 step 5.10, s215): the centre marks KOMPAS puts on holes by itself (type 42) were
            # not listed, so nothing named the one to delete (drw_view_edit(delete=[ref]) removes it for good)
            marks_c = []
            cm = as_list(dc.Objects(42))
            for o in cm[:20]:
                c = cast(o, "ICentreMarker")
                marks_c.append({"ref": int(cast(o, "IDrawingObject").Reference),
                                "x": round(c.X, 3), "y": round(c.Y, 3)})
            if marks_c:
                out["centre_marks"] = marks_c
                if len(cm) > len(marks_c):
                    out["centre_marks_total"] = len(cm)
            hatches = []
            for o in as_list(dc.Objects(7))[:20]:
                hp = try_cast(o, "IHatchParam")
                hatches.append({"ref": int(cast(o, "IDrawingObject").Reference),
                                **({"angle": hp.HatchAngle, "step": hp.Step} if hp is not None else {})})
            if hatches:
                out["hatches"] = hatches
        except pythoncom.com_error:
            pass
        return out

    @staticmethod
    def _view_axes(av: Any) -> list[list[Any] | None] | None:
        """[horizontal, vertical] of a view as [model axis, sign, view coordinate of the model origin], None where
        the view axis runs along no model axis (an isometric view). Read by projecting the origin and the unit
        vectors (GetProjectionPoint): projection views have no ProjectionName (plan 09 п. 1.3)."""
        try:
            pts = []
            for p in ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)):
                ok_, x, y = av.GetProjectionPoint(*p)
                if not ok_:
                    return None
                pts.append((x, y))
        except pythoncom.com_error:
            return None
        out: list[list[Any] | None] = []
        for k in (0, 1):
            o = pts[0][k]
            hit = [(name, pts[i + 1][k] - o) for i, name in enumerate("XYZ") if abs(abs(pts[i + 1][k] - o) - 1) < 1e-6]
            out.append([hit[0][0], 1 if hit[0][1] > 0 else -1, round(o, 4)] if len(hit) == 1 else None)
        return out

    def _drawings_of(self, model_path: str) -> list[dict[str, Any]]:
        """Open drawings with associative views of this model file (best effort)."""
        want = os.path.normcase(os.path.abspath(model_path))
        out = []
        for kd in self._iter_docs():
            if kd.DocumentType != ksDocumentDrawing:
                continue
            try:
                if any(os.path.normcase(os.path.abspath(av.SourceFileName or "")) == want
                       for _, av in self._model_views(kd)):
                    out.append(self._public(kd))
            except pythoncom.com_error:
                continue
        return out

    # bindings a dimension made by drw_add_dimension keeps to the view geometry (s23): a linear one — two
    # ksCMergePoints (its points 0 and 1), a diameter/radius — one ksCAssociation to the circle
    DIM_BINDINGS = {"linear": 2, "diameter": 1, "radius": 1}

    def _dim_values(self, views: list[tuple[int, Any]], unbound: list[str] | None = None) -> dict[str, float]:
        """Dimension values by key; with `unbound`, also collects the keys of dimensions that have fewer bindings
        to the model than they should (one walk, no extra pass)."""
        out: dict[str, float] = {}
        for n, av in views:
            sym = cast(av, "ISymbols2DContainer")
            for coll, item, tag in ((sym.LineDimensions, "LineDimension", "linear"),
                                    (sym.DiametralDimensions, "DiametralDimension", "diameter"),
                                    (sym.RadialDimensions, "RadialDimension", "radius")):
                for j in range(coll.Count):
                    dim = getattr(coll, item)(j)
                    key = f"view{n}.{tag}{j}"
                    out[key] = round(cast(dim, "IDimensionText").NominalValue, 4)
                    if unbound is not None:
                        cons = cast(dim, "IDrawingObject1").Constraints
                        k = 0 if cons is None else len(cons) if isinstance(cons, tuple) else 1
                        if k < self.DIM_BINDINGS[tag]:
                            unbound.append(key)
        return out

    @staticmethod
    def _angles_read(views: list[tuple[int, Any]]) -> dict[tuple[int, int], tuple[float, str]]:
        """(view, index) -> (value, shown text) of the angular dimensions: they are made through API5 and KOMPAS does
        not keep them in step with the model (s98: after a model change and a rebuild the value reads the complement
        and the text is empty) — drw_rebuild compares them before and after (perf de37715 P2)."""
        out: dict[tuple[int, int], tuple[float, str]] = {}
        for n, av in views:
            for j, o in enumerate(as_list(cast(av, "IDrawingContainer").Objects(10))):
                tx = cast(o, "IDimensionText")
                out[(n, j)] = (round(tx.NominalValue, 3), clean(tx.NominalText.Str))
        return out

    def _sheet_print(self, d: Any) -> tuple | None:
        """What a hand on the sheet would change: the views and the number of objects in each (plan 09 П.8). Two
        equal prints = nobody drew, moved a view or added a dimension in between; None when unreadable."""
        try:
            coll = self._views(d)
            out = []
            for i in range(coll.Count):
                v = cast(coll.View(i), "IView")
                out.append((int(v.Number), int(v.ObjectCount), round(v.X, 3), round(v.Y, 3), round(v.Scale, 6)))
            td = cast(d, "IDrawingDocument").TechnicalDemand
            return (tuple(out), clean(td.Text.Str) if td.IsCreated else "")
        except pythoncom.com_error:
            return None

    def drw_rebuild(self, doc: str, save: bool = False) -> dict[str, Any]:
        """Bring a drawing's associative views AND dimension values up to date with the saved models. In-session
        Rebuild/RebuildViews redraw the views but keep the old dimension values (s18); closing the drawing and
        reopening it with HideMessage=ksHideMessageYes (= «Да» to «Перестроить чертеж?») updates both (s18b)."""
        d, kd = self._drawing(doc, "drw_rebuild")
        self._guard_modal()
        self._guard_user_busy(d)
        if kd.DocumentType != ksDocumentDrawing:
            raise KompasMcpError(Code.VALIDATION, "drw_rebuild works on drawings (.cdw)")
        path = kd.PathName
        if not path:
            raise KompasMcpError(Code.VALIDATION, "the drawing has never been saved",
                                 hint="save it with doc_save(path=…) first: the rebuild reopens the file")
        # plan 09 П.8 / gap Б3: a drawing KOMPAS rebuilt while doc_open opened it reads «changed» with no edit of
        # anyone's — closing it loses nothing the reopen does not redo
        printed = self._rebuilt_on_open.get(os.path.normcase(path))
        rebuilt_only = printed is not None and printed == self._sheet_print(d)   # nobody drew on it since
        if kd.Changed and not save and not rebuilt_only:
            raise KompasMcpError(Code.CONFIRMATION_REQUIRED, "the drawing has unsaved changes",
                                 hint="ask the user, then call again with save=true (the drawing is saved, closed "
                                      "and reopened)", details=self._public(kd))
        typed = self._typed_views(d)
        views = [(n, av) for n, _, av in typed]
        if not views:
            raise KompasMcpError(Code.VALIDATION, "the drawing has no associative views")
        # a destroyed view keeps the path of its model as a stale label (s249): not a source of this drawing
        sources = sorted({av.SourceFileName for _, t, av in typed if _shows_model(t, av)})
        warnings = []
        src_keys = {os.path.normcase(s) for s in sources}
        for m in self._iter_docs():
            if m.DocumentType in DOCS_3D and m.Changed and os.path.normcase(m.PathName or "") in src_keys:
                warnings.append(f"{os.path.basename(m.PathName)} has UNSAVED changes: the drawing shows the saved "
                                "file — doc_save the model, then drw_rebuild again")
        warnings += [f"{s} does not exist" for s in sources if not os.path.isfile(s)]
        unbound_before: list[str] = []
        before = self._dim_values(views, unbound_before)
        angles_before = self._angles_read(views)
        if kd.Changed and (save or not rebuilt_only):     # a rebuild on open is redone by the reopen: no save
            self.doc_save(doc)
        try:                                              # «… СБ» / «Сборочный чертеж» do not follow the model
            doc_code = self._doc_code_read(kd)            # by themselves (П.26): written again after the reopen
        except (pythoncom.com_error, KeyError, KompasMcpError):
            doc_code = {}
        try:                                              # «См. табл.» of a group drawing (П.26): the reopen fills
            mass_cell = clean(kd.LayoutSheets.Item(0).Stamp.Text(5).Str)   # the model's mass back in
        except pythoncom.com_error:
            mass_cell = ""
        app = self.app()
        if self._close_answering(kd)[0] is False:         # Т.6: no «Перестроить чертеж?» left by the close
            raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS refused to close the drawing", details=self._kerr())
        with self._answering(app, ksHideMessageYes):      # «Да» to «Перестроить чертеж?»
            nd = app.Documents.Open(path, True, False)
        if nd is None:
            raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS could not reopen {path}", details=self._kerr())
        nk = cast(nd, "IKompasDocument")
        self._rebuilt_on_open.pop(os.path.normcase(path), None)
        if nk.Changed:
            self._rebuilt_on_open[os.path.normcase(path)] = self._sheet_print(nd)
        new_views = self._assoc_views(nd)                 # one pass per document (perf 37c7421)
        unbound: list[str] = []
        after = self._dim_values(new_views, unbound)
        for key, (val, text) in self._angles_read(new_views).items():
            was = angles_before.get(key)
            if was is not None and was != (val, text):
                warnings.append(f"angular dimension {key[1]} in view {key[0]} did not follow the model: it read "
                                f"{was[0]:g}° «{was[1]}», now {val:g}° «{text}» — delete it (drw_view_edit "
                                "delete=[ref]) and add it again with drw_add_dimension (an angle made through API5 "
                                "is not kept in step with the model)")
        changed = {k: {"before": before.get(k), "after": v} for k, v in after.items() if before.get(k) != v}
        invalid = [n for n, av in new_views if not av.Valid]
        if invalid:
            warnings.append(f"views {invalid} lost their model geometry (model edited/renamed?)")
        # plan 09 П.10 / gap Б5: dimensions the drawing's author never bound were explained as «the change replaced
        # the edge» — three times in lesson 07. Only those bound before the rebuild and not after lost a binding.
        lost = [k for k in unbound if k not in set(unbound_before)]
        never = [k for k in unbound if k in set(unbound_before)]
        if lost:
            # s23: the views DO follow the model; a dimension whose edge/face the change replaced (e.g. a cut makes a
            # new end face) loses that binding and keeps its old value. KOMPAS's own F5/«Перестроить» and a manual
            # reopen do not re-attach it (checked with the user); in some runs KOMPAS re-binds it by itself
            warnings.append(f"dimensions {lost} lost their binding to the model (the change replaced the edge/"
                            "face they were attached to): the views are up to date, but these values are stale — "
                            "delete them and add them again with drw_add_dimension, or ask the user to re-attach "
                            "them in KOMPAS")
        if never:
            # protocols 52, 60 (B65): «put on by hand by the drawing's author» about dimensions this server had put
            # on (to points with no edge) — who put them is not known, only that they are not bound
            warnings.append(f"{len(never)} dimension(s) were not bound to the model before the rebuild either (put "
                            "on points with no model edge, or by hand): their values are what was typed or measured "
                            "then — check them against the model")
        if doc_code.get("code") or doc_code.get("doc_name"):
            m = self._open_by_path(sources[0]) if sources else None
            top = None
            if m is not None:
                try:
                    top = self._top_part(m)[1]
                except (pythoncom.com_error, KompasMcpError):
                    top = None
            if top is None:
                warnings.append("the document code / name (" + " / ".join(
                    x for x in (doc_code.get("code"), doc_code.get("doc_name")) if x) + ") were kept as they were: "
                    "open the model to bring them onto its current designation and name")
            else:
                mark, nm = clean(top.Marking).strip(), clean(top.Name).strip()
                if mark != doc_code.get("base") or nm != doc_code.get("name_base"):
                    self._doc_code_write(nk, doc_code.get("code"), doc_code.get("doc_name"), base=mark,
                                         name_base=nm)
                    nk.LayoutSheets.Item(0).Stamp.Update()
                    warnings.append(f"the title block took the model's new designation / name: «{mark}» «{nm}» "
                                    f"with «{doc_code.get('code', '')}» «{doc_code.get('doc_name', '')}»")
        if self.SEE_TABLE_RE.fullmatch(mass_cell.strip()):
            st = nk.LayoutSheets.Item(0).Stamp
            if clean(st.Text(5).Str) != mass_cell:
                st.Text(5).Str = mass_cell
                st.Update()
        res = {"backend": "com", "document": self._public(nk), "models": sources, "dimensions": after,
               "changed_dimensions": changed, "unbound_dimensions": unbound, "lost_binding": lost,
               "unsaved": bool(nk.Changed),
               "note": "rebuilt from the saved models" + ("; save it with doc_save" if nk.Changed else "")}
        if warnings:
            res["warnings"] = warnings
        return res
