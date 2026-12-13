"""Drawings: dimensions - by points and by model objects, their texts (special signs, stacked fractions), tolerances and
fits, the roughness sign, the angular dimension, and the check that numbers and leaders do not lie on each other."""

from __future__ import annotations

import math
import re
from typing import Any

from .. import dim_clutter
from ..errors import Code, KompasMcpError
from ..stamp_text import field_text
from .com_base import (
    as_list,
    cast,
    clean,
    keeps_doc_front,
    keeps_user_doc,
    o3d_edge,
    o3d_face,
    o3d_vertex,
    pythoncom,
    try_cast,
)
from .com_drawing import (
    deg_text,
    leader_problems,
    parse_metric_thread,
    plan_dimension,
)

# plan 11 G-2 / spike s321: IDimensionParams is reachable by casting a drawing dimension (the typelib has no member
# that returns one), the writes hold and the render changes — so the placement ГОСТ 2.307 asks for is ours to set.
DIM_ARROW_POS = {"inside": 0, "outside": 1, "auto": 2}                             # ksDimensionArrowPosEnum
DIM_TEXT_POS = {"on_line": 0, "parallel_in_cut": 1, "horizontal_in_cut": 2}          # ksDimensionTextPosEnum
DIM_TEXT_TYPE = {"auto": 0, "manual": 1, "shelf": 2}                                # ksDimensionTextTypeEnum
DIM_TEXT_BASE = {"center": 0, "p1": 1, "p2": 2, "common_base": 3, "first_common_base": 4}   # ksDimensionBaseEnum


