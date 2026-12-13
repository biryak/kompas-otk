"""Drawings: edits in place - deleting objects by their ref, layers, objects in a frame, moving / turning /
mirroring / trimming / copying drawn geometry, changing a dimension, a cutting line, a text."""

from __future__ import annotations

import logging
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
    keeps_user_doc,
    pythoncom,
    try_cast,
)


class DrawingEditOps:
    """Mixin for ComBackend: the delete and edit branches of drw_view_edit / drw_draw."""

    # what drw_read gives a `ref` for and drw_view_edit(delete=…) removes (DrawingObjectTypeEnum)
    DELETABLE = (("dimension", 9), ("dimension", 10), ("dimension", 13), ("dimension", 14), ("position", 21),
                 ("leader", 20),
                 ("line", 1), ("circle", 2), ("arc", 3), ("text", 4), ("hatch", 7), ("xline", 28),
                 # protocol 57 (lesson 9, A14 / A91): drw_draw answered «delete: drw_view_edit(delete=[ref])» and
                 # these were NOT_FOUND
                 ("base", 17), ("tolerance", 24), ("detail", 47), ("centre", 42), ("axis", 48), ("rough", 16),
                 ("marking", 23))

    def _view_objects(self, v: Any) -> dict[int, tuple[str, Any]]:
        """Reference -> (kind, object) of the deletable / editable objects of a view. The description of an object
        is read only for the ones a call names (_what; perf 32d0977 P3: reading it for every object cost ≈0,2–0,4 s
        on 100 dimensions)."""
        out: dict[int, tuple[str, Any]] = {}
        dc = cast(v, "IDrawingContainer")
        for kind, t in self.DELETABLE:
            for o in as_list(dc.Objects(t)):
                out[int(cast(o, "IDrawingObject").Reference)] = (kind, o)
        io = dc.InsertionObjects                  # pass 67 F-B67-2: an УГО / fragment insertion (drw_draw insert)
        for k in range(int(io.Count)):
            o = io.Item(k)
            out[int(cast(o, "IDrawingObject").Reference)] = ("insert", o)
        cls = cast(v, "ISymbols2DContainer").CutLines
        for k in range(cls.Count):
            cl = cls.CutLine(k)
            out[int(cast(cl, "IDrawingObject").Reference)] = ("cut_line", cl)
        return out

    @staticmethod
    def _what(kind: str, o: Any) -> str:
        """A short description of a view object for the answer: the value, the position number, the letter."""
        if kind == "dimension":
            return f"{round(cast(o, 'IDimensionText').NominalValue, 3):g}"
        if kind == "position":
            return field_text(clean(cast(o, "IPositionLeader").Positions.Str)).strip()
        if kind == "text":
            return clean(cast(o, "IText").Str)[:40]
        if kind == "leader":
            return clean(cast(o, "ILeader").TextOnShelf.Str)[:40]
        if kind in ("line", "circle", "arc", "hatch", "xline", "tolerance", "centre", "axis", "rough"):
            return kind
        if kind == "marking":
            return clean(cast(o, "IMarkLeader").Designation.Str)
        if kind == "base":
            return field_text(clean(cast(o, "IBase").Text.Str)).strip()
        if kind == "detail":
            return field_text(clean(cast(o, "IRemoteElement").TextUp.Str)).strip()
        if kind == "insert":
            return "fragment insertion"
        return clean(cast(o, "ICutLine").Text.Str)

    def _drop_detail_circle(self, coll: Any, name: str) -> dict[str, Any] | None:
        """A detail view («Выносной элемент А») leaves its circle + letter on the base view when the view is deleted
        (live s34, lesson 29 step 16.13): the circle of that letter goes with it."""
        m = re.search(r"Выносной элемент\s+(\S+)", name or "")
        if not m:
            return None
        letter = m.group(1)
        for i in range(coll.Count):
            cont = try_cast(coll.View(i), "ISymbols2DContainer")
            rems = getattr(cont, "RemoteElements", None) if cont is not None else None
            if rems is None:
                continue
            for j in range(rems.Count):
                rem = cast(rems.RemoteElement(j), "IRemoteElement")
                if clean(rem.TextUp.Str).strip() == letter and cast(rem, "IDrawingObject").Delete():
                    return {"kind": "detail_circle", "ref": None, "what": letter}
        return None

    def _drop_view_arrow(self, coll: Any, name: str) -> dict[str, Any] | None:
        """A «Вид по стрелке А» leaves its arrow with the letter on the base view when the view is deleted (pass 64,
        group A, A06 / A59): the arrow of that letter goes with it."""
        m = re.search(r"Вид по стрелке\s+(\S+)", name or "")
        if not m:
            return None
        letter = m.group(1)
        for i in range(coll.Count):
            cont = try_cast(coll.View(i), "ISymbols2DContainer")
            ptrs = getattr(cont, "ViewPointers", None) if cont is not None else None
            if ptrs is None:
                continue
            fetch = getattr(ptrs, "ViewPointer", None) or ptrs.Item
            for j in range(int(ptrs.Count)):
                ptr = cast(fetch(j), "IViewPointer")
                if clean(ptr.Text.Str).strip() == letter and cast(ptr, "IDrawingObject").Delete():
                    return {"kind": "view_arrow", "ref": None, "what": letter}
        return None

    def _drop_cut_line(self, coll: Any, name: str) -> dict[str, Any] | None:
        """A section view («Разрез А-А», «Сечение Б-Б») leaves its cutting line on the base view when the view is
        deleted (protocol 18 / 39, twice): the line of that letter goes with it."""
        m = re.search(r"(?:Разрез|Сечение)\s+(\S+?)\s*-\s*(?:\1)(?!\w)", name or "")
        if not m:
            return None
        letter = m.group(1)
        for i in range(coll.Count):
            cont = try_cast(coll.View(i), "ISymbols2DContainer")
            cls_ = getattr(cont, "CutLines", None) if cont is not None else None
            if cls_ is None:
                continue
            for j in range(cls_.Count):
                cl = cls_.CutLine(j)
                if clean(cl.Text.Str).strip() == letter and cast(cl, "IDrawingObject").Delete():
                    return {"kind": "cut_line", "ref": None, "what": letter}
        return None

    def _drw_delete(self, doc: str, d: Any, view: int, refs: list[int], delete_view: bool) -> dict[str, Any]:
        """Plan 09 П.13 / gap Е1 (8 lessons of 12): a wrong dimension, leader, cutting line or view could not be
        removed — the sheet was made again, up to 51 calls, and a failed try stayed on it. All or nothing, one
        Ctrl+Z: every ref is looked up before anything is deleted; the answer names what went and which views
        went with it (a section view whose cutting line was removed, live s-p13)."""
        coll = self._views(d)
        v = coll.ViewByNumber(view)
        if v is None:
            raise KompasMcpError(Code.NOT_FOUND, f"view {view} not found", hint="inspect_model lists the views")
        iv = cast(v, "IView")
        if delete_view and iv.ViewType == 0:
            raise KompasMcpError(Code.VALIDATION, "the system view (0) cannot be deleted")
        vname = clean(iv.Name)

        def numbers() -> dict[int, str]:
            return {int(cast(coll.View(i), "IView").Number): clean(cast(coll.View(i), "IView").Name)
                    for i in range(coll.Count)}
        views_before = numbers()
        objs = self._view_objects(v) if refs else {}
        missing = [r for r in refs if r not in objs]
        if missing:
            raise KompasMcpError(Code.NOT_FOUND, f"view {view} has no objects with ref {missing}",
                                 hint="refs come from inspect_model on the drawing (dimensions, positions, cut_lines "
                                      "of this view); they change when the drawing is reopened",
                                 changed="no")
        deleted: list[dict[str, Any]] = []
        with self._undo_2d(d):
            for r in refs:
                kind, o = objs[r]
                what = self._what(kind, o)
                if not cast(o, "IDrawingObject").Delete():
                    raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS did not delete the {kind} {what!r} (ref {r})",
                                         details=self._kerr(), hint="Ctrl+Z returns what this call already removed",
                                         changed="yes" if deleted else "no")
                deleted.append({"kind": kind, "ref": r, "what": what})
            if delete_view and not iv.Delete():
                raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS did not delete view {view}", details=self._kerr(),
                                     changed="yes" if deleted else "no")
            if delete_view:
                circle = self._drop_detail_circle(coll, views_before.get(view, ""))
                if circle:
                    deleted.append(circle)
                line = self._drop_cut_line(coll, views_before.get(view, ""))
                if line:
                    deleted.append(line)
                arrow = self._drop_view_arrow(coll, views_before.get(view, ""))
                if arrow:
                    deleted.append(arrow)
        left = self._view_objects(coll.ViewByNumber(view)) if refs and not delete_view else {}
        still = [r for r in refs if r in left]
        views_after = numbers()
        if still or (delete_view and view in views_after):
            raise KompasMcpError(Code.VERIFY_FAILED, "KOMPAS answered «deleted» but these are still there: "
                                 + ", ".join([f"ref {r}" for r in still] + ([f"view {view}"] if delete_view and
                                                                             view in views_after else [])),
                                 hint="Ctrl+Z returns the rest", changed="yes" if deleted else "unknown")
        res: dict[str, Any] = {"backend": "com", "doc": doc, "view": view, "deleted": deleted}
        gone = [{"view": n, "name": views_before[n]} for n in views_before if n not in views_after]
        if delete_view:
            res["view_deleted"] = True
            # protocol 54 (lesson 11, A18 / A19): the view went and the answer said deleted: [] — it is listed
            res["deleted"] = [{"kind": "view", "number": view, "what": vname}, *deleted]
        also = [g for g in gone if g["view"] != view]
        if also:
            res["views_also_deleted"] = also
        # a section view stays when its cutting line goes (s-p13): name it, so it is removed on purpose or kept
        letters = {x["what"] for x in deleted if x["kind"] == "cut_line" and x["what"]}
        orphans = [{"view": n, "name": nm} for n, nm in views_after.items()
                   if any(re.search(rf"\b{re.escape(L)}\s*-\s*{re.escape(L)}\b", nm) for L in letters)]
        notes = [f"view {o['view']} «{o['name']}» stays without its cutting line — remove it with "
                 "delete_view=true if it is not wanted" for o in orphans]
        if letters:      # live recheck Л5 (lesson 11): the section view goes with its line when the file is rebuilt
            notes.append("a section view does not outlive its cutting line: KOMPAS removes it on the next rebuild or "
                         "reopen (inspect_model may still list it until then)")
        if any(x["kind"] == "hatch" for x in deleted):      # Л3
            notes.append("a section's hatching is made by KOMPAS: drw_rebuild brings it back (draw a hatching of "
                         "your own only for what KOMPAS does not hatch)")
        if notes:
            res["warnings"] = notes
        return res

    # a position leader is not here: KOMPAS keeps its text point ON the leader line (live: SetBranchTextPosition
    # with +5 in x slid it 4,31 along the line), so a free move of the shelf is not possible in place
    EDIT_KEYS = {"dimension": {"move", "angle", "tolerance", "deviations", "show",
                               # plan 11 G-2 / spike s321: the ГОСТ 2.307 placement of an existing dimension
                               "text_on_line", "arrow_pos", "text_pos", "text_type", "text_base"}, "position": set(),
                 # r3 cause 8 (lesson 10 Ч2.7, s239): the ends of an axis line — automatic ones of a view too
                 "axis": {"extend"},
                 "cut_line": {"move", "letter", "look"}, "hatch": {"angle", "step"}, "line": set(), "circle": set(),
                 "arc": set(), "text": {"text"}, "xline": set(), "insert": {"variables"}, "leader": {"text"}}

    # ------------------------------------------------------------- 2D.3 (б): edit drawn geometry
    GEOMETRY_TYPES = (1, 2, 3, 4, 5, 7, 28, 31, 32, 33, 36)    # line, circle, arc, text, point, hatch, xline, …

    GEOMETRY_OPS = {"move": ("refs", "dx", "dy"), "rotate": ("refs", "x", "y", "angle"),
                    "mirror": ("refs", "x1", "y1", "x2", "y2", "copy"),
                    # lesson 10/12/13 pass recipes 2 and 3: trim = IKompasDocument2D1.TrimCurve, copy = API5 ksCopyObj
                    "trim": ("refs", "x1", "y1", "x2", "y2"), "copy": ("refs", "dx", "dy", "angle", "scale"),
                    # В9 recipe 6 / Г1: layers — move drawn objects to a layer (made on first use), show / hide it
                    # lesson 19 ЛР 3 step 8 (s216): `box` = a frame on the sheet, the lines of the view inside it
                    "layer": ("name", "refs", "visible", "box", "kinds"),
                    # R3 blocker 8 (lessons 22/7, 32/13, 33 Ф15): «Разрушить» a fragment insertion into its objects
                    "explode": ("refs",)}

    @staticmethod
    def _insertions(v: Any) -> list[Any]:
        """The fragment insertions of a view (the collection is read by Count / Item: iterating it fails)."""
        io = cast(v, "IDrawingContainer").InsertionObjects
        return [io.Item(k) for k in range(int(io.Count))]

    @staticmethod
    def _layer(v: Any, name: str, make: bool = True) -> Any:
        """The view's layer of that name (made when `make`); None when it is absent."""
        lays = cast(v, "IView").Layers
        for k in range(int(lays.Count)):
            la = lays.Layer(k)
            if clean(la.Name) == name:
                return la
        if not make:
            return None
        la = lays.Add()
        la.Name = name
        if not la.Update():
            raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS did not make the layer «{name}»")
        return la

    def _to_layer(self, v: Any, name: str, refs: list[int]) -> None:
        by_ref = {int(cast(o, "IDrawingObject").Reference): o for o in as_list(cast(v, "IDrawingContainer").Objects(0))}
        la = self._layer(v, name)
        for r in refs:
            if r in by_ref:
                cast(by_ref[r], "IDrawingObject").LayerNumber = int(la.LayerNumber)

    BOX_KINDS = {"line": 1, "circle": 2, "arc": 3, "polyline": 31, "ellipse": 32, "nurbs": 33, "polygon": 36,
                 "hatch": 7, "text": 4}

    @keeps_user_doc
    def _refs_in_box(self, d: Any, v: Any, box: Any, kinds: Any, i: int) -> list[int]:
        """Lesson 19 ЛР 3 step 8 (s216): «select the lines behind the cutting plane with a frame and put them on the
        hidden layer». The refs of the view's objects of `kinds` (default: lines, arcs, circles, curves; not hatches or
        texts) whose box (API5 ksGetObjGabaritRect, sheet mm) lies wholly inside box = [x1, y1, x2, y2]."""
        if not (isinstance(box, (list, tuple)) and len(box) == 4 and all(isinstance(c, (int, float)) for c in box)):
            raise KompasMcpError(Code.VALIDATION, f"edit[{i}] (layer): box = [x1, y1, x2, y2], sheet mm")
        names = list(kinds) if kinds else ["line", "circle", "arc", "polyline", "ellipse", "nurbs", "polygon"]
        bad = [n for n in names if n not in self.BOX_KINDS]
        if bad:
            raise KompasMcpError(Code.VALIDATION, f"edit[{i}] (layer): kinds {bad}: use {' | '.join(self.BOX_KINDS)}")
        bx0, bx1 = sorted((float(box[0]), float(box[2])))
        by0, by1 = sorted((float(box[1]), float(box[3])))
        cast(d, "IKompasDocument").Active = True
        k5 = self._k5()
        doc2d = k5.ActiveDocument2D()
        dc = cast(v, "IDrawingContainer")
        out: list[int] = []
        eps = 1e-6
        rp = k5.GetParamStruct(15)                  # one structure for the pass (perf b963134 P3-1)
        for n in names:
            for o in as_list(dc.Objects(self.BOX_KINDS[n])):
                ref = int(cast(o, "IDrawingObject").Reference)
                if not doc2d.ksGetObjGabaritRect(ref, rp):
                    continue
                b, t = rp.GetpBot(), rp.GetpTop()
                if b.x >= bx0 - eps and t.x <= bx1 + eps and b.y >= by0 - eps and t.y <= by1 + eps:
                    out.append(ref)
        if not out:
            raise KompasMcpError(Code.NOT_FOUND, f"edit[{i}] (layer): no {'/'.join(names)} of the view lies wholly "
                                 "inside the box", changed="no", hint="box is in sheet mm: the view's x, y and "
                                 "scale are in inspect_model; a frame must enclose whole objects")
        return out

    GEOMETRY_NAMES = {1: "line", 2: "circle", 3: "arc", 4: "text", 5: "point", 7: "hatch", 28: "xline", 31: "polyline",
                      32: "ellipse", 33: "nurbs", 36: "polygon"}

    def _drawn_rows(self, v: Any, limit: int) -> list[dict[str, Any]]:
        """The hand-drawn geometry of a view: [{ref, kind, numbers…}] — line x1 y1 x2 y2, circle xc yc r, arc xc yc r
        a1 a2, xline x y angle, text its string; others by kind. At most `limit` rows (the rest counted)."""
        rows: list[dict[str, Any]] = []
        dc = cast(v, "IDrawingContainer")
        total = 0
        for t, name in self.GEOMETRY_NAMES.items():
            for o in as_list(dc.Objects(t)):
                total += 1
                if len(rows) >= limit:
                    continue
                row: dict[str, Any] = {"ref": int(cast(o, "IDrawingObject").Reference), "kind": name}
                try:
                    if t == 1:
                        q = cast(o, "ILineSegment")
                        row.update(x1=round(q.X1, 4), y1=round(q.Y1, 4), x2=round(q.X2, 4), y2=round(q.Y2, 4))
                    elif t == 2:
                        q = cast(o, "ICircle")
                        row.update(xc=round(q.Xc, 4), yc=round(q.Yc, 4), r=round(q.Radius, 4))
                    elif t == 3:
                        q = cast(o, "IArc")
                        row.update(xc=round(q.Xc, 4), yc=round(q.Yc, 4), r=round(q.Radius, 4),
                                   a1=round(q.Angle1, 4), a2=round(q.Angle2, 4))
                    elif t == 28:
                        q = cast(o, "ILine")
                        row.update(x=round(q.X1, 4), y=round(q.Y1, 4), angle=round(q.Angle, 4))
                    elif t == 4:
                        row["text"] = self._unspecial_signs(clean(cast(o, "IText").Str))[:60]
                except pythoncom.com_error:
                    pass
                rows.append(row)
        if total > len(rows):
            rows.append({"kind": "more", "count": total - len(rows)})
        return rows

    def _geometry_sig(self, v: Any) -> dict[int, tuple[float, ...]]:
        """A numeric signature of the geometry drawn in a view: ref -> (coordinates / radius / angles). Lines,
        circles and arcs (what TrimCurve / copy / move change); anything else by its ref alone."""
        return {ref: self._sig_of(o) for ref, o in self._geometry_by_ref(v).items()}

    @staticmethod
    def _sig_of(o: Any) -> tuple[float, ...]:
        """The numbers of ONE drawn object: a line (x1 y1 x2 y2), a circle (xc yc r), an arc (xc yc r a1 a2); () for
        any other. perf f203355: a constraint reads only the objects it joins, not the whole view."""
        for iface, names in (("ILineSegment", ("X1", "Y1", "X2", "Y2")), ("ICircle", ("Xc", "Yc", "Radius")),
                             ("IArc", ("Xc", "Yc", "Radius", "Angle1", "Angle2"))):
            q = try_cast(o, iface)
            if q is not None:
                try:
                    return tuple(round(float(getattr(q, n)), 6) for n in names)
                except pythoncom.com_error:
                    continue
        return ()

    @staticmethod
    def _geometry_one(v: Any, ref: int, types: tuple[int, ...]) -> Any:
        """One drawn object of the view by its ref: only the given object types are walked, and the walk stops at
        it (perf c606c7d P3: centre `of` and measure walked the whole view per object)."""
        dc = cast(v, "IDrawingContainer")
        for t in types:
            for o in as_list(dc.Objects(t)):
                if int(cast(o, "IDrawingObject").Reference) == ref:
                    return o
        return None

    def _geometry_by_ref(self, v: Any) -> dict[int, Any]:
        dc = cast(v, "IDrawingContainer")
        out: dict[int, Any] = {}
        for t in self.GEOMETRY_TYPES:
            for o in as_list(dc.Objects(t)):
                out[int(cast(o, "IDrawingObject").Reference)] = o
        return out

    @staticmethod
    def _group_frame(d: Any, in_view: bool, frame: tuple[float, float, float], group: tuple[Any, ...]
                     ) -> tuple[float, float, float]:
        """Origin and scale the coordinates of a rotate / mirror are read in. Protocol 44 / false success: a group of
        SHEET objects that holds a hatch is read in the ACTIVE view's frame (copies of the lines of a mirror about
        x = 100 landed at x = 340 for a view at 100, 190), a group of lines alone in the sheet's."""
        if in_view or not any(try_cast(o, "IHatch") is not None for o in group):
            return frame
        av = cast(cast(d, "IKompasDocument2D").ViewsAndLayersManager.Views.ActiveView, "IView")
        if int(av.ViewType) == 0:
            return frame
        return float(av.X), float(av.Y), float(av.Scale) or 1.0

    def _drw_geometry_ops(self, doc: str, d: Any, view: int, v: Any, ops: list[dict[str, Any]]) -> dict[str, Any]:
        """Backlog-next 2D.3 (б), human parity: move / rotate / mirror (with or without a copy) what was drawn on the
        SHEET (view 0), by `ref` from drw_draw — IKompasDocument2D1.MoveObjects / RotateObjects / SymmetryObjects.
        Sheet mm, angle in degrees counter-clockwise. All or nothing is not promised by KOMPAS for a series: the ops
        are checked first and run in order inside one undo container."""
        iv = cast(v, "IView")
        in_view = int(iv.ViewType) != 0
        if in_view and any(o.get("op") == "copy" for o in ops):
            # lesson 10/12/13 re-pass: trim, layer, move, rotate, mirror work in a view (probes c1–c3, 33); copy goes
            # through API5 ksCopyObj, tried on the sheet only
            raise KompasMcpError(Code.VALIDATION, "in a view trim, layer, move, rotate and mirror work; copy is for "
                                 "what is drawn on the sheet (view 0)",
                                 hint="a view of a model changes with drw_view_edit(x, y, angle)")
        vx, vy, vsc = (float(iv.X), float(iv.Y), float(iv.Scale) or 1.0) if in_view else (0.0, 0.0, 1.0)
        objs = self._geometry_by_ref(v)
        inserts = ({int(cast(x, "IDrawingObject").Reference): x for x in self._insertions(v)}
                   if any(o.get("op") == "explode" for o in ops) else {})
        objs = {**objs, **inserts}
        everything = self._geometry_ops_check(ops, d, v, objs, view)
        k2 = cast(d, "IKompasDocument2D1")
        out: list[dict[str, Any]] = []
        def run_ops() -> None:
            nonlocal objs
            for op in ops:
                group = tuple(objs[r] if r in objs else (everything or {})[r] for r in op.get("refs", [])
                              if r in objs or r in (everything or {}))
                before = set(self._geometry_by_ref(v))
                kind = op["op"]
                all_before = ({int(cast(o_, "IDrawingObject").Reference)
                               for o_ in as_list(cast(v, "IDrawingContainer").Objects(0))}
                              if kind == "copy" or kind == "mirror" and op.get("copy") else None)
                if kind == "layer":
                    self._geometry_op_layer(v, op, out)
                    continue
                if kind == "trim":
                    if len(op["refs"]) != 1:
                        raise KompasMcpError(Code.VALIDATION, "trim takes ONE ref: the curve to cut")
                    # the part between (x1, y1) and (x2, y2) goes (both points ON the curve). Lesson 10/12/13 re-pass:
                    # the call returns None whether it worked or not (a circle and an arc ARE trimmed, the old
                    # «is not None» called that an error) — success is a change of the drawn geometry
                    sig0 = self._geometry_sig(v)
                    tx1, ty1 = (float(op["x1"]) - vx) / vsc, (float(op["y1"]) - vy) / vsc     # sheet mm -> the view's
                    tx2, ty2 = (float(op["x2"]) - vx) / vsc, (float(op["y2"]) - vy) / vsc
                    ax = try_cast(group[0], "IAxisLine")
                    if ax is not None:
                        # protocols 51, 54 (lesson 9 step 27, B56 / B58): «укоротить осевую, пересекающую размерную»
                        # — an axis line is no curve to TrimCurve: the part from an end to the points goes by moving
                        # that end
                        self._shorten_axis(ax, (tx1, ty1), (tx2, ty2))
                        out.append({"op": kind, "refs": list(op["refs"]),
                                    "axis": [round(float(c), 4) for c in (ax.X1, ax.Y1, ax.X2, ax.Y2)]})
                        continue
                    if try_cast(group[0], "ICircle") is not None:
                        # s164: type 0 does nothing on a circle; type 2 keeps the arc running COUNTER-CLOCKWISE from
                        # the first point to the second — so the points go swapped to remove the part between them
                        k2.TrimCurve(group[0], tx2, ty2, tx1, ty1, tx1, ty1, 2)
                    else:
                        k2.TrimCurve(group[0], tx1, ty1, tx2, ty2, tx2, ty2, 0)
                    ok_ = self._geometry_sig(v) != sig0
                elif kind == "explode":
                    if any(r not in inserts for r in op["refs"]):
                        raise KompasMcpError(Code.VALIDATION, "explode takes refs of fragment insertions (drw_draw "
                                             "insert)", changed="no")
                    # pass 33 probe destroy_ins: the insertion goes, its lines / arcs / dimensions stay on the view
                    k2.DestroyObjects(group)
                    left = {int(cast(x, "IDrawingObject").Reference) for x in self._insertions(v)}
                    ok_ = not (set(op["refs"]) & left)
                elif kind == "copy":
                    cast(d, "IKompasDocument").Active = True
                    d5 = self._k5().ActiveDocument2D()
                    g5 = d5.ksNewGroup(0)
                    for r in op["refs"]:
                        d5.ksAddObjGroup(g5, r)
                    d5.ksEndGroup()
                    r2 = d5.ksCopyObj(g5, 0.0, 0.0, float(op["dx"]), float(op["dy"]), float(op.get("scale", 1.0)),
                                      float(op.get("angle", 0.0)))
                    ok_ = bool(r2)
                elif kind == "move":                      # sheet mm -> the view's own units (÷ scale)
                    ok_ = k2.MoveObjects(group, float(op["dx"]) / vsc, float(op["dy"]) / vsc)
                elif kind == "rotate":
                    gx, gy, gsc = self._group_frame(d, in_view, (vx, vy, vsc), group)
                    ok_ = k2.RotateObjects(group, (float(op["x"]) - gx) / gsc, (float(op["y"]) - gy) / gsc,
                                           float(op["angle"]))
                else:
                    gx, gy, gsc = self._group_frame(d, in_view, (vx, vy, vsc), group)
                    ok_ = k2.SymmetryObjects(group, (float(op["x1"]) - gx) / gsc, (float(op["y1"]) - gy) / gsc,
                                             (float(op["x2"]) - gx) / gsc, (float(op["y2"]) - gy) / gsc,
                                             flag(op, "copy"), True, False) is not None
                if not ok_:
                    raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS did not {kind} the objects", details=self._kerr())
                objs = self._geometry_by_ref(v)
                self._geometry_op_row(kind, op, objs, before, all_before, v, group, out)

        # protocol 62 (lesson 32, A29–A32): dy 10 on the sheet moved the line by 20 — KOMPAS takes the offsets of
        # MoveObjects / RotateObjects / SymmetryObjects in the CURRENT view's units, and a 2:1 view made before was
        # current; the view edited is made current for them
        with self._undo_2d(d):
            self._find_in_view(d, v, run_ops)
        return self._geometry_ops_answer(d, view, doc, out)

    def _geometry_ops_check(self, ops: list[dict[str, Any]], d: Any, v: Any, objs: Any, view: int) -> Any:
        """Every edit is checked before any runs: its keys, its refs (a layer by a frame collects them), the layer.
        Returns all the objects of the view by ref when a ref was not drawn geometry (else None)."""
        everything: dict[int, Any] | None = None
        for i, op in enumerate(ops):
            kind = op.get("op")
            if kind not in self.GEOMETRY_OPS:
                raise KompasMcpError(Code.VALIDATION, f"edit[{i}].op: {' | '.join(self.GEOMETRY_OPS)}")
            need = self.GEOMETRY_OPS[kind]
            optional = {"mirror": {"copy"}, "copy": {"angle", "scale"},
                        "layer": {"refs", "visible", "box", "kinds"}}.get(kind, set())
            miss = [k for k in need if k not in op and k not in optional]
            extra = sorted(set(op) - set(need) - {"op"})
            if miss or extra:
                raise KompasMcpError(Code.VALIDATION, f"edit[{i}] ({kind}): " + "; ".join(
                    ([f"missing {miss}"] if miss else []) + ([f"unknown {extra}"] if extra else [])),
                    hint=f"{kind} takes {', '.join(need)}")
            refs = list(op.get("refs", []))
            if kind == "layer" and ("box" in op or "kinds" in op):
                if "box" not in op:
                    raise KompasMcpError(Code.VALIDATION, f"edit[{i}] (layer): kinds goes with box")
                refs += [r for r in self._refs_in_box(d, v, op["box"], op.get("kinds"), i) if r not in refs]
                op["refs"] = refs
            if kind == "layer":
                if not refs and "visible" not in op:
                    raise KompasMcpError(Code.VALIDATION, f"edit[{i}] (layer): refs to move onto it and / or visible")
                if "visible" in op and self._layer(v, str(op["name"]), make=False) is None and not refs:
                    raise KompasMcpError(Code.NOT_FOUND, f"edit[{i}]: no layer «{op['name']}»", changed="no")
            pool = objs
            if any(r not in objs for r in refs):
                # R3 blocker 28 (lessons 11, 22/1, 32/10–12, 33 Ф8: «размеры на слой «Размеры»»): a layer takes any
                # object of the view — dimensions, texts, designations — not only drawn geometry; protocol 54
                # (A25): so do move / rotate / mirror / copy (the centre marks drw_draw had given refs to)
                if everything is None:
                    everything = {int(cast(o, "IDrawingObject").Reference): o
                                  for o in as_list(cast(v, "IDrawingContainer").Objects(0))}
                    # protocol 57 (lesson 9, A04 / A05): a centre mark of view 2 was not in Objects(0) — the
                    # designations by their own types too
                    everything.update({r: o for r, (_, o) in self._view_objects(v).items() if r not in everything})
                pool = everything
            if kind != "layer" and not refs or any(r not in pool for r in refs):
                where = "the sheet" if int(view) == 0 else f"view {view}"
                raise KompasMcpError(Code.NOT_FOUND, f"edit[{i}]: {where} has no object(s) with ref "
                                     f"{[r for r in refs if r not in pool]}", hint="refs come from drw_draw / "
                                     "inspect_model on the drawing (in this view)", changed="no")
        return everything

    def _geometry_op_layer(self, v: Any, op: Any, out: Any) -> None:
        """edit op=layer: the objects go onto the layer; the layer is shown or hidden (a current one is left first)."""
        self._to_layer(v, str(op["name"]), list(op.get("refs", [])))
        if "visible" in op:
            la = self._layer(v, str(op["name"]))
            if not op["visible"] and la.Current:
                # protocol 40 / false success: the CURRENT layer reads Visible=False and stays on the
                # sheet — the system layer is made current first
                lays = cast(v, "IView").Layers
                other = next((lays.Layer(k) for k in range(int(lays.Count))
                              if clean(lays.Layer(k).Name) != str(op["name"])), None)
                if other is None:
                    raise KompasMcpError(Code.VALIDATION, "the only layer of the view is the current one: "
                                         "KOMPAS does not hide it", changed="no")
                other.Current = True
                other.Update()
                la = self._layer(v, str(op["name"]))
            la.Visible = flag(op, "visible")
            la.Update()
        out.append({"op": "layer", "name": op["name"], "refs": op.get("refs", []),
                    "visible": bool(self._layer(v, str(op["name"])).Visible)})

    @staticmethod
    def _geometry_op_row(kind: Any, op: Any, objs: Any, before: Any, all_before: Any, v: Any, group: Any,
                         out: Any) -> None:
        """The answer row of one edit: its refs and the new ones (all the view's new objects for a copy and a mirror
        with a copy, dimensions too); they say what KOMPAS did not copy."""
        row: dict[str, Any] = {"op": kind, "refs": op["refs"]}
        new = sorted(set(objs) - before)
        if all_before is not None:
            # pass 64 (group A, A17 / A59): 3 refs mirrored with a copy gave 2 new ones, the centre mark was
            # left out and nothing said so
            now = {int(cast(o_, "IDrawingObject").Reference): o_
                   for o_ in as_list(cast(v, "IDrawingContainer").Objects(0))}
            new_all = set(now) - all_before
            new = sorted(set(new) | new_all)
            if len(new_all) < len(group):
                row["warning"] = (f"{len(group)} objects were {'copied' if kind == 'copy' else 'mirrored'}, "
                                  f"{len(new_all)} copies appeared: what is missing (a centre mark, an axis line) "
                                  "KOMPAS does not copy — draw it again where it belongs")
            from .com_layout import LayoutOps
            if kind == "copy" and any(int(cast(now[r], "IDrawingObject").DrawingObjectType) in LayoutOps.DIM_TYPES
                                      for r in new_all):
                # pass 62 (lesson 32/13 Ф18): the copies of dimensions were not counted (13 new of 25) and their
                # variables were looked for; s282: neither ksCopyObj nor CopyObjects makes variables for them
                row["note"] = ("the copied dimensions have no variables of their own (KOMPAS makes none on a copy "
                               "through its API); a variable made by variables_set is a new one, not tied to them")
        if new:
            row["new_refs"] = new
        out.append(row)

    def _geometry_ops_answer(self, d: Any, view: int, doc: str, out: Any) -> dict[str, Any]:
        """The answer of the geometry edits: what was done, the annotations now off the frame, the rows' own warnings,
        the objects an edit put outside the sheet."""
        warn = self._annotation_issues(d, [view])
        res: dict[str, Any] = {"backend": "com", "doc": doc, "view": view, "done": out}
        if warn:
            res["warnings"] = [w["message"] for w in warn]
        row_warn = [x["warning"] for x in out if x.get("warning")]
        if row_warn:
            res["warnings"] = [*res.get("warnings", []), *row_warn]
        # protocol 49 / false success: a mirror in a view put its copies at x = 702 mm, off the sheet, and said ok
        moved = sorted({r for row in out if row["op"] in ("move", "rotate", "mirror", "copy")
                        for r in [*row.get("new_refs", []), *row.get("refs", [])]})
        away = self._off_sheet_refs(d, moved)
        if away:
            res.setdefault("warnings", []).append(
                f"object(s) {away} lie outside the sheet frame after the edit (a view's coordinates are in model mm: "
                "x1, y1, x2, y2 of a mirror and the point of a rotate are SHEET mm): delete them (drw_view_edit "
                "delete) or undo the edit and give the sheet's mm")
        return res

    def _off_sheet_refs(self, d: Any, refs: list[int]) -> list[int]:
        """Refs whose box (API5 ksGetObjGabaritRect, sheet mm) leaves the sheet. Best effort: none on failure."""
        prev = None
        try:
            w, h, _zones = self._sheet_geometry(d)
            prev = self.app().ActiveDocument
            cast(d, "IKompasDocument").Active = True
            k5 = self._k5()
            doc2d = k5.ActiveDocument2D()
            rp = k5.GetParamStruct(15)
            away = []
            for r in refs:
                if not doc2d.ksGetObjGabaritRect(int(r), rp):
                    continue
                b, tp = rp.GetpBot(), rp.GetpTop()
                if tp.x < -1 or tp.y < -1 or b.x > w + 1 or b.y > h + 1:
                    away.append(int(r))
            return away
        except Exception:  # noqa: BLE001
            logging.getLogger(__name__).debug("_off_sheet_refs failed", exc_info=True)
            return []
        finally:
            self._reactivate(prev, d)

    def _drw_edit(self, doc: str, d: Any, view: int, edits: list[dict[str, Any]]) -> dict[str, Any]:
        """Plan 09 П.13 / gap Е1: change a dimension or a cutting line in place, not delete and make again (a
        position leader is refused: KOMPAS keeps its shelf on the leader). move = [dx, dy] in view mm (model mm): a
        linear dimension's line, a whole cutting line; angle (deg) of a ⌀ / R dimension line; tolerance /
        deviations / show of a dimension (as in drw_add_dimension); letter / look of a cutting line (KOMPAS renames
        the section view itself). All or nothing, one Ctrl+Z; every ref is looked up and every edit checked
        before anything changes."""
        from .. import dim_geometry as g
        coll = self._views(d)
        v = coll.ViewByNumber(view)
        if v is None:
            raise KompasMcpError(Code.NOT_FOUND, f"view {view} not found", hint="inspect_model lists the views")
        if any("op" in e for e in edits):
            if not all("op" in e for e in edits):
                raise KompasMcpError(Code.VALIDATION, "edit: {op, refs, …} (move / rotate / mirror) and {ref, …} "
                                     "edits go in separate calls")
            return self._drw_geometry_ops(doc, d, int(view), v, edits)
        objs = self._view_objects(v)
        if any("variables" in e for e in edits):
            # protocol 61 (lesson 33, B81 [4]): the variables of a fragment insertion — «view has no object with
            # ref», though explode took the same ref
            objs.update({int(cast(x, "IDrawingObject").Reference): ("insert", x) for x in self._insertions(v)})
        plan: list[tuple[dict[str, Any], str, Any, str, int]] = []
        for i, e in enumerate(edits):
            r = e.get("ref")
            if r not in objs:
                raise KompasMcpError(Code.NOT_FOUND, f"edit[{i}]: view {view} has no object with ref {r}",
                                     hint="refs come from inspect_model on the drawing; they change when the drawing "
                                     "is reopened", changed="no")
            kind, o = objs[r]
            what = self._what(kind, o)
            keys = set(e) - {"ref"}
            if not keys:
                raise KompasMcpError(Code.VALIDATION, f"edit[{i}]: nothing to change for ref {r}")
            if kind == "position":
                raise KompasMcpError(Code.VALIDATION, f"edit[{i}]: a position leader is not changed in place (KOMPAS "
                                     "keeps its shelf on the leader line)", hint="delete it (delete=[ref]) and add it "
                                     "again with drw_add_positions at the new place")
            # protocols 51, 62 (lesson 32, A92): the text of a leader — INTERNAL KeyError 'leader' with a trace
            bad = keys - self.EDIT_KEYS.get(kind, set())
            if bad:
                can = sorted(self.EDIT_KEYS.get(kind, set())) or "nothing in place"
                raise KompasMcpError(Code.VALIDATION, f"edit[{i}]: a {kind} takes {can}, not {sorted(bad)}")
            t = int(cast(o, "IDrawingObject").DrawingObjectType)
            if "move" in e and (len(e["move"]) != 2 or (kind == "dimension" and t != 9)):
                raise KompasMcpError(Code.VALIDATION, f"edit[{i}]: move = [dx, dy]; of a dimension only a linear "
                                     "one moves (a ⌀ / R one turns: angle)")
            if "angle" in e and kind == "dimension" and t not in (13, 14):
                raise KompasMcpError(Code.VALIDATION, f"edit[{i}]: angle is for a ⌀ or R dimension")
            if kind == "axis" and not (isinstance(e["extend"], (list, tuple)) and len(e["extend"]) == 2
                                       and all(isinstance(c, (int, float)) and not isinstance(c, bool)
                                               for c in e["extend"])):
                raise KompasMcpError(Code.VALIDATION, f"edit[{i}]: extend = [at the start, at the end] mm along the "
                                     "axis line (sheet mm, a negative number shortens)")
            if kind == "cut_line" and "look" in e:
                try:
                    g.arrow_pos(list(o.Points)[:4], e["look"])
                except ValueError as err:
                    raise KompasMcpError(Code.VALIDATION, f"edit[{i}]: {err}") from None
            plan.append((e, kind, o, what, t))
        done: list[dict[str, Any]] = []
        with self._undo_2d(d):
            for e, kind, o, what, t in plan:
                row: dict[str, Any] = {"ref": e["ref"], "kind": kind, "what": what}
                if kind == "dimension":
                    if "move" in e:
                        ld = cast(o, "ILineDimension")
                        ld.X3, ld.Y3 = ld.X3 + float(e["move"][0]), ld.Y3 + float(e["move"][1])
                    if "angle" in e:
                        cast(o, "IDiametralDimension" if t == 13 else "IRadialDimension").Angle = float(e["angle"])
                    if e.get("tolerance") or e.get("deviations"):
                        self._dim_tolerance(cast(o, "IDimensionText"), e, len(done))
                    placed = self._dim_placement(o, e, len(done))
                    ok_ = cast(o, "IDrawingObject").Update()
                    if e.get("tolerance") or e.get("deviations"):
                        row.update(self._tolerance_read(cast(o, "IDimensionText")))
                    if placed:
                        row["placement"] = placed
                elif kind in ("leader", "text"):
                    if kind == "leader":
                        cast(o, "ILeader").TextOnShelf.Str = self._special_signs(str(e["text"]))
                        ok_ = cast(o, "IBaseLeader").Update()
                        row["text"] = self._unspecial_signs(clean(cast(o, "ILeader").TextOnShelf.Str))
                    else:
                        cast(o, "IText").Str = self._special_signs(str(e["text"]))
                        ok_ = cast(o, "IDrawingObject").Update()
                        row["text"] = self._unspecial_signs(clean(cast(o, "IText").Str))
                elif kind == "axis":
                    ax = cast(o, "IAxisLine")
                    sc = float(cast(self._views(d).ViewByNumber(int(view)), "IView").Scale or 1.0) if int(view) else 1.0
                    x1, y1, x2, y2 = ax.X1, ax.Y1, ax.X2, ax.Y2
                    ln = math.hypot(x2 - x1, y2 - y1)
                    if ln < 1e-9:
                        raise KompasMcpError(Code.VALIDATION, f"edit[{len(done)}]: the axis line has no length")
                    ux, uy = (x2 - x1) / ln, (y2 - y1) / ln
                    ds, de = (float(c) / sc for c in e["extend"])
                    if ln + ds + de <= 1e-6:
                        raise KompasMcpError(Code.VALIDATION, f"edit[{len(done)}]: the axis line would have no length")
                    ax.X1, ax.Y1 = x1 - ux * ds, y1 - uy * ds
                    ax.X2, ax.Y2 = x2 + ux * de, y2 + uy * de
                    ok_ = cast(o, "IDrawingObject").Update()
                    row["length_mm"] = round((ln + ds + de) * sc, 3)
                elif kind == "insert":
                    ins = cast(o, "IInsertionFragment")
                    row["variables"] = self._insert_variables(ins, e["variables"], f"edit[{len(done)}]")
                    ok_ = True
                elif kind == "hatch":                      # plan 09 П.29 / gap Е7: step and angle of a hatching
                    hp = cast(o, "IHatchParam")
                    if "angle" in e:
                        hp.HatchAngle = float(e["angle"])
                    if "step" in e:
                        hp.Step = float(e["step"])
                    ok_ = cast(o, "IDrawingObject").Update()
                    row.update({"angle": hp.HatchAngle, "step": hp.Step})
                else:
                    cl = cast(o, "ICutLine")
                    pts = [float(c) for c in cl.Points]
                    if "move" in e:
                        dx, dy = (float(c) for c in e["move"])
                        pts = [c + (dx if k % 2 == 0 else dy) for k, c in enumerate(pts)]
                        cl.X1, cl.Y1, cl.X2, cl.Y2 = pts[0], pts[1], pts[-2], pts[-1]
                        cl.Points = pts
                    if "look" in e:
                        cl.ArrowPos = g.arrow_pos(pts[:4], e["look"])
                    if e.get("letter"):
                        cl.Text.Str = str(e["letter"])     # live: KOMPAS renames «Разрез А-А» itself
                        row["letter"] = str(e["letter"])
                    ok_ = cl.Update()
                if not ok_:
                    raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS rejected the change of the {kind} {what!r} "
                                         f"(ref {e['ref']})", details=self._kerr(),
                                         hint="Ctrl+Z returns what this call already changed",
                                         changed="yes" if done else "no")
                done.append(row)
        res: dict[str, Any] = {"backend": "com", "doc": doc, "view": view, "edited": done}
        warn = self._layout_warnings(d, [view])
        if warn:
            res["warnings"] = warn
        return res

    @staticmethod
    def _shorten_axis(ax: Any, p1: tuple[float, float], p2: tuple[float, float]) -> None:
        """The part of an axis line between two points on it goes — only from an END (a piece out of the middle
        would leave two axis lines). Points in the view's own mm."""
        x1, y1, x2, y2 = float(ax.X1), float(ax.Y1), float(ax.X2), float(ax.Y2)
        dx, dy = x2 - x1, y2 - y1
        ln2 = dx * dx + dy * dy
        if ln2 < 1e-12:
            raise KompasMcpError(Code.VALIDATION, "the axis line has no length", changed="no")
        ts = sorted(((p[0] - x1) * dx + (p[1] - y1) * dy) / ln2 for p in (p1, p2))
        off = max(abs((p[0] - x1) * dy - (p[1] - y1) * dx) / ln2 ** 0.5 for p in (p1, p2))
        if off > 0.5:
            raise KompasMcpError(Code.VALIDATION, f"the points are {off:.2f} mm off the axis line: give two points ON "
                                 "it", changed="no")
        eps = 1e-3
        if ts[0] <= eps and ts[1] < 1 - eps:
            ax.X1, ax.Y1 = x1 + dx * ts[1], y1 + dy * ts[1]
        elif ts[1] >= 1 - eps and ts[0] > eps:
            ax.X2, ax.Y2 = x1 + dx * ts[0], y1 + dy * ts[0]
        else:
            raise KompasMcpError(Code.VALIDATION, "an axis line is shortened from an END: one point at its end, the "
                                 "other where it should stop (a piece from the middle would leave two lines)",
                                 hint="the ends are in inspect_model of the drawing", changed="no")
        if not ax.Update():
            raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS did not shorten the axis line", changed="unknown")
