"""Checks and measurements of a document: inspect_check (collisions, coplanar overlaps, …) and measure in 3D and
on a drawing."""

from __future__ import annotations

import math
from typing import Any

from ..errors import Code, KompasMcpError
from .com_base import (
    DOCS_2D,
    cast,
    pythoncom,
    try_cast,
)


class MeasureOps:
    """Mixin for ComBackend: inspect_check, measure."""

    # ---------------------------------------------------------------- geometry check (PLAN §5 #9)
    CHECKS = {"boundary_edges": "CheckBoundaryEdges", "face_self_intersection": "CheckFaceSelfIntersection",
              "faces_intersection": "CheckFacesIntersection", "tiny_objects": "CheckTinyObjects",
              "spikes_and_cuts": "CheckSpikesAndCutes", "parallel": "CheckParallel"}

    RESULT_TYPES = {0: "boundary_edges", 1: "shell_tolerance", 2: "tiny_objects", 3: "spikes_and_cuts",
                    4: "no_parallel", 5: "face_self_intersection", 6: "faces_intersection", 7: "matching_edges",
                    8: "max_gabarit"}

    def inspect_check(self, doc: str, checks: list[str] | None = None, linear_tolerance_mm: float = 0.01
                      ) -> dict[str, Any]:
        """KOMPAS «Проверка геометрии» on the part (spike s14): a temporary ICheckGeometry object, never in the
        tree, removed afterwards; no Undo entry; the document's Changed flag is restored."""
        self._guard_modal()
        d, _ = self._resolve(doc)
        self._guard_user_busy(d)
        d3, part = self._top_part(d)
        kd = cast(d3, "IKompasDocument")
        was_changed = bool(kd.Changed)
        want = checks or [*self.CHECKS, "coplanar_overlap"]
        bad = [c for c in want if c not in self.CHECKS and c != "coplanar_overlap"]
        if bad:
            raise KompasMcpError(Code.VALIDATION, f"unknown checks {bad}", hint=", ".join([*self.CHECKS,
                                                                                         "coplanar_overlap"]))
        own = "coplanar_overlap" in want
        want = [c for c in want if c != "coplanar_overlap"]
        d3.EnableUndo = False
        cg = None
        try:
            issues = []
            r = None
            if want:
                cg = cast(part, "IMeasurementContainer").CheckGeometries.Add()  # typed already (QI fails)
                for c in want:
                    setattr(cg, self.CHECKS[c], True)
                cg.LinearTolerance = float(linear_tolerance_mm)
                cg.Update()
                r = cg.CheckGeometry()
            if own:
                issues += self._coplanar_overlaps(part)
            n = r.ResultCount if r is not None else 0
            for i in range(n):
                item = {"type": self.RESULT_TYPES.get(r.ResultType(i), str(r.ResultType(i)))}
                try:
                    item["value"] = r.ErrorValue(i)
                except pythoncom.com_error:
                    pass
                issues.append(item)
        finally:
            if cg is not None:
                try:
                    cast(cg, "IFeature7").Delete()
                except pythoncom.com_error:
                    pass
            d3.EnableUndo = True
            if not was_changed:
                cast(d3, "IKompasDocument1").SetChanged(False)
        by_type: dict[str, int] = {}
        for it in issues:
            by_type[it["type"]] = by_type.get(it["type"], 0) + 1
        return {"backend": "com", "doc": doc, "checks": want + (["coplanar_overlap"] if own else []),
                "ok": not issues, "issue_count": len(issues),
                "by_type": by_type, "issues": issues[:200]}

    COPLANAR_FACE_LIMIT = 150

    def _coplanar_overlaps(self, part: Any) -> list[dict[str, Any]]:
        """Lesson 30 passes: three flaps of a mirrored end overlapped each other — `ok` everywhere, the volume the same,
        KOMPAS's geometry check silent. Planar faces that look the SAME way (equal normals), lie in one plane and cover
        the same area are named: the faces of valid solid, or of touching solids (opposite normals), do not do so.
        Sampled on a 5 × 5 grid of each face; skipped over COPLANAR_FACE_LIMIT faces."""
        from .com_base import as_list, normal_at, o3d_face
        faces = [cast(f, "IFace") for f in as_list(cast(part, "IFeature7").ModelObjects(o3d_face))]
        if len(faces) > self.COPLANAR_FACE_LIMIT:
            return []
        planar = []
        for f in faces:
            if not f.IsPlanar:
                continue
            n = normal_at(f, 0.5, 0.5)
            p = f.GetPoint(0.5, 0.5)[1:]
            planar.append((f, n, sum(n[k] * p[k] for k in range(3))))
        out: list[dict[str, Any]] = []
        for i in range(len(planar)):
            for j in range(i + 1, len(planar)):
                a, na, da = planar[i]
                b, nb, db = planar[j]
                if sum(na[k] * nb[k] for k in range(3)) < 1 - 1e-6 or abs(da - db) > 1e-4:
                    continue
                hit = tot = 0
                for iu in range(1, 6):
                    for iv in range(1, 6):
                        pt = a.GetPoint(iu / 6.0, iv / 6.0)
                        if not pt[0] or a.GetDistanceToPoint(*pt[1:]) > 1e-6:
                            continue                       # a sample outside the (trimmed) face
                        tot += 1
                        hit += b.GetDistanceToPoint(*pt[1:]) < 1e-6
                if hit >= 2:
                    out.append({"type": "coplanar_overlap", "value": f"{hit}/{tot} samples",
                                "at_mm": [round(c, 3) for c in a.GetPoint(0.5, 0.5)[1:]]})
        return out

    # ksMeasureResultEnum: how the two objects relate (s25)
    MEASURE_RESULTS = {1: "axes_coaxial", 2: "axes_parallel", 3: "axes_intersect", 4: "axes_skew",
                       5: "axis_on_surface", 6: "axis_parallel_to_surface", 7: "axis_intersects_surface",
                       8: "axis_away_from_surface", 9: "surfaces_coincide", 10: "surfaces_parallel",
                       11: "surfaces_intersect", 12: "centres_distance", 13: "from_centre_distance"}

    def _measure_2d(self, d: Any, doc: str, obj1: str, obj2: str) -> dict[str, Any]:
        """R3 blocker 14 (lessons 22/1, 32/10 Ч1.22): the minimum distance between two objects drawn on a drawing or
        a fragment — 'view:ref' each (refs from drw_draw / inspect_model) — exact, by kompas_mcp.measure2d (API7 has
        no 2D measurer). In the view's own mm (= model mm of that view)."""

        from .. import measure2d as m2

        def prim(h: str) -> tuple[Any, ...]:
            parts = str(h).split(":")
            if len(parts) != 2 or not all(x.strip().lstrip("-").isdigit() for x in parts):
                raise KompasMcpError(Code.VALIDATION, f"{h!r}: on a drawing measure takes 'view:ref' of drawn objects "
                                     "(refs from drw_draw / inspect_model)")
            v = self._views(d).ViewByNumber(int(parts[0]))
            o = self._geometry_one(v, int(parts[1]), self.GEOMETRY_TYPES) if v is not None else None
            if o is None:
                raise KompasMcpError(Code.NOT_FOUND, f"{h}: no drawn object with this ref in view {parts[0]}")
            q = try_cast(o, "ILineSegment")
            if q is not None:
                return m2.segment(q.X1, q.Y1, q.X2, q.Y2)
            q = try_cast(o, "ICircle")
            if q is not None:
                return m2.arc(q.Xc, q.Yc, q.Radius)
            q = try_cast(o, "IArc")
            if q is not None:                        # P1 start, P2 end, P3 a point between (live probe)
                ang = [math.degrees(math.atan2(y - q.Yc, x - q.Xc)) % 360 for x, y in
                       ((q.X1, q.Y1), (q.X2, q.Y2), (q.X3, q.Y3))]
                ccw = (ang[2] - ang[0]) % 360 <= (ang[1] - ang[0]) % 360
                return m2.arc(q.Xc, q.Yc, q.Radius, ang[0], ang[1], ccw=ccw)
            q = try_cast(o, "IPoint")
            if q is not None:
                return m2.point(q.X, q.Y)
            raise KompasMcpError(Code.VALIDATION, f"{h}: measures a line segment, circle, arc or point")
        dist, pa, pb = m2.distance(prim(obj1), prim(obj2))
        return {"backend": "com", "doc": doc, "obj1": obj1, "obj2": obj2, "min_distance_mm": round(dist, 6),
                "closest_points": [[round(c, 6) for c in pa], [round(c, 6) for c in pb]],
                "note": "in the view's own mm (the model's, whatever the view scale)"}

    @staticmethod
    def _measure_vertex(a: Any, b: Any) -> dict[str, Any] | None:
        """The distance from a vertex to a vertex, face, edge or plane, computed from the vertex's point (KOMPAS's
        Measurement3D answers no vertex, pass 71). None when neither object is a vertex or the other is not one of
        those."""
        def point(o: Any) -> tuple[float, float, float] | None:
            vx = try_cast(o, "IVertex")
            if vx is None:
                return None
            ok, x, y, z = vx.GetPoint()
            return (float(x), float(y), float(z)) if ok else None

        pa, pb = point(a), point(b)
        if pa is None and pb is None:
            return None
        p, other = (pa, b) if pa is not None else (pb, a)
        q = point(other)
        try:
            if q is not None:
                dist = math.dist(p, q)
            elif (f := try_cast(other, "IFace")) is not None:
                dist = float(f.GetDistanceToPoint(*p))
            elif (e := try_cast(other, "IEdge")) is not None:
                dist = float(e.MathCurve.GetDistanceToPoint(*p))
            elif (pl := try_cast(other, "IPlane3D")) is not None:
                srf = pl.Surface
                u, v = (srf.ParamUMin + srf.ParamUMax) / 2, (srf.ParamVMin + srf.ParamVMax) / 2
                o = [float(c) for c in srf.GetPoint(u, v) if not isinstance(c, bool)][-3:]
                n = [float(c) for c in srf.GetNormal(u, v) if not isinstance(c, bool)][-3:]
                ln = math.sqrt(sum(c * c for c in n)) or 1.0
                dist = abs(sum((p[k] - o[k]) * n[k] for k in range(3))) / ln
            else:
                return None
        except (pythoncom.com_error, TypeError, ValueError, AttributeError):
            return None
        return {"min_distance_mm": round(dist, 6), "vertex_point_mm": [round(c, 6) for c in p],
                "measured_by": "server: from the vertex's point (KOMPAS's measurer takes no vertex)"}

    def measure(self, doc: str, obj1: str, obj2: str) -> dict[str, Any]:
        """Distance and angle between two model objects (faces, edges, vertices, planes, axes, components) via
        IPart7.Measurement3D (s25). Nothing is added to the tree; no Undo entry; Changed kept."""
        self._guard_modal()
        d, _ = self._resolve(doc)
        if cast(d, "IKompasDocument").DocumentType in DOCS_2D:
            return self._measure_2d(d, doc, obj1, obj2)
        self._guard_user_busy(d)
        d3, part = self._top_part(d)
        kd = cast(d3, "IKompasDocument")
        was_changed = bool(kd.Changed)
        ctx = {"doc": doc, "d3": d3, "part": part, "results": []}
        a, b = self._ref_obj(ctx, obj1), self._ref_obj(ctx, obj2)
        try:
            m = cast(part.Measurement3D, "IMeasurement3D")
            m.Object1, m.Object2 = a, b
            res = m.Calculate()
            if not res or res < 0:
                by_vertex = self._measure_vertex(a, b)
                if by_vertex is not None:
                    # pass 71 (lesson 12 step 17, B51): KOMPAS's measurer took no vertex at all (plane-vertex,
                    # face-vertex: KOMPAS_ERROR) - the distance from the vertex's point is computed here
                    return {"backend": "com", "doc": doc, "obj1": obj1, "obj2": obj2, **by_vertex}
                # protocol 54 (A42, B: a spiral; a point and the origin): KOMPAS_ERROR with KOMPAS's own
                # «Успешное завершение» as the details — the objects KOMPAS did not take are named instead
                kerr = self._kerr()
                kinds = []
                for o in (a, b):
                    try:
                        kinds.append(int(cast(o, "IModelObject").ModelObjectType))
                    except pythoncom.com_error:
                        kinds.append(None)
                quiet = "успешн" in str(kerr).lower()
                raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS could not measure these objects",
                                     hint="the measurer takes faces, edges, planes and axes of the model; a "
                                          "spiral, a 3D curve or two bare points it may not — measure to a face or "
                                          "an edge of a body instead",
                                     details={"model_object_types": kinds, **({} if quiet else {"kompas": kerr})})
            p1, p2 = m.GetMinPoint1(), m.GetMinPoint2()
            out: dict[str, Any] = {
                "backend": "com", "doc": doc, "obj1": obj1, "obj2": obj2,
                "relation": self.MEASURE_RESULTS.get(res, str(res)),
                "min_distance_mm": round(m.Lmin, 6), "max_distance_mm": round(m.Lmax, 6),
                "closest_points_mm": [[round(v, 6) for v in p[1:4]] for p in (p1, p2) if p and p[0]]}
            if res in (2, 6, 10):                       # parallel: the distance along the normal is meaningful
                out["normal_distance_mm"] = round(m.LNormal, 6)
            if m.IsAngleValid:
                out["angle_deg"] = round(m.Angle, 6)
                if m.Angle > 90 + 1e-9:     # measured along the directions/normals: the acute angle is the other
                    out["acute_angle_deg"] = round(180 - m.Angle, 6)
        finally:
            if not was_changed:
                cast(d3, "IKompasDocument1").SetChanged(False)
        return out
