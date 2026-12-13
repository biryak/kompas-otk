"""Editing what is already in the model: feature parameters, names, deletion, part properties, variables and
their tolerances."""

from __future__ import annotations

import re
from typing import Any

import pythoncom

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
    flag,
    normal_at,
    o3d_cutExtrusion,
    o3d_cutRotated,
    try_cast,
)
from .com_sheet import MEASURE, _sub, line_side
from .com_stage import DIRECTIONS


def tolerance_shown(tol_on: bool, dev_on: bool) -> str:
    """What the dimension text of a variable shows: the class (field), the deviations, both."""
    return "both" if tol_on and dev_on else "field" if tol_on else "deviations"


class FeatureOps:
    """Mixin for ComBackend: feature_edit / feature_set / variables."""

    # ---------------------------------------------------------------- feature edit / delete / properties
    def feature_pointer(self, doc: str, obj: str) -> dict[str, Any]:
        """The tree's pointer («указатель», protocol 52 lesson 1 steps 26, 38; s178): IKompasDocument3D1.RollBackFeature
        is the last ACTIVE feature — the ones below roll back (they leave the tree's listing and the volume, and the
        next operations go in after the pointer). The answer names them and the handle that puts the pointer back at
        the end: a rolled-back feature is still found by its handle.
        NOT a stage (protocol 53, V42: the stage's Undo rollback of a refused move DELETED the features below the
        pointer, «restored» said the answer): a move that does not read back puts the pointer back where it was."""
        self._guard_modal()
        d, ref = self._resolve(doc)
        d3, part = self._top_part(d)
        k1 = cast(d3, "IKompasDocument3D1")
        kd1 = cast(d3, "IKompasDocument1")
        feats = as_list(cast(part, "IFeature7").SubFeatures(0, True, False))
        was = k1.RollBackFeature
        end = self._obj_handle(d3, ref, feats[-1]) if feats else None     # before: a rolled-back one has no id
        names = [clean(cast(f, "IFeature7").Name) for f in feats]
        ids = [kd1.GetObjectId(f, None) for f in feats]
        o = self._find_obj(d3, obj)
        want = kd1.GetObjectId(o, None)
        k1.RollBackFeature = o
        part.RebuildModel(True)
        now = k1.RollBackFeature
        want = want or kd1.GetObjectId(o, None)          # a rolled-back feature has its id once active again
        if now is None or kd1.GetObjectId(now, None) != want:
            if was is not None:
                k1.RollBackFeature = was
                part.RebuildModel(True)
            raise KompasMcpError(Code.VERIFY_FAILED, "KOMPAS did not move the tree's pointer there; it stays where "
                                 "it was", hint="obj: a valid feature of the part's tree (inspect_model "
                                 "sections=['tree'])", changed="no", details=self._kerr())
        below = names[ids.index(want) + 1:] if want in ids else []
        self.__dict__.setdefault("_pointer", {})[ref.key] = below and {"after": clean(cast(o, "IFeature7").Name),
                                                                      "rolled_back": below, "back_to_end": end}
        res: dict[str, Any] = {"backend": "com", "doc": doc, "pointer_after": clean(cast(o, "IFeature7").Name)}
        if below:
            res.update(rolled_back=below, back_to_end=end,
                       note="the features below the pointer are not in the tree, the mass or the box until it goes "
                            "back (feature_edit(obj=back_to_end, pointer=true)); new operations go in after it")
        self._bump(ref.key)
        return res

    def feature_edit(self, doc: str, obj: str, rename: str | None = None,
                     exclude: bool | None = None) -> dict[str, Any]:
        if rename is None and exclude is None:
            raise KompasMcpError(Code.VALIDATION, "nothing to change: give rename and/or exclude")

        def body(ctx: dict[str, Any]) -> dict[str, Any]:
            o = self._find_obj(ctx["d3"], obj)
            if rename is not None:
                mo = cast(o, "IModelObject")
                mo.Name = rename
                mo.Update()
                self._undo_barrier(ctx["part"])  # renaming is not recorded in Undo (spike dbg_edit_undo)
            if exclude is not None:
                later = self._later(ctx["part"], clean(cast(o, "IFeature7").Name))
                was = {n for n, f in later if f.Excluded}
                cast(o, "IFeature7").Excluded = bool(exclude)
                # pass 70 F70-A6: excluding a copy took the 17 features after it along, and the answer said only
                # that the part had lost its volume; KOMPAS answers so for the features that depend on it
                other = sorted({n for n, f in later if f.Excluded} ^ was)
                if other:
                    verb = "excluded" if exclude else "included"
                    return {"created": [o], "extra": {"also_" + verb: other, "warnings": [
                        f"KOMPAS {verb} {len(other)} more feature(s) with it ({', '.join(other[:5])}"
                        + (", …" if len(other) > 5 else "") + "): they depend on it; "
                        + ("exclude=false brings back only this one - the others one by one" if exclude else
                           "check each of them")]}}
            return {"created": [o]}
        res = self._stage(doc, "feature_edit", body, None)
        if rename is not None and rename not in self._snapshot_names(doc):
            raise KompasMcpError(Code.VERIFY_FAILED, f"the feature was not renamed to {rename!r}")
        if rename is not None:
            res["receipt"]["undo_note"] = ("KOMPAS does not record renaming in Undo: Ctrl+Z will not restore the old "
                                           "name (earlier work is protected). Rename back explicitly if needed.")
        return res

    @staticmethod
    def _later(part: Any, name: str) -> list[tuple[str, Any]]:
        """(name, IFeature7) of the features after `name` in the tree, excluded ones too (the stage's walk leaves them
        out; SubFeatures(…, True, …) takes them, pass 70). Only those can follow an exclude (the tree is built by
        history): perf 3bcfb59 P3 - Excluded was read on every feature twice."""
        fs = [cast(f, "IFeature7") for f in as_list(cast(part, "IFeature7").SubFeatures(0, True, False)) or []]
        names = [clean(f.Name) for f in fs]
        i = names.index(name) if name in names else -1
        return list(zip(names[i + 1:], fs[i + 1:], strict=True))

    def feature_delete(self, doc: str, obj: str) -> dict[str, Any]:
        def body(ctx: dict[str, Any]) -> dict[str, Any]:
            o = self._find_obj(ctx["d3"], obj)
            name = clean(cast(o, "IFeature7").Name)
            # only the features from this one on can go or break with it (the tree is built by history), and their
            # names are in the stage snapshot already (perf ea2b340 P3)
            k = self._index_in(ctx, o)
            names_before = ctx["before"]["names"][k:]
            invalid_before = self._health(ctx["part"], k, ctx)
            if not cast(o, "IFeature7").Delete():
                raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS refused to delete {name!r} (dependent features?)",
                                     details=self._kerr())
            ctx["part"].RebuildModel(True)
            left = {clean(cast(f, "IFeature7").Name) for f in self._features(ctx["part"])[k:]}
            also = [n for n in names_before if n not in left and n != name]
            broken = self._damage(invalid_before, self._health(ctx["part"], k, axes=invalid_before["_axes"]), left)
            if also or broken:
                # Plan 09 П.1 / gap А3: deleting a sketch took its extrusion and the body along, two cuts broke,
                # and the receipt looked ordinary. Refuse; the stage puts everything back.
                raise KompasMcpError(Code.VERIFY_FAILED,
                                     f"deleting {name!r} would " + "; ".join(p for p in (
                                         f"also delete {also}" if also else "",
                                         f"break {broken}" if broken else "") if p),
                                     hint="delete or re-base the dependent features first (newest first), then this "
                                          "one; nothing was deleted",
                                     details={"also_deleted": also, "broken": broken})
            return {"extra": {"deleted": name, "_same_name": ctx["before"]["names"].count(name)}}
        res = self._stage(doc, "feature_delete", body, None)
        # protocol 54 (lesson 19, B60): two features of one name — the other one stayed and the answer said «still
        # in the tree» although the delete went through: one of that name less is the check
        n_before = res.pop("_same_name", 1)
        if self._snapshot_names(doc).count(res.get("deleted")) >= n_before:
            raise KompasMcpError(Code.VERIFY_FAILED, "the feature is still in the tree after Delete")
        return res

    def part_set_properties(self, doc: str, marking: str | None = None, name: str | None = None) -> dict[str, Any]:
        if marking is None and name is None:
            raise KompasMcpError(Code.VALIDATION, "nothing to change: give marking and/or name")
        d, _ = self._resolve(doc)
        _, part = self._top_part(d)
        before = {"marking": clean(part.Marking), "name": clean(part.Name)}
        em = try_cast(part, "IEmbodimentsManager") if marking is not None else None
        n_emb = em.EmbodimentCount if em is not None else 0
        if n_emb > 1:
            # plan 09 П.6 / gap А9: IPart7.Marking on a part with embodiments rewrote the designation of EVERY
            # embodiment and dropped their -NN numbers (spike 2026-11-21: both read «…002»), the receipt named one.
            # The base part is written per embodiment through IEmbodimentsManager.SetEmbodimentMarking(i, 1, …),
            # which keeps each number; a -NN in the given text would double it.
            if re.search(r"-\d{2}$", marking.strip()):
                raise KompasMcpError(Code.VALIDATION,
                                     f"with {n_emb} embodiments give the base designation without -NN "
                                     f"(«{marking}» would become «{marking}-01», «{marking}-02» …)",
                                     hint="KOMPAS adds each embodiment's number itself; the number of an embodiment "
                                          "is set by embodiment(create, number=…)")
            emb_before = [e["marking"] for e in self._emb_list(em)]

        def body(ctx: dict[str, Any]) -> dict[str, Any]:
            p = ctx["part"]
            if marking is not None and n_emb > 1:
                m = cast(p, "IEmbodimentsManager")
                for i in range(m.EmbodimentCount):
                    if not m.SetEmbodimentMarking(i, 1, marking):
                        raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS did not take the designation of embodiment "
                                             f"{i}", details=self._kerr())
            elif marking is not None:
                p.Marking = marking
            if name is not None:
                p.Name = name
            p.Update()
            return {"extra": {"before": before}}
        res = self._stage(doc, "part_set_properties", body, None, light=True)
        d, _ = self._resolve(doc)
        _, part = self._top_part(d)
        after = {"marking": clean(part.Marking), "name": clean(part.Name)}
        if n_emb > 1:
            em = cast(part, "IEmbodimentsManager")
            rows = self._emb_list(em)
            res["embodiments"] = [{"before": b, "after": e["marking"]} for b, e in zip(emb_before, rows, strict=False)]
            wrong = [e["marking"] for e in rows
                     if clean(em.GetEmbodimentMarking(e["index"], 1, False)) != marking
                     or e["marking"] != marking + e["number"]]
            if wrong:
                raise KompasMcpError(Code.VERIFY_FAILED, "the embodiments' designations did not read back as written",
                                     details={"embodiments": res["embodiments"]}, changed="yes")
            res["note"] = (f"the base designation is shared by all {n_emb} embodiments; each keeps its number "
                           "(see 'embodiments')")
        elif marking is not None and after["marking"] != marking:
            raise KompasMcpError(Code.VERIFY_FAILED, "properties did not read back as written", details=after)
        if name is not None and after["name"] != name:
            raise KompasMcpError(Code.VERIFY_FAILED, "properties did not read back as written", details=after)
        res["after"] = after
        return res

    # ---------------------------------------------------------------- feature definition: read / change (s27)
    # ModelObjectType -> kind; the hole feature from Holes3D reads 583, not o3d_holeOperation (s27)
    FEATURE_KINDS = {24: "extrusion", 25: "extrusion", 26: "extrusion", 27: "revolve", 28: "revolve",
                     29: "revolve", 33: "chamfer", 34: "fillet", 43: "shell", 583: "hole", 36: "circular_pattern",
                     35: "linear_pattern", 14: "offset_plane", 5: "sketch", 75: "sheet_metal_bend",
                     76: "sheet_metal_line_bend", 541: "sheet_metal_stamp", 542: "sheet_metal_stamp",
                     533: "sheet_metal_jog"}

    # plan 09 П.34 / gap Д1 (3 lessons): these read `kind: null` — no name at all. Named now, read-only: their
    # parameters stay in KOMPAS (change the sketch or the variables they use)
    READ_ONLY_KINDS = {9: "axis_2_planes", 10: "axis_2_points", 11: "axis_cone_face", 12: "axis_edge",
                       13: "axis_operation", 15: "plane_angle", 16: "plane_3_points", 17: "plane_normal",
                       18: "plane_tangent", 19: "plane_edge_point", 20: "plane_parallel",
                       21: "plane_perpendicular", 22: "plane_line_edge", 23: "plane_line_plane", 66: "plane_middle",
                       30: "loft", 31: "loft", 32: "loft", 37: "curve_pattern", 38: "pattern_circular_parts",
                       39: "pattern_mesh_parts", 40: "pattern_curve_parts", 41: "pattern_derived_parts",
                       42: "draft", 44: "rib", 45: "sweep", 46: "sweep", 47: "sweep", 48: "mirror",
                       49: "mirror_all", 50: "cut_by_plane", 51: "cut_by_sketch", 53: "polyline",
                       54: "conic_spiral", 55: "spline", 56: "helix", 58: "thread", 74: "sheet_metal_body",
                       77: "sheet_metal_hole",
                       78: "sheet_metal_cut", 4: "point_cs", 70: "point_3d", 85: "local_coordinate_system"}

    EDITABLE = {"extrusion": {"depth", "depth2", "direction", "through", "sketch", "until", "along"},
                "revolve": {"angle", "angle2", "axis"},
                # protocol 52 (lesson 1 «Вилка», «Редактирование»): the set of edges of a rounding / chamfer
                # F16: «tantent» is KOMPAS's own switch («По касательным рёбрам») and the API cannot write it —
                # it was listed as editable and silently ignored; now feature_set refuses it by name
                "fillet": {"radius", "edges"}, "chamfer": {"distance", "angle", "edges"},
                "shell": {"thickness", "outward"}, "hole": {"diameter", "depth", "through"},
                "circular_pattern": {"count", "step", "axis"}, "linear_pattern": {"count", "step", "axis"},
                "offset_plane": {"offset", "reverse"},
                # lesson 8 step 46 «Редактирование операции» (re-pass 28.11): the sheet-metal operations
                "sheet_metal_bend": {"angle", "radius", "length"}, "sheet_metal_line_bend": {"angle", "radius"},
                "sheet_metal_stamp": {"height", "angle"},
                # R3 blocker 23 (lessons 8 / 14 step 46, s172): the jog (подсечка) — ISheetMetalUndercut + LineBend
                "sheet_metal_jog": {"distance", "measure", "add_material", "angle", "radius", "k_factor", "reverse",
                                    "keep_point"}}

    def _definition(self, d3: Any, ref: Any, o: Any, constraints: bool = False) -> dict[str, Any]:
        t = cast(o, "IModelObject").ModelObjectType
        kind = self.FEATURE_KINDS.get(t)
        if kind == "sketch":
            return self._sketch_definition(d3, ref, o, constraints=constraints)
        if kind is None and t in self.READ_ONLY_KINDS:
            return {"kind": self.READ_ONLY_KINDS[t], "params": {}, "editable": [], "read_only": True,
                    "model_object_type": t,
                    "note": "named, parameters not exposed here: change its sketch or the variables it uses"}
        if kind is None:
            return {"kind": None, "model_object_type": t, "editable": [],
                    "note": "parameters of this feature type are not exposed; change its variables instead"}
        p: dict[str, Any] = {}
        if kind == "extrusion":
            ex = cast(o, "IExtrusion")
            p["op"] = "cut" if t == o3d_cutExtrusion else "boss"
            # s104: KOMPAS reports an intersect boss as a cut feature, only OperationResult (3) tells
            ex1 = try_cast(o, "IExtrusion1")
            if ex1 is not None and ex1.OperationResult == 3:
                p["op"] = "intersect"
            p["direction"] = {v: k for k, v in DIRECTIONS.items()}.get(ex.Direction, ex.Direction)
            side = ex.GetSideParameters(ex.Direction != dtReverse)     # (ok, type, depth, draft, outward, obj)
            p["through"], p["depth"] = side[1] == etThroughAll, side[2]
            # protocol 52 (s174): «до объекта» — the depth is then the offset from the object (+ short, − past)
            for key, sd in (("until", side), *((("until2", ex.GetSideParameters(False)),)
                                               if ex.Direction == dtBoth else ())):
                if sd[1] in (etUpToSurfaceTo, etUpToVertexTo):
                    p[key] = self._handle_of(d3, ref, sd[5]) or "an object (offset = its depth)"
                elif sd[1] == etUpToNearSurface:
                    p[key] = "the nearest surface"
                if key == "until2":
                    p["depth2"] = sd[2]
            p["sketch"] = self._handle_of(d3, ref, ex.Sketch)
            e1 = try_cast(o, "IExtrusion1")
            if e1 is not None:            # s177: a face as the profile, an edge as the direction (ASCON's «Вилка»)
                pr, dr = e1.Profile, e1.DirectionObject
                if pr is not None and try_cast(pr, "IFace") is not None:
                    # protocol 53 (V70): a region of the sketch (ModelObjectType 625) is an IFace too — not a face
                    regions = cast(pr, "IModelObject").ModelObjectType == 625
                    p["sketch"] = (self._handle_of(d3, ref, ex.Sketch) if regions else "a face of the body")
                    if regions:
                        p["regions"] = len(as_list(e1.Profiles))
                if dr is not None and try_cast(dr, "IEdge") is not None:
                    p["along"] = "an edge"
        elif kind == "revolve":
            ro = cast(o, "IRotated")
            p["op"] = "cut" if t == o3d_cutRotated else "boss"
            ro1 = try_cast(o, "IRotated1")
            if ro1 is not None and ro1.OperationResult == 3:
                p["op"] = "intersect"
            p["angle"], p["axis"] = ro.Angle(ro.Direction != dtReverse), self._handle_of(d3, ref, ro.Axis)
            try:
                # protocol 53 (lesson 2, K17): a revolve «up to an object» read angle 360 and no object —
                # ksRotatedTypeEnum 1 vertex / 2 surface, the object in AngleObject
                main_side = ro.Direction != dtReverse
                if ro.RotatedType(main_side) in (1, 2):
                    p["until"] = self._handle_of(d3, ref, ro.AngleObject(main_side)) or "an object"
                    p.pop("angle", None)
            except pythoncom.com_error:
                pass
            if ro.Direction != dtNormal:                      # plan 09 П.19: reverse / both / middle (s53)
                p["direction"] = {dtReverse: "reverse", dtBoth: "both", dtMiddlePlane: "middle"}.get(ro.Direction,
                                                                                                  ro.Direction)
            if ro.Direction == dtBoth:
                p["angle2"] = ro.Angle(False)
        elif kind == "fillet":
            fl = cast(o, "IFillet")
            p["radius"] = fl.Radius1
            p["edge_count"] = len(as_list(fl.BaseObjects))
            if fl.BuildingType == 3:                          # s179: «с постоянной хордой»
                p["chord"] = fl.Chord
            # F16 (lesson 3, pass 23 / 23.12): the difference of a sample's rounding was its «По касательным рёбрам»
            # switch, which the API cannot set — the reader now shows all the switches so the difference is visible
            for key, attr in (("tangent", "Tangent"), ("smooth_corner", "SmoothCorner"),
                              ("round_corners", "RoundCorners"), ("building_type", "BuildingType"),
                              ("auto_save_edge", "AutoSaveEdge"), ("variable_radius_on", "VariableRadiusOn")):
                try:
                    p[key] = bool(getattr(fl, attr))
                except (pythoncom.com_error, AttributeError):
                    pass
            try:
                p["variable_radius_on"] = bool(fl.VariableRadiusOn)
                if fl.VariableRadiusOn:
                    p["coefficient"] = fl.Coefficient
            except (pythoncom.com_error, AttributeError):
                pass

        elif kind == "chamfer":
            c = cast(o, "IChamfer")
            p["edge_count"] = len(as_list(c.BaseObjects))
            p["distance"], p["angle"] = c.Distance1, c.Angle
        elif kind == "shell":
            s = cast(o, "IShell")
            p["thickness"], p["outward"] = s.Thickness, not s.ThinType
        elif kind == "hole":
            h = cast(o, "IHole3D")
            p["diameter"], p["through"] = h.Diameter, h.DepthType == 1
            if not p["through"]:
                p["depth"] = h.Depth
        elif kind == "circular_pattern":
            c = cast(o, "ICircularPattern")
            p["count"] = c.Count2
            p["step"] = None if c.BoundaryInstancesStepFactor2 and abs(c.Step2 - 360.0) < 1e-9 else c.Step2
            p["axis"] = self._handle_of(d3, ref, c.Axis)
        elif kind == "linear_pattern":
            c = cast(o, "ILinearPattern")
            p["count"], p["step"], p["axis"] = c.Count1, c.Step1, self._handle_of(d3, ref, c.Axis1)
        elif kind == "offset_plane":
            pl = cast(o, "IPlane3DByOffset")
            p["offset"], p["reverse"] = pl.Offset, not pl.Direction
        elif kind == "sheet_metal_bend":
            b = cast(o, "ISheetMetalBend")
            p["angle"], p["radius"], p["length"] = b.Angle, b.Radius, b.Length
        elif kind == "sheet_metal_line_bend":
            b = cast(o, "ISheetMetalLineBend")
            p["angle"], p["radius"] = b.Angle, b.Radius
        elif kind == "sheet_metal_stamp":
            b = cast(o, "ISheetMetalPressForming")
            p["height"], p["angle"] = b.Height, b.Angle
        elif kind == "sheet_metal_jog":
            u, b = cast(o, "ISheetMetalUndercut"), cast(o, "ISheetMetalLineBend")
            p["distance"] = u.Distance
            p["measure"] = {v: k for k, v in MEASURE.items()}.get(u.DistanceType, u.DistanceType)
            p["add_material"] = bool(u.WithAddMaterial)
            p["angle"], p["radius"], p["k_factor"] = b.Angle, b.Radius, b.BendCoefficient
            p["reverse"] = not b.Direction
        return {"kind": kind, "params": p, "editable": sorted(self.EDITABLE.get(kind, ()))}

    def _edge_set(self, ctx: dict[str, Any], params: dict[str, Any]) -> list[Any]:
        """The new edges of a rounding / chamfer (topo: from select), with their tangent chain when asked."""
        edges = params["edges"]
        if not isinstance(edges, list) or not edges or not all(isinstance(e, str) for e in edges):
            raise KompasMcpError(Code.VALIDATION, "edges: a list of topo: handles (select kind=edge)")
        objs = [self._ref_obj(ctx, e) for e in edges]
        return self._tangent_chain(ctx, objs) if params.get("tangent") else objs

    def feature_set(self, doc: str, obj: str, params: dict[str, Any]) -> dict[str, Any]:
        """Change parameters of an existing feature (not only numbers through its variables: direction, through,
        sketch, axis …). Inside the undo container this is ONE Ctrl+Z (s27). Verified: the feature and every
        feature that was valid before stay valid."""
        if not params:
            raise KompasMcpError(Code.VALIDATION, "params is empty")
        d, ref = self._resolve(doc)
        d3, _ = self._top_part(d)
        before = self._definition(d3, ref, self._find_obj(d3, obj))
        kind = before["kind"]
        if kind is None or before.get("read_only"):
            raise KompasMcpError(Code.VALIDATION, before["note"], details={"model_object_type":
                                                                            before["model_object_type"]})
        bad = set(params) - set(before["editable"])
        if bad:
            raise KompasMcpError(Code.VALIDATION, f"{kind}: cannot change {sorted(bad)}",
                                 hint="editable: " + (", ".join(before["editable"]) or "nothing — the sketch has no "
                                                      "driving dimensions (sketch_create dimensions=…)"))
        if "direction" in params and params["direction"] not in DIRECTIONS:
            raise KompasMcpError(Code.VALIDATION, "direction: normal | reverse | both | middle")
        new = {**before["params"], **params}

        def body(ctx: dict[str, Any]) -> dict[str, Any]:
            ctx["doc"] = doc
            o = self._find_obj(ctx["d3"], obj)
            # features before this one cannot break: walk from it (perf ea2b340 P3; Name only when needed)
            k = self._index_in(ctx, o)
            invalid_before = self._health(ctx["part"], k, ctx)
            if kind == "sketch":
                ok = self._fset_sketch(o, params)
            elif kind == "extrusion":
                ok = self._fset_extrusion(ctx, o, params, new)
            elif kind == "revolve":
                ok = self._fset_revolve(ctx, o, params, new)
            elif kind == "fillet":
                ok = self._fset_fillet(ctx, o, params, new)
            elif kind == "chamfer":
                ok = self._fset_chamfer(ctx, o, params, new)
            elif kind == "shell":
                ok = self._fset_shell(o, new)
            elif kind == "hole":
                ok = self._fset_hole(o, new)
            elif kind == "circular_pattern":
                ok = self._fset_circular_pattern(ctx, o, params, new)
            elif kind == "linear_pattern":
                ok = self._fset_linear_pattern(ctx, o, params, new)
            elif kind in ("sheet_metal_bend", "sheet_metal_line_bend", "sheet_metal_stamp"):
                ok = self._fset_sheet_metal(o, params, kind)
            elif kind == "sheet_metal_jog":
                ok = self._edit_jog(o, params)
            else:  # offset_plane
                ok = self._fset_offset_plane(o, new)
            if not ok:
                raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS rejected the new {kind} parameters",
                                     details=self._kerr())
            ctx["part"].RebuildModel(True)
            broken = self._damage(invalid_before, self._health(ctx["part"], like=invalid_before))
            if "edges" in params:        # fewer edges of THIS rounding is the edit itself, not damage
                me = clean(cast(o, "IFeature7").Name)
                broken = [b for b in broken if not b.startswith(f"{me} (rounds ")]
            if broken:
                if kind == "sketch":
                    # Plan 09 П.1 / gap А5: sketch values are not in Undo — the stage Undo left the new value and
                    # an invalid sketch behind while the hint said "restored". Write the old values back here.
                    old = {k: before["params"][k] for k in params if k in before["params"]}
                    sk = cast(o, "ISketch")
                    frag = sk.BeginEdit()
                    try:
                        self._set_sketch_vars(sk, frag, old)
                    finally:
                        sk.EndEdit()
                    ctx["part"].RebuildModel(True)
                    still = self._damage(invalid_before, self._health(ctx["part"], like=invalid_before))
                    self._undo_barrier(ctx["part"])
                    if still:
                        raise KompasMcpError(Code.ROLLBACK_INCOMPLETE,
                                             f"the change breaks {broken}; the old values {old} were written back "
                                             f"but {still} stay invalid",
                                             hint="ask the user to check the model; a backup copy exists",
                                             details={"broken": broken, "still_invalid": still})
                raise KompasMcpError(Code.VERIFY_FAILED, f"the change breaks {broken}",
                                     hint="the model was restored; try other values", details={"broken": broken})
            return {"created": [o]}

        res = self._stage(doc, "feature_set", body, None)
        d, ref = self._resolve(doc)
        d3, _ = self._top_part(d)
        if kind == "sketch":   # only the values are checked: no second read-only open (perf 83c4d86 P3)
            vals = self._sketch_vars(self._find_obj(d3, obj))
            after = {"params": {k: vals[k][0] for k in before["editable"] if k in vals}}
        else:
            after = self._definition(d3, ref, self._find_obj(d3, obj))
        unread = ("sketch", "axis", "keep_point", "edges", "tangent")       # handles / lists: checked otherwise
        wrong = {k: (v, after["params"].get(k)) for k, v in params.items() if k not in unread
                 and not isinstance(v, str)
                 and not (v == after["params"].get(k) or (isinstance(v, (int, float)) and not isinstance(v, bool)
                          and abs(float(v) - float(after["params"].get(k) or 0)) < 1e-9))}
        excluded = bool(cast(self._find_obj(d3, obj), "IFeature7").Excluded) if "edges" in params else False
        # protocol 53 (V77): an EXCLUDED rounding reads no edges back although the new set is in it
        if "edges" in params and not excluded and int(after["params"].get("edge_count") or 0) < len(params["edges"]):
            wrong["edges"] = (len(params["edges"]), after["params"].get("edge_count"))   # read back as a count
        if wrong:
            raise KompasMcpError(Code.VERIFY_FAILED, "parameters did not read back as written",
                                 hint="the change was kept as KOMPAS applied it; compare before/after and set the "
                                      "parameters again or restore them from 'before'",
                                 details={"wanted_vs_read": wrong, "before": before["params"],
                                          "after": after["params"]})
        res["before"], res["after"] = before["params"], after["params"]
        return res

    def _fset_sketch(self, o: Any, params: dict[str, Any]) -> Any:
        sk = cast(o, "ISketch")
        frag = sk.BeginEdit()
        try:
            self._set_sketch_vars(sk, frag, params)
        finally:
            sk.EndEdit()
        ok = True
        return ok

    def _fset_extrusion(self, ctx: dict[str, Any], o: Any, params: dict[str, Any], new: dict[str, Any]) -> Any:
        ex = cast(o, "IExtrusion")
        if "sketch" in params:
            ex.Sketch = self._ref_obj(ctx, params["sketch"])
        dt = DIRECTIONS[new["direction"]]
        # protocol 36 / false success: the side's draft angle and its direction were written as 0 / False —
        # changing the direction or the depth silently dropped «Угол 1» (a cone became a cylinder): keep them
        was = ex.Direction
        main = ex.GetSideParameters(was != dtReverse)      # (ok, type, depth, draft, outward, obj)
        second = ex.GetSideParameters(False) if was == dtBoth else None
        ex.Direction = dt
        et = etThroughAll if flag(new, "through") else etBlind
        # protocol 52 (s174): an «up to an object» side kept its object only until an edit — the depth
        # (= its offset) written as etBlind with no object turned it into a plain depth, ok and no word
        upto = (etUpToSurfaceTo, etUpToVertexTo, etUpToNearSurface)
        keep1 = (main[1], main[5]) if main[1] in upto and "through" not in params else (et, None)
        if params.get("until"):
            # protocol 53 (lesson 1, V52): «until» could not be changed after the creation
            tgt = self._ref_obj(ctx, params["until"])
            keep1 = (etUpToVertexTo if cast(tgt, "IModelObject").ModelObjectType == 8 else etUpToSurfaceTo,
                     tgt)
        if params.get("along"):
            # protocol 53 (lesson 1, V43 / step 34): the direction object in an edit
            cast(ex, "IExtrusion1").DirectionObject = self._ref_obj(ctx, params["along"])
        keep2 = ((second[1], second[5]) if second and second[1] in upto and "through" not in params
                 else keep1 if dt == dtReverse else (et, None))
        # the draft of the main side goes with the main side to wherever the depth now is
        if dt in (dtNormal, dtBoth, dtMiddlePlane):
            ex.SetSideParameters(True, keep1[0], float(new["depth"]), main[3], bool(main[4]), keep1[1])
        if dt in (dtReverse, dtBoth):
            d2, o2 = (second[3], bool(second[4])) if second and dt == dtBoth else (
                (main[3], bool(main[4])) if dt == dtReverse else (0.0, False))
            dep2 = new.get("depth2") if new.get("depth2") is not None else new["depth"]
            ex.SetSideParameters(False, keep2[0], float(dep2), d2, o2, keep2[1])
        ok = ex.Update()
        if ok and "sketch" in params:
            kd1 = cast(ctx["d3"], "IKompasDocument1")
            want = kd1.GetObjectId(self._ref_obj(ctx, params["sketch"]), None)
            if kd1.GetObjectId(ex.Sketch, None) != want:
                # gap А3: KOMPAS kept the old sketch and the call answered ok (plan 09 П.1)
                raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS kept the old sketch of the extrusion",
                                     hint="the new sketch must lie on a plane the extrusion accepts and "
                                          "hold a closed contour; nothing was changed")
        return ok

    def _fset_revolve(self, ctx: dict[str, Any], o: Any, params: dict[str, Any], new: dict[str, Any]) -> Any:
        ro = cast(o, "IRotated")
        if "axis" in params:
            ro.Axis = self._axis(ctx, params["axis"])
        if new.get("angle") is not None:              # «up to an object» has no angle to write
            ro.SetAngle(ro.Direction != dtReverse, float(new["angle"]))
        if ro.Direction == dtBoth and new.get("angle2") is not None:
            ro.SetAngle(False, float(new["angle2"]))
        ok = ro.Update()
        return ok

    def _fset_fillet(self, ctx: dict[str, Any], o: Any, params: dict[str, Any], new: dict[str, Any]) -> Any:
        f = cast(o, "IFillet")
        f.Radius1 = float(new["radius"])
        if "edges" in params:
            f.BaseObjects = self._edge_set(ctx, params)
        ok = f.Update()
        return ok

    def _fset_chamfer(self, ctx: dict[str, Any], o: Any, params: dict[str, Any], new: dict[str, Any]) -> Any:
        c = cast(o, "IChamfer")
        c.Distance1, c.Angle = float(new["distance"]), float(new["angle"])
        if "edges" in params:
            c.BaseObjects = self._edge_set(ctx, params)
        ok = c.Update()
        return ok

    def _fset_shell(self, o: Any, new: dict[str, Any]) -> Any:
        s = cast(o, "IShell")
        s.Thickness, s.ThinType = float(new["thickness"]), not flag(new, "outward", True)
        ok = s.Update()
        return ok

    def _fset_hole(self, o: Any, new: dict[str, Any]) -> Any:
        h = cast(o, "IHole3D")
        h.Diameter = float(new["diameter"])
        if flag(new, "through"):
            h.DepthType = 1
        else:
            if not new.get("depth"):
                raise KompasMcpError(Code.VALIDATION, "a blind hole needs depth (mm)")
            h.DepthType, h.Depth = 0, float(new["depth"])
        ok = h.Update()
        return ok

    def _fset_circular_pattern(self, ctx: dict[str, Any], o: Any, params: dict[str, Any], new: dict[str, Any]) -> Any:
        c = cast(o, "ICircularPattern")
        if "axis" in params:
            c.Axis = self._axis(ctx, params["axis"])
        c.Count2 = int(new["count"])
        if new["step"] is None:
            c.BoundaryInstancesStepFactor2, c.Step2 = True, 360.0
        else:
            c.BoundaryInstancesStepFactor2, c.Step2 = False, float(new["step"])
        ok = cast(c, "IModelObject").Update()
        return ok

    def _fset_linear_pattern(self, ctx: dict[str, Any], o: Any, params: dict[str, Any], new: dict[str, Any]) -> Any:
        c = cast(o, "ILinearPattern")
        if "axis" in params:
            c.Axis1 = self._axis(ctx, params["axis"])
        c.Count1, c.Step1 = int(new["count"]), float(new["step"] or 0.0)
        ok = cast(c, "IModelObject").Update()
        return ok

    def _fset_sheet_metal(self, o: Any, params: dict[str, Any], kind: str) -> Any:
        iface = {"sheet_metal_bend": "ISheetMetalBend", "sheet_metal_line_bend": "ISheetMetalLineBend",
                 "sheet_metal_stamp": "ISheetMetalPressForming"}[kind]
        b = cast(o, iface)
        for key, attr in (("angle", "Angle"), ("radius", "Radius"), ("length", "Length"),
                          ("height", "Height")):
            if key in params:
                setattr(b, attr, float(params[key]))
        ok = b.Update()
        return ok

    def _fset_offset_plane(self, o: Any, new: dict[str, Any]) -> Any:
        pl = cast(o, "IPlane3DByOffset")
        pl.Offset, pl.Direction = float(new["offset"]), not flag(new, "reverse")
        ok = cast(pl, "IModelObject").Update()
        return ok

    def _edit_jog(self, o: Any, params: dict[str, Any]) -> bool:
        """The jog's own parameters (s172: all of them take effect at once — the box and the centre of mass move).
        keep_point = the side of the jog line that stays put, as at creation: the rule read off the spike is
        BendLeftSideFixed = (the point is on the left of the line, seen from the face's normal)."""
        u, b = cast(o, "ISheetMetalUndercut"), cast(o, "ISheetMetalLineBend")
        if "measure" in params:
            if params["measure"] not in MEASURE:
                raise KompasMcpError(Code.VALIDATION, f"measure: {' | '.join(MEASURE)}")
            u.DistanceType = MEASURE[params["measure"]]
        if "distance" in params:
            u.Distance = float(params["distance"])
        if "add_material" in params:
            u.WithAddMaterial = flag(params, "add_material")
        for key, attr in (("angle", "Angle"), ("radius", "Radius"), ("k_factor", "BendCoefficient")):
            if key in params:
                setattr(b, attr, float(params[key]))
        if "reverse" in params:
            b.Direction = not flag(params, "reverse")
        if "keep_point" in params:
            kp = params["keep_point"]
            edge = try_cast(b.Line, "IEdge")
            face = next((f for f in (try_cast(x, "IFace") for x in as_list(b.Faces)) if f is not None), None)
            if not (isinstance(kp, (list, tuple)) and len(kp) == 3) or edge is None or face is None:
                raise KompasMcpError(Code.VALIDATION, "keep_point: [x, y, z] mm, a point of the part on the side that "
                                     "stays; the jog needs its line and face")
            a, e2 = edge.GetPoint(True)[1:], edge.GetPoint(False)[1:]
            side = line_side(a, _sub(e2, a), normal_at(face, 0.5, 0.5), kp)
            if not side:
                raise KompasMcpError(Code.VALIDATION, "keep_point lies on the jog line: take one on the side that "
                                     "stays")
            b.BendLeftSideFixed = side == 1
        return bool(b.Update())
