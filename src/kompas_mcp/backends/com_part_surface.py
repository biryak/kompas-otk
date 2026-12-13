"""3D parts: surfaces, helices and auxiliary geometry - offset planes, points, axes, local coordinate systems."""

from __future__ import annotations

import math
from typing import Any

from ..ecad.harness import check_point_name
from ..errors import Code, KompasMcpError
from .com_base import (
    as_list,
    cast,
    clean,
    dtNormal,
    dtReverse,
    etBlind,
    flag,
    ksLUnMM,
    o3d_face,
    o3d_planeOffset,
    try_cast,
)
from .com_stage import plane_frame, public_frame


class PartSurfaceOps:
    """Mixin for ComBackend: the surface operations of part_body and aux_plane."""

    SURFACE_OPS = {"points": ("rows",), "thicken": ("surfaces", "thickness"), "stitch": ("surfaces",),
                   "curves": ("u_curves", "v_curves"), "patch": ("edges",), "ruled": ("curves1", "curves2"),
                   "extrude": ("sketch", "depth"), "revolve": ("sketch", "axis"),
                   "trim": ("surface", "cutter"), "remove_faces": ("faces",)}

    SURFACE_MAY = {"points": {"op", "closed_u", "closed_v", "degree"}, "thicken": {"op", "reverse"},
                   "stitch": {"op", "solid"}, "curves": {"op"}, "patch": {"op"},
                   "ruled": {"op", "split_edges"},
                   "extrude": {"op", "reverse"}, "revolve": {"op", "angle"}, "trim": {"op", "reverse"},
                   "remove_faces": {"op", "keep_body"}}

    def _surface_body_area(self, part: Any, body_ref: int, feature: Any = None) -> float:
        """The area of the faces of one body (the faces of a surface carry no МЦХ area). With `feature` — the faces
        that feature made (perf c8d2d7d P3: walking every face of the part is dear on a part with a solid of hundreds
        of faces); none found there — the part's faces."""
        pools: list[Any] = []
        if feature is not None and try_cast(feature, "IFeature7") is not None:
            pools.append(as_list(cast(feature, "IFeature7").ModelObjects(o3d_face)))
        pools.append(None)
        for pool in pools:
            faces = pool if pool is not None else as_list(cast(part, "IFeature7").ModelObjects(o3d_face))
            total = 0.0
            for fo in faces:
                fa = cast(fo, "IFace")
                if fa.Body is not None and int(cast(fa.Body, "IBody7").Reference) == body_ref:
                    total += float(fa.GetArea(ksLUnMM))
            if total > 0:
                return total
        return 0.0

    @staticmethod
    def _surface_body_ref(o: Any) -> int | None:
        """The reference of the body a face (or the first face of a surface feature) belongs to."""
        face = try_cast(o, "IFace")
        if face is None and try_cast(o, "IFeature7") is not None:
            fs = as_list(cast(o, "IFeature7").ModelObjects(o3d_face))
            face = cast(fs[0], "IFace") if fs else None
        if face is None or face.Body is None:
            return None
        return int(cast(face.Body, "IBody7").Reference)

    def _op_surface(self, ctx: dict[str, Any], spec: dict[str, Any], name: str = "",
                    probe: dict[str, Any] | None = None) -> Any:
        """Block ПВ (lesson 9, s145): op=points — a surface through a mesh of points (rows of [x, y, z]; IMeshPoints
        Surface); op=thicken — surfaces become a solid of a given thickness (ISurfaceThickening); op=stitch — surfaces
        sewn into one (ISurfaceSewer; solid=true makes a body of a closed shell)."""
        op = spec.get("op")
        if op not in self.SURFACE_OPS:
            raise KompasMcpError(Code.VALIDATION, "surface.op: points | curves | patch | ruled | extrude | revolve | "
                                 "trim | remove_faces | stitch | thicken")
        need = self.SURFACE_OPS[op]
        miss = [k for k in need if k not in spec]
        extra = sorted(set(spec) - set(need) - self.SURFACE_MAY[op])
        if miss or extra:
            raise KompasMcpError(Code.VALIDATION, f"surface ({op}): " + "; ".join(
                ([f"missing {miss}"] if miss else []) + ([f"unknown {extra}"] if extra else [])),
                hint=f"{op} takes {', '.join(need)}")
        for key in ("split_edges", "keep_body", "solid", "closed_u", "closed_v", "reverse"):
            if key in spec:
                flag(spec, key)      # perf be320c3: true/false (0/1 also) — a string would silently flip the flag
        part = ctx["part"]
        if op == "points":
            rows = spec["rows"]
            if (not isinstance(rows, list) or len(rows) < 2 or any(not isinstance(r, list) or len(r) != len(rows[0])
                                                                    or len(r) < 2 for r in rows)):
                raise KompasMcpError(Code.VALIDATION, "surface.rows: at least 2 rows of equal length (2+ points), "
                                     "each point [x, y, z] mm")
            ms = cast(cast(part, "ISurfaceContainer").MeshPointsSurfaces.Add(), "IMeshPointsSurface")
            for i, row in enumerate(rows):
                if not ms.BeginPointsSeries(True, i):
                    raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS did not start a row of the mesh",
                                         details=self._kerr())
                for p in row:
                    if len(p) != 3:
                        raise KompasMcpError(Code.VALIDATION, "a point is [x, y, z] mm")
                    ms.AddPoint(float(p[0]), float(p[1]), float(p[2]), 1.0, 1, None)
                ms.EndPointsSeries()
            if flag(spec, "closed_u"):
                ms.ClosedU = True
            if flag(spec, "closed_v"):
                ms.ClosedV = True
            # protocol 59 (lesson 21, A02 / A06): without degree the mesh came out of order 3, KOMPAS's own (the
            # sample, fig. 9_006) is 4 — 4 by default now, and the answer names it
            rows_ = spec.get("rows") or []
            deg = int(spec.get("degree") or min(4, len(rows_), min((len(r) for r in rows_), default=4)))
            ms.DegreeU = ms.DegreeV = deg
            if probe is not None:
                probe["degree"] = deg
            obj: Any = ms
        elif op == "curves":
            mesh = cast(cast(part, "ISurfaceContainer").NurbsSurfacesByCurvesMeshs.Add(), "INurbsSurfaceByCurvesMesh")
            mesh.UCurves = [self._ref_obj(ctx, h) for h in spec["u_curves"]]
            mesh.VCurves = [self._ref_obj(ctx, h) for h in spec["v_curves"]]
            obj = mesh
        elif op == "patch":
            pt = cast(cast(part, "ISurfaceContainer").SurfacePatches.Add(), "ISurfacePatch")
            pt.Edges = [self._ref_obj(ctx, h) for h in spec["edges"]]
            obj = pt
        elif op == "ruled":
            rs = cast(cast(part, "ISurfaceContainer").RuledSurfaces.Add(), "IRuledSurface")
            prm = cast(rs.Parameters, "IRuledSurfaceParametersByCurves")
            prm.Curves1 = [self._ref_obj(ctx, h) for h in spec["curves1"]]
            prm.Curves2 = [self._ref_obj(ctx, h) for h in spec["curves2"]]
            # s301 (lesson 21 Ш10): «Разбивать на грани» decides whether a guiding curve of several COLLINEAR
            # segments gives one face or one per segment (a corner splits the surface anyway); KOMPAS's default is on
            if spec.get("split_edges") is not None:
                prm.SplitEdges = flag(spec, "split_edges")
            obj = rs
        elif op == "extrude":                        # lesson 32 pass, lesson 6: ExtrusionSurfaces.Add(60)
            if float(spec["depth"]) <= 0:
                raise KompasMcpError(Code.VALIDATION, "surface.depth must be > 0 mm")
            ex = cast(cast(part, "ISurfaceContainer").ExtrusionSurfaces.Add(60), "IExtrusion")
            ex.Sketch = self._ref_obj(ctx, spec["sketch"])
            ex.Direction = dtReverse if spec.get("reverse") else dtNormal
            ex.SetSideParameters(not spec.get("reverse"), etBlind, float(spec["depth"]), 0.0, False, None)
            obj = ex
        elif op == "revolve":                        # RotatedSurfaces.Add(61): a profile about an axis
            ang = float(spec.get("angle", 360.0))
            if not 0 < ang <= 360:
                raise KompasMcpError(Code.VALIDATION, "surface.angle: degrees, 0…360")
            ro = cast(cast(part, "ISurfaceContainer").RotatedSurfaces.Add(61), "IRotated")
            ro.Profile = self._ref_obj(ctx, spec["sketch"])
            ro.Axis = self._axis(ctx, str(spec["axis"]))
            ro.Direction = dtNormal
            ro.SetRotatedType(True, 0)
            ro.SetAngle(True, ang)
            obj = ro
        elif op == "trim":                           # TrimmedSurfaces: a surface cut by a plane / surface (s161)
            tr = cast(cast(part, "ISurfaceContainer").TrimmedSurfaces.Add(), "ITrimmedSurface")
            src = self._ref_obj(ctx, spec["surface"])
            tr.Surface = src
            tr.CutObject = self._ref_obj(ctx, spec["cutter"])
            if probe is not None:                    # protocols 49, 50: the area of the surface before the cut
                probe["body"] = self._surface_body_ref(src)
                if probe["body"] is not None:
                    probe["before"] = self._surface_body_area(part, probe["body"], src)
            tr.Sense = not spec.get("reverse")       # True keeps the side the cutter's normal looks to
            obj = tr
        elif op == "remove_faces":                   # FaceRemovers: «Удалить грани» of a surface / body
            fr = cast(cast(part, "ISurfaceContainer").FaceRemovers.Add(), "IFaceRemover")
            fr.Faces = [self._ref_obj(ctx, h) for h in spec["faces"]]
            fr.SaveBody = flag(spec, "keep_body")     # s161: True is refused (Update False), False works
            obj = fr
        elif op == "thicken":
            if float(spec["thickness"]) <= 0:
                raise KompasMcpError(Code.VALIDATION, "surface.thickness must be > 0 mm")
            faces = []
            for h in spec["surfaces"]:
                o = self._ref_obj(ctx, h)
                if try_cast(o, "IFace") is None and try_cast(o, "IFeature7") is not None:
                    faces += as_list(cast(o, "IFeature7").ModelObjects(o3d_face))      # a surface feature: its faces
                else:
                    faces.append(o)
            if not faces:
                raise KompasMcpError(Code.VALIDATION, "surface.surfaces: no face in the given objects")
            th = cast(cast(part, "IModelContainer").SurfaceThickenings.Add(), "ISurfaceThickening")
            th.Faces = faces
            cast(th, "IThinParameters").SetThinParameters(True, 1 if spec.get("reverse") else 0,
                                                          float(spec["thickness"]), 0.0)
            obj = th
        else:
            sew = cast(cast(part, "ISurfaceContainer").SurfaceSewers.Add(), "ISurfaceSewer")
            sew.Shells = [self._ref_obj(ctx, h) for h in spec["surfaces"]]
            sew.CreateBody = flag(spec, "solid")
            obj = sew
        if name:
            cast(obj, "IModelObject").Name = name
        if not cast(obj, "IModelObject").Update():
            raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS rejected the surface operation ({op})",
                                 details=self._kerr())
        if op == "trim" and probe is not None and probe.get("before"):
            # protocols 49, 50: reverse left out kept two strips of 43.96 mm² of a 5 350 mm² face and the answer said
            # ok. The part kept is read back: much less than the surface was — said, with the other side's area
            probe["kept"] = self._surface_body_area(part, probe["body"], obj)
            before, kept = probe["before"], probe["kept"]
            if kept < before / 3:
                other = "reverse=false" if spec.get("reverse") else "reverse=true"
                ctx.setdefault("warnings", []).append(
                    f"the trim kept {kept:.2f} of {before:.2f} mm² of the surface and dropped {before - kept:.2f}: "
                    f"the side the cutter's normal looks to stays, reverse=true keeps the other. If the dropped "
                    f"side was meant, delete this trim (feature_edit delete) and repeat with {other}")
        return obj

    HELIX_KEYS = {"diameter", "pitch", "height", "turns", "plane", "left", "down", "angle", "anchor"}

    HELIX_PLANES = {"XY": 1, "ZX": 2, "ZY": 3}               # o3d_planeXOY / XOZ / YOZ

    def _op_helix(self, ctx: dict[str, Any], spec: dict[str, Any], name: str = "") -> Any:
        """A cylindric spiral (plan 09 П.33 / gap Г13: a spring could not be built; s96, s97) through API5 3D
        (ksPart.NewEntity(o3d_cylindricSpiral)): a diameter and two of pitch / height / turns, on a default plane,
        starting at x = R. turnDir = right-hand (s97: the hand follows turnDir only; buildDir only the direction).
        anchor [u, v] (s300) is KOMPAS's «Точка привязки»: the point of the plane the spiral's axis passes through,
        i.e. the centre of the first turn — the turn itself still starts at u = R, and `angle` turns where. Read and
        set through api7 ICylindricSpiral3D (SetBasePoint / GetBasePoint), which the API5-created object answers."""
        bad = sorted(set(spec) - self.HELIX_KEYS)
        if bad:
            raise KompasMcpError(Code.VALIDATION, f"helix: unknown {bad}", hint=", ".join(sorted(self.HELIX_KEYS)))
        given = [k for k in ("pitch", "height", "turns") if spec.get(k) is not None]
        if spec.get("diameter") is None or len(given) != 2:
            raise KompasMcpError(Code.VALIDATION, "helix needs diameter and exactly two of pitch, height, turns",
                                 hint="e.g. {diameter: 20, pitch: 5, turns: 6}")
        try:
            nums = {k: float(spec[k]) for k in ("diameter", *given)}
        except (TypeError, ValueError, OverflowError):
            raise KompasMcpError(Code.VALIDATION, "helix: diameter, pitch, height and turns must be numbers (mm)",
                                 details={"given": {k: str(spec[k])[:120]
                                                    for k in ("diameter", *given)}}) from None
        if any(not math.isfinite(v) for v in nums.values()):
            # perf b5e7646 «следить» 10, finished: nan/inf pass the "> 0" test (nan <= 0 is False) and reach COM
            raise KompasMcpError(Code.VALIDATION, "helix: diameter, pitch, height and turns must be finite")
        if any(v <= 0 for v in nums.values()):
            raise KompasMcpError(Code.VALIDATION, "helix: diameter, pitch, height and turns must be > 0")
        plane = str(spec.get("plane", "XY"))
        if plane.lower().startswith(("obj:", "topo:")):
            # F1 (lesson 5а, pass 21 K.1 / spies s360, s361): API5's SetLocation takes two floats and API7's
            # SetBasePoint an (u, v) pair - a 3D point of the tree cannot be attached; and a spiral on an AUXILIARY
            # plane is refused by KOMPAS itself (error 145 «Операция потеряла опорные объекты»), so a plane handle is
            # no way round it either. Refuse it here, naming the real way out.
            raise KompasMcpError(Code.VALIDATION, "KOMPAS builds a spiral only on a standard plane: an auxiliary "
                                 "plane gives error 145 «Операция потеряла опорные объекты», and a 3D point cannot "
                                 "be attached (SetLocation/SetBasePoint take the base point's u, v in the plane)",
                                 changed="no", hint="helix.plane: XY | ZX | ZY; to start the spiral at a Z, move "
                                 "the body/feature afterwards (part_body(move)) or build the part on a plane the "
                                 "lesson's construction starts from")
        plane = plane.upper()
        if plane not in self.HELIX_PLANES:
            raise KompasMcpError(Code.VALIDATION, "helix.plane: XY | ZX | ZY")
        anchor: tuple[float, float] | None = None
        if spec.get("anchor") is not None:
            a = spec["anchor"]
            if not isinstance(a, (list, tuple)) or len(a) != 2:
                raise KompasMcpError(Code.VALIDATION, "helix.anchor: [u, v] — two numbers, mm, in the helix plane",
                                     hint="KOMPAS's «Точка привязки» is the point of the plane the spiral's axis "
                                          "passes through (the centre of the first turn); default 0, 0 — the first "
                                          "turn starts at u = R and `angle` turns where")
            try:
                anchor = (float(a[0]), float(a[1]))
            except (TypeError, ValueError):
                raise KompasMcpError(Code.VALIDATION, f"helix.anchor: {a!r} is not two numbers (mm)") from None
            if not all(math.isfinite(c) for c in anchor):      # perf b5e7646 «следить»: nan/inf would reach COM
                raise KompasMcpError(Code.VALIDATION, f"helix.anchor: {a!r} is not finite (mm)")
        cast(ctx["d3"], "IKompasDocument").Active = True
        part5 = self._k5().ActiveDocument3D().GetPart(-1)           # pTop_Part
        ent = part5.NewEntity(56)                                   # o3d_cylindricSpiral
        df = ent.GetDefinition()
        df.SetPlane(part5.GetDefaultEntity(self.HELIX_PLANES[plane]))
        df.buildMode = {frozenset(("pitch", "turns")): 0, frozenset(("pitch", "height")): 1,
                        frozenset(("turns", "height")): 2}[frozenset(given)]
        df.diam = float(spec["diameter"])
        df.firstAngle = float(spec.get("angle", 0.0))              # the start angle of the first turn, degrees
        df.turnDir = not spec.get("left", False)
        df.buildDir = not spec.get("down", False)
        for k, attr in (("pitch", "step"), ("height", "height"), ("turns", "turn")):
            if spec.get(k) is not None:
                setattr(df, attr, float(spec[k]))
        def helices() -> list[Any]:
            return [f for f in as_list(cast(ctx["part"], "IFeature7").SubFeatures(0, True, False))
                    if int(cast(f, "IModelObject").ModelObjectType) == 56]
        n0 = len(helices())
        if not ent.Create():
            raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS rejected the helix", details=self._kerr())
        mine = helices()
        if len(mine) != n0 + 1:                    # perf 5fa47f4 P3: the name must not go to an older helix
            raise KompasMcpError(Code.VERIFY_FAILED, "KOMPAS answered ok but no new helix is in the model tree")
        if name:
            cast(mine[-1], "IModelObject").Name = name           # IFeature7.Name is read-only (live recheck ПБ7)
        if anchor is not None:                                   # s300: api7 gives the API5 object its base point
            cyl = try_cast(mine[-1], "ICylindricSpiral3D")
            if cyl is None:
                raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS does not answer ICylindricSpiral3D for the spiral, "
                                     "so its anchor cannot be set")
            u, v = anchor
            if not cyl.SetBasePoint(u, v):
                raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS rejected the helix anchor",
                                     details=self._kerr())
            if not cyl.Update():
                raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS rejected the helix with its anchor",
                                     details=self._kerr())
            ok, got_u, got_v = cyl.GetBasePoint()
            if not ok or abs(got_u - u) > 1e-6 or abs(got_v - v) > 1e-6:
                raise KompasMcpError(Code.VERIFY_FAILED, f"the anchor did not hold: asked ({u:g}, {v:g}) mm, "
                                     f"KOMPAS reads ({got_u:g}, {got_v:g})")
        return mine[-1]

    def _op_offset_plane(self, ctx: dict[str, Any], base: str = "XY", offset: float = 0.0, reverse: bool = False,
                         name: str = "") -> Any:
        ag = cast(ctx["part"], "IAuxiliaryGeomContainer")
        p = cast(ag.Planes3D.Add(o3d_planeOffset), "IPlane3DByOffset")
        p.BasePlane = self._plane(ctx, base)
        p.Offset = float(offset)
        p.Direction = not reverse
        if name:
            cast(p, "IModelObject").Name = name
        if not cast(p, "IModelObject").Update():
            raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS rejected the offset plane", details=self._kerr())
        return p

    # ---------------------------------------------------------------- other auxiliary geometry (s32)
    def _aux_point(self, ctx: dict[str, Any], p: Any) -> Any:
        """[x, y, z] -> a new auxiliary point (IPoint3D by coordinates); a handle -> that object (vertex, point)."""
        if isinstance(p, (list, tuple)):
            if len(p) != 3:
                raise KompasMcpError(Code.VALIDATION, "a point is [x, y, z] mm or a handle")
            pt = cast(cast(ctx["part"], "IModelContainer").Points3D.Add(), "IPoint3D")
            pt.ParameterType = 1                                   # ksPParamCoord
            pt.X, pt.Y, pt.Z = (float(c) for c in p)
            if not pt.Update():
                raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS rejected the point {p}", details=self._kerr())
            if ctx.get("_aux_main") is not None:
                ctx.setdefault("extra_created", []).append(pt)
            return pt
        return self._ref_obj(ctx, str(p))

    def _op_aux(self, ctx: dict[str, Any], kind: str = "offset", base: str = "XY", offset: float = 0.0,
                reverse: bool = False, angle: float | None = None, line: str | None = None,
                points: list[Any] | None = None, by: str | None = None, refs: list[str] | None = None,
                at: list[float] | None = None, name: str = "") -> Any:
        """offset plane | plane at an angle to a plane through a line | plane through 3 points | axis | point."""
        if kind == "offset":
            return self._op_offset_plane(ctx, base=base, offset=offset, reverse=reverse, name=name)
        ag = cast(ctx["part"], "IAuxiliaryGeomContainer")
        ctx["_aux_main"] = True
        try:
            if kind == "angle":
                if angle is None or line is None:
                    raise KompasMcpError(Code.VALIDATION, "a plane at an angle needs base (plane), line (axis/edge) "
                                                          "and angle")
                a = float(angle) % 360
                # gap Г4: angle + 180 is the same plane — but turned over: a sketch on it is mirrored (Т.6, lesson 5:
                # blade sections on planes at 210…330°). A plane at a > 180 is exactly the one at 360 - a with
                # reverse=true (probe 26.11: the same sketch axes); 180 is the base plane turned over, and has no
                # other way to say it
                if not 0 < a <= 180:
                    raise KompasMcpError(Code.VALIDATION, "a plane at an angle: 0 < angle <= 180; a plane at a > 180 "
                                         f"is angle={360 - a:g} with reverse={'false' if reverse else 'true'} (the "
                                         "same plane, the same side up)")
                o = cast(ag.Planes3D.Add(15), "IPlane3DByAngle")       # o3d_planeAngle
                o.BasePlane = self._plane(ctx, base)
                o.BaseLine = self._axis(ctx, line)
                o.Angle = float(angle)
                o.Direction = not reverse
            elif kind == "perpendicular":
                # plan 09 П.33 / gap Г15 (s99): a plane normal to a curve / edge at a point — the profile plane of a
                # sweep along a bent path or a helix
                if line is None or at is None or len(at) != 3:
                    raise KompasMcpError(Code.VALIDATION, "a plane perpendicular to a curve needs line (the curve or "
                                         "edge: obj: / topo:) and at ([x, y, z] mm, a point on it)")
                edge = self._ref_obj(ctx, line)
                if try_cast(edge, "ISketch") is not None:      # live recheck ПБ6: KOMPAS refuses it with code 10
                    raise KompasMcpError(Code.VALIDATION, "perpendicular needs a model edge or a spatial curve "
                                         "(topo: / a helix), not a sketch", hint="a plane normal to a sketch arc: "
                                         "aux_plane(kind='three_points') through the arc's end and a point along "
                                         "its tangent")
                o = cast(ag.Planes3D.Add(21), "IPlane3DPerpendicularByEdge")    # o3d_planePerpendicular
                o.Edge = edge
                o.Point = self._aux_point(ctx, [float(v) for v in at])
            elif kind == "three_points":
                if not points or len(points) != 3:
                    raise KompasMcpError(Code.VALIDATION, "three_points needs points: three [x, y, z] or handles")
                ps = [self._aux_point(ctx, p) for p in points]
                o = cast(ag.Planes3D.Add(16), "IPlane3DBy3Points")     # o3d_plane3Points
                o.Point1, o.Point2, o.Point3 = ps
            elif kind == "axis":
                if by == "two_points":
                    if not points or len(points) != 2:
                        raise KompasMcpError(Code.VALIDATION, "an axis by two points needs points: two [x, y, z] "
                                                              "or handles")
                    ps = [self._aux_point(ctx, p) for p in points]
                    o = cast(ag.Axes3D.Add(10), "IAxis3DBy2Points")
                    o.Point1, o.Point2 = ps
                elif by == "edge":
                    o = cast(ag.Axes3D.Add(12), "IAxis3DByEdge")
                    o.Edge = self._ref_obj(ctx, (refs or [""])[0])
                elif by == "two_planes":
                    if not refs or len(refs) != 2:
                        raise KompasMcpError(Code.VALIDATION, "an axis by two planes needs refs: two planes/faces")
                    o = cast(ag.Axes3D.Add(9), "IAxis3DBy2Planes")
                    o.Plane1, o.Plane2 = (self._plane(ctx, r) for r in refs)
                elif by == "face":
                    o = cast(ag.Axes3D.Add(11), "IAxis3DByConeface")    # cylinder or cone axis
                    o.Face = self._ref_obj(ctx, (refs or [""])[0])
                else:
                    raise KompasMcpError(Code.VALIDATION, "axis by: two_points | edge | two_planes | face")
            elif kind == "point":
                if not at:
                    raise KompasMcpError(Code.VALIDATION, "a point needs at=[x, y, z]")
                ctx["_aux_main"] = None
                o = self._aux_point(ctx, at)
            elif kind == "connection":               # plan 10-И П8 (s259): «Точка подключения» of a harness
                if not at or len(at) != 3:
                    raise KompasMcpError(Code.VALIDATION, "a connection point needs at=[x, y, z] and name (the pin "
                                         "«1» or the address «X1:1»)")
                try:
                    name = check_point_name(name)
                except ValueError as e:
                    raise KompasMcpError(Code.VALIDATION, str(e)) from None
                cc = ag.ConjunctivePoints
                if any(clean(cast(cc.Item(i), "IConjunctivePoint").Name) == name for i in range(int(cc.Count))):
                    raise KompasMcpError(Code.VALIDATION, f"the part has a connection point {name!r} already")
                ctx["_aux_main"] = None
                o = cast(cc.Add(), "IConjunctivePoint")
                o.X, o.Y, o.Z = (float(c) for c in at)
            elif kind == "cs":                       # lesson 32 pass, lesson 6: «ЛСК» (s162)
                if not at or len(at) != 3:
                    raise KompasMcpError(Code.VALIDATION, "a local coordinate system needs at=[x, y, z] (its origin)")
                ctx["_aux_main"] = None
                lcs = cast(ag.LocalCoordinateSystems.Add(), "ILocalCoordinateSystem")
                lcs.X, lcs.Y, lcs.Z = (float(c) for c in at)
                o = lcs
            elif kind in ("polyline", "spline"):
                # block ПВ (lesson 9 pass, recipe from the probes): a 3D curve through points — AddVertex(k), then
                # ICurveVertexParam.SetParamVertex(x, y, z, 0)
                if not points or len(points) < 2 or any(
                        not isinstance(q, (list, tuple)) or len(q) != 3 for q in points):
                    raise KompasMcpError(Code.VALIDATION, f"a {kind} needs points: 2+ of [x, y, z] mm")
                curve = cast(ag.PolyLines.Add() if kind == "polyline" else ag.Splines3D.Add(),
                             "IPolyLine" if kind == "polyline" else "ISpline3D")
                for k, q in enumerate(points):
                    cast(curve.AddVertex(k), "ICurveVertexParam").SetParamVertex(
                        float(q[0]), float(q[1]), float(q[2]), 0.0)
                o = curve
            else:
                raise KompasMcpError(Code.VALIDATION, "kind: offset | angle | three_points | axis | point | "
                                     "polyline | spline | cs | connection")
        finally:
            ctx.pop("_aux_main", None)
        if name:
            cast(o, "IModelObject").Name = name
        if not cast(o, "IModelObject").Update() or not cast(o, "IModelObject").Valid:
            raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS rejected the auxiliary {kind}", details=self._kerr())
        return o

    def aux_plane(self, doc: str, base: str = "XY", offset: float = 0.0, reverse: bool = False,
                  name: str = "", kind: str = "offset", **kw: Any) -> dict[str, Any]:
        def body(ctx: dict[str, Any]) -> dict[str, Any]:
            ctx["doc"] = doc
            o = self._op_aux(ctx, kind=kind, base=base, offset=offset, reverse=reverse, name=name, **kw)
            ctx["results"].append(o)
            fr = public_frame(plane_frame(o)) if kind in ("offset", "angle", "three_points", "perpendicular") else None
            return {"created": [o, *ctx.get("extra_created", [])], "extra": {"plane": fr} if fr else {}}
        return self._stage(doc, f"aux_{kind}", body, None)
