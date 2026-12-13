"""3D parts: patterns and mirrors, sweeps and lofts, threads, ribs and drafts."""

from __future__ import annotations

import math
import os
from typing import Any

from ..errors import Code, KompasMcpError
from .com_base import (
    as_list,
    cast,
    clean,
    etBlind,
    kompas_major,
    normal_at,
    o3d_bossEvolution,
    o3d_bossLoft,
    o3d_circPartArray,
    o3d_circularCopy,
    o3d_cutEvolution,
    o3d_cutLoft,
    o3d_meshCopy,
    o3d_meshPartArray,
    o3d_mirrorAllOperation,
    o3d_mirrorOperation,
    o3d_PointDrivenPattern,
    o3d_TablePattern,
    pythoncom,
    try_cast,
)
from .com_part import (
    table_file_problems,
)
from .com_stage import plane_frame, sketch_frame


def draft_reach(faces_box: list[float], p: list[float], n: list[float], angle: float) -> float:
    """How far a draft can move a point of the drafted faces sideways, mm: the largest distance of the faces' box
    (x1, y1, z1, x2, y2, z2) from the neutral plane (a point p of it, its unit normal n) times tan(angle)."""
    far = max(abs(sum((c - b) * m for c, b, m in zip((x, y, z), p, n, strict=True)))
              for x in faces_box[0::3] for y in faces_box[1::3] for z in faces_box[2::3])
    return far * math.tan(math.radians(angle))


def lost_beyond_reach(before: list[float], after: list[float], faces_box: list[float], reach: float,
                      tol: float = 0.01) -> list[str]:
    """The sides of the body's box (x1, y1, z1, x2, y2, z2, mm) a draft pulled in although the body there lay
    further from the drafted faces than the draft reaches. A draft moves a point of a face by at most `reach`,
    and the corner with a sharp neighbour slides further only from the face's own edge — a side of the body
    beyond that is made by material the draft has no business with, so it stays where it was. A necessary sign
    of a sound draft, not a proof of one."""
    out = []
    for k, ax in enumerate("XYZ"):
        if before[k] < faces_box[k] - reach - tol and after[k] > before[k] + tol:
            out.append(f"−{ax} by {after[k] - before[k]:.6g} mm")
        if before[k + 3] > faces_box[k + 3] + reach + tol and after[k + 3] < before[k + 3] - tol:
            out.append(f"+{ax} by {before[k + 3] - after[k + 3]:.6g} mm")
    return out


