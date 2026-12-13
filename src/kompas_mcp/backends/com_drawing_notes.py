"""Drawings: position leaders and the technical requirements with the general roughness sign."""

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
    pythoncom,
    try_cast,
)
from .com_drawing import (
    _turn,
    leader_problems,
    place_shelves_sides,
)


class DrawingNoteOps:
    """Mixin for ComBackend: drw_add_positions and drw_tech_requirements."""

    @keeps_doc_front
    def _add_positions_across_views(self, doc: str, d: Any, items: list[dict[str, Any]], side: str,
                                    gap: float, offset: float, clear: bool) -> dict[str, Any]:
        """Each item on SOME view that shows its component (pass 88/89: one view does not show the inside parts).
        Items need `component`; the first view (by number) whose FindFace answers that component keeps the leader."""
        coll = self._views(d)
        av_views = []
        for k in range(coll.Count):
            iv = cast(coll.View(k), "IView")
            av = self._model_view(iv)
            if av is not None:
                av_views.append((int(iv.Number), av))
        plan: dict[int, list[dict[str, Any]]] = {}
        warnings: list[str] = []
        for i, it in enumerate(items):
            ref = str(it.get("component") or "").strip()
            pos = str(it.get("position") or "").strip()
            if not ref:
                raise KompasMcpError(Code.VALIDATION, f"items[{i}]: across_views needs component, not point",
                                     changed="no")
            placed = None
            for n, av in av_views:
                src = clean(av.SourceFileName or "")
                model = self._open_by_path(src) if hasattr(self, "_open_by_path") and src else None
                if model is None:
                    continue
                try:
                    point, shown = self._visible_point_on_component(av, cast(model, "IKompasDocument3D"), ref, n)
                except KompasMcpError:
                    continue
                if shown:
                    placed = (n, point)
                    break
            if placed is None:
                warnings.append(f"position {pos}: no view of the drawing shows this component")
                continue
            n, point = placed
            item = {"position": pos, "point": point}
            if it.get("shelf"):
                item["shelf"] = it["shelf"]
            plan.setdefault(n, []).append(item)
        res: dict[str, Any] = {"backend": "com", "doc": doc, "leaders": [],
                               "across_views": {str(n): len(v) for n, v in sorted(plan.items())},
                               "note": "each leader went to the first view (by number) that shows its component"}
        for n, its in sorted(plan.items()):
            r = self.drw_add_positions(doc, n, its, side, gap, offset, None, clear)
            res["leaders"] += [{**L, "view": n} for L in r.get("leaders") or []]
            warnings += r.get("warnings") or []
        if warnings:
            res["warnings"] = warnings
        return res

    def drw_add_positions(self, doc: str, view: int, items: list[dict[str, Any]] | None = None, side: str = "right",
                          gap: float = 10.0, offset: float = 15.0, refdes: str | None = None,
                          clear: bool = False, across_views: bool = False) -> dict[str, Any]:
        """Position leaders (линии-выноски позиций, ГОСТ Р 2.109-2023) on an associative view (spike s22): Leaders.Add(
        ksDrPosLeader) -> IPositionLeader.Positions + IBranchs (arrow point, shelf X0/Y0). Arrow points are MODEL
        points projected onto the view. Shelves are lined up in one column (side left/right) or row (top/bottom),
        or (auto) a column on each side for the arrows nearer to it; outside the view, ordered like the arrows so
        the leader lines do not cross; item.shelf ([x, y] sheet mm) overrides. One Ctrl+Z for the call."""
        if refdes is not None:                     # plan 10-И П3: designators of a board unit (com_drawing_refdes)
            if items:
                raise KompasMcpError(Code.VALIDATION, "refdes takes no items: the designators come from the model")
            return self._add_refdes(doc, view, refdes)
        d, kd = self._drawing(doc)
        self._guard_modal()
        self._guard_user_busy(d)
        if not items and not clear:
            raise KompasMcpError(Code.VALIDATION, "items is empty")
        if side not in ("right", "left", "top", "bottom", "auto"):
            raise KompasMcpError(Code.VALIDATION, "side: right | left | top | bottom | auto")
        if across_views:
            if refdes is not None:
                raise KompasMcpError(Code.VALIDATION, "across_views takes no refdes", changed="no")
            if not items:
                raise KompasMcpError(Code.VALIDATION, "across_views needs items with component", changed="no")
            return self._add_positions_across_views(doc, d, items, side, gap, offset, clear)
        base = self._views(d).ViewByNumber(int(view))
        if base is None:
            raise KompasMcpError(Code.NOT_FOUND, f"view {view} not found", hint="inspect_model lists the views")
        cleared = self._clear_positions(d, base) if clear else []
        if clear and not items:                      # verification 88: there was no way to re-place a leader
            return {"backend": "com", "doc": doc, "view": int(view), "cleared": cleared,
                    "note": "the position leaders of this view are gone; place the new ones with items"}
        if cleared:
            pass
        av = self._model_view(base)
        if av is None:
            # r3 cause 3 (lessons 22/5, 32/12, 33/5; s219 / s220): a view drawn by hand or the sheet itself — the
            # leaders go by sheet points to the objects of the drawing's own specification
            return self._add_positions_by_hand(doc, d, int(view), base, items, side, gap, offset)
        v = cast(base, "IView")
        scale = float(v.Scale) or 1.0
        vx, vy = float(v.X), float(v.Y)                    # read once (perf 574f6de)
        # protocol 60 (lesson 8, A62 / A63): on a view turned 180° side=left put the shelves on the right, mirrored
        # — the layout is made in the sheet's directions about the view's origin (the view box already is), the
        # leader is written in the view's own turned frame
        turn = float(v.Angle or 0.0)
        ann0 = self._annotation_refs(d, int(view), (), self.POS_TYPES)
        hidden_note: list[str] = []
        arrows = []
        for i, it in enumerate(items):
            p = it.get("point")
            pos = str(it.get("position", "")).strip()
            if not pos:
                raise KompasMcpError(Code.VALIDATION, f"items[{i}].position is empty")
            if it.get("object"):
                raise KompasMcpError(Code.VALIDATION, f"items[{i}].object is for a view with no model or the sheet")
            if it.get("component"):
                if p:
                    raise KompasMcpError(Code.VALIDATION, f"items[{i}]: give point or component, not both")
                src = clean(av.SourceFileName or "")
                model = self._open_by_path(src) if hasattr(self, "_open_by_path") and src else None
                if model is None:
                    raise KompasMcpError(Code.VALIDATION, f"items[{i}].component: the view's model {src} is not "
                                         "open", changed="no", hint="doc_open the assembly first")
                p, shown = self._visible_point_on_component(av, cast(model, "IKompasDocument3D"),
                                                            str(it["component"]), int(view))
                if not shown:
                    hidden_note.append(f"position {pos or i}: the component is not visible in view {view} — the "
                                       "arrow will fall on another part (use a view that shows it or item.point)")
            if not isinstance(p, (list, tuple)) or len(p) != 3:
                raise KompasMcpError(Code.VALIDATION, f"items[{i}].point must be [x, y, z] model mm")
            ok_, xv, yv = av.GetProjectionPoint(*(float(c) for c in p))
            if not ok_:
                raise KompasMcpError(Code.KOMPAS_ERROR, f"could not project items[{i}].point onto view {view}")
            arrows.append((float(xv), float(yv)))
        own = arrows                                       # the view's own frame: what KOMPAS takes
        arrows = [_turn(a, turn) for a in own]             # the sheet's directions
        box = self._view_box(d, v)
        if box is None:
            xs, ys = [a[0] for a in arrows], [a[1] for a in arrows]
            box = (min(xs), min(ys), max(xs), max(ys))
        fixed = {i: ((float(it["shelf"][0]) - vx) / scale, (float(it["shelf"][1]) - vy) / scale)
                 for i, it in enumerate(items) if it.get("shelf")}
        labels = [str(it["position"]).strip() for it in items]
        try:
            w, h, zones = self._sheet_geometry(d, with_tt=True, reserve_tt=True)
        except pythoncom.com_error:
            w, h, zones = 297.0, 210.0, []
        coll = self._views(d)
        for k in range(coll.Count):                  # other views are not a place for a shelf either (ux review)
            ov = cast(coll.View(k), "IView")
            if ov.ViewType == 0 or int(ov.Number) == int(view):
                continue
            r = self._group_box(d, [int(ov.Number)])
            if r is not None:
                zones.append(("VIEW_OVERLAP", f"view «{clean(ov.Name)}»", r))
        try:
            auto_shelves, left_ids, layout_note = place_shelves_sides(arrows, labels, fixed, box, side,
                                                                      offset / scale, gap / scale, (vx, vy), scale,
                                                                      w, h, zones)
        except ValueError as e:
            raise KompasMcpError(Code.VALIDATION, f"the position shelves do not fit inside the frame: {e}",
                                 hint="move the view (drw_view_edit x/y) away from the edge or reduce its scale; or "
                                      "give item.shelf=[x, y] inside the frame (x 20…, y 5…, off the title "
                                      "block)") from None
        shelves = {**auto_shelves, **fixed}
        sym = cast(base, "ISymbols2DContainer")
        made: list[Any] = []
        out = []
        with self._undo_2d(d):
            try:
                leaders = sym.Leaders
                for i, it in enumerate(items):
                    ld = leaders.Add(21)                               # ksDrPosLeader
                    if ld is None:
                        raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS could not add a position leader",
                                             details=self._kerr())
                    made.append(ld)
                    br = cast(ld, "IBranchs")
                    br.X0, br.Y0 = _turn(shelves[i], -turn)
                    br.AddBranchByPoint(0, *own[i])
                    pl = cast(ld, "IPositionLeader")
                    # the shelf's side is the view's: on a view turned past 90° the sheet's left is its right
                    if (i in left_ids) != (math.cos(math.radians(turn)) < 0):
                        pl.ShelfDirection = -1                         # ksLSLeft
                    label = str(it["position"]).strip()
                    pl.Positions.Str = label
                    if not cast(ld, "IBaseLeader").Update():
                        raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS rejected the leader for position "
                                             f"{it['position']}", details=self._kerr())
                    sx, sy = shelves[i]
                    out.append({"position": label,
                                "arrow": [round(vx + arrows[i][0] * scale, 2), round(vy + arrows[i][1] * scale, 2)],
                                "shelf": [round(vx + sx * scale, 2), round(vy + sy * scale, 2)]})
                link_why = None
                link_rows: list[dict[str, str]] = []
                if clean(av.SourceFileName or "").lower().endswith(".a3d"):
                    pairs = [(o["position"], ld) for o, ld in zip(out, made, strict=True)]
                    linked, link_why, link_rows = self._link_positions(d, pairs)
                    for o, ok in zip(out, linked, strict=True):
                        o["linked"] = ok
            except Exception:
                for ld in made:
                    try:
                        cast(ld, "IBaseLeader").Delete()
                    except pythoncom.com_error:
                        pass
                raise
        warnings = list(hidden_note)
        # protocol 55 (lesson 31, B29 / B33): the number of ANOTHER part went ok and linked — the arrow's part is
        # checked against the linked object when the assembly is open (the review's own check). Pass 88/89 showed the
        # check must run whenever the parts are readable, not only when the LINKING reported a row: 24 leaders were
        # placed and the mismatch surfaced only in the later review. Same comparison as the review's.
        try:
            from ..review import position_part_findings
            mine = {int(cast(ld, "IDrawingObject").Reference) for ld in made}
            lds = self._positions_read(v, av, cast(base, "IDrawingContainer"), parts=True, only=mine)
            descr0, _made0 = self._drawing_descr(d)
            rows0 = self._spec_rows_com(d, descr=descr0) if descr0 is not None else []
            if lds and rows0:
                warnings += [f["message"] for f in position_part_findings(lds, rows0)]
            elif link_rows:
                warnings += [f["message"] for f in position_part_findings(lds, link_rows)]
        except (pythoncom.com_error, KompasMcpError):
            pass
        loose = [o["position"] for o in out if o.get("linked") is False]
        if loose:
            warnings.append(f"positions {loose} are plain text, not linked to the specification — they will not "
                            f"follow a new order" + (f": {link_why}" if link_why else ""))
        dup = sorted({o["position"] for o in out if [x["position"] for x in out].count(o["position"]) > 1})
        if dup:
            warnings.append(f"positions {dup} appear more than once")
        if layout_note:
            warnings.append(layout_note)
        # В.3: what KOMPAS really drew (shelf + text + line), not our estimate
        warnings += [i["message"] for i in self._annotation_issues(d, [int(view)], ann0)]
        warnings += leader_problems(out, left_ids)
        # protocol 55 (lesson 31, B30 / B33): a new shelf 14 mm from one ALREADY on the view — ok here, ANNOTATION_
        # OVERLAP in the review: the new leaders are checked against all of the view's
        if len(out) < sum(1 for _ in as_list(cast(base, "IDrawingContainer").Objects(21))):
            import re as _re
            new = {o["position"] for o in out}
            for i_ in self._leader_clash_issues(d, [int(view)]):
                m_ = _re.search(r"positions (\S+) and (\S+)", i_["message"])
                names = set(m_.groups()) if m_ else set()
                if names & new and i_["message"] not in warnings:
                    warnings.append(i_["message"])
        note = "positions come from spec_create rows; check the layout with view_capture"
        if any(o.get("linked") for o in out):
            note += ("; linked leaders hold the number of their specification object — after spec_create orders the "
                     "rows anew, drw_rebuild renumbers them")
        res = {"backend": "com", "doc": doc, "view": int(view), "leaders": out, "note": note}
        if warnings:
            res["warnings"] = warnings
        return res

    def _clear_positions(self, d: Any, base: Any) -> list[dict[str, Any]]:
        """Delete the position leaders of a view (verification 88: a placed leader could not be re-placed — the only
        way was doc_close(discard_changes) and start again). Returns what was deleted: position text, arrow and ref."""
        dc = cast(base, "IDrawingContainer")
        out: list[dict[str, Any]] = []
        with self._undo_2d(d):
            for o in as_list(dc.Objects(21)):
                pl = try_cast(o, "IPositionLeader")
                item: dict[str, Any] = {"ref": int(cast(o, "IDrawingObject").Reference)}
                if pl is not None:
                    item["position"] = field_text(clean(pl.Positions.Str)).strip()
                if cast(o, "IDrawingObject").Delete():
                    out.append(item)
        return out

    def _load_part(self, p7: Any, depth: int = 0) -> None:
        """Load a component's geometry (and its sub-assemblies') before reading it: an assembly opens lazily and the
        same drawing then reports a different set of «not visible» components on every run (pass 89, spike s352)."""
        if depth > 4:
            return
        try:
            p7.Load()
        except (pythoncom.com_error, AttributeError, TypeError):
            pass
        try:
            for b in as_list(p7.Parts):
                sub = try_cast(b, "IPart7")
                if sub is not None:
                    self._load_part(sub, depth + 1)
        except (pythoncom.com_error, AttributeError, TypeError):
            pass

    def _visible_point_on_component(self, av: Any, d3: Any, comp_ref: str,
                                    view: int) -> tuple[list[float], bool]:
        """A MODEL point of the component that the view actually shows (pass 88/89: arrows placed on a bbox centre
        landed on other parts — 18 POSITION_WRONG_PART). The component's solid boxes are asked first (centre, then
        the six face centres); IAssociationView.FindFace decides whether the view sees that part there."""
        from ..handles import parse_obj
        kd1 = cast(d3, "IKompasDocument1")
        oref = parse_obj(comp_ref, self.gen)
        obj = kd1.FindObjectById(oref.kompas_id, None)
        if obj is None:
            raise KompasMcpError(Code.NOT_FOUND, f"component {comp_ref} is not in this assembly", changed="no",
                                 hint="inspect_model(sections=['components']) lists the obj: handles")
        p7 = try_cast(obj, "IPart7")
        if p7 is None:
            raise KompasMcpError(Code.VALIDATION, f"{comp_ref} is not a component", changed="no")
        iv_own = try_cast(av, "IView")
        if iv_own is not None and int(iv_own.ViewType) == 7:
            # a section view: FindFace answers the housing, not the cut face (spike s356) — the visibility search
            # cannot be trusted there, so such a view never counts as «shows the component»
            raise KompasMcpError(Code.VALIDATION, "a section view does not answer FindFace reliably", changed="no")
        # an assembly opens lazily: a part's geometry is not there until it is loaded, and the same drawing then
        # answers «no visible point» for a different set of components each time (pass 89: 1, 3, 5, 7). Load it and
        # its sub-assemblies unconditionally - LoadState is not a reliable gate
        self._load_part(p7)
        lo = [1e30, 1e30, 1e30]
        hi = [-1e30, -1e30, -1e30]
        try:
            for b in as_list(p7.Parts):
                bp = cast(b, "IPart7")
                ok, x1, y1, z1, x2, y2, z2 = bp.GetGabarit(False, True)
                if ok:
                    lo = [min(lo[0], x1), min(lo[1], y1), min(lo[2], z1)]
                    hi = [max(hi[0], x2), max(hi[1], y2), max(hi[2], z2)]
        except (pythoncom.com_error, AttributeError):
            pass
        if lo[0] > hi[0]:
            ok, x1, y1, z1, x2, y2, z2 = p7.GetGabarit(False, False)
            if not ok:
                raise KompasMcpError(Code.VERIFY_FAILED, f"could not read the size of {comp_ref}", changed="no")
            lo, hi = [x1, y1, z1], [x2, y2, z2]
        centre = [(lo[i] + hi[i]) / 2 for i in range(3)]
        cands = [centre]
        for axis in range(3):
            for side in (lo[axis], hi[axis]):
                p = list(centre)
                p[axis] = side
                cands.append(p)
        a3 = cast(d3, "IKompasDocument3D")
        # a part cut by a SECTION shows its cut face on the cutting plane, not its outer faces: a grid inside the box
        # is asked after the centre and the six face centres failed (pass 89: Втулка/Подшипник/Штифт were «not visible»
        # in every view, although the section В-В cuts the pin)
        for k in (0.25, 0.5, 0.75):
            for m in (0.25, 0.5, 0.75):
                for q in (0.25, 0.5, 0.75):
                    cands.append([lo[0] + (hi[0] - lo[0]) * k, lo[1] + (hi[1] - lo[1]) * m,
                                  lo[2] + (hi[2] - lo[2]) * q])
        seen: set[tuple[float, float, float]] = set()
        for p in cands:
            key = (round(p[0], 6), round(p[1], 6), round(p[2], 6))
            if key in seen:
                continue
            seen.add(key)
            ok, xv, yv = av.GetProjectionPoint(float(p[0]), float(p[1]), float(p[2]))
            if not ok:
                continue
            f = av.FindFace(float(xv), float(yv), a3)
            if f is not None and try_cast(cast(f, "IModelObject").Part, "IPart7") is not None:
                got = cast(cast(f, "IModelObject").Part, "IPart7")
                if int(got.Reference) == int(p7.Reference):
                    return [round(float(c), 3) for c in p], True
        # the component is hidden in this view (inside, behind another): the leader still goes SOMEWHERE — the
        # projected centre — and the answer says it will point at another part
        ok, xv, yv = av.GetProjectionPoint(float(centre[0]), float(centre[1]), float(centre[2]))
        if not ok:
            raise KompasMcpError(Code.VALIDATION, f"could not project {comp_ref} onto view {view}", changed="no")
        return [round(float(c), 3) for c in centre], False

    def _add_positions_by_hand(self, doc: str, d: Any, view: int, base: Any, items: list[dict[str, Any]],
                               side: str = "right", gap: float = 10.0, offset: float = 15.0) -> dict[str, Any]:
        """Position leaders on a view with no model (or on the sheet, view 0): item {object | position, point: [x, y]
        sheet mm (the arrow), shelf?: [x, y]}. `object` names an object of the drawing's own specification (its
        designation, name or position); the number the table gives it is the leader's text and the leader is
        included into the object, so it follows the object's number (s220)."""
        sds = cast(d, "IKompasDocument2D").SpecificationDescriptions
        if not sds.Count:
            raise KompasMcpError(Code.VALIDATION, "the drawing has no specification of its own", changed="no",
                                 hint="spec_edit(attach=[part files]) makes its «Детали» objects, "
                                      "spec_edit(on_sheet=true) puts the table on the sheet and counts positions")
        descr = cast(sds.Active, "ISpecificationDescription")
        bo = descr.BaseObjects
        v = cast(base, "IView")
        by_sheet = int(v.ViewType) == 0
        scale = 1.0 if by_sheet else (float(v.Scale) or 1.0)
        vx, vy = (0.0, 0.0) if by_sheet else (float(v.X), float(v.Y))
        plan = []
        index = self._spec_index(bo)
        for i, it in enumerate(items):
            bad = set(it) - {"object", "position", "point", "shelf"}
            p = it.get("point")
            if bad or not (isinstance(p, (list, tuple)) and len(p) == 2
                           and all(isinstance(c, (int, float)) for c in p)):
                raise KompasMcpError(Code.VALIDATION, f"items[{i}]: {{object | position, point: [x, y] sheet mm, "
                                     "shelf?}" + (f" - unknown {sorted(bad)}" if bad else ""), changed="no")
            key = str(it.get("object") or it.get("position") or "").strip()
            if not key:
                raise KompasMcpError(Code.VALIDATION, f"items[{i}]: object (or position) is empty", changed="no")
            o = self._spec_object_of(bo, key, index)
            label = clean(cast(o.Columns.Column(3, 1, 0), "ISpecificationColumn").Text.Str).strip()
            if not label:
                raise KompasMcpError(Code.VALIDATION, f"items[{i}]: «{key}» has no position yet", changed="no",
                                     hint="spec_edit(on_sheet=true): the table counts the positions")
            arrow = (float(p[0]), float(p[1]))
            plan.append((label, arrow, tuple(float(c) for c in it["shelf"]) if it.get("shelf") else None, o))
        # pass 64 (group B, B55): the shelves stood at the arrow +25, +20 — on the dimensions, in no column. They are
        # laid out as on a view of a model (place_shelves): one column / row beside the figure, off the frame margins,
        # the title block, the technical requirements and the other views
        labels = [p_[0] for p_ in plan]
        arrows_v = [((a_[0] - vx) / scale, (a_[1] - vy) / scale) for _, a_, _, _ in plan]
        fixed = {k: ((s_[0] - vx) / scale, (s_[1] - vy) / scale) for k, (_, _, s_, _) in enumerate(plan) if s_}
        box = None if by_sheet else self._view_box(d, v)
        if box is None:
            coll_ = self._views(d)
            nums = [int(cast(coll_.View(k), "IView").Number) for k in range(coll_.Count)
                    if int(cast(coll_.View(k), "IView").ViewType) != 0]
            box = self._group_box(d, nums) if (by_sheet and nums) else None
        if box is None:
            xs, ys = [a_[0] for a_ in arrows_v], [a_[1] for a_ in arrows_v]
            box = (min(xs), min(ys), max(xs), max(ys))
        try:
            w, h, zones = self._sheet_geometry(d, with_tt=True, reserve_tt=True)
        except pythoncom.com_error:
            w, h, zones = 297.0, 210.0, []
        coll2 = self._views(d)
        for k in range(coll2.Count):
            ov = cast(coll2.View(k), "IView")
            if ov.ViewType == 0 or int(ov.Number) == int(view):
                continue
            r_ = self._group_box(d, [int(ov.Number)])
            if r_ is not None:
                zones.append(("VIEW_OVERLAP", f"view «{clean(ov.Name)}»", r_))
        try:
            auto_shelves, _left, layout_note = place_shelves_sides(arrows_v, labels, fixed, box, side,
                                                                   offset / scale, gap / scale, (vx, vy), scale, w,
                                                                   h, zones)
        except ValueError as e:
            raise KompasMcpError(Code.VALIDATION, f"the position shelves do not fit inside the frame: {e}",
                                 hint="give item.shelf=[x, y] (sheet mm) inside the frame, off the title block",
                                 changed="no") from None
        plan = [(lb, ar, sh if sh else (vx + auto_shelves[k][0] * scale, vy + auto_shelves[k][1] * scale), o_)
                for k, (lb, ar, sh, o_) in enumerate(plan)]
        sym = cast(base, "ISymbols2DContainer")
        made: list[Any] = []
        out: list[dict[str, Any]] = []
        ann0 = self._annotation_refs(d, view, (), self.POS_TYPES)
        with self._undo_2d(d):
            try:
                for label, arrow, shelf, _o in plan:
                    ld = sym.Leaders.Add(21)                           # ksDrPosLeader
                    if ld is None:
                        raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS could not add a position leader",
                                             details=self._kerr())
                    made.append(ld)
                    br = cast(ld, "IBranchs")
                    br.X0, br.Y0 = (shelf[0] - vx) / scale, (shelf[1] - vy) / scale
                    br.AddBranchByPoint(0, (arrow[0] - vx) / scale, (arrow[1] - vy) / scale)
                    if shelf[0] < arrow[0]:
                        cast(ld, "IPositionLeader").ShelfDirection = -1
                    cast(ld, "IPositionLeader").Positions.Str = label
                    if not cast(ld, "IBaseLeader").Update():
                        raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS rejected the leader for position {label}",
                                             details=self._kerr())
                    out.append({"position": label, "arrow": [round(arrow[0], 2), round(arrow[1], 2)],
                                "shelf": [round(shelf[0], 2), round(shelf[1], 2)]})
                pairs = [(o["position"], ld) for o, ld in zip(out, made, strict=True)]
                linked, why, _rows = self._link_positions(d, pairs)
                for o, ok in zip(out, linked, strict=True):
                    o["linked"] = ok
            except Exception:
                for ld in made:
                    try:
                        cast(ld, "IBaseLeader").Delete()
                    except pythoncom.com_error:
                        pass
                raise
        warnings = []
        loose = [o["position"] for o in out if not o.get("linked")]
        if loose:
            warnings.append(f"positions {loose} are plain text, not linked to the specification"
                            + (f": {why}" if why else ""))
        if layout_note:
            warnings.append(layout_note)
        warnings += [i["message"] for i in self._annotation_issues(d, [view], ann0)]
        res = {"backend": "com", "doc": doc, "view": view, "leaders": out,
               "note": "positions of the drawing's own specification; a linked leader holds its object's number and "
                       "follows it after drw_rebuild"}
        if warnings:
            res["warnings"] = warnings
        return res

    def _general_roughness(self, d: Any, gr: dict[str, Any]) -> dict[str, Any]:
        """«Неуказанная шероховатость» in the top right corner (IDrawingDocument.SpecRough, s37): text, sign type,
        add_sign = the «(√)» meaning «the rest as specified on the views». One Ctrl+Z."""
        text = str(gr.get("text") or "").strip()
        if not text:
            raise KompasMcpError(Code.VALIDATION, "general_roughness needs text, e.g. 'Ra 6,3'")
        with self._undo_2d(d):
            sr = cast(cast(d, "IDrawingDocument").SpecRough, "ISpecRough")
            sr.Text = text
            sr.SignType = self._rough_method(gr.get("method"), "general_roughness")
            sr.AddSign = flag(gr, "add_sign", True)
            sr.AutoPlacement = True
            if not sr.Update():
                raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS rejected the general roughness", details=self._kerr())
        sr = cast(cast(d, "IDrawingDocument").SpecRough, "ISpecRough")
        if not sr.IsCreated or clean(sr.Text) != text:
            raise KompasMcpError(Code.VERIFY_FAILED, "the general roughness did not read back")
        return {"text": clean(sr.Text), "method": {v: k for k, v in self.ROUGH_METHOD.items()}.get(sr.SignType),
                "add_sign": bool(sr.AddSign)}

    def _tt_place(self, d: Any, td: Any, n_lines: int = 1) -> tuple[float, float, float, float] | None:
        """Where KOMPAS cannot find a place for the technical requirements it puts them off the sheet (live, 3 lessons:
        BlocksGabarits (-370, 20, -195, 277)). The block's box is set by hand (s148: an in-sheet box is kept): beside
        the title block at the bottom left when the sheet is wide enough, else above it; 175 mm wide, 8 mm a line. None
        when there is no room or KOMPAS refuses."""
        try:
            w, h, _ = self._sheet_geometry(d)
            ls = cast(d, "IKompasDocument").LayoutSheets.Item(0)
            th = 15.0 if int(round(float(ls.LayoutStyleNumber or 1))) == 2 else 55.0
            bh = max(15.0, 8.0 * (n_lines + 1))
            options = []
            if w - 5 - 185 - 3 - 25 >= 100:                         # room beside the title block
                options.append((25.0, 8.0, min(25.0 + 175.0, w - 5 - 185 - 3), 8.0 + bh))
            options.append((25.0, 5 + th + 3, min(25.0 + 175.0, w - 5), 5 + th + 3 + bh))      # above it
            for box in options:
                if box[3] > h - 5 or box[2] - box[0] < 60:
                    continue
                td.BlocksGabarits = box
                if td.Update() and self._tt_off_sheet(d, td) is None:
                    return box
        except pythoncom.com_error:
            return None
        return None

    @keeps_doc_front
    def drw_tech_requirements(self, doc: str, lines: list[str] | None = None,
                              general_roughness: dict[str, Any] | None = None, numbered: bool = False
                              ) -> dict[str, Any]:
        d, kd = self._drawing(doc)
        self._guard_modal()
        self._guard_user_busy(d)
        if cast(d, "IKompasDocument").ReadOnly:        # pass 68 F68-C5: ok here, refused only at doc_save
            raise KompasMcpError(Code.VALIDATION, "the drawing is open read-only: its technical requirements could "
                                 "not be saved", hint="doc_open(path, read_only=false), then repeat", changed="no")
        if lines is None and not general_roughness:
            raise KompasMcpError(Code.VALIDATION, "give lines and/or general_roughness")
        rough = self._general_roughness(d, general_roughness) if general_roughness else None
        if lines is None:
            return {"backend": "com", "doc": doc, "general_roughness": rough}
        if not lines:                                  # plan 09 Х.5: [] = remove the technical requirements
            td = cast(d, "IDrawingDocument").TechnicalDemand
            before = clean(td.Text.Str) if td.IsCreated else ""
            if td.IsCreated:
                with self._undo_2d(d):
                    td.Delete()
            if cast(d, "IDrawingDocument").TechnicalDemand.IsCreated:
                raise KompasMcpError(Code.VERIFY_FAILED, "the technical requirements are still on the sheet",
                                     changed="unknown")
            res = {"backend": "com", "doc": doc, "before": before, "after": []}
            if rough:
                res["general_roughness"] = rough
            return res
        from ..review import TT_PLACEHOLDER
        blank = [ln for ln in lines if TT_PLACEHOLDER.search(str(ln))]
        if blank:
            raise KompasMcpError(Code.VALIDATION, f"a TT line still looks like a template blank: «{blank[0][:60]}»",
                                 hint="ask the user for the actual value; the server never writes blanks to a "
                                      "drawing", details={"lines": blank[:5]})
        if numbered:     # plan 09 П.29 / gap Е20 (s114): ITextLine.Numbering = 1 — KOMPAS numbers the lines itself
            typed = [ln for ln in lines if re.match(r"\s*\d+[.)]\s", str(ln))]
            if typed:
                raise KompasMcpError(Code.VALIDATION, f"numbered=true numbers the lines itself, «{typed[0][:40]}» "
                                     "already has a number", hint="drop the numbers from the lines or numbered")
        td = cast(d, "IDrawingDocument").TechnicalDemand
        before = clean(td.Text.Str) if td.IsCreated else ""
        with self._undo_2d(d):
            txt = td.Text
            if td.IsCreated:
                txt.Clear()
            for line in lines:
                tl = txt.Add()
                parts = self._tt_parts(str(line))
                tl.Str = parts[0][1]
                for kind, s_ in parts[1:]:                 # Г6 (s155): a fraction = numerator, denominator, end
                    it = tl.Add()
                    it.ItemType = kind
                    it.Str = s_
                if numbered:
                    tl.Numbering = 1
            if not td.Update():
                raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS rejected the technical requirements",
                                     details=self._kerr())
        raw = [ln for ln in clean(td.Text.Str).split("\n") if ln]
        after = [self._TT_FRACTION_READ.sub(r"{{\1|\2}}", ln) for ln in raw]
        # plan 09 П.5 / gap А12: KOMPAS wraps a long line into two text lines — the text was written and the answer
        # was VERIFY_FAILED with changed=unknown. Compare the words, not the line breaks.
        if " ".join(after).split() != " ".join(clean(x) for x in lines).split():
            raise KompasMcpError(Code.VERIFY_FAILED, "technical requirements did not read back",
                                 details={"read_back": after}, changed="yes")
        res: dict[str, Any] = {"backend": "com", "doc": doc, "before": before, "after": [clean(x) for x in lines]}
        if len(after) != len(lines):
            res["note"] = f"KOMPAS wrapped long lines: {len(lines)} lines take {len(after)} on the sheet"
        off = self._tt_off_sheet(d, td)
        moved_to = self._tt_place(d, td, len(after)) if off else None       # lesson 10/12/13 pass, recipe 9
        if moved_to:
            res["note"] = (res.get("note", "") + f" KOMPAS put the TT off the sheet ({off}); it was moved to "
                           f"x {moved_to[0]:g}…{moved_to[2]:g}, y {moved_to[1]:g}…{moved_to[3]:g} mm").strip()
            off = self._tt_off_sheet(d, td)
        if off:
            # gap А10 (protocol 09): KOMPAS put the text 185 mm left of the frame and the answer was ok
            raise KompasMcpError(
                Code.VERIFY_FAILED, f"KOMPAS placed the technical requirements off the sheet: {off}",
                hint="the text is written; free the strip above the title block (move the views up or the "
                     "dimensions) and call again, or write the TT before drw_create_views",
                details={"tt_box_mm": list(td.BlocksGabarits or ()), "after": after}, changed="yes")
        if moved_to:
            # protocols 51, 62 (lesson 32, A37 / A38): the TT moved «above the title block» lay over a view — only
            # the note said where it went
            coll = self._views(d)
            over = []
            for k in range(coll.Count):
                iv = cast(coll.View(k), "IView")
                if iv.ViewType == 0:
                    continue
                b = self._group_box(d, [int(iv.Number)])
                if b and b[0] < moved_to[2] and moved_to[0] < b[2] and b[1] < moved_to[3] and moved_to[1] < b[3]:
                    over.append(clean(iv.Name) or f"view {iv.Number}")
            if over:
                res.setdefault("warnings", []).append(
                    f"the technical requirements lie over {', '.join(over)}: move the view(s) up (drw_view_edit x/y) "
                    "or give the requirements fewer lines; KOMPAS had no free place for them")
        if rough:
            res["general_roughness"] = rough
        return res
