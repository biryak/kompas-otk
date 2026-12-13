"""3D parts: the sketch of an operation - made on a plane or a face, with fragments inserted into it, bound to model
edges, and the note about an open contour."""

from __future__ import annotations

import os
from typing import Any

from ..errors import Code, KompasMcpError
from .com_base import (
    as_list,
    cast,
    clean,
    flag,
    ksHideMessageNo,
    pythoncom,
    try_cast,
)
from .com_part import (
    LINE_STYLES,
)
from .com_sketch import TakenNames, check_keys, check_model_keys, entity_fillet, expand_origin, to_sketch
from .com_stage import sketch_frame


class PartSketchOps:
    """Mixin for ComBackend: sketch_create and its stage. The sketch geometry itself: SketchOps."""

    # ================================================================ operation bodies (used by tools and batch)
    def _op_sketch(self, ctx: dict[str, Any], plane: str = "XY", entities: list[dict[str, Any]] | None = None,
                   name: str = "", constraints: list[dict[str, Any]] | None = None,
                   dimensions: list[dict[str, Any]] | None = None, parametric: bool = False,
                   into: str | None = None, auto_dimensions: bool = False,
                   remove: list[str] | None = None, edit: list[dict[str, Any]] | None = None,
                   model_points: bool = False, fragments: list[dict[str, Any]] | None = None) -> Any:
        if not fragments:
            return self._op_sketch_core(ctx, plane, entities, name, constraints, dimensions, parametric, into,
                                        auto_dimensions, remove, edit, model_points)
        # r3 cause 7 (lessons 22/7 Ф34-Ф36, 32/13, 33; s237 / s238): a fragment inserted INTO the sketch
        self._check_fragments(fragments)
        if model_points:
            raise KompasMcpError(Code.VALIDATION, "fragments go with entities in the sketch's own axes, not "
                                 "model_points")
        if entities or into:
            sk = self._op_sketch_core(ctx, plane, entities, name, constraints, dimensions, parametric, into,
                                      auto_dimensions, remove, edit, model_points)
        else:
            if constraints or dimensions or remove or edit:
                raise KompasMcpError(Code.VALIDATION, "constraints / dimensions / remove / edit go with entities "
                                     "or into")
            sk = cast(ctx["part"], "IModelContainer").Sketchs.Add()
            sk.Plane = self._plane(ctx, plane)
            if name:
                sk.Name = name
            sk.Update()
        ctx["fragments"] = self._sketch_fragments(sk, fragments)
        return sk

    def _op_sketch_core(self, ctx: dict[str, Any], plane: str = "XY", entities: list[dict[str, Any]] | None = None,
                        name: str = "", constraints: list[dict[str, Any]] | None = None,
                        dimensions: list[dict[str, Any]] | None = None, parametric: bool = False,
                        into: str | None = None, auto_dimensions: bool = False,
                        remove: list[str] | None = None, edit: list[dict[str, Any]] | None = None,
                        model_points: bool = False) -> Any:
        if model_points:
            return self._op_sketch_model(ctx, plane, entities or [], name, constraints, dimensions, parametric,
                                         into, auto_dimensions)
        if (remove or edit) and not into:
            raise KompasMcpError(Code.VALIDATION, "remove / edit go with into (the sketch to change)")
        if not entities and not into:  # an into call may only remove / edit
            raise KompasMcpError(Code.VALIDATION, "a sketch needs at least one entity")
        check_keys(entities or [], constraints or [], dimensions or [])   # every path, also the bare sketch
        if entities or (into and (constraints or dimensions)):
            # protocol 53 (lesson 2, K07): 'origin' in a dimension of an `into` call without new entities was «unknown
            # sketch reference» — the origin's helper point is added to the existing sketch then too
            entities, constraints, dimensions = expand_origin(entities or [], constraints or [], dimensions or [])
        if entities and any(e.get("type") == "projection" for e in entities):
            # plan 09 П.18 / gaps В2, В3: model edges and vertices as references of the sketch
            ents = []
            for e in entities:
                if e.get("type") == "projection":
                    if not isinstance(e.get("of"), str) or not e["of"].startswith(("topo:", "obj:")):
                        raise KompasMcpError(Code.VALIDATION, "a projection needs of = topo: of a model edge or "
                                             "vertex (from select)")
                    e = {**e, "_model": self._ref_obj(ctx, e["of"])}
                ents.append(e)
            entities = ents
        if into:
            sk = try_cast(self._ref_obj(ctx, into), "ISketch")
            if sk is None:
                raise KompasMcpError(Code.VALIDATION, f"{into} is not a sketch")
        else:
            if constraints or dimensions:  # a bad spec must fail before an empty sketch is added (plan 09 П.2)
                self._sketch_validate(entities or [], constraints or [], dimensions or [],
                                      TakenNames(ctx["part"] if dimensions else None))
            mc = cast(ctx["part"], "IModelContainer")
            sk = mc.Sketchs.Add()
            sk.Plane = self._plane(ctx, plane)
            if name:
                sk.Name = name
            sk.Update()
        if into or constraints or dimensions or parametric:
            info = self._sketch_fill(sk, entities or [], constraints or [], dimensions or [], parametric,
                                     auto_dimensions=auto_dimensions and parametric, part=ctx["part"],
                                     remove=remove, edit=edit)
            ctx.setdefault("sketch_info", []).append(info)
            return sk
        frag = sk.BeginEdit()
        try:
            dc = cast(cast(frag, "IKompasDocument2D").ViewsAndLayersManager.Views.ActiveView, "IDrawingContainer")
            for e in entities:
                self._draw_entity(sk, dc, e)
        finally:
            sk.EndEdit()  # never leave the sketch in edit mode between calls (PLAN §5)
        return sk

    FRAGMENT_KEYS = {"file", "x", "y", "angle", "scale", "mirror", "variables", "explode"}

    @classmethod
    def _check_fragments(cls, fragments: list[dict[str, Any]]) -> None:
        for i, f in enumerate(fragments):
            bad = set(f) - cls.FRAGMENT_KEYS
            if bad or not f.get("file") or "x" not in f or "y" not in f:
                raise KompasMcpError(Code.VALIDATION, f"fragments[{i}]: {{file (.frw), x, y, angle?, scale?, mirror?, "
                                     "variables? {external: value}, explode?}" + (f" - unknown {sorted(bad)}"
                                                                                  if bad else ""))
            if not str(f["file"]).lower().endswith(".frw") or not os.path.isfile(str(f["file"])):
                raise KompasMcpError(Code.NOT_FOUND, f"fragments[{i}]: {f['file']} is no existing .frw fragment")

    def _sketch_fragments(self, sk: Any, fragments: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Fragments inserted into a sketch by reference («Вставка - Фрагмент…»): the sketch's own 2D document takes
        IInsertionsManager.AddDefinition + InsertionObjects.Add (s237). Their external variables are set per
        insertion; explode=true is «Разрушить» (IKompasDocument2D1.DestroyObjects): the fragment's circles / arcs /
        lines and dimensions become the sketch's own, its variables the sketch's (named vN_<name>) (s238)."""
        out: list[dict[str, Any]] = []

        def sketch_vars() -> dict[str, float]:
            return {clean(cast(v, "IVariable7").Name): float(cast(v, "IVariable7").Value)
                    for v in as_list(cast(sk, "IFeature7").Variables(False, False))}
        before_vars = set(sketch_vars())
        frag = sk.BeginEdit()
        made: list[Any] = []
        try:
            doc2 = cast(frag, "IKompasDocument2D")
            im = cast(frag, "IInsertionsManager")
            dc = cast(doc2.ViewsAndLayersManager.Views.ActiveView, "IDrawingContainer")
            for i, f in enumerate(fragments):
                path = str(f["file"])
                name = os.path.splitext(os.path.basename(path))[0]
                with self._answering(self.app(), ksHideMessageNo):
                    df = im.AddDefinition(1, name, path)
                    ins = (cast(dc.InsertionObjects.Add(cast(df, "IInsertionDefinition")), "IInsertionFragment")
                           if df is not None else None)
                if ins is None:
                    raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS could not read fragments[{i}] as a fragment",
                                         details=self._kerr())
                made.append(ins)
                ins.SetPlacement(float(f["x"]), float(f["y"]), float(f.get("angle", 0.0)),
                                 flag(f, "mirror"))
                ins.Scale = float(f.get("scale", 1.0))
                row: dict[str, Any] = {"file": path}
                if not ins.Update():
                    raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS did not insert fragments[{i}]",
                                         details=self._kerr())
                if f.get("variables"):      # as in a drawing: the values go after the insertion, with their own Update
                    row["variables"] = self._insert_variables(ins, f["variables"], f"fragments[{i}]")
                else:
                    row["external_variables"] = {k: v.Value for k, v in self._insert_vars(ins).items()}
                if f.get("explode"):
                    if not cast(frag, "IKompasDocument2D1").DestroyObjects((ins,)):
                        raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS did not explode fragments[{i}]",
                                             details=self._kerr())
                    made.remove(ins)
                    row["exploded"] = True
                    now = sketch_vars()          # the variables this fragment brought (perf 31836fc P3)
                    added = {k: v for k, v in now.items() if k not in before_vars}
                    if added:
                        row["sketch_variables_added"] = added
                    before_vars |= set(now)
                out.append(row)
        except Exception:
            for ins in made:
                try:
                    cast(ins, "IDrawingObject").Delete()
                except pythoncom.com_error:
                    pass
            raise
        finally:
            sk.EndEdit()
        return out

    def _op_sketch_model(self, ctx: dict[str, Any], plane: str, entities: list[dict[str, Any]], name: str,
                         constraints: Any, dimensions: Any, parametric: bool, into: str | None,
                         auto_dimensions: bool) -> Any:
        """perf 91f8657 P2: entities in model mm, turned into the sketch's own axes once the sketch is there —
        an agent drawing on a face needed a probe sketch and an undo to learn them."""
        if not entities:
            raise KompasMcpError(Code.VALIDATION, "a sketch needs at least one entity")
        check_model_keys(entities)                # a bad entity fails before a sketch is added
        models: list[Any] = []                     # the model objects of projections, resolved before the sketch
        for e in entities:
            if e.get("type") == "projection" and (not isinstance(e.get("of"), str)
                                                  or not e["of"].startswith(("topo:", "obj:"))):
                raise KompasMcpError(Code.VALIDATION, "a projection needs of = topo: of a model edge or vertex "
                                     "(from select)")
            models.append(self._ref_obj(ctx, e["of"]) if e.get("type") == "projection" else None)
        if into:
            sk = try_cast(self._ref_obj(ctx, into), "ISketch")
            if sk is None:
                raise KompasMcpError(Code.VALIDATION, f"{into} is not a sketch")
        else:
            sk = cast(ctx["part"], "IModelContainer").Sketchs.Add()
            sk.Plane = self._plane(ctx, plane)
            if name:
                sk.Name = name
            sk.Update()
        fr = sketch_frame(cast(sk, "ISketch"))
        if fr is None:
            raise KompasMcpError(Code.KOMPAS_ERROR, "the sketch's axes could not be read")
        local = to_sketch(entities, fr)
        check_keys(local, constraints or [], dimensions or [])
        # protocol 52 (lesson 14, S-36): 'origin' in a dimension was «unknown sketch reference» with model_points —
        # the helper point of the sketch's origin (its own (0, 0), as without model_points) was never added
        local, constraints, dimensions = expand_origin(local, constraints or [], dimensions or [])
        for e, m in zip(local, models, strict=False):
            if m is not None:
                e["_model"] = m
        if into or constraints or dimensions or parametric:
            info = self._sketch_fill(sk, local, constraints or [], dimensions or [], parametric,
                                     auto_dimensions=auto_dimensions and parametric, part=ctx["part"])
            ctx.setdefault("sketch_info", []).append(info)
            return sk
        return self._draw_all(sk, local)

    def _draw_all(self, sk: Any, entities: list[dict[str, Any]]) -> Any:
        frag = sk.BeginEdit()
        try:
            dc = cast(cast(frag, "IKompasDocument2D").ViewsAndLayersManager.Views.ActiveView, "IDrawingContainer")
            for e in entities:
                self._draw_entity(sk, dc, e)
        finally:
            sk.EndEdit()
        return sk

    @staticmethod
    def _draw(dc: Any, e: dict[str, Any]) -> list[Any]:
        """Draw one entity; returns its KOMPAS objects (4 sides of a rect, the segments of a polyline)."""
        t = e.get("type")
        style = LINE_STYLES.get(e.get("style"), 1) if e.get("style") else (3 if e.get("axis") else 1)

        def seg(x1: float, y1: float, x2: float, y2: float, st: int = 1) -> Any:
            s = dc.LineSegments.Add()
            s.X1, s.Y1, s.X2, s.Y2, s.Style = x1, y1, x2, y2, st
            s.Update()
            return s
        if t == "line":
            return [seg(e["x1"], e["y1"], e["x2"], e["y2"], style)]
        rounded = entity_fillet(e)
        if rounded is not None:                     # plan 09 П.22 (s61): the sides, then one arc per corner
            out = [seg(*s) for s in rounded[0]]
            for spec in rounded[1]:
                a = dc.Arcs.Add()
                a.Xc, a.Yc, a.Radius = spec["xc"], spec["yc"], spec["r"]
                a.Angle1, a.Angle2, a.Direction = spec["a1"], spec["a2"], False     # counter-clockwise
                a.Update()
                out.append(a)
            return out
        if t == "rect":
            x, y, w, h = e["x"], e["y"], e["w"], e["h"]
            pts = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
            return [seg(x1, y1, x2, y2) for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1], strict=True)]
        if t == "circle":
            c = dc.Circles.Add()
            c.Xc, c.Yc, c.Radius, c.Style = e["xc"], e["yc"], e["r"], style     # axis: an axial circle (В5)
            c.Update()
            return [c]
        if t == "arc":
            a = dc.Arcs.Add()
            a.Xc, a.Yc, a.Radius = e["xc"], e["yc"], e["r"]
            # IArc.Direction=True is CLOCKWISE (dbg_arc_dir: ccw=True gave a 270° arc for 0->90)
            a.Angle1, a.Angle2, a.Direction, a.Style = e["a1"], e["a2"], not flag(e, "ccw", True), style
            a.Update()
            return [a]
        if t == "ellipse":                           # plan 09 П.22 / gap В11 (s58)
            el = cast(dc.Ellipses.Add(), "IEllipse")
            el.Xc, el.Yc, el.SemiAxisA, el.SemiAxisB = e["xc"], e["yc"], e["a"], e["b"]
            el.Angle, el.Style = float(e.get("angle", 0.0)), style
            el.Update()
            return [el]
        if t == "polygon":
            pg = cast(dc.RegularPolygons.Add(), "IRegularPolygon")
            pg.Xc, pg.Yc, pg.Radius, pg.Count = e["xc"], e["yc"], e["r"], int(e["count"])
            pg.Angle, pg.Style = float(e.get("angle", 0.0)), style
            pg.Describe = flag(e, "outside")   # r to the corners (inscribed) or to the sides
            pg.Update()
            return [pg]
        if t == "point":                             # backlog-next ПК1: an auxiliary point
            pt = dc.Points.Add()
            pt.X, pt.Y, pt.Style = e["x"], e["y"], 6    # вспомогательная (ksCSConstruction)
            pt.Update()
            return [pt]
        if t == "polyline":
            pts = e["points"]
            closed = e.get("closed", True)
            return [seg(x1, y1, x2, y2) for (x1, y1), (x2, y2)
                    in zip(pts, pts[1:] + (pts[:1] if closed else []), strict=False)]
        raise KompasMcpError(Code.VALIDATION, f"unknown sketch entity type {t!r}",
                             hint="line | rect | circle | arc | ellipse | polygon | polyline | point (axis=true)")

    def _open_contour_note(self, ctx: dict[str, Any], sketch: str, closed_hint: bool = False) -> str:
        """After a rejected extrusion / revolve: the sketch's free contour ends (plan 09 П.35 / gap В15), the usual
        cause. Empty when the contour is closed or the sketch cannot be read — unless closed_hint asks for the other
        cause (verification 87, lesson 33): KOMPAS error 19 for a contour whose ends meet within a thousandth but were
        never merged into points (a 'tangent' constraint does NOT merge them)."""
        try:
            sk = self._ref_obj(ctx, sketch)
            ref = self._resolve(ctx["doc"])[1]
            ends = self._sketch_definition(ctx["d3"], ref, sk)["sketch"].get("open_ends")
        except Exception:  # noqa: BLE001
            return ""
        if not ends:
            if not closed_hint:
                return ""
            return (": the contour's ends meet within a thousandth but are NOT merged into points — add a "
                    "«coincident» constraint at every joint ('tangent' does not merge points; a fragment's arcs "
                    "inserted into the sketch carry their own ends), then extrude again")
        parts = []
        for e in ends[:4]:
            n = e.get("nearest_free_end")
            parts.append(f"({e['x']:g}, {e['y']:g}) of {e['of']}" + (f", {n['distance_mm']:g} mm from the free end "
                                                                     f"({n['x']:g}, {n['y']:g})" if n else ""))
        return (f": the sketch contour is not closed — free ends {'; '.join(parts)} "
                "(fix the points or add a constraint 'coincident' / use a polyline with closed=true)")

    def sketch_create(self, doc: str, plane: str = "XY", entities: list[dict[str, Any]] | None = None,
                      name: str = "", constraints: list[dict[str, Any]] | None = None,
                      dimensions: list[dict[str, Any]] | None = None, parametric: bool = False,
                      into: str | None = None, auto_dimensions: bool = False,
                      remove: list[str] | None = None, edit: list[dict[str, Any]] | None = None,
                      model_points: bool = False, fragments: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        def body(ctx: dict[str, Any]) -> dict[str, Any]:
            ctx["doc"] = doc
            sk = self._op_sketch(ctx, plane=plane, entities=entities, name=name, constraints=constraints,
                                 dimensions=dimensions, parametric=parametric, into=into,
                                 auto_dimensions=auto_dimensions, remove=remove, edit=edit,
                                 model_points=model_points, fragments=fragments)
            ctx["results"].append(sk)
            info = ctx.get("sketch_info")
            extra: dict[str, Any] = {"sketch": info[0]} if info else {}
            if ctx.get("fragments"):
                extra["fragments"] = ctx["fragments"]
            if not into:
                # plan 09 П.15 / gap В6: on a face the sketch axes were named nowhere
                fr = sketch_frame(cast(sk, "ISketch"))
                if fr:
                    extra["sketch_axes"] = {k: fr[k] for k in ("origin_mm", "x", "y", "normal")}
            return {"created": [sk], "extra": extra}
        return self._stage(doc, "sketch_append" if into else "sketch_create", body, None)