class PartPatternOps:
    """Mixin for ComBackend: part_pattern, part_sweep_loft, part_thread_rib_draft."""

    def _op_pattern(self, ctx: dict[str, Any], kind: str, features: list[str], axis: str = "Z", count: int = 2,
                    step: float | None = None, count2: int = 1, step2: float = 0.0, axis2: str | None = None,
                    plane: str | None = None, name: str = "", geometric: bool = False,
                    points: list[list[float]] | None = None, file: str | None = None,
                    base_point: list[float] | None = None) -> Any:
        if base_point is not None and kind != "table":
            raise KompasMcpError(Code.VALIDATION, "base_point is for kind=table", changed="no")
        mc = cast(ctx["part"], "IModelContainer")
        srcs = [self._ref_obj(ctx, h) for h in features]
        # lesson 3 re-pass: a sketch in `features` was ok and silently copied nothing of it (only the operation)
        not_ops = [h for h, o in zip(features, srcs, strict=True)
                   if (m := try_cast(o, "IModelObject")) is not None
                   and (m.ModelObjectType in (4, 5, 14, 70, 85) or 9 <= m.ModelObjectType <= 23
                        or m.ModelObjectType == 66)]
        if not_ops:
            raise KompasMcpError(Code.VALIDATION, "a pattern copies operations: a sketch, plane or axis among "
                                 "`features` is not one", details={"not_operations": not_ops},
                                 hint="give the operation that uses the sketch (its tree row), not the sketch",
                                 changed="no")
        # plan 09 П.3 / gap А14 (lesson 11, s63): KOMPAS copies the features of a circular or linear pattern WITHOUT
        # a draft among them — the copies came out straight and the answer was ok (only the volume showed it)
        drafts = [h for h, o in zip(features, srcs, strict=True) if try_cast(o, "IIncline") is not None] \
            if kind in ("circular", "linear") else []
        if drafts:
            raise KompasMcpError(Code.VALIDATION, "KOMPAS copies a pattern without its draft: the copies would come "
                                 "out straight", details={"drafts": drafts},
                                 hint="pattern the features without the draft, then draft the faces of the "
                                      "source and all copies in one part_thread_rib_draft(kind='draft') call")
        # BoundaryInstancesStepFactor*=True (KOMPAS default) makes Step the span between the EXTREME copies
        # (dbg_pattern_factor: 6 copies, step 60 -> 0..60° every 12°). Full circle: factor True + 360° = N copies
        # evenly, and stays even when only the count changes (so a variable needs to drive the count only).
        if kind == "circular":
            # R3 blocker 19 (lesson 16 step 39; s187): components of an assembly — «массив по концентрической сетке»
            # of components (o3d_circPartArray 38), the same ICircularPattern: Count2 / Step2 round the axis
            comps = all(try_cast(o, "IPart7") is not None for o in srcs)
            p = cast(mc.FeaturePatterns.Add(o3d_circPartArray if comps else o3d_circularCopy), "ICircularPattern")
            p.Axis = self._axis(ctx, axis)
            p.Count2 = int(count)
            if step is None:
                p.BoundaryInstancesStepFactor2 = True
                p.Step2 = 360.0
            else:
                p.BoundaryInstancesStepFactor2 = False  # degrees between adjacent copies
                p.Step2 = float(step)
            p.Count1 = 1
        elif kind == "linear":
            comps = all(try_cast(o, "IPart7") is not None for o in srcs)
            p = cast(mc.FeaturePatterns.Add(o3d_meshPartArray if comps else o3d_meshCopy), "ILinearPattern")
            p.Axis1 = self._axis(ctx, axis)
            p.BoundaryInstancesStepFactor1 = False  # mm between adjacent copies
            p.Count1, p.Step1 = int(count), float(step or 0.0)
            if axis2:
                p.Axis2 = self._axis(ctx, axis2)
            p.BoundaryInstancesStepFactor2 = False
            p.Count2, p.Step2 = int(count2), float(step2)
        elif kind == "mirror":
            p = cast(mc.FeaturePatterns.Add(o3d_mirrorOperation), "IMirrorPattern")
            p.Plane = self._plane(ctx, plane or "ZY")
        elif kind == "mirror_body":
            # R3 blocker 22 (lessons 20 В14 / Н13, 21; s197): «Зеркально отразить тело» (o3d_mirrorAllOperation 49)
            # — the bodies as they are: a sheet body with its bends doubled exactly (16 942,478 → 33 884,956 mm³);
            # a mirror of the OPERATIONS left the bend out (+12 000 only)
            # pass 71 (lesson 20 В14 / Н13, s291): with the surfaces of a copied collection among the part's bodies
            # the mirror with no bodies given failed (Update False, ok Δ0); given the solids it mirrors them.
            # features = the bodies to mirror (obj: from inspect_model(sections=["bodies"])); [] = every solid
            if features:
                srcs = [self._body(ctx, f) for f in features]
            else:
                allb = [cast(b, "IBody7") for b in as_list(cast(ctx["part"], "IFeature7").ResultBodies) or []]
                srcs = [b for b in allb if b.IsSolid] or allb
                if len(srcs) < len(allb):
                    ctx.setdefault("warnings", []).append(
                        f"{len(allb) - len(srcs)} surface(s) of the part were not mirrored, its {len(srcs)} solid "
                        "bod(ies) were: name the bodies with features=[obj: …] (inspect_model sections=['bodies'])")
            if not srcs:
                raise KompasMcpError(Code.VALIDATION, "the part has no body to mirror", changed="no")
            p = cast(mc.FeaturePatterns.Add(o3d_mirrorAllOperation), "IMirrorPattern")
            p.Plane = self._plane(ctx, plane or "ZY")
            p.AddInitialObjects(self._feature_bodies(ctx, srcs))
        elif kind == "points":
            # backlog-next Г9 (lesson 14, s147): copies of the sources where the points are — KOMPAS's «по таблице»
            # takes a file of its own; IPointDrivenPattern takes points (a copy where a point lies on the source: none)
            if not points or any(not isinstance(q, (list, tuple)) or len(q) != 3 for q in points):
                raise KompasMcpError(Code.VALIDATION, "kind=points needs points: [[x, y, z] mm, …] in model "
                                     "coordinates, where the copies go", hint="the original stays where it is; a point "
                                     "on it adds nothing")
            p = cast(mc.FeaturePatterns.Add(o3d_PointDrivenPattern), "IPointDrivenPattern")
            p.DrivenObjects = [self._aux_point(ctx, [float(c) for c in q]) for q in points]
        elif kind == "table":
            # R3 blocker 7 (lessons 19, 20; s186): «Массив по таблице» — ONE operation (o3d_TablePattern 522) from a
            # text file, a line «x y z» (tab or space, mm) per copy; «x y» or «x;y» KOMPAS refuses (error 54)
            if not file or not os.path.isfile(file):
                raise KompasMcpError(Code.VALIDATION, "kind=table needs file: an existing text file, a line 'x y z' "
                                     "(mm) per copy")
            # protocol 54 (lesson 19, B04 / B14): a 4th column (the diameter) was dropped without a word, every copy
            # came out the size of the source; a line of two numbers answered KOMPAS's bare error 54
            bad = table_file_problems(file)
            if bad:
                raise KompasMcpError(Code.VALIDATION, f"kind=table: {bad}", hint="a line per copy: 'x y z' — three "
                                     "numbers, mm, ABSOLUTE model coordinates of the copy's place; a size per copy "
                                     "is not taken by the pattern (a variable in a table: variables_set(table))")
            p = cast(mc.FeaturePatterns.Add(o3d_TablePattern), "ITablePattern")
            p.AddInitialObjects(srcs)
            p.FileName = os.path.abspath(file)
            # pass 71 (lesson 20 Н9, A74; s295): a line places KOMPAS's base point of the source - the centre of its
            # sketch outline by length (an L: (21.25, 6.25)), not an arc's centre: lines at the arc's centre put the
            # copies 0.84 mm off, ok. base_point = «Базовая точка» (setting it makes BasePointType 1)
            if base_point is not None:
                p.BasePoint = self._aux_point(ctx, [float(c) for c in base_point])
            else:
                ctx.setdefault("warnings", []).append(
                    "each line placed KOMPAS's own base point of the source - the centre of its sketch outline by "
                    "length (not an arc's centre, not the sketch origin): check a copy's place, or give "
                    "base_point=[x, y, z] of the source that the lines mean")
        else:
            raise KompasMcpError(Code.VALIDATION, "kind must be circular | linear | mirror | mirror_body | points | "
                                 "table")
        if kind != "table":
            p.InitialObjects = srcs
        if geometric:         # plan 09 П.33 / gap Г18 (s105): copies the shape of the source, no rebuild per copy
            p.GeometryPattern = True
        elif kind == "mirror" and self._adaptive_depth(srcs):
            # protocol 36 / false success: a mirror of a pattern of «to object» cuts re-evaluated the depth of every
            # copy (they ran to the inner face of the opposite flange and cut the pipe too): ok, volume −11 827
            # instead of −5 195
            ctx.setdefault("warnings", []).append(
                "the mirrored operation's depth is not blind (to an object / through all): KOMPAS re-evaluates it "
                "for every copy, so the copies may differ from a true mirror — compare volume_delta_mm3 with the "
                "source's, or repeat with geometric=true")
        if name:
            cast(p, "IModelObject").Name = name
        if not cast(p, "IModelObject").Update():
            raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS rejected the {kind} pattern", details=self._kerr(),
                                 hint="geometric=true copies only the shape: it fails where a copy must adapt "
                                      "(a depth up to a face, a through cut on a stepped part)" if geometric else "")
        return p

    @staticmethod
    def _adaptive_depth(srcs: list[Any], level: int = 0) -> bool:
        """Does an extrusion among `srcs` (or in the pattern they are) stop at an object / go through all — a depth
        that is evaluated again for a copy?"""
        for o in srcs:
            try:
                ex = try_cast(o, "IExtrusion")
                if ex is not None:
                    if any(ex.GetSideParameters(s)[1] != etBlind for s in (True, False)):
                        return True
                    continue
                inner = None
                if level < 3:      # a handle gives a generic object: read through the pattern's interface
                    for iface in ("ICircularPattern", "ILinearPattern", "IMirrorPattern", "IPointDrivenPattern"):
                        pat = try_cast(o, iface)
                        if pat is not None:
                            inner = pat.InitialObjects
                            break
                    else:
                        inner = getattr(o, "InitialObjects", None)
                if inner and PartPatternOps._adaptive_depth(as_list(inner), level + 1):
                    return True
            except Exception:  # noqa: BLE001,S112  (a source that cannot be read: no warning, never a failure)
                continue
        return False

    SWEEP_SHIFT = {"parallel": 0, "keep_angle": 1, "orthogonal": 2}   # ksEvolutionShiftSketchTypeEnum

    def _op_sweep(self, ctx: dict[str, Any], profile: str, path: list[str], op: str = "boss",
                  shift: str = "keep_angle", name: str = "") -> Any:
        """Кинематическая операция (IEvolution, s28): a closed profile sketch moved along a path — a path sketch
        and/or edges, starting on the profile's plane."""
        if not path:
            raise KompasMcpError(Code.VALIDATION, "path needs a sketch or edges (obj:/topo:/$N)")
        if shift not in self.SWEEP_SHIFT:
            raise KompasMcpError(Code.VALIDATION, "shift: keep_angle | parallel | orthogonal")
        mc = cast(ctx["part"], "IModelContainer")
        ev = cast(mc.Evolutions.Add(o3d_cutEvolution if op == "cut" else o3d_bossEvolution), "IEvolution")
        ev.Sketch = self._ref_obj(ctx, profile)
        ev.Edges = [self._ref_obj(ctx, p) for p in path]
        ev.SketchShiftType = self.SWEEP_SHIFT[shift]
        if name:
            ev.Name = name
        if not ev.Update():
            raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS rejected the sweep (does the path start on the "
                                 "profile plane? is the profile closed?)", details=self._kerr())
        return ev

    def _op_loft(self, ctx: dict[str, Any], sections: list[str], op: str = "boss", closed: bool = False,
                 name: str = "", guides: list[str] | None = None, center_line: str | None = None) -> Any:
        """Операция по сечениям (ILoft, s28): a body through 2+ section sketches in order."""
        if len(sections) < 2:
            raise KompasMcpError(Code.VALIDATION, "a loft needs at least two section sketches")
        mc = cast(ctx["part"], "IModelContainer")
        sks = [self._ref_obj(ctx, s) for s in sections]
        self._loft_order(sections, sks)
        lo = cast(mc.Lofts.Add(o3d_cutLoft if op == "cut" else o3d_bossLoft), "ILoft")
        lo.Sketchs = sks
        lo.Closed = bool(closed)
        if guides:          # plan 09 П.33 / gap Г14 (s107): guide curves and a centre line of «по сечениям»
            lo.DirectionalLines = [self._ref_obj(ctx, g) for g in guides]
        if center_line:
            lo.AxisLine = self._ref_obj(ctx, center_line)
        if name:
            lo.Name = name
        if not lo.Update():
            raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS rejected the loft (sections closed, in order, on "
                                 "different planes" + (", the guides touching every section" if guides or center_line
                                                       else "") + "?)", details=self._kerr())
        return lo

    @staticmethod
    def _loft_order(sections: list[str], sks: list[Any]) -> None:
        """Plan 09 П.3 / gap А6 (lesson 5, s64): sections on parallel planes out of order (z 0, 40, 20) gave a body
        folded on itself, wider than its sections, IsSolid True, and the answer ok. Their planes' places along the
        common normal must run one way; sections on planes that are not parallel are left to KOMPAS."""
        frames = [sketch_frame(cast(s, "ISketch")) for s in sks]
        if any(f is None for f in frames):
            return
        n = frames[0]["_n"]
        nn = sum(c * c for c in n) ** 0.5 or 1.0
        n = [c / nn for c in n]
        for f in frames[1:]:
            m = f["_n"]
            mm = sum(c * c for c in m) ** 0.5 or 1.0
            if abs(sum(a * b for a, b in zip(n, m, strict=True))) / mm < 0.999999:
                return
        o0 = frames[0]["origin_mm"]
        t = [sum((a - b) * c for a, b, c in zip(f["origin_mm"], o0, n, strict=True)) for f in frames]
        steps = [b - a for a, b in zip(t, t[1:], strict=False)]
        if any(abs(s) < 1e-6 for s in steps) or not (all(s > 0 for s in steps) or all(s < 0 for s in steps)):
            raise KompasMcpError(Code.VALIDATION, "the loft sections are not in order along their planes: the body "
                                 "would fold on itself", details={"section_places_mm": [round(x, 3) for x in t]},
                                 hint="give the sections in the order they lie, from one end to the other")

    # ---------------------------------------------------------------- thread / rib / draft (s31)
    def _op_thread(self, ctx: dict[str, Any], face: str, thread: str, standard: str | None = None,
                   length: float | None = None, left: bool = False, name: str = "", start: str | None = None) -> Any:
        """Cosmetic thread (IThread) on a cylindrical face — outer (shaft) or inner (bore). The face radius must
        match the thread: outer = d/2, inner = d1/2 (the drill diameter)."""
        from .. import threads
        info = threads.resolve(thread, standard, threads.find_db(kompas_major()))
        f = try_cast(self._ref_obj(ctx, face), "IFace")
        if f is None or not f.IsCylinder:
            raise KompasMcpError(Code.VALIDATION, "a thread needs a cylindrical face (topo: from select)")
        r = f.Radius
        if abs(2 * r - info["d"]) > 0.05 * info["d"] and abs(2 * r - info["d1"]) > 0.05 * info["d"]:
            raise KompasMcpError(Code.VALIDATION, f"face Ø{2 * r:g} does not fit {info['designation']} "
                                                  f"(shaft Ø{info['d']:g}, bore Ø{info['d1']:g})")
        t = cast(cast(ctx["part"], "ISymbols3DContainer").Threads.Add(), "IThread")
        t.BaseObject = self._ref_obj(ctx, face)
        cast(t, "IThreadsParameters").Init(info["table"], info["d"], info["p"])
        if length:
            t.AutoLenght = False
            t.Lenght = float(length)
        else:
            t.AutoLenght = True
        if left:
            t.LeftThread = True
        if start:          # plan 09 П.33 / gap Г25 (s106): IThread.InitialBorder — the face the thread starts from
            start_obj = self._ref_obj(ctx, start)
            sf = try_cast(start_obj, "IFace")
            if sf is None or sf.IsCylinder:
                raise KompasMcpError(Code.VALIDATION, "start: a planar end face of the shaft / bore (topo: from "
                                                      "select), not the cylinder")
            # backlog-next A5 (perf 4c29b41): a face that does not touch the cylinder is no place for the thread to
            # start from — KOMPAS took it and put the thread somewhere else (or nowhere)
            try:
                touches = bool(sf.IsConnectedWith(f))
            except pythoncom.com_error:
                touches = True                  # cannot tell: KOMPAS's own check below (InitialBorder read back)
            if not touches:
                raise KompasMcpError(Code.VALIDATION, "start: this end face does not touch the cylinder the thread "
                                     "is on", hint="pick the planar end face that bounds THAT cylinder: "
                                     "select(kind='face', surface_type='plane', adjacent_to=<the cylinder>)")
            t.InitialBorder = start_obj
        t.Name = name or f"Резьба {info['designation']}"
        if not t.Update() or not t.Valid:
            raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS rejected the thread {info['designation']}",
                                 details=self._kerr())
        tp = cast(t, "IThreadsParameters")
        # plan 09 П.4 / gap А11: the face had to fit d OR d1 within 5 % of d — for a fine pitch both are inside, so
        # an inner M50×1,5 went onto a Ø50 bore (no metal to cut the thread in). KOMPAS knows the side: check the
        # face against the diameter of THAT side, within a third of the pitch (a drill or a shaft a little off).
        if start and t.InitialBorder is None:
            raise KompasMcpError(Code.VERIFY_FAILED, "KOMPAS did not take the start face of the thread")
        inner = bool(tp.Internal)
        want = info["d1"] if inner else info["d"]
        if abs(2 * r - want) > max(0.3 * info["p"], 0.01):
            raise KompasMcpError(
                Code.VALIDATION,
                f"{'an inner' if inner else 'an outer'} thread {info['designation']} needs a "
                f"{'bore' if inner else 'shaft'} of Ø{want:g} ({'d1, the tapping drill' if inner else 'd'}), the "
                f"face is Ø{2 * r:g}",
                hint=("make the hole Ø d1 (part_hole with thread=… does it) and put the thread on it"
                      if inner else "make the shaft Ø d, then put the thread on it"),
                details={"face_diameter": 2 * r, "needed": want, "internal": inner, "source": "KOMPAS thread.db"})
        ctx.setdefault("threads", []).append({**info, "external": not inner, "length_mm": t.Lenght,
                                              "designation_read_back": clean(tp.Designation)})
        return t

    def _op_rib(self, ctx: dict[str, Any], sketch: str, thickness: float, side: str = "auto",
                name: str = "") -> Any:
        """Rib (ребро жёсткости) from an open line in a sketch between walls (s31: IRib.Side picks the side the
        rib grows to in the sketch plane — the wrong one is rejected, so 'auto' tries both; IThinParameters
        ThinType 3 = symmetric about the line with ThicknessNormal = full thickness)."""
        if thickness <= 0:
            raise KompasMcpError(Code.VALIDATION, "thickness must be > 0 mm")
        rb = cast(cast(ctx["part"], "IModelContainer").Ribs.Add(), "IRib")
        rb.Sketch = self._ref_obj(ctx, sketch)
        cast(rb, "IThinParameters").SetThinParameters(True, 3, float(thickness), float(thickness))
        if name:
            rb.Name = name
        tries = {"auto": (1, 0), "a": (1,), "b": (0,)}.get(side)
        if tries is None:
            raise KompasMcpError(Code.VALIDATION, "side: auto | a | b")
        for s in tries:
            rb.Side = s
            if rb.Update() and rb.Valid:
                return rb
        raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS rejected the rib",
                             hint="the sketch line must run between two walls of the body (ends on or past them)",
                             details=self._kerr())

    @staticmethod
    def _side_of_plane(faces: list[Any], fr: dict[str, Any]) -> float | None:
        """Where faces lie about a plane: the mean distance of their middle points from it along its normal, mm
        (None when a face cannot be read, or they lie on the plane itself)."""
        ds = []
        for f in faces:
            fc = try_cast(f, "IFace")
            if fc is None:
                return None
            try:
                ok, x, y, z = fc.GetPoint((fc.ParamUMin + fc.ParamUMax) / 2, (fc.ParamVMin + fc.ParamVMax) / 2)
            except (pythoncom.com_error, TypeError, ValueError):
                return None
            if not ok:
                return None
            ds.append(sum((a - b) * n for a, b, n in zip((x, y, z), fr["_p"], fr["_n"], strict=True)))
        side = sum(ds) / len(ds) if ds else 0.0
        return side if abs(side) > 1e-6 else None

    @staticmethod
    def _bodies_box(part: Any) -> list[float] | None:
        """The overall box of the part's bodies, mm (x1, y1, z1, x2, y2, z2)."""
        try:
            ok, *g = part.GetGabarit(False, False)
        except pythoncom.com_error:
            return None
        return [float(c) for c in g] if ok and len(g) == 6 else None

    def _draft_watch(self, ctx: dict[str, Any], neutral: Any, fr: dict[str, Any] | None, drafted: list[Any],
                     angle: float) -> dict[str, Any] | None:
        """What a draft's result is checked against (lost_beyond_reach), read BEFORE it is built: the box of the
        bodies, the box of the drafted faces and the draft's reach from them. None when one of them cannot be
        read (a neutral face that is not flat, a face without a box) — then the draft is not checked this way."""
        try:
            if fr is not None:
                p, n = fr["_p"], fr["_n"]
            else:
                nf = cast(neutral, "IFace")
                if not nf.IsPlanar:
                    return None
                ok, *p = nf.GetPoint(0.5, 0.5)
                n = list(normal_at(nf, 0.5, 0.5))
                if not ok:
                    return None
            boxes = []
            for f in drafted:
                ok, *g = cast(f, "IFace").MathSurface.GetGabarit()
                if not ok or len(g) != 6:
                    return None
                boxes.append(g)
        except (pythoncom.com_error, AttributeError, TypeError, ValueError):
            return None
        box = self._bodies_box(ctx["part"])
        if box is None or not boxes:
            return None
        fb = [min(b[k] for b in boxes) for k in range(3)] + [max(b[k] for b in boxes) for k in range(3, 6)]
        return {"box": box, "faces": fb, "reach": draft_reach(fb, p, n, angle)}

    def _op_draft(self, ctx: dict[str, Any], faces: list[str], base: str, angle: float,
                  outward: bool = False, name: str = "") -> Any:
        """Draft (уклон) of faces about a neutral plane/face (s31: Direction False = inward, removes material)."""
        if not faces:
            raise KompasMcpError(Code.VALIDATION, "faces is empty")
        if not 0 < angle < 90:
            raise KompasMcpError(Code.VALIDATION, "angle must be between 0 and 90 degrees")
        inc = cast(cast(ctx["part"], "IModelContainer").Inclines.Add(), "IIncline")
        neutral = self._ref_obj(ctx, base)
        inc.Plane = neutral
        drafted = [self._ref_obj(ctx, f) for f in faces]
        inc.Faces = drafted
        inc.Angle = float(angle)
        # generalization test 30.11 (36ce582): KOMPAS takes Direction against the normal of the neutral object. A face's
        # normal points out of the body, so False is inward; a plane's may point INTO the body (XY under a box): there
        # False added material, and base='XY' could not give an inward draft at all. Flip when the drafted faces lie
        # on the plane's normal side (spike: XY, a face, an offset plane above / below the body). The side is the
        # FACES' own, not the body's centre (replay of lesson 11, 03.12.2026: a leg under the plate, drafted about
        # the plane the plate stands on, lies beyond that plane — the centre of the whole body flipped it the wrong
        # way, inward added material and no value of outward gave an inward draft); the centre only when the faces
        # cannot be placed.
        flip = False
        fr = None
        if try_cast(neutral, "IFace") is None:
            fr = plane_frame(neutral)
            side = self._side_of_plane(drafted, fr) if fr else None
            c = (ctx.get("before") or {}).get("center_mm")
            if side is None and fr and c:
                side = sum((a - b) * n for a, b, n in zip(c, fr["_p"], fr["_n"], strict=True))
            flip = side is not None and side > 1e-6
        inc.Direction = bool(outward) != flip
        if name:
            inc.Name = name
        watch = self._draft_watch(ctx, neutral, fr, drafted, angle)
        if not inc.Update() or not inc.Valid:
            raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS rejected the draft", details=self._kerr())
        # replay of lesson 05 (03.12.2026): for the hub cylinder with two lofted blades through it KOMPAS answered
        # Valid and left ONE blade of the body (12.43 -> 1.77 million mm3) - «the volume shrank» let it through
        after = self._bodies_box(ctx["part"]) if watch else None
        lost = lost_beyond_reach(watch["box"], after, watch["faces"], watch["reach"]) if watch and after else []
        if lost:
            raise KompasMcpError(
                Code.VERIFY_FAILED,
                "KOMPAS built the draft, but the body lost material beyond the reach of the drafted faces: its box "
                f"moved in at {', '.join(lost)}, while a draft of {angle:g}° moves these faces by at most "
                f"{watch['reach']:.4g} mm",
                hint="KOMPAS cannot draft these faces as the model is (features crossing them?); the model is "
                     "restored - make the taper another way: part_extrude(draft=...), a part_revolve of the "
                     "tapered profile, or the draft before the features that cross the faces",
                details={"box_before_mm": watch["box"], "box_after_mm": after, "faces_box_mm": watch["faces"],
                         "reach_mm": watch["reach"]})
        return inc

    def part_thread_rib_draft(self, doc: str, kind: str, **kw: Any) -> dict[str, Any]:
        if kind == "thread":
            def body(ctx: dict[str, Any]) -> dict[str, Any]:
                ctx["doc"] = doc
                t = self._op_thread(ctx, **kw)
                ctx["results"].append(t)
                return {"created": [t], "extra": {"threads": ctx["threads"]}}
            return self._stage(doc, "part_thread", body, None)
        if kind == "rib":
            return self._single(doc, "part_rib", self._op_rib, "volume_up", **kw)
        if kind == "draft":
            return self._single(doc, "part_draft", self._op_draft,
                                "volume_up" if kw.get("outward") else "volume_down", **kw)
        raise KompasMcpError(Code.VALIDATION, "kind: thread | rib | draft")

    def part_sweep_loft(self, doc: str, kind: str, op: str = "boss", profile: str | None = None,
                        path: list[str] | None = None, sections: list[str] | None = None,
                        shift: str = "keep_angle", closed: bool = False, name: str = "",
                        helix: dict[str, Any] | None = None, guides: list[str] | None = None,
                        center_line: str | None = None, surface: dict[str, Any] | None = None,
                        wire: dict[str, Any] | None = None) -> dict[str, Any]:
        expect = "volume_down" if op == "cut" else "volume_up"
        if kind == "wire":                         # plan 10-И П8 (s275): a harness wire, com_harness
            if op != "boss":
                raise KompasMcpError(Code.VALIDATION, "a wire is a boss")
            return self.harness_wire(doc, wire or {}, name)
        if wire:
            raise KompasMcpError(Code.VALIDATION, "wire goes with kind='wire'")
        if kind == "surface":                      # block ПВ (lesson 9): surfaces and their turning into a body
            spec = surface or {}
            trim = spec.get("op") == "trim"
            thick = spec.get("op") == "thicken"
            before = self.inspect_model(doc, ["bbox"]).get("bbox_mm") if trim else None
            n_bodies = (len([b for b in self.inspect_model(doc, ["bodies"]).get("bodies", [])
                             if b.get("kind") == "solid"]) if thick else 0)
            probe: dict[str, Any] = {}
            res = self._single(doc, "part_surface", self._op_surface, "volume_up" if thick else None,
                               spec=spec, name=name, probe=probe)
            if thick:      # lesson 24 re-pass: a shell crossing two bodies fused them, the answer said ok only
                now = len([b for b in self.inspect_model(doc, ["bodies"]).get("bodies", [])
                           if b.get("kind") == "solid"])
                if now < n_bodies + (0 if n_bodies == 0 else 1):
                    res.setdefault("warnings", []).append(
                        f"the thickened shell joined the solids it touches: {n_bodies} solid body(ies) before, "
                        f"{now} after (the shell is added to them, not kept apart) — Ctrl+Z / thicken a surface "
                        "that does not cross a body if they must stay apart")
            if "degree" in probe:
                res["degree"] = probe["degree"]           # protocol 59: the order of the point mesh is said
            if trim:       # lesson 32 re-pass: which side stayed was a guess — the box before and after says it
                after = self.inspect_model(doc, ["bbox"]).get("bbox_mm")
                res["trim"] = {"box_before_mm": before, "box_after_mm": after,
                               "note": "the side the cutter's normal looks to stays; reverse=true keeps the other"}
                if "kept" in probe:           # protocols 49, 50: the strips left were told by no number
                    res["trim"]["area_mm2"] = {"before": round(probe["before"], 3), "kept": round(probe["kept"], 3),
                                               "other_side": round(probe["before"] - probe["kept"], 3)}
            return res
        if kind == "helix":
            return self._single(doc, "part_helix", self._op_helix, None, spec=helix or {}, name=name)
        if kind == "sweep":
            if not profile:
                raise KompasMcpError(Code.VALIDATION, "sweep needs profile (sketch) and path")
            return self._single(doc, "part_sweep", self._op_sweep, expect, profile=profile, path=path or [],
                                op=op, shift=shift, name=name)
        if kind == "loft":
            return self._single(doc, "part_loft", self._op_loft, expect, sections=sections or [], op=op,
                                closed=closed, name=name, guides=guides, center_line=center_line)
        raise KompasMcpError(Code.VALIDATION, "kind: sweep | loft | helix | surface")

    def part_pattern(self, doc: str, kind: str, features: list[str], **kw: Any) -> dict[str, Any]:
        try:
            res = self._single(doc, f"part_pattern_{kind}", self._op_pattern, None, kind=kind, features=features,
                               **kw)
            m0, m1 = res["receipt"]["metrics_before"], res["receipt"]["metrics_after"]
            same = all(abs(m1[k] - m0[k]) <= 1e-9 * max(1.0, abs(m0[k])) for k in ("volume_mm3", "area_mm2")) and all(
                abs(a - b) <= 1e-6 for a, b in zip(m1["center_mm"] or [], m0["center_mm"] or [], strict=False))
            if kind in ("mirror", "mirror_body") and same and not m0["volume_mm3"] and not m0["area_mm2"]:
                # protocol 59 (A11): surfaces only — the mirror was right, «nothing was copied» was not
                res.setdefault("warnings", []).append(
                    "the part has no solid: the receipt's volume / area / centre do not see surfaces, so they cannot "
                    "show the copy — check it with inspect_model(bbox)")
            elif kind in ("mirror", "mirror_body") and same:
                # protocol 40 / false success: a mirror of a stitched surface / of two operations: ok, nothing added
                res.setdefault("warnings", []).append(
                    "the mirror changed neither the volume, the area nor the centre: nothing was copied (a surface, a "
                    "feature on the plane itself, or a body KOMPAS did not take) — check with inspect_model(bbox)")
            elif kind == "mirror":
                self._mirror_of_sheet_note(doc, features, res, m0, m1)
            elif same and (m0["volume_mm3"] or m0["area_mm2"]):
                # protocol 61 (lesson 24, A18 [4] / A90 [7]): a pattern of a cut whose copies all lay off the body —
                # ok, the volume as before, no word
                res.setdefault("warnings", []).append(
                    "the pattern changed neither the volume, the area nor the centre: no copy reached the body (off "
                    "the part? the step / the direction?) — check the copies' places with inspect_model(bbox) or "
                    "view_capture")
            return res
        except KompasMcpError as e:       # perf d72e7c5 P3: the hint also on a rollback by the stage's checks
            if kw.get("geometric") and not e.hint and e.code in (Code.KOMPAS_ERROR, Code.VERIFY_FAILED):
                raise KompasMcpError(e.code, e.message, "geometric=true copies only the shape: it fails where a "
                                     "copy must adapt (a depth up to a face, a through cut on a stepped part)",
                                     e.details, e.changed) from None
            raise

    def _mirror_of_sheet_note(self, doc: str, features: list[str], res: dict[str, Any], m0: dict[str, Any],
                              m1: dict[str, Any]) -> None:
        """Protocol 47 (lesson 20): the mirror of a sheet body with its bend added the FLAT sheet only (+800 mm³, a copy
        is +1047.12) and was ok. A whole-part copy off the plane adds the volume the part had; for a sheet-metal part a
        different gain is named (a part that crosses the plane gains less by design: the note says so). Only when the
        sheet BODY is among `features`: a hole, a cut or a bend mirrored alone has a gain of its own (perf ce005f7)."""
        d, _ref = self._resolve(doc)
        d3, _part = self._top_part(d)
        if not any(try_cast(self._find_obj(d3, h), "ISheetMetalBody") is not None for h in features):
            return
        v0 = float(m0["volume_mm3"])
        gain = float(m1["volume_mm3"]) - v0
        if v0 > 0 and abs(gain - v0) > 0.005 * v0:
            res.setdefault("warnings", []).append(
                f"the mirror added {gain:.2f} mm³ to a sheet-metal part of {v0:.2f} mm³: a whole copy off the plane "
                f"adds {v0:.2f}. KOMPAS mirrors the sheet, not the bends, jogs and cuts made on it — check "
                "inspect_model(bodies, bbox); mirror the sheet-metal body before the bends, or bend the copy again")
