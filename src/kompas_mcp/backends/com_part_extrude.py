"""3D parts: extrusion and revolution (boss, cut, intersection, thin wall, up to a face) and the operations on
bodies - boolean, «Копировать объекты», collections."""

from __future__ import annotations

import os
from typing import Any

from ..errors import Code, KompasMcpError
from .com_base import (
    as_list,
    cast,
    clean,
    dtBoth,
    dtMiddlePlane,
    dtNormal,
    dtReverse,
    etBlind,
    etThroughAll,
    etUpToNearSurface,
    etUpToSurfaceTo,
    etUpToVertexTo,
    ksHideMessageNo,
    ksLUnMM,
    o3d_bossExtrusion,
    o3d_bossRotated,
    o3d_cutExtrusion,
    o3d_cutRotated,
    o3d_edge,
    o3d_vertex,
    same_file,
    try_cast,
)
from .com_stage import DIRECTIONS, sketch_frame


class PartExtrudeOps:
    """Mixin for ComBackend: part_extrude, part_revolve, part_body."""

    def _op_extrude(self, ctx: dict[str, Any], sketch: str, depth: float = 0.0, op: str = "boss",
                    direction: str = "normal", through: bool = False, depth2: float | None = None,
                    name: str = "", new_body: bool = False, until: str | None = None,
                    until_nearest: bool = False, thin: float | None = None, thin_side: str = "normal",
                    draft: float | None = None, until2: str | None = None, along: str | None = None,
                    regions: list[list[float]] | None = None, contour: list[list[float]] | None = None,
                    bodies: list[str] | None = None) -> Any:
        sk = self._ref_obj(ctx, sketch)
        # protocol 52 (lesson 1 «Вилка», steps 19, 34; s177, s177b): ASCON's sample extrudes a FACE of the body and
        # along an EDGE («направляющий объект»): IExtrusion1.Profile / DirectionObject
        face = try_cast(sk, "IFace") if str(sketch).startswith("topo:") else None
        if face is not None and not face.IsPlanar:
            raise KompasMcpError(Code.VALIDATION, "sketch: a sketch, or a PLANAR face to extrude")
        direction_obj = None
        if along:
            direction_obj = self._ref_obj(ctx, along)
            eg = try_cast(direction_obj, "IEdge")
            if eg is None or not eg.IsStraight:
                raise KompasMcpError(Code.VALIDATION, "along: a straight edge (topo: from select kind=edge) the "
                                                      "extrusion goes along")
        mc = cast(ctx["part"], "IModelContainer")
        if draft is not None and not -45 <= float(draft) <= 45:
            raise KompasMcpError(Code.VALIDATION, "draft: degrees, −45…45 (positive narrows along the extrusion)")
        # live (test_extrusion_with_a_draft…): DraftOutward=False WIDENS along the extrusion, True narrows
        dr, dr_out = (abs(float(draft)), float(draft) > 0) if draft else (0.0, False)
        # plan 09 П.19 / gaps Г1, Г12 (5 lessons): depths were numbers only — «до поверхности», «до ближайшей», a
        # thin wall could not be given, so a later edit left the depth behind
        if sum(bool(v) for v in (through, until, until_nearest)) > 1:
            raise KompasMcpError(Code.VALIDATION, "through, until and until_nearest exclude each other")
        if until_nearest and direction in ("both", "middle"):
            raise KompasMcpError(Code.VALIDATION, "until_nearest goes with direction normal or reverse")
        if until and direction == "middle":
            raise KompasMcpError(Code.VALIDATION, "until goes with direction normal, reverse or both (until2: the "
                                                  "second side's object)")
        if until2 and direction != "both":
            # pass 71 (lesson 20 КЛ5, A141): «the first side 2 mm, the second up to a vertex» was refused - until2
            # wanted until too; the second side's object goes with a blind first side as well
            raise KompasMcpError(Code.VALIDATION, "until2 is the second side's object: direction='both'")
        # protocol 52 (lesson 1 «Вилка», step 35: «до объекта + смещение 6», both ways; s174): with until the
        # side's depth IS the offset from the object — positive stops short of it, negative goes past
        if float(depth) < 0 and not until:
            raise KompasMcpError(Code.VALIDATION, "depth < 0 only as the offset past the until object")
        target = self._ref_obj(ctx, until) if until else None
        target2 = self._ref_obj(ctx, until2) if until2 else None
        if depth2 is not None and float(depth2) <= 0 and not until2:        # with until2 it is an offset: 0 too
            # lesson 32 pass: depth2 = -47 («cut 50 and −47») went through ok and cut the whole 97 mm
            raise KompasMcpError(Code.VALIDATION, "depth2 is the positive depth of the second side",
                                 hint="a lesson's «50 and −47» is a slab 3 mm thick: give depth=3 on the face it "
                                      "starts from (or a sketch on the plane 47 mm in)")
        ex = mc.Extrusions.Add(o3d_cutExtrusion if op == "cut" else o3d_bossExtrusion)
        if face is not None:
            cast(ex, "IExtrusion1").Profile = face
        else:
            ex.Sketch = sk
            if regions and contour:
                raise KompasMcpError(Code.VALIDATION, "regions or contour, not both")
            if regions:
                cast(ex, "IExtrusion1").Profiles = self._sketch_regions(sk, regions)
            if contour:
                # protocol 53 (lesson 1 step 17; s192): «Контур» — a part of the sketch's curve as the section
                # (IContour3D of the sketch's edges through Edges, not AddEdge: type mismatch), with the sketch set
                cast(ex, "IExtrusion1").Profile = self._sketch_contour(ctx, sk, contour)
        if direction_obj is not None:
            cast(ex, "IExtrusion1").DirectionObject = direction_obj
        dt = DIRECTIONS[direction]
        ex.Direction = dt
        if until_nearest:
            et = etUpToNearSurface
        elif target is not None:
            et = etUpToVertexTo if cast(target, "IModelObject").ModelObjectType == o3d_vertex else etUpToSurfaceTo
        else:
            et = etThroughAll if through else etBlind
        if dt in (dtNormal, dtBoth, dtMiddlePlane):
            ex.SetSideParameters(True, et, float(depth), dr, dr_out, target)
        if dt == dtReverse:
            ex.SetSideParameters(False, et, float(depth2 if depth2 is not None else depth), dr, dr_out, target)
        elif dt == dtBoth:
            # the second side: its own object (until2) or a blind depth2 — not the first side's object (s174)
            et2 = (etUpToVertexTo if cast(target2, "IModelObject").ModelObjectType == o3d_vertex
                   else etUpToSurfaceTo) if target2 is not None else (etThroughAll if through else etBlind)
            d2 = depth2 if depth2 is not None else (0.0 if target2 is not None else depth)
            ex.SetSideParameters(False, et2, float(d2), dr, dr_out, target2)
        if thin:
            tp = try_cast(ex, "IThinParameters")
            if tp is None:
                raise KompasMcpError(Code.CAPABILITY_MISSING, "this extrusion takes no thin wall")
            td = DIRECTIONS[thin_side]
            tp.SetThinParameters(True, td, *self._thin_walls(td, float(thin)))
        if name:
            ex.Name = name
        if op == "intersect":      # plan 09 П.33 / gap Г24 (s104): OperationResult 0 add, 1 new body, 2 cut, 3 meet
            if new_body:
                raise KompasMcpError(Code.VALIDATION, "op=intersect keeps the overlap; new_body is for a boss")
            cast(ex, "IExtrusion1").OperationResult = 3
        elif new_body:
            if op == "cut":
                raise KompasMcpError(Code.VALIDATION, "new_body is for a boss, not a cut")
            cast(ex, "IExtrusion1").OperationResult = 1            # ksOperationNewBody (s34)
        if bodies:
            # plan 09 cause 1 (lesson 20, pass 59): a boss over the bodies «Копировать объекты» brought joined them all
            # with the part's body. s280: IChooseBodies7 «Область применения» — type 2 = the bodies given (1 = all)
            if new_body:
                raise KompasMcpError(Code.VALIDATION,
                                     "bodies is what the boss joins / the cut cuts; new_body joins none")
            cb = try_cast(ex, "IChooseBodies7")
            if cb is None:
                raise KompasMcpError(Code.CAPABILITY_MISSING, "this extrusion takes no choice of bodies")
            cb.ChooseBodiesType = 2
            cb.Bodies = self._feature_bodies(ctx, [self._body(ctx, b) for b in bodies])
        if not ex.Update():
            note = self._open_contour_note(ctx, sketch, closed_hint=True) if face is None else ""
            hint = ""
            if not note and (through or until_nearest) and direction in ("normal", "reverse"):
                # generalization test 30.11: «through all» the wrong way came back as error 28 with no word — it goes
                # one way only and found nothing to cut / reach there
                side = self._body_side(ctx, sk, cut=op == "cut") if face is None else None
                hint = (f"{'through' if through else 'until_nearest'} goes one way only and met no material that "
                        "way: " + (f"the body lies on the '{side}' side of the sketch — direction='{side}'"
                                   if side and side != direction else "try the other direction or 'both'"))
            elif not note and face is None:
                # pass 70 F70-A9: a sketch of projections only (no contour:true) is all auxiliary - error 54, no word
                hint = ("if the contour is made of projections ({type:'projection'}), they are auxiliary lines unless "
                        "contour:true - the sketch then has no contour to extrude")
            raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS rejected the extrusion parameters" + note, hint=hint,
                                 details=self._kerr())
        return ex

    def _sketch_contour(self, ctx: dict[str, Any], sk: Any, points: list[list[float]]) -> Any:
        """The sketch's segments that pass through the given model points, as one «Контур» (s192)."""
        segs = as_list(cast(sk, "IFeature7").ModelObjects(o3d_edge))
        picked: list[Any] = []
        for p in points:
            if not isinstance(p, list | tuple) or len(p) != 3:
                raise KompasMcpError(Code.VALIDATION, "contour: [[x, y, z], …] — a model point ON each segment")
            hit = [e for e in segs if self._distance_to(e, "edge", {}, [float(c) for c in p], 0.01) <= 0.01]
            if len(hit) != 1:
                raise KompasMcpError(Code.VALIDATION, f"contour: {list(p)} lies on {len(hit)} segments of the sketch")
            if hit[0] not in picked:
                picked.append(hit[0])
        c3 = cast(cast(ctx["part"], "IAuxiliaryGeomContainer").Contours3D.Add(), "IContour3D")
        c3.Edges = picked
        if not c3.Update():
            raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS did not build the contour of these segments",
                                 hint="adjacent segments of one sketch, end to end", details=self._kerr())
        return c3

    @staticmethod
    def _sketch_regions(sk: Any, points: list[list[float]]) -> list[Any]:
        """Protocol 52 (lesson 1 «Вилка», steps 17, 31, 45, 46; s177c): the regions of a sketch (ModelObjectType
        625) that hold the given model points — ASCON's sample extrudes one region of a sketch of several contours.
        KOMPAS takes them as IExtrusion1.Profiles only with the sketch set too."""
        regs = [r for r in as_list(cast(sk, "IFeature7").ModelObjects(625)) if try_cast(r, "IFace") is not None]
        out: list[Any] = []
        for p in points:
            if not isinstance(p, list | tuple) or len(p) != 3:
                raise KompasMcpError(Code.VALIDATION, "regions: [[x, y, z], …] — a model point inside each region")
            hit = [r for r in regs if float(cast(r, "IFace").GetDistanceToPoint(*[float(c) for c in p])) <= 1e-4]
            if len(hit) != 1:
                raise KompasMcpError(Code.VALIDATION, f"regions: {list(p)} lies in {len(hit)} regions of the sketch",
                                     hint="a point inside one closed region, on the sketch's plane",
                                     details={"region_areas_mm2": [round(float(cast(r, "IFace").GetArea(ksLUnMM)), 3)
                                                                   for r in regs]})
            if hit[0] not in out:
                out.append(hit[0])
        return out

    @staticmethod
    def _body_side(ctx: dict[str, Any], sk: Any, cut: bool = False) -> str | None:
        """The direction toward the body's centre from the sketch plane, None when unknown or no body. A cut's
        'normal' goes AGAINST the sketch normal, a boss's along it (generalization test 30.11; s12)."""
        fr = sketch_frame(cast(sk, "ISketch"))
        before = ctx.get("before") or {}
        c = before.get("center_mm")
        if not fr or not c or not before.get("volume_mm3"):
            return None
        s = sum((a - b) * n for a, b, n in zip(c, fr["_o"], fr["_n"], strict=True))
        return None if abs(s) < 1e-6 else "normal" if (s > 0) != cut else "reverse"

    @staticmethod
    def _thin_walls(td: int, thin: float) -> tuple[float, float]:
        """(normal side, reverse side) of a thin wall. Lesson 30 / 32 pass: thin_side=reverse passed (T, 0) — the wall
        of the reverse direction is the SECOND number — and a closed circle came out solid, an open one was refused
        as «not closed»."""
        return (0.0 if td == dtReverse else thin), (thin if td in (dtBoth, dtReverse) else 0.0)

    def _sketch_has_axis_line(self, ctx: dict[str, Any], sketch: str) -> bool:
        """Does the sketch carry an axial line (style «осевая», axis: true)? Best effort: False when unreadable."""
        try:
            sk = self._ref_obj(ctx, sketch)
            ref = self._resolve(ctx["doc"])[1]
            ents = self._sketch_definition(ctx["d3"], ref, sk)["sketch"].get("entities") or []
            return any(e.get("axis") for e in ents)
        except Exception:  # noqa: BLE001
            return False

    def _op_revolve(self, ctx: dict[str, Any], sketch: str, axis: str | None = None, angle: float = 360.0,
                    op: str = "boss", name: str = "", new_body: bool = False, direction: str = "normal",
                    angle2: float | None = None, thin: float | None = None, thin_side: str = "normal",
                    until: str | None = None) -> Any:
        """Plan 09 П.19 for a revolve (s53): direction normal / reverse (the angle is on the second side) / both
        (angle + angle2) / middle (angle in total, symmetric); a thin wall like an extrusion's. «Up to an object»
        (protocol 53, lesson 2 К12; s189): RotatedType 2 + SetAngleObject — the old note «refused, error 28» was a
        plane through the profile, not the API."""
        if direction not in DIRECTIONS:
            raise KompasMcpError(Code.VALIDATION, "direction: normal | reverse | both | middle")
        if angle2 is not None and direction != "both":
            raise KompasMcpError(Code.VALIDATION, "angle2 is the second side of direction=both")
        dt = DIRECTIONS[direction]
        a2 = float(angle2 if angle2 is not None else angle)
        if (dt == dtBoth and float(angle) + a2 > 360.0 + 1e-9) or not 0 < float(angle) <= 360:
            raise KompasMcpError(Code.VALIDATION, "the angles of a revolve add up to at most 360°")
        mc = cast(ctx["part"], "IModelContainer")
        ro = cast(mc.Rotateds.Add(o3d_cutRotated if op == "cut" else o3d_bossRotated), "IRotated")
        ro.Profile = self._ref_obj(ctx, sketch)
        if axis is None and self._sketch_has_axis_line(ctx, sketch):
            axis = ""                      # lesson 32 pass: the sketch's own axial line is the axis (as in the UI)
        elif axis is None:
            axis = "X"                     # the old default for a sketch without one (shafts: X, sketch on XY)
        if axis:
            ro.Axis = self._axis(ctx, axis)
        ro.Direction = dt
        # Angle/RotatedType are per-side indexed properties -> SetX(Normal, value) in pywin32 (live test G2)
        if until and dt not in (dtNormal, dtReverse):
            raise KompasMcpError(Code.VALIDATION, "until goes with direction normal or reverse")
        if until:
            ro.SetRotatedType(dt != dtReverse, 2)                    # ksRTSurface (a vertex reads as 2 too, s189)
            ro.SetAngleObject(dt != dtReverse, self._ref_obj(ctx, until))
        elif dt != dtReverse:
            ro.SetRotatedType(True, 0)  # ksRTAngle
            ro.SetAngle(True, float(angle))
        if dt in (dtReverse, dtBoth) and not until:
            ro.SetRotatedType(False, 0)
            ro.SetAngle(False, float(angle) if dt == dtReverse else a2)
        if thin:
            tp = try_cast(ro, "IThinParameters")
            if tp is None:
                raise KompasMcpError(Code.CAPABILITY_MISSING, "this revolve takes no thin wall")
            td = DIRECTIONS[thin_side]
            tp.SetThinParameters(True, td, *self._thin_walls(td, float(thin)))
        if name:
            ro.Name = name
        if op == "intersect":
            if new_body:
                raise KompasMcpError(Code.VALIDATION, "op=intersect keeps the overlap; new_body is for a boss")
            cast(ro, "IRotated1").OperationResult = 3
        elif new_body:
            if op == "cut":
                raise KompasMcpError(Code.VALIDATION, "new_body is for a boss, not a cut")
            cast(ro, "IRotated1").OperationResult = 1              # ksOperationNewBody (s34)
        if not ro.Update():
            raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS rejected the revolve parameters" +
                                 self._open_contour_note(ctx, sketch, closed_hint=True), details=self._kerr())
        return ro

    def part_extrude(self, doc: str, sketch: str, depth: float = 0.0, op: str = "boss", direction: str = "normal",
                     through: bool = False, depth2: float | None = None, name: str = "",
                     new_body: bool = False, until: str | None = None, until_nearest: bool = False,
                     thin: float | None = None, thin_side: str = "normal",
                     draft: float | None = None, until2: str | None = None,
                     along: str | None = None, regions: list[list[float]] | None = None,
                     contour: list[list[float]] | None = None, bodies: list[str] | None = None) -> dict[str, Any]:
        expect = {"cut": "volume_down", "intersect": "intersect"}.get(op, "volume_up")
        kw: dict[str, Any] = {"new_body": True} if new_body else {}
        kw.update({k: v for k, v in (("until", until), ("until2", until2), ("along", along), ("regions", regions),
                                     ("contour", contour), ("bodies", bodies),
                                     ("until_nearest", until_nearest),
                                     ("thin", thin),
                                     ("thin_side", thin_side if thin else None), ("draft", draft)) if v})

        def body(ctx: dict[str, Any]) -> dict[str, Any]:
            ctx["doc"] = doc
            # the receipt says which side the material went (plan 09 П.15 / gap Г9)
            sk_ = try_cast(self._ref_obj(ctx, sketch), "ISketch")      # a face as the profile: no sketch frame
            ctx["extrude_frame"] = sketch_frame(sk_) if sk_ is not None else None
            b0 = as_list(cast(ctx["part"], "IFeature7").ResultBodies)
            n0 = len(b0)
            # pass 72 (lesson 20 П3, О2, К2, КЛ3, ПЛ3): a part holding only the surfaces of a copy got «does not
            # touch the existing body» for its first solid - the solids are what a boss touches
            s0 = sum(1 for x in b0 if cast(x, "IBody7").IsSolid) if op == "boss" and not new_body else 0
            obj = self._op_extrude(ctx, sketch=sketch, depth=depth, op=op, direction=direction, through=through,
                                   depth2=depth2, name=name, **kw)
            ctx["results"].append(obj)
            extra: dict[str, Any] = {}
            b1 = as_list(cast(ctx["part"], "IFeature7").ResultBodies)
            n1 = len(b1)
            s1 = sum(1 for x in b1 if cast(x, "IBody7").IsSolid) if s0 >= 1 and n1 > n0 else 0
            if op == "boss" and not new_body and s0 >= 1 and n1 > n0 and s1 > s0:
                # lesson 24 pass: a boss that missed the base made a SECOND body and the answer said nothing
                extra["warnings"] = ["the boss does not touch the existing body: it made a second, separate body "
                                     "(put the sketch on the base or overlap it; new_body=true says it was meant)"]
            if op == "boss" and not new_body and not bodies and n1 < n0:
                # pass 59 (lesson 20): the boss swallowed copied bodies (12 -> 11) and the answer said nothing
                extra.setdefault("warnings", []).append(
                    f"the boss joined {n0 - n1 + 1} bodies into one (the part had {n0}, now {n1}): give `bodies` "
                    "(obj: from inspect_model sections=['bodies']) to join only those, or new_body=true")
            return {"created": [obj], "extra": extra}
        return self._stage(doc, "part_extrude", body, expect)

    def part_revolve(self, doc: str, sketch: str, axis: str | None = None, angle: float = 360.0, op: str = "boss",
                     name: str = "", new_body: bool = False, direction: str = "normal",
                     angle2: float | None = None, thin: float | None = None,
                     thin_side: str = "normal", until: str | None = None) -> dict[str, Any]:
        expect = {"cut": "volume_down", "intersect": "intersect"}.get(op, "volume_up")
        kw: dict[str, Any] = {"new_body": True} if new_body else {}
        kw.update({k: v for k, v in (("direction", direction if direction != "normal" else None),
                                     ("angle2", angle2), ("thin", thin), ("until", until),
                                     ("thin_side", thin_side if thin else None)) if v is not None})
        return self._single(doc, "part_revolve", self._op_revolve, expect, sketch=sketch, axis=axis, angle=angle,
                            op=op, name=name, **kw)

    # ---------------------------------------------------------------- bodies (s34)
    BOOLEAN = {"intersect": 1, "difference": 2, "union": 3}

    @staticmethod
    def _feature_bodies(ctx: dict[str, Any], given: list[Any]) -> list[Any]:
        """Each body as the LAST feature before this one made it (pass 70 F70-A7): the part-level body kept the
        boss in a loop - the boss went error 183 on a later rebuild while the answer had said ok (s284: the boss
        of the pass's file, given the sheet feature's own body, is valid again). Matched by name."""
        names = {clean(cast(b, "IFeature7").Name): i for i, b in enumerate(given)}
        out = list(given)
        for f in as_list(cast(ctx["part"], "IFeature7").SubFeatures(1, False, False)) or []:
            rb = cast(f, "IFeature7").ResultBodies
            for b in as_list(rb) if rb is not None else []:
                i = names.get(clean(cast(b, "IFeature7").Name))
                if i is not None:
                    out[i] = b
        return out

    def _body(self, ctx: dict[str, Any], h: str) -> Any:
        b = self._ref_obj(ctx, h)
        if try_cast(b, "IBody7") is None:
            raise KompasMcpError(Code.VALIDATION, f"{h} is not a body", hint="inspect_model(sections=['bodies'])")
        return b

    def _op_body(self, ctx: dict[str, Any], kind: str, base: str | None = None, tools: list[str] | None = None,
                 operation: str = "union", plane: str | None = None, keep_point: list[float] | None = None,
                 bodies: list[str] | None = None, offset: list[float] | None = None, copy: bool = False,
                 name: str = "", source: str | None = None, collection: str | None = None,
                 cs: str | None = None) -> Any:
        mc = cast(ctx["part"], "IModelContainer")
        if kind == "copy":
            return self._copy_objects(ctx, mc, source, name, collection, cs, picks=bodies)
        if kind == "collection":                    # lesson 6 of the series: «Коллекция геометрии» (s162)
            if not bodies:
                raise KompasMcpError(Code.VALIDATION, "collection needs bodies: obj: handles of what it collects "
                                     "(bodies, surfaces, curves, sketches)")
            cg = cast(mc.CollectionsGeometry.Add(), "ICollectionGeometry")
            objs = [self._ref_obj(ctx, b) for b in bodies]
            cg.Geometry = objs
            # pass 70 (B132-B134): the answer did not say what the collection holds; planes and local CS went in
            # without a word and a copy of the collection («Копировать объекты») does not take them
            other = [clean(cast(o, "IFeature7").Name) for o in objs if try_cast(o, "IBody7") is None]
            ctx["collection"] = {"objects": len(objs), "not_bodies": other}
            if other:
                ctx.setdefault("warnings", []).append(
                    f"the collection holds {', '.join(other[:5])} that are no bodies: a copy of it "
                    "(part_body copy, collection=) takes bodies and surfaces only")
            if name:
                cg.Name = name
            if not cg.Update():
                raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS rejected the collection of geometry",
                                     details=self._kerr())
            return cg
        if kind == "boolean":
            if not base or not tools:
                raise KompasMcpError(Code.VALIDATION, "boolean needs base (a body) and tools (bodies)")
            if operation not in self.BOOLEAN:
                raise KompasMcpError(Code.VALIDATION, "operation: union | difference | intersect")
            o = cast(mc.Booleans.Add(), "IBoolean")
            o.BooleanType = self.BOOLEAN[operation]
            o.BaseObject = self._body(ctx, base)
            o.ModifyObjects = [self._body(ctx, t) for t in tools]
        elif kind == "cut_off":
            if not plane or not keep_point or len(keep_point) != 3:
                raise KompasMcpError(Code.VALIDATION, "cut_off needs plane and keep_point [x, y, z] (a point of "
                                                      "the part that must remain)")
            o = cast(mc.Cuts.Add(), "ICut")
            o.BuildingType = 1                                     # ksCutByPlane
            o.CutObject = self._plane(ctx, plane)
            o.Direction = False
        elif kind == "move":
            if not bodies or not offset or len(offset) != 3:
                raise KompasMcpError(Code.VALIDATION, "move needs bodies and offset [dx, dy, dz] mm")
            o = cast(mc.BodyRepositions.Add(), "IBodyReposition")
            o.RepositionObjects = [self._body(ctx, b) for b in bodies]
            lcs = cast(o.Position, "ILocalCoordinateSystem")       # s34: the target placement of the bodies
            lcs.X, lcs.Y, lcs.Z = (float(v) for v in offset)
            lcs.Update()
            o.CopyBoby = bool(copy)
        else:
            raise KompasMcpError(Code.VALIDATION, "kind: boolean | cut_off | move | copy | collection")
        if name:
            o.Name = name
        if not o.Update() or not o.Valid:
            raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS rejected the {kind}", details=self._kerr())
        if kind == "cut_off" and not self._keeps(ctx["part"], keep_point):
            o.Direction = True                                    # s34: Direction picks the side that stays
            if not o.Update() or not o.Valid or not self._keeps(ctx["part"], keep_point):
                raise KompasMcpError(Code.VERIFY_FAILED, "keep_point is not in the part on either side of the plane")
        return o

    def _copy_objects(self, ctx: dict[str, Any], mc: Any, source: str | None, name: str,
                      collection: str | None = None, cs: str | None = None, picks: list[str] | None = None) -> Any:
        """«Копировать объекты» (Г10, lessons 18 and 32 pass): the bodies of another part file become a feature of this
        part (ICopyGeometry.AddInitialObjectsFromExternalDocument(document, local CS, objects)); the copy remembers
        its file (DocumentFileName) and follows it (Synhronise). The source is opened invisibly and read-only unless it
        is open already."""
        if picks:
            return self._copy_picked(ctx, mc, source, name, picks, collection, cs)
        if not source or not os.path.isfile(source):
            raise KompasMcpError(Code.VALIDATION, "copy needs source: an existing saved part / assembly file")
        app = self.app()
        key = os.path.normcase(os.path.abspath(source))
        src = next((kd for kd in self._iter_docs() if kd.PathName and os.path.normcase(kd.PathName) == key), None)
        opened = False
        if src is None:
            with self._answering(app, ksHideMessageNo):
                src = app.Documents.Open(source, False, True)
            opened = True
            if src is None:
                raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS could not open the source part", details=self._kerr())
        try:
            d3 = cast(src, "IKompasDocument3D")
            cols = cast(d3.TopPart, "IModelContainer").CollectionsGeometry
            names = [clean(cast(cols.Item(i), "ICollectionGeometry").Name) for i in range(cols.Count)]
            if collection is not None:
                # protocols 59, 61 (lessons 20, 24; s212): «Копировать объекты» of ONE collection of the source — all
                # its bodies and surfaces came over (11 objects for the 2 of «Для Верха корпуса»). The collection
                # itself is given, as in KOMPAS's dialog: the copy follows what the collection holds
                if collection not in names:
                    raise KompasMcpError(Code.VALIDATION, f"the source has no collection {collection!r}",
                                         details={"collections": names}, changed="no")
                bodies = [cols.Item(names.index(collection))]
                if cs is not None:
                    # pass 70 (lesson 24 ч. 6, s286): with the collection itself KOMPAS drops the local CS - the copy
                    # stayed where it lies in the source, ok. Its bodies and surfaces are placed by the CS
                    geo = as_list(cast(bodies[0], "ICollectionGeometry").Geometry) or []
                    bodies = [g for g in geo if try_cast(g, "IBody7") is not None]
                    ctx.setdefault("warnings", []).append(
                        "with cs the copy takes the bodies the collection holds now (KOMPAS places a collection by "
                        "no local CS): a body added to the collection later does not come over")
            else:
                bodies = as_list(cast(d3.TopPart, "IFeature7").ResultBodies)
            if not bodies:
                raise KompasMcpError(Code.VALIDATION, "the source part has no bodies to copy")
            # pass 72 (lesson 20 В15, A28-A29): a collection of surfaces only («Для Верха корпуса_2») was refused by
            # the volume check (VERIFY_FAILED «surfaces add no volume») - the lesson copies just that; its surfaces
            # coming over is what is checked
            held = ([] if collection is None else bodies if cs is not None      # with cs: what it holds already
                    else as_list(cast(bodies[0], "ICollectionGeometry").Geometry) or [])
            only_surfaces = collection is not None and not any(
                (b7 := try_cast(g, "IBody7")) is not None and b7.IsSolid for g in held)
            n0 = len(as_list(cast(ctx["part"], "IFeature7").ResultBodies)) if only_surfaces else 0
            lcs = None
            if cs is not None:
                # protocol 61 (lesson 24, Ч5.37): «ЛСК источника» — the copy placed by a local CS of the source
                lc = cast(d3.TopPart, "IAuxiliaryGeomContainer").LocalCoordinateSystems
                found = {clean(cast(lc.Item(i), "ILocalCoordinateSystem").Name): lc.Item(i) for i in range(lc.Count)}
                if cs not in found:
                    raise KompasMcpError(Code.VALIDATION, f"the source has no local CS {cs!r}",
                                         details={"local_cs": sorted(found)}, changed="no")
                lcs = found[cs]
            import pythoncom as pc
            from win32com.client import VARIANT
            cg = cast(mc.CopiesGeometry.Add(), "ICopyGeometry")
            if not cg.AddInitialObjectsFromExternalDocument(d3, lcs, VARIANT(pc.VT_ARRAY | pc.VT_DISPATCH,
                                                                              tuple(bodies))):
                raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS did not take the objects of the source",
                                     details=self._kerr())
            if name:
                cast(cg, "IModelObject").Name = name
            if not cg.Update() or not cg.Valid:
                raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS rejected the copy of objects", details=self._kerr())
            if only_surfaces:
                came = len(as_list(cast(ctx["part"], "IFeature7").ResultBodies)) - n0
                if came <= 0:
                    raise KompasMcpError(Code.VERIFY_FAILED, f"the collection {collection!r} holds surfaces only and "
                                         "none came over", details={"held": len(held)})
                ctx["copy_surfaces_only"] = True
            ctx["copy_source"] = {"file": source, **({"cs": cs} if cs is not None else {}),
                                  **({"surfaces_only": True} if only_surfaces else {}),
                                  **({"collection": collection} if collection is not None
                                                     else {"bodies": len(bodies)}),
                                  **({"collections_in_source": names} if names and collection is None else {})}
            return cg
        finally:
            if opened:
                src.Close(0)

    def _copy_picked(self, ctx: dict[str, Any], mc: Any, source: str | None, name: str, picks: list[str],
                     collection: str | None, cs: str | None) -> Any:
        """«Копировать объекты» of single faces / edges of another open document (pass 71, lesson 20 К1, ПЛ1, КЛ1;
        s294): ASCON's sample copies faces of the layout's components (3, 2, 6 faces), not bodies. They are picked
        with select in the source document (an assembly: created_by=<component>) and given as topo: handles; its
        bodies as obj: handles (pass 72, Пн1)."""
        if collection is not None or cs is not None:
            raise KompasMcpError(Code.VALIDATION, "bodies (picked faces) go without collection and cs", changed="no")
        docs = {":".join(str(p).split(":")[1:3]) for p in picks}
        # pass 72 (lesson 20 Пн1, A85): the sample copies Поверхности 6-9 as faces AND Тело 3, Тело 4 as bodies -
        # the bodies of the source (obj: from inspect_model sections=['bodies'] in it) now go with the faces
        if len(docs) != 1 or not all(str(p).startswith(("topo:", "obj:")) and "/" not in str(p) for p in picks):
            raise KompasMcpError(Code.VALIDATION, "copy bodies: topo: handles of faces / edges (select) and obj: "
                                 "handles of bodies (inspect_model sections=['bodies']), all from ONE source "
                                 "document (doc_open it)", changed="no")
        src_doc = "doc:" + docs.pop()
        if src_doc == ctx["doc"]:
            raise KompasMcpError(Code.VALIDATION, "the picked faces are this part's own: give faces of another "
                                 "document", changed="no")
        d, sref = self._resolve(src_doc)
        kd = cast(d, "IKompasDocument")
        path = clean(kd.PathName or "")
        if not path:
            raise KompasMcpError(Code.VALIDATION, "the source document is not saved: the copy follows a file",
                                 hint="doc_save it first", changed="no")
        if source and not same_file(source, path):
            raise KompasMcpError(Code.VALIDATION, f"the picked faces are of {path}, not of source {source}",
                                 changed="no")
        # one tree walk for all the topo: picks; none for bodies alone (perf ba23c2a)
        rev = self._rev(self._top_part(d)[1], sref.key) if any(str(p).startswith("topo:") for p in picks) else None
        d3s = cast(d, "IKompasDocument3D")
        objs = [self.resolve_topo(src_doc, p, rev=rev) if str(p).startswith("topo:") else self._find_obj(d3s, p)
                for p in picks]
        import pythoncom as pc
        from win32com.client import VARIANT
        cg = cast(mc.CopiesGeometry.Add(), "ICopyGeometry")
        if not cg.AddInitialObjectsFromExternalDocument(d3s, None,
                                                        VARIANT(pc.VT_ARRAY | pc.VT_DISPATCH, tuple(objs))):
            raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS did not take the picked objects", details=self._kerr())
        if name:
            cast(cg, "IModelObject").Name = name
        if not cg.Update() or not cg.Valid:
            raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS rejected the copy of objects", details=self._kerr())
        ctx["copy_source"] = {"file": path, "picked": len(objs),
                              "bodies": sum(1 for p in picks if str(p).startswith("obj:"))}
        return cg

    @staticmethod
    def _keeps(part: Any, p: list[float]) -> bool:
        """Is keep_point inside a body's box? ICut.Update() already rebuilds the bodies: no RebuildModel here
        (perf dd1b29f P3; test_v16_bodies checks both sides)."""
        for b in as_list(cast(part, "IFeature7").ResultBodies):
            b7 = try_cast(b, "IBody7")
            if b7 is None:
                continue
            _, x1, y1, z1, x2, y2, z2 = b7.GetGabarit()
            if x1 - 1e-6 <= p[0] <= x2 + 1e-6 and y1 - 1e-6 <= p[1] <= y2 + 1e-6 and z1 - 1e-6 <= p[2] <= z2 + 1e-6:
                return True
        return False

    def part_body(self, doc: str, kind: str, **kw: Any) -> dict[str, Any]:
        expect = {"cut_off": "volume_down", "copy": "volume_up"}.get(kind)
        if kind == "copy" and kw.get("bodies"):
            expect = None                              # picked faces come over as surfaces: no volume (s294)
        if kind == "move" and kw.get("copy"):
            expect = "volume_up"
        res = self._single(doc, f"part_body_{kind}", self._op_body, expect, kind=kind, **kw)
        d, ref = self._resolve(doc)
        d3, part = self._top_part(d)
        res["bodies"] = self._bodies(d3, part, ref)
        return res
