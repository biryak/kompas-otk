"""Drawings: the dimensions the model itself holds (sketch and operation sizes) shown on the views of a drawing."""

from __future__ import annotations

import math
import os
import re
from typing import Any

from ..errors import Code, KompasMcpError
from .com_base import (
    DOCS_3D,
    as_list,
    cast,
    clean,
    ksHideMessageNo,
    o3d_face,
    off_recent_list,
    pythoncom,
    try_cast,
)


class DrawingModelDimOps:
    """Mixin for ComBackend: the model's own dimensions on a drawing (drw_add_dimension from_model)."""

    def _model_dims_read(self, src: str) -> tuple[list[dict[str, Any]], tuple[float, ...] | None]:
        """The sketch and operation dimensions of a saved part (plan 09 п. 1.1, spike s66): a COPY of the file is
        opened invisibly, ISymbols3DContainer.CreateGenerativeDimensions («Отобразить размеры эскизов и операций»)
        adds them as 3D dimensions there, their points (GetDimensionPoint kind 1: where they attach to the
        geometry), values and variables are read, and the copy is closed unsaved. On the model itself the call
        and the removal move UpdateStamp and set Changed (s66): its drawings would ask «Перестроить чертеж?».
        Rows: linear {p1, p2}, diameter / radius {centre, axis}; and the part's overall box (model mm). Kept per
        saved file (path, time, size): a second view, a second review read nothing again."""
        import copy as copy_
        if not src.lower().endswith(".m3d"):
            raise KompasMcpError(Code.VALIDATION, "from_model: the view must show a part (.m3d)",
                                 hint="an assembly drawing: dimension by model objects (between, of)")
        if not os.path.isfile(src):
            raise KompasMcpError(Code.NOT_FOUND, f"the model of the view is not on disk: {src}")
        st = os.stat(src)
        key = (os.path.normcase(os.path.abspath(src)), st.st_mtime_ns, st.st_size)
        cache = self.__dict__.setdefault("_model_dims_cache", {})
        if key not in cache:          # perf c057bfb P2: the saved file decides; a new save changes the key
            app = self.app()
            with off_recent_list(app):                       # the copy is deleted right after (perf c057bfb P1)
                cache[key] = self._model_dims_open(app, src)
            while len(cache) > 8:
                cache.pop(next(iter(cache)))
        rows, box = cache[key]
        return copy_.deepcopy(rows), box

    def _model_dims_open(self, app: Any, src: str) -> tuple[list[dict[str, Any]], tuple[float, ...] | None]:
        import shutil
        import tempfile

        from .. import dim_geometry as g
        tmp = tempfile.mkdtemp(prefix="kompas-mcp-dims-")
        rows: list[dict[str, Any]] = []
        box = None
        try:
            copy = os.path.join(tmp, "model.m3d")
            shutil.copyfile(src, copy)                     # the user's file and its time stay as they are
            prev = app.ActiveDocument
            # with a drawing active KOMPAS leaves out the operations' own dimensions (the depth of an extrusion,
            # s66): the copy is then opened visibly for the moment of the reading, and the drawing made active again
            seen = prev is None or cast(prev, "IKompasDocument").DocumentType not in DOCS_3D
            with self._answering(app, ksHideMessageNo):
                d = app.Documents.Open(copy, seen, False)  # changed in memory only, closed unsaved
            if d is None:
                raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS could not open a copy of the model")
            try:
                part = cast(cast(d, "IKompasDocument3D").TopPart, "IPart7")
                f7 = cast(part, "IFeature7")
                sym = cast(part, "ISymbols3DContainer")
                ok_, *gab = part.GetGabarit(True, True)       # before: the 3D dimensions widen it (s66)
                box = tuple(gab) if ok_ else None
                sym.CreateGenerativeDimensions(tuple(as_list(f7.SubFeatures(0, True, False))), False)

                def pt(d3d: Any, kind: int, k: int) -> list[float] | None:
                    res = d3d.GetDimensionPoint(kind, k)
                    return [float(c) for c in res[1:]] if res and res[0] else None

                def row(x: Any, kind: str) -> dict[str, Any]:
                    mo = cast(x, "IModelObject")
                    r: dict[str, Any] = {"kind": kind, "value": float(cast(x, "IDimensionText").NominalValue),
                                         "source": "sketch" if mo.ModelObjectType == 577 else "operation"}
                    var = sym.GetDimensionVariable(x)
                    if var is not None:
                        v7 = cast(var, "IVariable7")
                        r["variable"] = clean(v7.Name)
                        try:                             # plan 09 п. 1.5: DIM_TOL_VS_MODEL compares with the sheet
                            if v7.HasTolerance and (v7.ToleranceOn or v7.DeviationOn):
                                t = {"field": clean(v7.Tolerance).strip() or None,
                                     "upper_mm": round(float(v7.HighDeviation), 6),
                                     "lower_mm": round(float(v7.LowDeviation), 6)}
                                # a sketch variable reads DeviationOn with +0 / +0 by default: no tolerance given
                                if t["field"] or t["upper_mm"] or t["lower_mm"]:
                                    r["tol"] = t
                        except pythoncom.com_error:
                            pass
                    return r
                c = sym.LineDimensions3D
                for i in range(c.Count):
                    x = c.Item(i)
                    r, d3d = row(x, "linear"), cast(x, "IDimension3D")
                    r["p1"], r["p2"] = pt(d3d, 1, 0), pt(d3d, 1, 1)
                    rows.append(r)                       # no points: skipped with the reason
                rounds = []
                for coll, kind in (("DiametralDimensions3D", "diameter"), ("RadialDimensions3D", "radius")):
                    c = getattr(sym, coll)
                    for i in range(c.Count):
                        x = c.Item(i)
                        r = row(x, kind)
                        r["centre"] = pt(cast(x, "IDimension3D"), 1, 0)
                        (rounds if r["centre"] else rows).append(r)
                cyl = []                     # the cylinders: the axis of a ⌀, and a shaft step's radius as ⌀
                # only when there is a ⌀ / R or a revolved feature (perf 03198e4: a face walk per saved file)
                if rounds or any(cast(x, "IModelObject").ModelObjectType in (27, 28, 29)   # base/boss/cut rotated
                                 for x in as_list(f7.SubFeatures(0, True, False))):
                    for f in as_list(f7.ModelObjects(o3d_face)):
                        if cast(f, "IFace").IsCylinder:
                            cyl.append(self._round_geom(g, f, 0))
                for r in rows:
                    if r["kind"] == "linear" and r.get("p1") and r.get("p2"):
                        g.radius_as_diameter(r, cyl)
                if rounds:                                   # the axis: the cylinder of that radius through it
                    for r in rounds:
                        rad = r["value"] / 2 if r["kind"] == "diameter" else r["value"]
                        r["axis"] = next((cg["axis"] for cg in cyl if abs(cg["r"] - rad) <= 1e-3 * max(1.0, rad)
                                          and g.norm(g.cross(g.sub(r["centre"], cg["centre"]), cg["axis"])) <= 1e-3),
                                         None)
                        rows.append(r)
            finally:
                cast(d, "IKompasDocument").Close(0)
                if seen and prev is not None:
                    try:
                        cast(prev, "IKompasDocument").Active = True
                    except pythoncom.com_error:
                        pass
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        return rows, box

    @staticmethod
    def _drawn_dims(v: Any) -> tuple[list[Any], list[Any]]:
        """The ends of a view's linear dimensions and the centres and radii of its ⌀ / R (view mm)."""
        dc = cast(v, "IDrawingContainer")
        lin = [((ld.X1, ld.Y1), (ld.X2, ld.Y2)) for ld in (cast(o, "ILineDimension") for o in as_list(dc.Objects(9)))]
        rnd = [((dd.Xc, dd.Yc), dd.Radius) for t, itf in ((13, "IDiametralDimension"), (14, "IRadialDimension"))
               for dd in (cast(o, itf) for o in as_list(dc.Objects(t)))]
        return lin, rnd

    @staticmethod
    def _projector(av: Any) -> Any:
        """model point -> view point (view mm) of an associative view from 4 GetProjectionPoint: a view is a parallel
        projection, so the origin and the three unit points give every other point (perf c057bfb P3: 2 calls per
        dimension and view before). None if KOMPAS does not project."""
        pts = []
        for p in ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)):
            try:
                ok_, x, y = av.GetProjectionPoint(*p)
            except pythoncom.com_error:
                return None
            if not ok_:
                return None
            pts.append((float(x), float(y)))
        (ox, oy), *e = pts
        ex, ey, ez = ((a - ox, b - oy) for a, b in e)

        def proj(p: Any) -> tuple[float, float]:
            x, y, z = (float(c) for c in p)
            return ox + x * ex[0] + y * ey[0] + z * ez[0], oy + x * ex[1] + y * ey[1] + z * ez[1]
        return proj

    def _shown_where(self, d: Any, src: str, skip_view: int | None = None, refs: bool = False) -> Any:
        """where(row) -> the number of a view of the model `src` that already shows this model dimension, or None:
        a linear one whose ends meet a drawn dimension's along the measured direction (wherever its extension lines
        stand), a ⌀ / R by its centre and radius. Every size once on the sheet (ГОСТ 2.307).
        refs=True: where(row) -> every (view, Reference) of the drawn dimensions showing it (DIM_TOL_VS_MODEL)."""
        from .. import dim_geometry as g
        views = []
        vs = self._views(d)
        key = os.path.normcase(src)
        for k in range(vs.Count):
            v2 = vs.View(k)
            iv = cast(v2, "IView")
            a2 = try_cast(v2, "IAssociationView") if iv.ViewType != 0 else None
            if a2 is None or iv.Number == skip_view or os.path.normcase(clean(a2.SourceFileName)) != key:
                continue
            lin, rnd = self._drawn_dims(v2)
            if lin or rnd:
                rl, rr = [], []
                if refs:                         # the same order as _drawn_dims reads them
                    dc = cast(v2, "IDrawingContainer")
                    rl = [int(cast(o, "IDrawingObject").Reference) for o in as_list(dc.Objects(9))]
                    rr = [int(cast(o, "IDrawingObject").Reference) for t in (13, 14) for o in as_list(dc.Objects(t))]
                views.append((iv.Number, a2, lin, rnd, rl, rr))

        projs = {n: self._projector(a2) for n, a2, *_ in views}

        def hits(r: dict[str, Any]) -> list[tuple[int, int]]:
            out: list[tuple[int, int]] = []
            for n, _a2, lin, rnd, rl, rr in views:
                q = projs[n]
                if q is None:
                    continue
                if r["kind"] == "linear":
                    a, b = q(r["p1"]), q(r["p2"])
                    out += [(n, rl[i] if rl else -1) for i, (x, y) in enumerate(lin) if g.same_size(a, b, x, y)]
                else:
                    c = q(r["centre"])
                    rad = r["value"] / 2 if r["kind"] == "diameter" else r["value"]
                    out += [(n, rr[i] if rr else -1) for i, x in enumerate(rnd)
                            if math.hypot(c[0] - x[0][0], c[1] - x[0][1]) < 1e-2 and abs(x[1] - rad) < 1e-3]
                if out and not refs:
                    break
            return out

        if refs:
            return hits
        return lambda r: next((n for n, _ in hits(r)), None)

    def _model_dims_specs(self, d: Any, av: Any, base: Any, view: int, scale: float,
                          variables: list[str] | None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """from_model: the specs of the model's own dimensions this view shows, rows stacked beyond the outline."""
        from .. import dim_geometry as g
        p2 = self._projector(av)
        if p2 is None:
            raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS does not project model points onto view {view}")
        rows, box3 = self._model_dims_read(clean(av.SourceFileName))
        if variables:
            want = set(variables)
            rows = [r for r in rows if r.get("variable") in want]
            missing = sorted(want - {r.get("variable") for r in rows})
            if missing:
                raise KompasMcpError(Code.NOT_FOUND, f"no sketch or operation dimension drives {', '.join(missing)}",
                                     hint="inspect_model(variables) lists them; a variable only in an expression "
                                     "has no dimension of its own")
        frame = g.view_frame(p2((0, 0, 0)), p2((1, 0, 0)), p2((0, 1, 0)), p2((0, 0, 1)))
        have_lin, have_rnd = self._drawn_dims(base)
        elsewhere = self._shown_where(d, clean(av.SourceFileName), skip_view=view)
        specs, skipped = g.model_dims_for_view(rows, p2, frame, have_lin, have_rnd=have_rnd, elsewhere=elsewhere)
        stackable = [(i, s["orientation"], float(s["offset"]), s["_value"]) for i, s in enumerate(specs)
                     if s.get("_contour")]
        if stackable and box3:
            x1, y1, z1, x2, y2, z2 = box3
            corners = [p2((x, y, z)) for x in (x1, x2) for y in (y1, y2) for z in (z1, z2)]
            box = (min(c[0] for c in corners), min(c[1] for c in corners),
                   max(c[0] for c in corners), max(c[1] for c in corners))
            for i, off in g.stack(stackable).items():
                pts = [p2(specs[i]["p1"]), p2(specs[i]["p2"])]
                specs[i] = {**specs[i], "offset": g.contour_offset(specs[i]["orientation"], pts, box, off, scale)}
        if specs:      # the model's own dimensions are placed here: drw_add_dimension does not touch them again
            specs = [{**s, "_contour_done": True} for s in specs]
        return specs, skipped

    def _dims_from_model(self, av: Any, view: int, scale: float,
                         specs: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """`of` (a cylinder face or a circle / arc edge) and `between` (two of: planar face, straight edge, vertex)
        -> the p1/p2 or center/radius form, from the model geometry (plan 09 П.16, s-p16). The handles must be of
        the model this view shows. The line`s offset and the 8-mm rows beyond the view's outline are made by
        drw_add_dimension for every dimension of the call (plan 11 G-3), not here."""
        from .. import dim_geometry as g

        def p2(p: Any) -> tuple[float, float]:
            ok_, x, y = av.GetProjectionPoint(*(float(c) for c in p))
            if not ok_:
                raise KompasMcpError(Code.KOMPAS_ERROR, f"could not project {list(p)} onto view {view}")
            return float(x), float(y)
        o = p2((0, 0, 0))
        frame = g.view_frame(o, p2((1, 0, 0)), p2((0, 1, 0)), p2((0, 0, 1)))
        src = os.path.normcase(os.path.abspath(av.SourceFileName or ""))
        objs: dict[str, Any] = {}
        model: list[Any] = []
        revs: dict[str, int] = {}                     # one tree walk per model, not per handle (perf b904a7c P2)

        def obj(topo: Any, what: str) -> Any:
            m = re.match(r"^topo:(\d+):([0-9a-f]{8}):r\d+:\d+$", topo) if isinstance(topo, str) else None
            if m is None:
                raise KompasMcpError(Code.VALIDATION, f"{what}: a topo: handle from select on the model")
            if topo not in objs:
                doc = f"doc:{m[1]}:{m[2]}"               # resolve_topo checks the generation and the revision
                if doc not in revs:
                    d3, ref = self._resolve(doc)
                    if os.path.normcase(os.path.abspath(d3.PathName or "")) != src:
                        raise KompasMcpError(Code.VALIDATION, f"{what}: {topo} is of another model than view "
                                             f"{view} shows ({av.SourceFileName})", hint="select on the model of "
                                             "this view")
                    revs[doc] = self._rev(self._top_part(d3)[1], ref.key)
                    if not model:
                        model.append(d3)
                objs[topo] = self.resolve_topo(doc, topo, rev=revs[doc])
            return objs[topo]

        out: list[dict[str, Any]] = []
        for i, spec in enumerate(specs):
            if spec.get("of"):
                out.append(self._dim_of(g, frame, p2, i, spec, obj(spec["of"], f"dimensions[{i}].of")))
            elif spec.get("centres"):
                out.append(self._dim_centres(g, frame, p2, i, spec, [
                    obj(t, f"dimensions[{i}].centres[{k}]") for k, t in enumerate(spec["centres"])]))
            elif spec.get("between"):
                pair = spec["between"]
                if not isinstance(pair, (list, tuple)) or len(pair) != 2:
                    raise KompasMcpError(Code.VALIDATION, f"dimensions[{i}].between: two topo: handles")
                oa, ob = obj(pair[0], f"dimensions[{i}].between[0]"), obj(pair[1], f"dimensions[{i}].between[1]")
                s2 = self._dim_between(g, frame, p2, i, spec, oa, ob)
                real = self._real_distance(model[0], oa, ob) if model else None
                if real is not None and abs(real - s2["_value"]) > 1e-3 * max(1.0, real):
                    # lesson 33 passes: a face of a component with a turned coordinate system gave its points in the
                    # component's frame — 14.87 instead of 299.5, and the answer was ok
                    raise KompasMcpError(
                        Code.VALIDATION, f"dimensions[{i}].between: KOMPAS measures {real:g} mm between the two "
                        f"objects, their points give {s2['_value']:g}: a component with a turned coordinate system "
                        "(select gives its points in its own frame)", hint="give p1 / p2 as MODEL points on the "
                        "edges instead", changed="no")
                out.append(s2)
            else:
                out.append(spec)
        return out
