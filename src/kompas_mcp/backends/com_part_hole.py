"""3D parts: holes - simple, counterbored, countersunk, centre and threaded ones, on a plane, a cylinder or a cone."""

from __future__ import annotations

from typing import Any

from ..errors import Code, KompasMcpError
from .com_base import (
    as_list,
    cast,
    clean,
    kompas_major,
    o3d_face,
    o3d_vertex,
    pythoncom,
    try_cast,
)
from .com_part import (
    face_turn_deg,
)
from .com_stage import PLANES


class PartHoleOps:
    """Mixin for ComBackend: part_hole."""

    def _op_hole(self, ctx: dict[str, Any], face: str, ref1: str | None = None, dist1: float = 0.0,
                 ref2: str | None = None, dist2: float = 0.0, at: list[float] | None = None,
                 diameter: float | None = None, depth: float | None = None, through: bool = False,
                 thread: str | None = None, thread_length: float | None = None, standard: str | None = None,
                 end: str = "cone", name: str = "", form: str = "simple",
                 counterbore: dict[str, float] | None = None, countersink: dict[str, float] | None = None,
                 cone: dict[str, float] | None = None, until: str | None = None) -> Any:
        """Hole feature (IHoles3D) on a planar face. Position: `at` = point coordinates on the face
        (Point3DParamSurface.OffsetType=3; dbg_hole_ot3: on faces parallel to XY they are global X, Y) or distances
        from two references (OffsetType=2 = mm; 1 = percent; spike s09b). Round faces accept no plane/face references
        (dbg_hole_refs) -> use `at`. Optional thread: a separate IThread on the hole's cylinder (spike s09c: the
        hole's built-in thread stays Valid=False)."""
        if at is None and not (ref1 and ref2):
            raise KompasMcpError(Code.VALIDATION, "give at=[x, y] or ref1/dist1 + ref2/dist2")
        th_info = None
        if thread:
            from .. import threads
            th_info = threads.resolve(thread, standard, threads.find_db(kompas_major()))
            if diameter is None:
                diameter = th_info["d1"]
        if not diameter or diameter <= 0:
            raise KompasMcpError(Code.VALIDATION, "give diameter (mm) or thread (e.g. 'M8')")
        if sum(bool(v) for v in (through, depth, until)) != 1:
            raise KompasMcpError(Code.VALIDATION, "give exactly one of depth (mm), through=true or until (a face "
                                 "or vertex the hole runs to)")
        form_type = self._hole_form_type(form, counterbore, countersink, cone)
        base = self._ref_obj(ctx, face)
        f = try_cast(base, "IFace")
        # plan 09 П.20 / gaps Г2, Г10: holes on round faces (a bush, a shaft) — at = a point ON the face [x, y, z]
        round_face = f is not None and (f.IsCylinder or f.IsCone)
        if f is None or not (f.IsPlanar or round_face):
            raise KompasMcpError(Code.VALIDATION, "the hole needs a planar, cylindrical or conical face (topo:)")
        if round_face and (at is None or len(at) != 3):
            raise KompasMcpError(Code.VALIDATION, "on a cylindrical / conical face give at = [x, y, z], a point on "
                                 "that face (model mm)", hint="select(kind='face', at=...) checks the point is on it")
        holes = cast(ctx["part"], "IModelContainer").Holes3D
        hole = holes.Add()
        disp = cast(hole, "IHoleDisposal")
        disp.BaseSurface = base
        pps = cast(disp.Point3DParamSurface, "IPoint3DParamSurface")
        # a planar face NOT parallel to XY: [x, y] are not its coordinates (the references of ref1 / ref2 are refused
        # there too — lessons 3, 32); a 3-number `at` (a point ON it) goes the way of a round face: (u, v) in percent
        by_point = round_face or (f.IsPlanar and at is not None and len(at) == 3)
        if by_point:
            # s-p20b: «coordinates on the face» (OffsetType 3) are refused on a cylinder; percent of the face's
            # parameter range (OffsetType 1) is taken — the point is projected to (u, v) first
            pt = [float(c) for c in at]
            ok_p, u, v = f.NearPointProjection(*pt)
            if not ok_p or f.GetDistanceToPoint(*pt) > 0.01:
                raise KompasMcpError(Code.VALIDATION, f"the point {at} is not on this face")
            pps.OffsetType = 1
            pps.Offset1 = 100.0 * (u - f.ParamUMin) / ((f.ParamUMax - f.ParamUMin) or 1.0)
            pps.Offset2 = 100.0 * (v - f.ParamVMin) / ((f.ParamVMax - f.ParamVMin) or 1.0)
            if f.IsCylinder:
                self._hole_cylinder_placement(f, ctx)
        elif at is not None:
            if len(at) != 2:
                raise KompasMcpError(Code.VALIDATION, "on a planar face at = [x, y]")
            pps.OffsetType = 3  # coordinates on the face
            pps.Offset1, pps.Offset2 = float(at[0]), float(at[1])
        else:
            self._hole_by_refs(pps, ctx, ref1, ref2, dist1, dist2)
        h3 = cast(hole, "IHole3D")
        h3.HoleType = form_type
        h3.Diameter = float(diameter)
        if form_type:
            said = self._hole_form(h3, form, counterbore, countersink, cone, float(diameter))
            if said:
                ctx["hole_defaults"] = said
        self._hole_depth_end(through, h3, until, ctx, depth, end)
        h3.ShowThread = False
        if name:
            h3.Name = name
        if not h3.Update():
            raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS rejected the hole parameters", details=self._kerr())
        if round_face:                                 # the axis must pass through the point asked
            self._hole_landed_check(diameter, hole, counterbore, countersink, cone, pt, at, f, u, v)
        if th_info:
            self._hole_thread(diameter, hole, ctx, th_info, thread_length)
        return hole

    def _hole_form_type(self, form: str, counterbore: dict[str, float] | None, countersink: dict[str, float] | None,
                        cone: dict[str, float] | None) -> Any:
        """IHole3D.HoleType of the form asked; the sizes the form needs must be given."""
        form_type = self.HOLE_FORMS.get(form)
        if form_type is None:
            raise KompasMcpError(Code.VALIDATION, f"form: {' | '.join(self.HOLE_FORMS)}")
        need = {"counterbore": ("counterbore",), "countersink": ("countersink",),
                "countersink_counterbore": ("countersink", "counterbore"), "cone": ("cone",)}.get(form, ())
        sizes = {"counterbore": counterbore, "countersink": countersink, "cone": cone}
        missing = [k for k in need if not sizes[k]]
        if missing:
            raise KompasMcpError(Code.VALIDATION, f"form={form} needs {missing}: sizes from the user or the fastener "
                                 "standard, never guessed", hint="counterbore {diameter, depth}; countersink "
                                 "{diameter, angle}; cone {diameter, angle}")
        return form_type

    @staticmethod
    def _hole_cylinder_placement(f: Any, ctx: dict[str, Any]) -> None:
        """What one percent of the hole's offsets is on this cylinder — for tying them to variables (protocol 53)."""
        # protocol 53 (lesson 2, К26–К29): «the angle v42/2 has nowhere to be tied» — the hole's own variables
        # «Смещение (U, %)» / «(V, %)» are; what 1 % is on THIS face (U: turns of the axis, s184; V: mm along)
        try:
            um = (f.ParamUMin + f.ParamUMax) / 2
            p_v0, p_v1 = f.GetPoint(um, f.ParamVMin)[1:], f.GetPoint(um, f.ParamVMax)[1:]
            axial = sum((a - b) ** 2 for a, b in zip(p_v0, p_v1, strict=True)) ** 0.5
            turn = face_turn_deg(f, (f.ParamVMin + f.ParamVMax) / 2)   # protocol 57 (B53, B63–B64)
            ctx["hole_placement"] = {
                "u_percent_deg": round(turn / 100.0, 6), "v_percent_mm": round(axial / 100.0, 6),
                "note": "the offsets are the hole's variables «Смещение (U, %)» (round the axis) and «(V, "
                        "%)» (along it): tie them with variables_set(obj=hole, expr), e.g. U = angle / "
                        f"{turn / 100.0:g}"}
        except (pythoncom.com_error, TypeError, ValueError):
            pass

    def _hole_by_refs(self, pps: Any, ctx: dict[str, Any], ref1: str | None, ref2: str | None, dist1: float,
                      dist2: float) -> None:
        """The hole's position by distances from two references (the references first, then the offset type, s190)."""
        # protocol 53 (lesson 1, V55; s190): the references FIRST, then OffsetType — set after OffsetType=2 the
        # default planes (and the tree's plane objects) were refused; before it both are taken
        ok_refs = pps.SetObject1(self._ref_obj(ctx, ref1)) and pps.SetObject2(self._ref_obj(ctx, ref2))
        pps.OffsetType = 2  # absolute distances
        if not ok_refs:
            # protocol 52 (lesson 1, V-17): ref1=ZX, ref2=ZY on a top face parallel to XY were refused and the hint
            # said the face was not parallel to XY — it was; the default planes were what KOMPAS did not take
            planes = [r for r in (ref1, ref2) if str(r).upper() in PLANES]
            raise KompasMcpError(Code.VALIDATION, "KOMPAS did not accept ref1/ref2 as position references",
                                 hint=(f"KOMPAS takes no default plane ({', '.join(planes)}) as a reference "
                                       "here: use straight edges of the base face or planar side faces, or "
                                       "at=[x, y] on a face parallel to XY" if planes else
                                       "use straight edges of the base face or planar side faces; on a round "
                                       "face or one not parallel to XY use at=[x, y, z], a point on the face"))
        pps.Offset1, pps.Offset2 = float(dist1), float(dist2)

    def _hole_depth_end(self, through: bool, h3: Any, until: str | None, ctx: dict[str, Any], depth: float | None,
                        end: str) -> None:
        """The depth of the hole (through, up to a face or a vertex, a number) and its end (drill point or flat)."""
        if through:
            h3.DepthType = 1  # ksDTReachThrough
        elif until:
            # backlog-next ПК2 (lessons 4, 5): «до объекта» — DepthType 2 with the face or the vertex (s133)
            target = self._ref_obj(ctx, until)
            h3.DepthType = 2  # ksDTObject
            if cast(target, "IModelObject").ModelObjectType == o3d_vertex:
                h3.DepthVertex = target
            else:
                h3.DepthFace = target
        else:
            h3.DepthType = 0
            h3.Depth = float(depth)
        # always explicit: a new IHole3D reads EndFaceType=0 but builds a 118° drill point (dbg_hole_volume)
        if end == "cone":
            h3.EndFaceType = 1  # ksEFConic
            h3.EndFaceAngle = 118.0
        elif end == "flat":
            h3.EndFaceType = 0  # ksEFFlat
        else:
            raise KompasMcpError(Code.VALIDATION, "end must be 'cone' (118° drill point) or 'flat'")

    @staticmethod
    def _hole_landed_check(diameter: float | None, hole: Any, counterbore: dict[str, float] | None,
                           countersink: dict[str, float] | None, cone: dict[str, float] | None, pt: Any,
                           at: list[float] | None, f: Any, u: Any, v: Any) -> None:
        """A hole on a round face: its axis passes through the point asked, and it runs into the body, not outward."""
        r = float(diameter) / 2
        cyl = [cast(o, "IFace") for o in as_list(cast(hole, "IFeature7").ModelObjects(o3d_face))
               if cast(o, "IFace").IsCylinder and abs(cast(o, "IFace").Radius - r) < 1e-3]
        # a countersink / counterbore / cone entry puts the point on a wider face than the bore: the distance
        # to the nearest hole face is between r and the entry's radius (live: a ⌀12 countersink on ⌀6 read 3.46)
        wide = max([float(diameter) / 2] + [float(v) / 2 for src in (counterbore, countersink, cone)
                                            for k, v in (src or {}).items() if k == "diameter"])
        if cyl and not (r - 0.05 <= min(c.GetDistanceToPoint(*pt) for c in cyl) <= wide + 0.05):
            raise KompasMcpError(Code.VERIFY_FAILED, f"the hole did not land on {at}")
        if cyl:
            # live recheck ПБ4 (Лопасть 22–24): a hole on a cone ran OUTWARD, through the blades next to it, and
            # the answer was ok (the volume did go down). KOMPAS's face normal points out of the material, so the
            # middle of the bore's wall must lie on the other side of the entry point
            _, nx, ny, nz = f.GetNormal(u, v)
            c0 = cyl[0]
            _, px, py, pz = c0.GetPoint((c0.ParamUMin + c0.ParamUMax) / 2, (c0.ParamVMin + c0.ParamVMax) / 2)
            if (px - pt[0]) * nx + (py - pt[1]) * ny + (pz - pt[2]) * nz > 0.05:
                raise KompasMcpError(
                    Code.VERIFY_FAILED, f"the hole at {at} runs OUTWARD from the face, not into the body",
                    hint="on a cone or a cylinder the hole follows the surface normal at the point; drill from "
                         "the other side, or cut a circle sketch with part_extrude(op='cut')")

    def _hole_thread(self, diameter: float | None, hole: Any, ctx: dict[str, Any], th_info: Any,
                     thread_length: float | None) -> None:
        """The thread of a threaded hole: a separate IThread on the hole's cylinder (s09c), named and read back."""
        r = float(diameter) / 2
        cyls = [o for o in as_list(cast(hole, "IFeature7").ModelObjects(o3d_face))
                if cast(o, "IFace").IsCylinder and abs(cast(o, "IFace").Radius - r) < 1e-3]
        if not cyls:
            raise KompasMcpError(Code.VERIFY_FAILED, "the hole's cylindrical face was not found for the thread")
        t = cast(cast(ctx["part"], "ISymbols3DContainer").Threads.Add(), "IThread")
        t.BaseObject = cyls[0]
        cast(t, "IThreadsParameters").Init(th_info["table"], th_info["d"], th_info["p"])
        if thread_length:
            t.AutoLenght = False
            t.Lenght = float(thread_length)
        else:
            t.AutoLenght = True
        t.Name = f"Резьба {th_info['designation']}"
        if not t.Update() or not t.Valid:
            raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS rejected the thread {th_info['designation']}",
                                 details=self._kerr())
        ctx.setdefault("extra_created", []).append(t)
        ctx.setdefault("threads", []).append(
            {**th_info, "hole_diameter": float(diameter),
             "designation_read_back": clean(cast(t, "IThreadsParameters").Designation)})

    # IHole3D.HoleType (s-p20): 1 spotfacing (цековка), 2 countersink (зенковка), 3 both, 4 conic
    HOLE_FORMS = {"simple": 0, "counterbore": 1, "countersink": 2, "countersink_counterbore": 3, "cone": 4}

    @staticmethod
    def _hole_form(h3: Any, form: str, cb: dict[str, float] | None, cs: dict[str, float] | None,
                   cone: dict[str, float] | None, d: float) -> str | None:
        hp = h3.HoleParameters

        def num(src: dict[str, float] | None, k: str) -> float:
            val = (src or {}).get(k)
            if not isinstance(val, (int, float)) or isinstance(val, bool) or val <= 0:
                raise KompasMcpError(Code.VALIDATION, f"{form}: {k} must be a positive number")
            return float(val)
        if form in ("counterbore", "countersink_counterbore") and num(cb, "diameter") <= d:
            raise KompasMcpError(Code.VALIDATION, "the counterbore diameter must exceed the hole diameter")
        if form == "countersink" and num(cs, "diameter") <= d:
            raise KompasMcpError(Code.VALIDATION, "the countersink diameter must exceed the hole diameter")
        if form == "counterbore":
            p = cast(hp, "ISpotfacingHoleParameters")
            p.SpotfacingDiameter, p.SpotfacingDepth = num(cb, "diameter"), num(cb, "depth")
        elif form in ("countersink", "countersink_counterbore"):
            p = cast(hp, "ICountersinkHoleParameters" if form == "countersink"
                     else "ICountersinkSpotfacingHoleParameters")
            if form == "countersink":
                p.CountersinkDiameter = num(cs, "diameter")
            else:
                p.SpotfacingCountersinkDiameter, p.SpotfacingDepth = num(cb, "diameter"), num(cb, "depth")
            if (cs or {}).get("angle") is None and float(p.CountersinkAngle) > 0:
                # protocol 53 (lesson 1, V15: «остальные параметры без изменений»): the angle left out is KOMPAS's own
                # default of a fresh hole (read, not assumed) — and named in the answer
                return f"countersink angle {float(p.CountersinkAngle):g}° — KOMPAS's default, not given"
            p.CountersinkAngle = num(cs, "angle")
        elif form == "cone":
            p = cast(hp, "IConicHoleParameters")
            p.ConicDiameter, p.ConicAngle = num(cone, "diameter"), num(cone, "angle")
        return None

    def part_hole(self, doc: str, face: str, **kw: Any) -> dict[str, Any]:
        def body(ctx: dict[str, Any]) -> dict[str, Any]:
            ctx["doc"] = doc
            hole = self._op_hole(ctx, face, **kw)
            ctx["results"].append(hole)
            extra = {"threads": ctx["threads"]} if ctx.get("threads") else {}
            if ctx.get("hole_placement"):
                extra["placement"] = ctx["hole_placement"]
            if ctx.get("hole_defaults"):
                extra["defaults"] = ctx["hole_defaults"]
            return {"created": [hole, *ctx.get("extra_created", [])], "extra": extra}
        res = self._stage(doc, "part_hole", body, "volume_down")
        # where did it land? centroid of the removed material lies on the hole axis (spike s12: distances from
        # default planes are taken to +X from ZY but to -Y from ZX — the receipt makes the side explicit)
        rc = res["receipt"]
        b, a = rc["metrics_before"], rc["metrics_after"]
        dv = b["volume_mm3"] - a["volume_mm3"]
        if dv > 0:
            rc["removed_centroid_mm"] = [round((b["volume_mm3"] * b["center_mm"][k] -
                                                a["volume_mm3"] * a["center_mm"][k]) / dv, 4) for k in range(3)]
        return res