class DrawingDimOps:
    """Mixin for ComBackend: drw_add_dimension and what it needs. The model's own dimensions: DrawingModelDimOps."""

    @keeps_doc_front
    def drw_add_dimension(self, doc: str, view: int, dimensions: list[dict[str, Any]] | None = None,
                          from_model: bool = False, variables: list[str] | None = None) -> dict[str, Any]:
        """Dimensions on an associative view (spikes s18/s18b; SDK sample Step2_API7_2D). Points are MODEL
        coordinates projected with IAssociationView.GetProjectionPoint (view coordinates = model mm, unscaled);
        IDrawingObject1.Associate() binds them to the projected geometry, so they follow model changes (s18b:
        100 -> 90 after the model was shortened and the drawing reopened). All dimensions of the call are one
        Ctrl+Z (UndoContainer)."""
        d, kd = self._drawing(doc)
        self._guard_modal()
        self._guard_user_busy(d)
        dimensions = list(dimensions or [])
        if not dimensions and not from_model:
            raise KompasMcpError(Code.VALIDATION, "dimensions is empty")
        if variables and not from_model:
            raise KompasMcpError(Code.VALIDATION, "variables goes with from_model=true")
        coll = self._views(d)
        base = coll.ViewByNumber(int(view))
        av = self._model_view(base)
        if av is None:
            raise KompasMcpError(Code.VALIDATION, f"view {view} is not an associative view",
                                 hint="use a view number from drw_create_views / drw_add_section")
        v = cast(base, "IView")
        scale = float(v.Scale) or 1.0
        ann0 = self._annotation_refs(d, int(view), self.DIM_TYPES)

        def proj(p: Any, what: str) -> tuple[float, float]:
            if not isinstance(p, (list, tuple)) or len(p) != 3:
                raise KompasMcpError(Code.VALIDATION, f"{what} must be [x, y, z] model mm")
            ok_, xv, yv = av.GetProjectionPoint(*(float(c) for c in p))
            if not ok_:
                raise KompasMcpError(Code.KOMPAS_ERROR, f"could not project {what} {p} onto view {view}")
            return float(xv), float(yv)

        # plan 09 П.16: «⌀ of this cylinder», «between these faces» -> points from the model
        if any(s.get("of") or s.get("between") or s.get("centres") for s in dimensions):
            dimensions = self._dims_from_model(av, view, scale, dimensions)
        skipped: list[dict[str, Any]] = []
        if from_model:           # plan 09 п. 1.1: the model's own sketch and operation dimensions (s66)
            n_given = len(dimensions)
            own, skipped = self._model_dims_specs(d, av, base, int(view), scale, variables)
            dimensions += own
            if not dimensions:
                return {"backend": "com", "doc": doc, "view": int(view), "dimensions": [],
                        "from_model": {"placed": 0, "skipped": skipped},
                        "warnings": ["no model dimension shows in true length in this view: try another view"]}
        # validate and project everything before touching the drawing
        plans = [plan_dimension(i, spec, scale, proj) for i, spec in enumerate(dimensions)]
        # plan 11 G-3 / ГОСТ 2.307 п. 5.26, 5.50: every explicit linear dimension of this call with
        # offset_from=contour (the default) keeps its line `offset` SHEET mm beyond the VIEW'S OUTLINE (not the
        # measured points); several of one call on one side stand in rows 8 mm apart with the SHORTEST nearest.
        # It is done here, once, whatever way the points came (p1/p2, of, centres, between).
        from .. import dim_geometry as gd
        stackable: list[tuple[int, str, float, float]] = []
        for i, (kind, spec, geo, expect) in enumerate(plans):
            if kind != "linear" or geo is None or expect is None:
                continue
            orient = geo[6]
            if (orient not in ("horizontal", "vertical") or spec.get("offset_from", "contour") != "contour"
                    or spec.get("_contour_done")):
                continue
            stackable.append((i, orient, float(spec.get("offset", 10.0)), float(expect)))
        def outline_box() -> tuple[float, float, float, float] | None:
            """The box of the view's GEOMETRY only (view mm) — the contour, not the annotations: a view's
            ksGetObjGabaritRect takes the dimensions in too, so a second call would count the first row as the outline.
            The straight lines of the view container are used instead (plan 11 G-3)."""
            xs: list[float] = []
            ys: list[float] = []
            try:
                for o in as_list(cast(base, "IDrawingContainer").Objects(1)):
                    ln = cast(o, "ILineSegment")
                    xs += [float(ln.X1), float(ln.X2)]
                    ys += [float(ln.Y1), float(ln.Y2)]
            except pythoncom.com_error:
                return None
            return (min(xs), min(ys), max(xs), max(ys)) if xs else None

        if stackable:
            box = outline_box()
            if box is not None:
                for i, off in gd.stack(stackable).items():
                    kind, spec, geo, expect = plans[i]
                    spec2 = {**spec, "orientation": geo[6],
                             "offset": gd.contour_offset(geo[6], [(geo[0], geo[1]), (geo[2], geo[3])], box, off,
                                                         scale)}
                    plans[i] = plan_dimension(i, spec2, scale, proj)
        sym = cast(base, "ISymbols2DContainer")
        colls: dict[str, Any] = {}                       # each collection fetched once (perf 6aae7e9 P3)

        def coll(kind: str) -> Any:
            if kind not in colls:
                colls[kind] = {"linear": sym.LineDimensions, "diameter": sym.DiametralDimensions,
                               "thread": sym.DiametralDimensions, "radius": sym.RadialDimensions}[kind]
            return colls[kind]
        made: list[Any] = []
        out, warnings = [], []
        with self._undo_2d(d):
            try:
                for i, (kind, spec, g, expect) in enumerate(plans):
                    if kind == "roughness":
                        ro, bound = self._roughness(d, base, g, spec)
                        made.append(ro)
                        out.append({"index": i, "kind": "roughness", "text": spec["text"], "associative": bound})
                        if not bound:
                            warnings.append(f"dimensions[{i}]: the roughness sign found no edge at p1 — it is placed "
                                            "there but not bound to the surface")
                        continue
                    if kind == "ordinate":
                        out.append(self._ordinate_dimension(d, base, g, i))
                        continue
                    if kind == "angle":
                        dm = self._angle_dimension(d, base, v.Number, g)
                        made.append(dm)
                    elif kind == "linear":
                        x1, y1, x2, y2, x3, y3, orient = g
                        dm = coll("linear").Add()
                        made.append(dm)
                        dm.X1, dm.Y1, dm.X2, dm.Y2, dm.X3, dm.Y3 = x1, y1, x2, y2, x3, y3
                        dm.Orientation = {"aligned": 0, "horizontal": 1, "vertical": 2}[orient]
                    else:
                        xc, yc, r = g
                        if spec.get("_centres"):                     # П.16 / Е2: the circle of centres first
                            made.append(self._circle_of_centres(d, base, spec["_centres"], i))
                        dm = coll(kind).Add()
                        made.append(dm)
                        dm.Xc, dm.Yc, dm.Radius = xc, yc, r
                        dm.DimensionType = kind != "radius"            # full dimension line for ⌀, with a break for R
                        dm.Angle = float(spec.get("angle", 45.0))
                    t = cast(dm, "IDimensionText")
                    self._dim_text(t, kind, spec, i)
                    if kind == "angle":
                        # plan 09 П.29 / gap Е19 (s92, s93): the API5 angle keeps its value in NominalValue but draws
                        # NO number (AutoNominalValue is off and the text empty; switching it on re-measures to the
                        # wrong side) — the number is written as the text, as ГОСТ 2.307 has it
                        t.NominalText.Str = deg_text(float(t.NominalValue))
                    placed = self._dim_placement(dm, spec, i)
                    # the API5-built angle is complete; an API7 Update() of it is rejected (s30)
                    if kind != "angle" and not dm.Update():
                        raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS rejected dimensions[{i}]",
                                             details=self._kerr())
                    assoc = bool(cast(dm, "IDrawingObject1").Associate())
                    if spec.get("_drop_unbound") and not assoc:     # п. 1.1: a hole seen from the side is hidden
                        dm.Delete()
                        made.remove(dm)
                        skipped.append({**spec["_row"], "why": "its silhouette is not drawn in this view (hidden)"})
                        continue
                    val = float(t.NominalValue)
                    item = {"index": i, "kind": kind, "value": round(val, 4), "associative": assoc}
                    if placed:
                        item["placement"] = placed
                    if spec.get("tolerance") or spec.get("deviations"):
                        item.update(self._tolerance_read(t))
                        if spec.get("tolerance") and item.get("upper_mm") is None:
                            warnings.append(f"dimensions[{i}]: KOMPAS gave no deviations for {spec['tolerance']} at "
                                            f"{val:g} mm (field not in its table?)")
                    if kind == "linear":
                        item["orientation"] = g[6]
                        if spec.get("thread"):
                            major = parse_metric_thread(str(spec["thread"]))["d"]
                            item["text"] = f"M{val:g}".replace(".", ",") + clean(t.Suffix.Str)
                            if abs(val - major) > 0.005 * major:
                                warnings.append(f"dimensions[{i}]: the thread {spec['thread']} has the major ⌀ "
                                                f"{major:g}, the two lines measure {val:g} — the points are not on "
                                                "its silhouette")
                    if spec.get("_from"):
                        item["from_model"] = spec["_from"]
                    if kind == "thread":
                        item["text"] = f"M{val:g}".replace(".", ",") + clean(t.Suffix.Str)
                        if not assoc:                              # KOMPAS draws any radius given: only
                            raise KompasMcpError(                      # the binding proves the circle is there
                                Code.VERIFY_FAILED, f"dimensions[{i}]: no circle ⌀{expect:g} of the thread "
                                f"{spec['thread']} at the center in this view — the designation does not match the "
                                "model or the hole is not seen as a circle here (the dimension was removed)",
                                changed="no")
                    if abs(val - expect) > 1e-3 * max(1.0, expect):
                        warnings.append(f"dimensions[{i}]: KOMPAS measured {val:g}, the points give {expect:g}")
                    if spec.get("_centres"):
                        item["centres"] = len(spec["_centres"])
                        if not assoc:              # s56: the grid follows the holes, a ⌀ on it does not bind
                            warnings.append(f"dimensions[{i}]: the circle of centres follows the holes; its ⌀ is "
                                            "not bound to it — after a change of the pitch, delete and add it again")
                    elif not assoc:
                        warnings.append(f"dimensions[{i}] is not associative: its points do not land on projected "
                                        "geometry (edges/vertices); it will not follow model changes")
                    out.append(item)
                moved, stuck = self._declutter_dimensions(d, base, made)
                if moved:
                    warnings += moved
                if stuck:
                    warnings += stuck
            except BaseException:
                for dm in made:
                    try:
                        dm.Delete()
                    except pythoncom.com_error:
                        pass
                raise
        res = {"backend": "com", "doc": doc, "view": int(view), "dimensions": out}
        if from_model:
            res["from_model"] = {"placed": sum(1 for x in out if x.get("from_model") and x["index"] >= n_given),
                                 "skipped": skipped}
        warnings += self._layout_warnings(d, [int(view)])
        warnings += [i["message"] for i in self._annotation_issues(d, [int(view)], ann0)]    # В.3
        if any(x["kind"] == "angle" for x in out):
            warnings.append("an angular dimension is not kept in step with the model (it is made through API5): "
                            "after a model change drw_rebuild names it — delete and add it again")
        if warnings:
            res["warnings"] = warnings
        return res

    # ------------------------------------------------------------- dimension texts must not lie on each other
    def _dim_item(self, o: Any, t: int, iv: Any, doc2d: Any, rp: Any) -> dict[str, Any] | None:
        """The boxes of one dimension on the sheet (dim_clutter): a horizontal / vertical linear one — its text and
        its lines; any other — the box KOMPAS gives for the object (API5 ksGetObjGabaritRect, sheet mm)."""
        ox, oy, sc = float(iv.X), float(iv.Y), float(iv.Scale) or 1.0
        tx = cast(o, "IDimensionText")
        label = f"dimension {tx.NominalValue:g}"
        if t == 9:
            ld = cast(o, "ILineDimension")
            orient = {1: "horizontal", 2: "vertical"}.get(int(ld.Orientation))
            if orient is None:               # «aligned» (ASCON's samples): axis-parallel ones read as H / V (s141)
                dx, dy = abs(float(ld.X2) - float(ld.X1)), abs(float(ld.Y2) - float(ld.Y1))
                orient = "horizontal" if dy < 1e-6 < dx else "vertical" if dx < 1e-6 < dy else None
            if orient is None:
                return None                  # an angled one: its place is not known well enough to name a clash
            w = float(tx.Width)
            along = abs(float(ld.X2) - float(ld.X1)) if orient == "horizontal" else abs(float(ld.Y2) - float(ld.Y1))
            span = along * sc
            if w + 2.0 > span:
                return None                  # the number does not fit between the extension lines: KOMPAS puts it
                                             # outside, on the side it likes — not known well enough (s140: «7×45°»)
            return {"label": label, "orient": orient,
                    "boxes": [dim_clutter.linear_text_box(orient, ld.X3, ld.Y3, w, ox, oy, sc)],
                    "segs": dim_clutter.linear_segments(orient, ld.X1, ld.Y1, ld.X2, ld.Y2, ld.X3, ld.Y3, ox, oy, sc)}
        if t in (13, 14):
            rd = cast(o, "IDiametralDimension" if t == 13 else "IRadialDimension")
            seg, box = dim_clutter.round_item_parts(float(rd.Xc), float(rd.Yc), float(rd.Radius), float(rd.Angle),
                                                    float(tx.Width), ox, oy, sc)
            return {"label": label, "boxes": [box], "segs": [seg]}
        return None                          # an angle: no box that is not the whole object's

    @keeps_user_doc
    def _dim_clash_issues(self, d: Any, view_numbers: list[int] | None = None) -> list[dict[str, Any]]:
        """Review (user report 27.11.2026): dimension numbers or lines lying on another dimension's number, per
        view, by the same boxes drw_add_dimension keeps clear (dim_clutter). Best effort."""
        out: list[dict[str, Any]] = []
        try:
            coll = self._views(d)
            cast(d, "IKompasDocument").Active = True
            k5 = self._k5()
            doc2d = k5.ActiveDocument2D()
            rp = k5.GetParamStruct(15)
            views = ([coll.ViewByNumber(n) for n in view_numbers] if view_numbers is not None
                     else [coll.View(i) for i in range(coll.Count)])
            for v in views:
                iv = cast(v, "IView")
                if iv.ViewType == 0 or abs(float(iv.Angle)) > 1e-6:
                    continue
                dc = cast(v, "IDrawingContainer")
                items: list[dict[str, Any]] = []
                # linear ones only: a hole's ⌀ is often on a shelf outside the circle (ASCON's samples), and where its
                # number lies is not known from the object — it would name clashes that are not there (s140)
                for t in (9,):
                    for o in dc.Objects(t) or ():
                        try:
                            it = self._dim_item(o, t, iv, doc2d, rp)
                        except pythoncom.com_error:
                            continue
                        if it is not None:
                            items.append(it)
                for i, it in enumerate(items):
                    hit = dim_clutter.clashes(it, items[:i])
                    if hit:
                        name = clean(iv.Name) or f"вид {iv.Number}"
                        out.append({"code": "DIM_TEXT_OVERLAP", "view": int(iv.Number), "view_name": name,
                                    "message": f"{it['label']} in «{name}» lies on {', '.join(hit[:3])}: move one of "
                                               "them (another offset or angle)"})
        except Exception:  # noqa: BLE001
            return out
        return out

    def _leader_clash_issues(self, d: Any, view_numbers: list[int]) -> list[dict[str, Any]]:
        """Review (Г5): position leaders ALREADY on the drawing whose lines cross or whose shelves lie on each other —
        drw_add_positions checks its own new ones (leader_problems), a drawing made by hand or by another run was
        not looked at. Best effort; sheet mm."""
        out: list[dict[str, Any]] = []
        try:
            coll = self._views(d)
            for n in view_numbers:
                v = coll.ViewByNumber(n)
                iv = cast(v, "IView")
                ox, oy, sc = float(iv.X), float(iv.Y), float(iv.Scale) or 1.0
                items: list[dict[str, Any]] = []
                for ld in as_list(cast(v, "IDrawingContainer").Objects(21)):
                    br = cast(ld, "IBranchs")
                    if not br.BranchCount:
                        continue
                    text = field_text(clean(cast(ld, "IPositionLeader").Positions.Str)).strip() or "?"
                    arrow = (ox + sc * float(br.BranchX(0)), oy + sc * float(br.BranchY(0)))
                    shelf = (ox + sc * float(br.X0), oy + sc * float(br.Y0))
                    items.append({"position": text, "arrow": arrow, "shelf": shelf})
                left = {k for k, it in enumerate(items) if it["shelf"][0] < it["arrow"][0]}
                name = clean(iv.Name) or f"вид {n}"
                out += [{"code": "ANNOTATION_OVERLAP", "view": int(n), "view_name": name,
                         "message": f"in «{name}»: {m}"} for m in leader_problems(items, left)]
        except Exception:  # noqa: BLE001
            return out
        return out

    @staticmethod
    def _dim_placement(dm: Any, spec: dict[str, Any], i: int) -> dict[str, Any]:
        """The placement of one dimension kept in IDimensionParams (plan 11 G-2): the text on the line or above it,
        the arrows inside / outside / auto, the text's own position (parallel to the line / in the cut) and its base.
        Askoed values are read back after the write — a silent ignore is raised, not reported as done."""
        want: dict[str, Any] = {}
        if spec.get("text_on_line") is not None:
            want["TextOnLine"] = 1 if spec["text_on_line"] else 0
        for key, prop, table in (("arrow_pos", "ArrowPos", DIM_ARROW_POS),
                                 ("text_pos", "TextPos", DIM_TEXT_POS),
                                 ("text_type", "TextType", DIM_TEXT_TYPE),
                                 ("text_base", "TextBase", DIM_TEXT_BASE)):
            if spec.get(key) is not None:
                want[prop] = table[str(spec[key])]
        if not want:
            return {}
        par = try_cast(dm, "IDimensionParams")
        if par is None:
            raise KompasMcpError(Code.KOMPAS_ERROR, f"dimensions[{i}]: KOMPAS does not answer IDimensionParams, "
                                                     "so the placement cannot be set")
        for prop, value in want.items():
            setattr(par, prop, value)
        got = {prop: getattr(par, prop) for prop in want}
        if got != want:
            raise KompasMcpError(Code.VERIFY_FAILED, f"dimensions[{i}]: the placement did not hold — asked {want}, "
                                                     f"KOMPAS reads {got}")
        return dict(want)

    def _declutter_dimensions(self, d: Any, base: Any, made: list[Any]) -> tuple[list[str], list[str]]:
        """User report 27.11.2026: dimension texts lay on each other (⌀60, ⌀54, ⌀37,04 of concentric circles at the
        same angle). Each dimension this call made is checked against the others of its view; a clash moves a linear
        dimension's line outward (7 mm a step, 5 tries) or turns a ⌀ / R to another angle. Returns the notes of what
        moved and the warnings of what could not be cleared. Best effort: a failure reads as «nothing found»."""
        moved: list[str] = []
        stuck: list[str] = []
        try:
            iv = cast(base, "IView")
            if abs(float(iv.Angle)) > 1e-6:
                return moved, stuck                       # a turned view: the boxes would need the matrix
            prev = self.app().ActiveDocument
            cast(d, "IKompasDocument").Active = True
            k5 = self._k5()
            doc2d = k5.ActiveDocument2D()
            rp = k5.GetParamStruct(15)
            dc = cast(base, "IDrawingContainer")
            mine = {int(cast(o, "IDrawingObject").Reference): o for o in made if try_cast(o, "IDimensionText")}
            existing: list[dict[str, Any]] = []
            for _, t in self.DIM_KINDS:
                for o in dc.Objects(t) or ():
                    if int(cast(o, "IDrawingObject").Reference) in mine:
                        continue
                    try:
                        it = self._dim_item(o, t, iv, doc2d, rp)
                    except pythoncom.com_error:
                        continue
                    if it is not None:
                        existing.append(it)
            for o in mine.values():
                t = int(cast(o, "IDrawingObject").DrawingObjectType)
                try:
                    it = self._dim_item(o, t, iv, doc2d, rp)
                except pythoncom.com_error:
                    continue
                if it is None:
                    continue
                hit = dim_clutter.clashes(it, existing)
                if hit and t == 9 and it.get("orient"):
                    ld = cast(o, "ILineDimension")
                    x1, y1, x2, y2, x3, y3 = (float(c) for c in (ld.X1, ld.Y1, ld.X2, ld.Y2, ld.X3, ld.Y3))
                    for k in range(1, dim_clutter.TRIES + 1):
                        ld.X3, ld.Y3 = dim_clutter.moved_anchor(it["orient"], x1, y1, x2, y2, x3, y3, k,
                                                                float(iv.Scale) or 1.0)
                        ld.Update()
                        cand = self._dim_item(o, t, iv, doc2d, rp)
                        if cand is not None and not dim_clutter.clashes(cand, existing):
                            moved.append(f"{it['label']}: its line moved {k * dim_clutter.STEP:g} mm outward — the "
                                         f"text lay on {', '.join(hit[:3])}")
                            it, hit = cand, []
                            break
                    else:
                        ld.X3, ld.Y3 = x3, y3             # nothing cleared it: back where it was
                        ld.Update()
                elif hit and t in (13, 14):
                    rd = cast(o, "IDiametralDimension" if t == 13 else "IRadialDimension")
                    ang0 = float(rd.Angle)
                    best: tuple[float, float, dict[str, Any]] | None = None     # (distance to the nearest, angle)
                    for ang in dim_clutter.ANGLES:
                        rd.Angle = ang
                        rd.Update()
                        cand = self._dim_item(o, t, iv, doc2d, rp)
                        if cand is None or dim_clutter.clashes(cand, existing):
                            continue
                        far = dim_clutter.nearest_distance(cand, existing)
                        if best is None or far > best[0]:
                            best = (far, ang, cand)
                    if best is not None:                  # the free angle farthest from the others' numbers
                        rd.Angle = best[1]
                        rd.Update()
                        moved.append(f"{it['label']}: turned to {best[1]:g}° — it lay on {', '.join(hit[:3])}")
                        it, hit = best[2], []
                    else:
                        rd.Angle = ang0
                        rd.Update()
                if hit:
                    stuck.append(f"{it['label']} lies on {', '.join(hit[:3])}: move it with drw_view_edit(move=…) or "
                                 "give another offset / angle")
                existing.append(it)
            self._reactivate(prev, d)
        except pythoncom.com_error:
            return moved, stuck
        return moved, stuck

    def _dim_centres(self, g: Any, frame: Any, p2: Any, i: int, spec: dict[str, Any],
                     objs: list[Any]) -> dict[str, Any]:
        """П.16 / Е2: holes (cylinder faces / circle edges) seen as circles in the view -> the ⌀ of the circle through
        their centres, and a point on each hole's circle in view coordinates for FindObject (at 45°: the centre
        marks' axes lie at 0° and 90°, s56)."""
        geos = [self._round_geom(g, o, i) for o in objs]
        for k, geo in enumerate(geos):
            if g.diameter_points(geo["centre"], geo["axis"], geo["r"], frame) is not None:
                raise KompasMcpError(Code.VALIDATION, f"dimensions[{i}].centres[{k}]: the hole is not seen as a "
                                     "circle in this view", hint="use the view along the hole axes")
        try:
            c, r = g.centres_circle([geo["centre"] for geo in geos])
        except ValueError as e:
            raise KompasMcpError(Code.VALIDATION, f"dimensions[{i}].centres: {e}") from None
        pts = []
        for geo in geos:
            x, y = p2(geo["centre"])
            pts.append((x + geo["r"] * 0.7071, y + geo["r"] * 0.7071))
        base = {k: v for k, v in spec.items() if k not in ("centres", "kind")}
        return {**base, "kind": "diameter", "center": list(c), "radius": r, "_centres": pts,
                "_from": f"⌀{2 * r:g} of the circle of centres of {len(geos)} holes"}

    def _find_in_view(self, d: Any, base: Any, fn: Any) -> Any:
        """Run fn (FindObject in view coordinates) with `base` as the current view, then make the view that was
        current current again. Making a view current reads its Scale as 0 until IView.Update() (live: a section
        added after it came out 1:1 instead of the base view's 1:2), so the views touched are updated. Measured
        (audit d02e16e): Scale reads 0 after every Current; IView.Update() then takes 0,2 ms and does not rebuild the
        view; writing Scale back does not help."""
        coll = self._views(d)
        current = coll.ActiveView
        iv = cast(base, "IView")
        iv.Current = True
        if not iv.Scale:
            # generalization test 30.11 (Т5): a projection view just made current found its hole circles 67–137 mm
            # off — FindObject read the view before its Scale was back; the second call (after the Update in
            # `finally`) found them all. Update it BEFORE the search.
            iv.Update()
        try:
            return fn()
        finally:
            cv = cast(current, "IView") if current is not None else None
            if cv is not None:
                cv.Current = True
            for v in {id(x): x for x in (iv, cv) if x is not None}.values():
                if not v.Scale:
                    v.Update()

    def _ordinate_dimension(self, d: Any, base: Any, geo: tuple[float, float, float, float], i: int) -> Any:
        """План 11 G-3, ГОСТ 2.307 п. 5.50 (координатный способ, s327–s331): an ordinate dimension from a common base.
        API7 has no interface for it (ksDrOrdinateDimension 40 only), API5 does: ksDocument2D.ksOrdinatedDimension
        with ko_OrdinatedDimParam — SPar = (base x, base y, measured x, measured y, text x, text y), DPar.type 0 =
        vertical. The base view is made current for the call (and given back), the value KOMPAS computed is read from
        the object (s330: NominalValue = y1 − y0) and compared with the planned one."""
        bx, by, px, py = geo
        k5 = self._k5()

        def make() -> Any:
            doc2d = k5.ActiveDocument2D()
            par = k5.GetParamStruct(117)                  # ko_OrdinatedDimParam
            spar = par.GetSPar()
            spar.x0, spar.y0, spar.x1, spar.y1, spar.x2, spar.y2 = bx, by, px, py, 0.0, 0.0
            par.SetSPar(spar)
            dpar = par.GetDPar()
            dpar.type = 0                                 # vertical ordinate (s331)
            par.SetDPar(dpar)
            return doc2d.ksOrdinatedDimension(par)

        ref = self._find_in_view(d, base, make)
        if not ref:
            raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS did not draw dimensions[{i}] (ordinate)")
        got = self._drawing_obj_by_ref(d, base, int(ref))
        tx = try_cast(got, "IDimensionText") if got is not None else None
        if tx is None:
            raise KompasMcpError(Code.VERIFY_FAILED, f"dimensions[{i}]: the ordinate dimension does not read back",
                                 details={"ref": int(ref)})
        value = float(tx.NominalValue)
        want = py - by
        if abs(value - want) > max(0.01, 1e-3 * abs(want)):
            raise KompasMcpError(Code.VERIFY_FAILED, f"dimensions[{i}]: the ordinate reads {value:g} mm, the points "
                                 f"give {want:g} mm", details={"ref": int(ref), "value": value, "want": want})
        return {"index": i, "kind": "ordinate", "ref": int(ref), "value": round(value, 6),
                "orientation": "vertical", "associative": False, "base": [bx, by]}

    @staticmethod
    def _drawing_obj_by_ref(d: Any, base: Any, ref: int) -> Any:
        """The drawn object with `ref` in the view's container (ordinates are not laid by IDrawingObjectType
        collections), or None."""
        coll = cast(d, "IKompasDocument2D").ViewsAndLayersManager.Views
        v = coll.ViewByNumber(int(cast(base, "IView").Number))
        if v is None:
            return None
        for o in as_list(cast(v, "IDrawingContainer").Objects(40)):      # ksDrOrdinateDimension
            if int(cast(o, "IDrawingObject").Reference) == ref:
                return o
        return None

    def _circle_of_centres(self, d: Any, base: Any, pts: list[tuple[float, float]], i: int) -> Any:
        """ISymbols2DContainer.CircularsCentries.Add on the projected hole circles found at `pts` (s56: it follows
        the model; the centre marks KOMPAS put on the holes stay). The view that was current is made current again."""
        k1 = cast(d, "IKompasDocument2D1")
        found = self._find_in_view(d, base, lambda: [k1.FindObject(x, y, 0.5, None) for x, y in pts])
        circles = [o for o in found if o is not None and cast(o, "IDrawingObject").DrawingObjectType == 2]
        if len(circles) != len(pts):
            raise KompasMcpError(Code.VERIFY_FAILED, f"dimensions[{i}].centres: found {len(circles)} of "
                                 f"{len(pts)} hole circles in the view", changed="no",
                                 hint="the holes must be drawn as circles in this view (not hidden lines)")
        cc = cast(cast(base, "ISymbols2DContainer").CircularsCentries.Add(circles, False, True, True),
                  "ICircularCentres")
        if not cc.Update():
            raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS rejected the circle of centres of dimensions[{i}]",
                                 details=self._kerr())
        return cc

    @staticmethod
    def _round_geom(g: Any, o: Any, i: int) -> dict[str, Any]:
        """Centre (mid-length for a face), axis and radius of a cylinder face or a circle / arc edge."""
        f = try_cast(o, "IFace")
        mo = try_cast(o, "IModelObject")
        if f is not None and mo is not None and mo.ModelObjectType == o3d_face:
            if not f.IsCylinder:
                raise KompasMcpError(Code.VALIDATION, f"dimensions[{i}].of: a cylindrical face or a circle edge "
                                     "(a cone has no single diameter: dimension its end circle edge)")
            u0, u1, v0, v1 = f.ParamUMin, f.ParamUMax, f.ParamVMin, f.ParamVMax
            r = float(f.Radius)

            def ring(fix: float, swap: bool) -> tuple[Any, float, Any]:
                lo, hi = (v0, v1) if swap else (u0, u1)
                ps = [(f.GetPoint(fix, lo + k * (hi - lo) / 3) if swap else f.GetPoint(lo + k * (hi - lo) / 3, fix))
                      [1:] for k in range(3)]
                return g.circle3(*ps)
            swap = False
            c_lo, rr, n = ring(v0, False)
            if abs(rr - r) > 1e-3 * max(1.0, r):         # u runs along the axis on this face: the other way round
                swap = True
                c_lo, rr, n = ring(u0, True)
            c_hi = ring(v1 if not swap else u1, swap)[0]
            mid = g.add(c_lo, g.sub(c_hi, c_lo), 0.5)
            axis = g.unit(g.sub(c_hi, c_lo)) if g.norm(g.sub(c_hi, c_lo)) > 1e-6 else n
            return {"centre": mid, "axis": axis, "r": r, "face": True}
        e = try_cast(o, "IEdge")
        if e is None or not (e.IsCircle or e.IsArc):
            raise KompasMcpError(Code.VALIDATION, f"dimensions[{i}].of: a cylindrical face or a circle / arc edge")
        mc = cast(e.MathCurve, "IMathCurve3D")
        t0, t1 = mc.ParamMin, mc.ParamMax
        c, r, n = g.circle3(*(mc.GetPoint(t0 + k * (t1 - t0) / 3)[1:] for k in range(3)))
        return {"centre": c, "axis": n, "r": r, "face": False}

    def _dim_of(self, g: Any, frame: Any, p2: Any, i: int, spec: dict[str, Any], o: Any) -> dict[str, Any]:
        kind = spec.get("kind", "diameter")
        if kind not in ("diameter", "radius"):
            raise KompasMcpError(Code.VALIDATION, f"dimensions[{i}]: `of` is for kind diameter / radius",
                                 hint="two faces / edges: between=[topo, topo] with kind linear")
        geo = self._round_geom(g, o, i)
        base = {k: v for k, v in spec.items() if k not in ("of", "kind")}
        side = g.diameter_points(geo["centre"], geo["axis"], geo["r"], frame)
        what = f"{'⌀' if kind == 'diameter' else 'R'}{2 * geo['r'] if kind == 'diameter' else geo['r']:g} of " \
               f"{'a cylinder' if geo['face'] else 'a circle edge'}"
        if side is None:                                  # seen as a circle here
            return {**base, "kind": kind, "center": list(geo["centre"]), "radius": geo["r"], "_from": what}
        if kind == "radius":
            raise KompasMcpError(Code.VALIDATION, f"dimensions[{i}]: the circle is seen edge-on in view; a radius "
                                 "goes where it is a circle", hint="kind=diameter puts ⌀ across it here")
        a2 = g.in_view(geo["axis"], frame)
        s2 = {**base, "kind": "linear", "p1": list(side[0]), "p2": list(side[1]), "diameter_sign": True,
              "orientation": g.side_orientation(a2), "_from": what + " (side view)"}
        if geo["face"] and "offset" not in spec:
            s2["offset"] = 0.0                            # across the image of the step (shaft practice)
        return s2

    @staticmethod
    def _feature_pts(o: Any, i: int) -> tuple[list[Any], Any, str]:
        """Points to dimension from (vertices), the normal of a planar face or None, and what it is."""
        mo = try_cast(o, "IModelObject")
        t = mo.ModelObjectType if mo is not None else None
        if t == o3d_face:
            f = cast(o, "IFace")
            if not f.IsPlanar:
                raise KompasMcpError(Code.VALIDATION, f"dimensions[{i}].between: a planar face, a straight edge "
                                     "or a vertex (a cylinder: `of` with kind diameter)")
            pts: list[Any] = []
            closed: list[Any] = []
            for e in as_list(f.LimitingEdges):
                ed = cast(e, "IEdge")
                if ed.IsCircle or ed.IsEllipse:         # closed outlines of holes: no corner (perf b904a7c P3)
                    closed.append(ed)
                    continue
                for end in (True, False):
                    p = ed.GetPoint(end)[1:]
                    if all(max(abs(a - b) for a, b in zip(p, q, strict=True)) > 1e-6 for q in pts):
                        pts.append(p)
            if not pts:                                 # a shaft's end face: its circle, a point on it
                pts = [ed.GetPoint(True)[1:] for ed in closed]
            if not pts:
                raise KompasMcpError(Code.VALIDATION, f"dimensions[{i}].between: the face has no edges to use")
            ok_, *nrm = f.GetNormal((f.ParamUMin + f.ParamUMax) / 2, (f.ParamVMin + f.ParamVMax) / 2)
            return pts, nrm, "face"
        if t == o3d_edge:
            ed = cast(o, "IEdge")
            return [ed.GetPoint(True)[1:], ed.GetPoint(False)[1:]], None, "edge"
        if t == o3d_vertex:
            return [cast(o, "IVertex").GetPoint()[1:]], None, "vertex"
        raise KompasMcpError(Code.VALIDATION, f"dimensions[{i}].between: faces, edges or vertices (topo:)")

    @staticmethod
    def _real_distance(d3: Any, a: Any, b: Any) -> float | None:
        """The distance KOMPAS itself measures between two model objects (IMeasurement3D; along the normal for
        parallel planes). None when it cannot say. No change of the model."""
        kd = cast(d3, "IKompasDocument")
        was_changed = bool(kd.Changed)
        try:
            part = cast(d3, "IKompasDocument3D").TopPart
            m = cast(part.Measurement3D, "IMeasurement3D")
            m.Object1, m.Object2 = a, b
            res = m.Calculate()
            if (res == -1 and try_cast(a, "IVertex") is not None and try_cast(b, "IVertex") is not None
                    and float(m.Lmin) > 0):
                return float(m.Lmin)       # protocol 41: two vertices answer -1 with the distance in Lmin (spike)
            if not res or res < 0:
                return None
            return float(m.LNormal if res in (2, 6, 10) else m.Lmin)
        except (pythoncom.com_error, AttributeError):
            return None
        finally:
            if not was_changed:
                cast(d3, "IKompasDocument1").SetChanged(False)

    def _dim_between(self, g: Any, frame: Any, p2: Any, i: int, spec: dict[str, Any], a: Any,
                     b: Any) -> dict[str, Any]:
        if spec.get("kind", "linear") != "linear":
            raise KompasMcpError(Code.VALIDATION, f"dimensions[{i}]: `between` is for kind linear")
        pa, na, ka = self._feature_pts(a, i)
        pb, nb, kb = self._feature_pts(b, i)
        n = na or nb
        if na and nb and abs(g.dot(na, nb)) < 1 - 1e-6:
            raise KompasMcpError(Code.VALIDATION, f"dimensions[{i}]: the two faces are not parallel",
                                 hint="an angle between faces: kind=angle")
        d2 = None
        if n is not None:
            d2 = g.in_view(n, frame)
            if math.hypot(*d2) < 1 - 1e-6:
                raise KompasMcpError(Code.VALIDATION, f"dimensions[{i}]: the face is not seen edge-on in view (its "
                                     "distance does not lie in the view plane)", hint="use a view where the "
                                     "faces are lines")
        orient = spec.get("orientation", "auto")
        if orient == "auto" and d2 is not None:
            orient = g.along_orientation(d2)
        off = float(spec.get("offset", 10.0))
        if d2 is not None:
            # the side the line goes to: + = up / right of the measuring direction's normal in the view
            nx, ny = (0.0, 1.0) if orient == "horizontal" else (1.0, 0.0) if orient == "vertical" else (-d2[1], d2[0])
            side = (nx * (1 if off >= 0 else -1), ny * (1 if off >= 0 else -1))
        else:
            side = (0.0, 1.0)
        ia, ib = g.pick_pair([p2(p) for p in pa], [p2(p) for p in pb], d2, side)
        p1, p2_ = pa[ia], pb[ib]
        value = abs(g.dot(g.sub(p2_, p1), n)) if n is not None else g.norm(g.sub(p2_, p1))
        if value < 1e-6:
            raise KompasMcpError(Code.VALIDATION, f"dimensions[{i}]: the two objects coincide (zero distance)")
        base = {k: v for k, v in spec.items() if k != "between"}
        if orient == "auto":
            a2, b2 = p2(p1), p2(p2_)
            orient = "horizontal" if abs(b2[0] - a2[0]) >= abs(b2[1] - a2[1]) else "vertical"
        return {**base, "kind": "linear", "p1": list(p1), "p2": list(p2_), "orientation": orient,
                "offset": off, "_value": value, "_contour": spec.get("offset_from", "contour") == "contour"
                and orient in ("horizontal", "vertical"), "_from": f"between a {ka} and a {kb}"}

    # s222-s224 (r3 cause 4; lesson 12 C15): KOMPAS keeps a special sign of a text as «@NN~» (ASCON's Опора СБ: items
    # [«ГОСТ 5264-80-Т3-», sign 34, «4»]); a plain «⊿» is a character the sheet's font lacks and drew «□»
    _SPECIAL_SIGNS = {"⊿": "@34~"}

    @classmethod
    def _special_signs(cls, text: str) -> str:
        # s272 (live 04.12): «&» opens KOMPAS's own text markup — a lone «&» is no text (Update False, the «&» of a
        # logic УГО), «a&b» drew «ab»; «&&» draws one «&» and reads back as «&»
        text = text.replace("&", "&&")
        for ch, markup in cls._SPECIAL_SIGNS.items():
            text = text.replace(ch, markup)
        return text

    @classmethod
    def _unspecial_signs(cls, text: str) -> str:
        for ch, markup in cls._SPECIAL_SIGNS.items():
            text = text.replace(markup, ch)
        return text

    @classmethod
    def _fractions_markup(cls, text: str) -> str:
        """«{{числитель|знаменатель}}» -> KOMPAS's own text markup «$dЧ;З$» (s157: written to a dimension text's
        Prefix / Suffix / TextUnder it becomes the items numerator / denominator / end — a stacked fraction)."""
        # s198 (protocol 54, B49): a lowercase letter right after «$d» is read as a code — «$dm6;M6$» drew «6/M6»;
        # a space before it keeps the letter («$d m6;M6$» draws m6/M6)
        return cls._TT_FRACTION.sub(
            lambda m: f"$d{' ' if m.group(1)[:1].islower() else ''}{m.group(1)};{m.group(2)}$", text)

    def _dim_text(self, t: Any, kind: str, spec: dict[str, Any], i: int) -> None:
        """Sign, prefix, suffix and tolerance of a dimension text (IDimensionText), before Update()."""
        if kind == "linear" and spec.get("diameter_sign"):
            t.Sign = 1                                     # ⌀ before the value (shaft on a side view)
        if kind == "thread" or (kind == "linear" and spec.get("thread")):
            # s46: «M10-6H» = no ⌀, prefix M, suffix. r3 cause 12 (lesson 4, «M42×2»): a thread seen from the side, its
            # two silhouette lines, takes the same text on a LINEAR dimension
            th = parse_metric_thread(str(spec["thread"]))
            if th is None:
                raise KompasMcpError(Code.VALIDATION, f"dimensions[{i}].thread: a metric designation from the model, "
                                     "e.g. 'M10', 'M42x2', 'M12LH'")
            t.Sign = 0
            t.Prefix.Str = "M"
            tol = (spec.get("thread_tolerance") or "").strip()
            t.Suffix.Str = th["rest"] + (f"-{tol}" if tol else "")
        if spec.get("prefix"):
            t.Prefix.Str = self._fractions_markup(str(spec["prefix"]))
        if spec.get("suffix"):
            t.Suffix.Str = self._fractions_markup(str(spec["suffix"]))     # «{{H7|g6}}»: a fraction (s157)
        if spec.get("text_under"):                         # backlog-next ПК5: «4 отв.» under the line (s132)
            t.TextUnder.Str = self._fractions_markup(str(spec["text_under"]))
        if spec.get("value_text"):
            # R3 blocker 29 (lesson 32/12 С10: «97» over the measured 97,5): a number typed over the measured one —
            # the review lists it as typed_by_hand
            t.AutoNominalValue = False
            t.NominalText.Str = str(spec["value_text"])
        if spec.get("tolerance") or spec.get("deviations"):
            self._dim_tolerance(t, spec, i)

    ROUGH_METHOD = {"any": 0, "removal": 1, "no_removal": 2}       # ГОСТ 2.309 sign types (s37)

    @classmethod
    def _rough_method(cls, name: Any, where: str) -> int:
        """The sign type of a roughness by name; an unknown name is refused (perf b963134 P3-5: it gave «removal»)."""
        if name is None or name == "":
            return cls.ROUGH_METHOD["removal"]
        if name not in cls.ROUGH_METHOD:
            raise KompasMcpError(Code.VALIDATION, f"{where}: method {name!r}: " + " | ".join(cls.ROUGH_METHOD))
        return cls.ROUGH_METHOD[name]

    @staticmethod
    def _dim_tolerance(t: Any, spec: dict[str, Any], i: int) -> None:
        """A REAL tolerance on the dimension by KOMPAS's own ESKD means (s39): the field (k6, H7…) makes KOMPAS
        take the limit deviations from its tolerance table (30 k6 -> +0,015/+0,002); `deviations` [upper, lower]
        for a non-standard tolerance. show: field | deviations | both (ГОСТ 2.307 allows each)."""
        show = spec.get("show") or ("both" if spec.get("tolerance") else "deviations")
        t.HasTolerance = True
        if spec.get("tolerance"):
            t.Tolerance = str(spec["tolerance"]).strip()
        if spec.get("deviations"):
            up, lo = (float(v) for v in spec["deviations"])
            if up < lo:
                raise KompasMcpError(Code.VALIDATION, f"dimensions[{i}]: upper deviation < lower")
            t.InitDeviations(up, lo)
        t.ToleranceOn = show in ("field", "both") and bool(spec.get("tolerance"))
        t.DeviationOn = show in ("deviations", "both")

    @staticmethod
    def _tolerance_read(t: Any) -> dict[str, Any]:
        out: dict[str, Any] = {}
        try:
            if t.HasTolerance:
                if clean(t.Tolerance):
                    out["tolerance"] = clean(t.Tolerance)
                up, lo = t.HighDeviationValue, t.LowDeviationValue
                if up or lo:
                    out["upper_mm"], out["lower_mm"] = round(up, 6), round(lo, 6)
        except pythoncom.com_error:
            pass
        return out

    def _roughness(self, d: Any, base: Any, g: tuple[float, float], spec: dict[str, Any]) -> tuple[Any, bool]:
        """Roughness sign on the projected edge at p1 (s37: IRough.BaseObject = the view's line found at the
        point, ShelfX/Y = the point -> the sign stands on the surface line with one binding). The view that was
        current is made current again."""
        x, y = g
        k1 = cast(d, "IKompasDocument2D1")
        edge = self._find_in_view(d, base, lambda: k1.FindObject(x, y, 1.0, None))
        ro = cast(cast(base, "ISymbols2DContainer").Roughs.Add(), "IRough")
        rp = cast(ro, "IRoughParams")
        rp.SignType = self._rough_method(spec.get("method"), "roughness")
        rp.RoughParamText.Str = str(spec["text"])
        if edge is not None:
            ro.BaseObject = edge
        ro.ShelfX, ro.ShelfY = x, y
        if not ro.Update():
            raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS rejected the roughness sign", details=self._kerr())
        return ro, bool(as_list(cast(ro, "IDrawingObject1").Constraints))

    @keeps_user_doc
    def _angle_dimension(self, d: Any, base: Any, number: int, g: tuple[float, ...]) -> Any:
        """API5 ksAngDimension in the view (s30: API7 IAngleDimension ignored Angle1/2 and X1..Y2 and measured
        nonsense). Returns the API7 object of the new dimension. The view that was current is made current again."""
        vx, vy, a1, a2, rad = g
        coll = self._views(d)
        current = coll.ActiveView
        cur_n = cast(current, "IView").Number if current is not None else None
        n0 = len(as_list(cast(base, "IDrawingContainer").Objects(10)))
        cast(d, "IKompasDocument").Active = True
        k5 = self._k5()
        doc2d = k5.ActiveDocument2D()
        try:
            doc2d.ksOpenView(int(number))
            par = k5.GetParamStruct(50)                            # ko_ADimParam
            sp, dp, tp = par.GetSPar(), par.GetDPar(), par.GetTPar()
            sp.Init()
            dp.Init()
            tp.Init(False)
            sp.xc, sp.yc, sp.ang1, sp.ang2, sp.rad, sp.dir = vx, vy, a1, a2, rad, 1
            par.SetSPar(sp)
            par.SetDPar(dp)
            par.SetTPar(tp)
            if not doc2d.ksAngDimension(par):
                raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS rejected the angular dimension",
                                     details={"kompas": k5.ksStrResult()})
        finally:
            if cur_n is not None and cur_n != number:
                try:
                    doc2d.ksOpenView(int(cur_n))
                except pythoncom.com_error:
                    pass
        objs = as_list(cast(base, "IDrawingContainer").Objects(10))
        if len(objs) <= n0:
            raise KompasMcpError(Code.VERIFY_FAILED, "the angular dimension was not found in the view")
        return cast(objs[-1], "IAngleDimension")

    _TT_FRACTION = re.compile(r"\{\{([^{}|]*)\|([^{}|]*)\}\}")

    _TT_FRACTION_READ = re.compile(r"\$d ?([^;$]*);([^$]*)\$")

    @classmethod
    def _tt_parts(cls, line: str) -> list[tuple[int, str]]:
        """A TT line with fractions «{{числитель|знаменатель}}» as KOMPAS text items (s155): 0 string, 1 numerator,
        2 denominator, 3 end of the fraction. The first item is always a string (may be empty)."""
        out: list[tuple[int, str]] = []
        pos = 0
        for m in cls._TT_FRACTION.finditer(line):
            out.append((0, line[pos:m.start()]))
            out += [(1, m.group(1)), (2, m.group(2)), (3, "")]
            pos = m.end()
        out.append((0, line[pos:]))
        return [out[0]] + [(k, t) for k, t in out[1:] if k != 0 or t]
