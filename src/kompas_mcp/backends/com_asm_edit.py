"""Assemblies: editing in place - moving, replacing, deleting, hiding, fixing a component, component patterns,
explode steps."""

from __future__ import annotations

import os
from typing import Any

from ..errors import Code, KompasMcpError
from .com_asm import (
    o3d_derivPartArray,
)
from .com_base import (
    cast,
    clean,
    o3d_axisOX,
    o3d_axisOY,
    o3d_axisOZ,
    o3d_mateConstraintGroup,
    pythoncom,
    try_cast,
)


def stale_mass_reason(mode_now: int, mat_now: str) -> str:
    """Why a replaced component's mass did not follow its volume (pass 85): the instance keeps a mass KOMPAS does not
    recount. The manual mode is a fact; without it the instance is bound (a catalogue one) or its mass was set by
    hand. The component's own material being empty is NOT named as «the file has no material» — the file may well
    have one (pass 85: it had), the instance simply shows none."""
    if mode_now != 0:
        return ("the component's mass is set by hand (MassSettingMode "
                f"{mode_now}): KOMPAS keeps it — set the mass by hand again or replace the component")
    text = ("the component keeps a mass KOMPAS does not recount while its volume follows the new file (a catalogue "
            "instance or a component whose mass was bound): the volume is the new file's, the mass and the BOM still "
            "describe the old product — detach the instance from the catalogue or set the component's mass by hand")
    if not (mat_now or "").strip() or "Без указания" in mat_now:
        text += (f"; the component itself shows no material («{mat_now or 'empty'}») — the file's material is the "
                 "source of truth (inspect_model of the file), and the instance may need it re-applied")
    return text


class AsmEditOps:
    """Mixin for ComBackend: asm_edit."""

    def _asm_pattern(self, doc: str, target: str, pattern_of: str | None, pattern_name: str | None
                     ) -> dict[str, Any]:
        """Plan 09 п. 3.3 / research 06 п. 5.3 (s75): copies of a component placed by a pattern of another
        component's part — «массив по образцу» (IDerivedPattern, o3d_derivPartArray): four screws into the four
        holes of a flange's pattern in one call, and they follow when the holes' pattern changes."""
        if not pattern_of:
            raise KompasMcpError(Code.VALIDATION, "pattern needs pattern_of: the component whose part has the pattern "
                                 "(e.g. the flange with a circular pattern of holes)")
        _, d3, top = self._assembly(doc)
        src = cast(self._find_obj(d3, pattern_of), "IPart7")
        fps = cast(src, "IModelContainer").FeaturePatterns
        pats = [fps.FeaturePattern(i) for i in range(fps.Count)]
        names = [clean(cast(p, "IModelObject").Name) for p in pats]
        pick = [p for p, n in zip(pats, names, strict=True) if pattern_name is None or n == pattern_name]
        if len(pick) != 1:
            raise KompasMcpError(Code.VALIDATION, f"{clean(src.Name)} has {len(pats)} pattern(s); name one in "
                                 "pattern_name" if pats else f"{clean(src.Name)} has no pattern of features",
                                 details={"patterns": names})
        n_parts = top.Parts.Count

        def body(ctx: dict[str, Any]) -> dict[str, Any]:
            comp = self._find_obj(ctx["d3"], target)
            p = cast(cast(ctx["part"], "IModelContainer").FeaturePatterns.Add(o3d_derivPartArray), "IDerivedPattern")
            p.MasterPattern = pick[0]
            p.InitialObjects = [comp]
            if not cast(p, "IModelObject").Update() or not p.Valid:
                raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS rejected the pattern of the component",
                                     details=self._kerr())
            ctx["part"].RebuildModel(True)
            return {"created": [p]}
        res = self._stage(doc, "asm_pattern", body, None)
        _, d3, top = self._assembly(doc)
        added = top.Parts.Count - n_parts
        if added < 1:
            raise KompasMcpError(Code.VERIFY_FAILED, "the pattern added no copy of the component")
        res["copies_added"] = added
        res["pattern"] = names[pats.index(pick[0])]
        return res

    def _explode_step(self, doc: str, target: str | None, shift: list[float] | None) -> dict[str, Any]:
        """R3 blocker 18 (lessons 16 steps 44, 45, 31 § 15; s188): a step of «разнесение» — the component moved along
        an axis of the assembly in the exploded view (IDismantleParameters of the assembly document: AddDismantleStep,
        Parts, DirectionObject = the axis, Distance), then the exploded state on; the placement there read back."""
        if not target or not shift or len(shift) != 3:
            raise KompasMcpError(Code.VALIDATION, "explode_step needs target (component) and origin = the shift "
                                 "[dx, dy, dz] mm along ONE axis of the assembly")
        nz = [k for k in range(3) if abs(float(shift[k])) > 1e-9]
        if len(nz) != 1:
            raise KompasMcpError(Code.VALIDATION, "explode_step: origin = a shift along X, Y or Z only, e.g. "
                                 "[0, 0, 40]")
        k = nz[0]
        _, d3, top = self._assembly(doc)
        comp = self._find_obj(d3, target)
        dp = cast(d3, "IDismantleParameters")
        o0 = self._placement(cast(comp, "IPart7"))["origin_mm"]
        st = cast(dp.AddDismantleStep(), "IDismantleStep")
        st.Parts = [comp]
        st.DirectionObject = top.DefaultObject((o3d_axisOX, o3d_axisOY, o3d_axisOZ)[k])
        st.Distance = float(shift[k])
        if not st.Update():
            dp.DeleteDismantleStep(dp.DismantleStepsCount - 1)
            raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS rejected the explode step", details=self._kerr())
        cast(d3, "IAssemblyDocument").DismantleMode = True
        now = self._placement(cast(comp, "IPart7"))
        if abs(now["origin_mm"][k] - o0[k] - float(shift[k])) > 1e-3 and self._exploded(d3):
            top.RebuildModel(True)            # perf c606c7d P3: only when the placement does not show the step yet
            now = self._placement(cast(comp, "IPart7"))
        return {"backend": "com", "doc": doc, "exploded": self._exploded(d3), "steps": int(dp.DismantleStepsCount),
                "placement_exploded": now,
                "note": "the exploded state is on (explode_off for the assembled one); the steps are kept in the file"}

    @staticmethod
    def _unit(v: list[float] | None, what: str) -> list[float] | None:
        if v is None:
            return None
        if len(v) != 3:
            raise KompasMcpError(Code.VALIDATION, f"{what} must be [x, y, z]")
        n = sum(c * c for c in v) ** 0.5
        if n < 1e-9:
            raise KompasMcpError(Code.VALIDATION, f"{what} must not be zero")
        return [c / n for c in v]

    def _invalid_in_assembly(self, part: Any) -> list[str]:
        """Components, mates and own features of an assembly that read invalid. The «Сопряжения» group reads invalid
        while it is empty (gap Ж1) and is left out; components by name (backlog-next A3)."""
        out: set[str] = set()
        parts = part.Parts
        for i in range(parts.Count):
            c = cast(parts.Part(i), "IFeature7")
            if not c.Valid:
                out.add(f"component {clean(c.Name)!r}")
        for f in self._features(part):
            f7 = cast(f, "IFeature7")
            if not f7.Valid and cast(f, "IModelObject").ModelObjectType != o3d_mateConstraintGroup:
                out.add(f"feature {clean(f7.Name)!r}")
        return sorted(out | self._invalid_mates(part))

    def asm_edit(self, doc: str, action: str, target: str | None = None, origin: list[float] | None = None,
                 x_axis: list[float] | None = None, z_axis: list[float] | None = None,
                 path: str | None = None, pattern_of: str | None = None,
                 pattern_name: str | None = None, index: int | None = None, color: str | None = None,
                 variables: dict[str, float] | None = None) -> dict[str, Any]:
        """move: set a component's placement by numbers (mates keep the degrees of freedom they constrain —
        the answer shows where it really is); replace: put another file in place of a component (its mates are
        re-evaluated and may break); delete: remove a component (with its mates); delete_mate: remove a mate.
        Each is one Ctrl+Z (s26)."""
        if action not in ("move", "replace", "delete", "delete_mate", "pattern", "fix", "unfix", "embodiment",
                          "rebuild", "explode_on", "explode_off", "explode_step", "color", "edit_part", "no_cut",
                          "cut"):
            raise KompasMcpError(Code.VALIDATION, "action: move | replace | delete | delete_mate | pattern | fix | "
                                 "unfix | embodiment | rebuild | explode_on | explode_off | explode_step | color | "
                                 "edit_part | no_cut | cut")
        if action == "explode_step":
            return self._explode_step(doc, target, origin)
        if action in ("explode_on", "explode_off"):      # lesson 33 pass (recipe 1): IAssemblyDocument.DismantleMode
            return self._asm_explode(doc, action)
        if action != "rebuild" and not target:
            raise KompasMcpError(Code.VALIDATION, f"{action} needs target: the obj: handle of the component (or mate)")
        _, d3, _ = self._assembly(doc)
        if action != "rebuild":
            self._guard_exploded(d3, f"asm_edit {action}")
        if action == "color":
            return self._comp_color(doc, d3, target, color)
        if action in ("no_cut", "cut"):
            return self._comp_cut(doc, d3, target, action == "cut")
        if action == "edit_part":
            return self._edit_part_in_place(doc, d3, target, variables)
        if action == "rebuild":      # plan 09 П.31 / gap З7: asm_bom's «rebuild the assembly» had no way to be done
            return self._asm_rebuild(doc)
        if action == "pattern":
            return self._asm_pattern(doc, target, pattern_of, pattern_name)
        obj = self._find_obj(d3, target)
        is_mate = cast(obj, "IModelObject").ModelObjectType == 106          # o3d_mateConstraint
        if (action == "delete_mate") != is_mate:
            raise KompasMcpError(Code.VALIDATION, "delete_mate takes a mate obj: handle; move/replace/delete a "
                                 "component obj: handle (inspect_model(sections=['components']))")
        xa, za = self._unit(x_axis, "x_axis"), self._unit(z_axis, "z_axis")
        if action == "move":
            self._asm_check_move(origin, xa, za)
        if action == "replace":
            if not path or not os.path.isfile(path):
                raise KompasMcpError(Code.NOT_FOUND, f"{path} does not exist")
        n_parts = self._top_part(self._resolve(doc)[0])[1].Parts.Count
        place0 = (self._placement(cast(self._find_obj(d3, target), "IPart7"), full=True) if action == "move"
                  else None)
        mcs0 = self._top_part(self._resolve(doc)[0])[1].MateConstraints
        n_mates = mcs0.Count
        # protocol 63 (lesson 30): a delete / replace took 5 mates with it and the answer gave only mate_count
        mates_before = ([clean(cast(mcs0.MateConstraint3D(k), "IFeature7").Name) for k in range(n_mates)]
                        if action in ("delete", "replace") else [])

        def body(ctx: dict[str, Any]) -> dict[str, Any]:
            o = self._find_obj(ctx["d3"], target)
            if action == "move":
                return self._asm_do_move(o, xa, za, origin, ctx)
            if action == "embodiment":                    # plan 09 П.32 / gap К1 (s100)
                return self._asm_do_embodiment(o, index, ctx)
            if action in ("fix", "unfix"):              # plan 09 П.31 / gap З5: fixing was only at insertion
                p7 = cast(o, "IPart7")
                p7.Fixed = action == "fix"
                return {"created": [o], "extra": {"fixed": bool(p7.Fixed)}}
            if action == "replace":
                return self._asm_do_replace(o, path, ctx, target)
            name = clean(cast(o, "IFeature7").Name)
            if not cast(o, "IFeature7").Delete():
                raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS refused to delete {name!r}", details=self._kerr())
            return {"extra": {"deleted": name}}

        expect = None
        if action == "delete":
            # lesson 33 pass: deleting a component EXCLUDED from the calculation takes no volume — the check
            # «volume went down» refused a delete that had happened
            try:
                comp_f = try_cast(self._find_obj(d3, target), "IFeature7")     # Excluded is a member of IFeature7
                expect = None if comp_f is not None and comp_f.Excluded else "volume_down"  # perf-ok: one
            except (pythoncom.com_error, KompasMcpError):
                expect = "volume_down"
        pre_name = ""
        if action == "replace":
            try:
                pre_name = clean(cast(self._find_obj(d3, target), "IPart7").Name)
            except (pythoncom.com_error, KompasMcpError):
                pre_name = ""
        res = self._stage(doc, f"asm_{action}", body, expect)
        d, ref = self._resolve(doc)
        d3, top = self._top_part(d)
        self._asm_edited_embodiment(top, res)
        broken = self._mates(d3, ref, top, broken_only=True)   # perf 8639fd4: not the whole list
        res["mate_count"] = top.MateConstraints.Count
        if mates_before and res["mate_count"] < len(mates_before):
            mcs = top.MateConstraints
            left = {clean(cast(mcs.MateConstraint3D(k), "IFeature7").Name) for k in range(mcs.Count)}
            res["mates_removed"] = [n for n in mates_before if n not in left]
        if action == "delete" and top.Parts.Count != n_parts - 1:
            raise KompasMcpError(Code.VERIFY_FAILED, "the component is still in the assembly")
        if action == "delete_mate" and top.MateConstraints.Count != n_mates - 1:
            raise KompasMcpError(Code.VERIFY_FAILED, "the mate is still in the assembly")
        if action == "embodiment":
            if cast(self._find_obj(d3, target), "IEmbodimentsManager").CurrentEmbodimentIndex != index:
                raise KompasMcpError(Code.VERIFY_FAILED, "the component did not take the embodiment")
        if action in ("fix", "unfix"):
            if bool(cast(self._find_obj(d3, target), "IPart7").Fixed) != (action == "fix"):
                raise KompasMcpError(Code.VERIFY_FAILED, f"KOMPAS did not {action} the component")
        if action in ("move", "replace"):
            o = self._find_obj(d3, target)
            res["placement"] = self._placement(cast(o, "IPart7"), full=True)
            if action == "replace":
                self._asm_replace_report(res, o, pre_name, path)
            else:
                self._asm_move_held(origin, xa, za, res, place0)
        if broken:
            res["broken_mates"] = [{"obj": m["obj"], "name": m["name"]} for m in broken]
            res["warning"] = "these mates are no longer valid: re-create them with asm_mate or delete them"
        return res

    def _asm_explode(self, doc: str, action: str) -> dict[str, Any]:
        """asm_edit(explode_on / explode_off): the exploded state of the assembly (IAssemblyDocument.DismantleMode)."""
        _, d3, _ = self._assembly(doc)
        want = action == "explode_on"
        before = self._exploded(d3)
        if before != want:
            cast(d3, "IAssemblyDocument").DismantleMode = want
        now = self._exploded(d3)
        if now != want:
            raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS did not switch the exploded state "
                                 f"{'on' if want else 'off'}", details=self._kerr())
        return {"backend": "com", "doc": doc, "exploded": now, "was_exploded": before,
                "note": "the state is saved with the assembly (doc_save); placements read after it are the "
                        + ("exploded" if now else "assembled") + " ones"}

    def _asm_rebuild(self, doc: str) -> dict[str, Any]:
        """asm_edit(rebuild): the assembly is rebuilt, and what stayed invalid or was not read again is named."""
        def rebuild(ctx: dict[str, Any]) -> dict[str, Any]:
            invalid_before = set(self._invalid_in_assembly(ctx["part"]))
            key = self._resolve(doc)[1].key
            # s211 (protocol 63, lesson 30, B65 / B66): a STEP (any imported file) changed on disk is NOT read
            # again by a rebuild — ok, the stale warning went, the old volume stayed. Only the KOMPAS files are
            # taken as synchronised; the imported ones stay named until replaced
            stale = self._asm_stale_components(ctx["d3"], ctx["part"], key)
            foreign = [n for n in stale if os.path.splitext(n)[1].lower() not in (".m3d", ".a3d")]
            ctx["part"].RebuildModel(True)
            import time as _t
            synced = self.__dict__.setdefault("_asm_synced", {})
            synced[key] = _t.time()
            kept = self.__dict__.setdefault("_asm_foreign_stale", {})
            kept[key] = foreign
            # backlog-next A3 (perf 92e7c45): what the rebuild left broken is named, not only counted
            now = self._invalid_in_assembly(ctx["part"])
            extra: dict[str, Any] = {"invalid_after": now,
                                     "newly_invalid": sorted(set(now) - invalid_before)}
            if now:
                extra["warning"] = ("after the rebuild these are invalid: " + ", ".join(now[:12])
                                    + (f" … and {len(now) - 12} more" if len(now) > 12 else "")
                                    + "; re-create the mates with asm_mate or fix the part")
            if foreign:
                w = (f"{', '.join(foreign[:5])} changed on disk: an imported file is read once, at insertion — "
                     "the rebuild did not take it in. Re-read it with asm_edit(action='replace', path=<a copy "
                     "of the file under a new name>): the same path is not read again")
                extra["warning"] = f"{extra['warning']}; {w}" if extra.get("warning") else w
            return {"extra": extra}
        return self._stage(doc, "asm_rebuild", rebuild, None)

    @staticmethod
    def _asm_check_move(origin: list[float] | None, xa: Any, za: Any) -> None:
        """asm_edit(move): what the arguments must be."""
        if origin is None and xa is None and za is None:
            raise KompasMcpError(Code.VALIDATION, "move needs origin and/or x_axis + z_axis")
        if (xa is None) != (za is None):
            raise KompasMcpError(Code.VALIDATION, "give both x_axis and z_axis to turn a component")
        if xa is not None and abs(sum(a * b for a, b in zip(xa, za, strict=True))) > 1e-6:
            raise KompasMcpError(Code.VALIDATION, "x_axis and z_axis must be perpendicular")
        if origin is not None and len(origin) != 3:
            raise KompasMcpError(Code.VALIDATION, "origin must be [x, y, z] in mm")

    @staticmethod
    def _asm_do_move(o: Any, xa: Any, za: Any, origin: list[float] | None, ctx: dict[str, Any]) -> dict[str, Any]:
        """The body of asm_edit(move): one placement matrix from the origin and the axes asked."""
        pl = cast(cast(o, "IPart7").Placement, "IPlacement3D")
        m = list(pl.GetMatrix3D())                # rows X, Y, Z, origin (s26b)
        x, z = (xa, za) if xa is not None else (m[0:3], m[8:11])
        y = [z[1] * x[2] - z[2] * x[1], z[2] * x[0] - z[0] * x[2], z[0] * x[1] - z[1] * x[0]]   # Z x X
        o3 = [float(c) for c in origin] if origin is not None else m[12:15]
        # one matrix: two SetVector calls re-orthogonalise each other (s26b: Z came out (0,0,-1))
        pl.InitByMatrix3D([*x, 0.0, *y, 0.0, *z, 0.0, *o3, 1.0])
        cast(o, "IPart7").UpdatePlacement(True)   # returns False although it applies (s26)
        ctx["part"].RebuildModel(True)
        return {"created": [o]}

    def _asm_do_embodiment(self, o: Any, index: int | None, ctx: dict[str, Any]) -> dict[str, Any]:
        """The body of asm_edit(embodiment): the component takes the embodiment asked."""
        em = try_cast(o, "IEmbodimentsManager")
        if em is None or em.EmbodimentCount < 2:
            raise KompasMcpError(Code.VALIDATION, "this component has no embodiments")
        if index is None or not 0 <= index < em.EmbodimentCount:
            raise KompasMcpError(Code.VALIDATION, f"index must be 0..{em.EmbodimentCount - 1}",
                                 details={"embodiments": self._emb_list(em)})
        if not em.SetCurrentEmbodiment(int(index)):
            raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS did not take the embodiment",
                                 details=self._kerr())
        cast(o, "IPart7").Update()                  # s100: the geometry follows after Update + RebuildModel
        ctx["part"].RebuildModel(True)
        return {"created": [o], "extra": {"embodiments": self._emb_list(em)}}

    def _asm_do_replace(self, o: Any, path: str | None, ctx: dict[str, Any], target: str | None) -> dict[str, Any]:
        """The body of asm_edit(replace): the component takes another file; a manual mass of the instance is dropped."""
        p7 = cast(o, "IPart7")
        old = clean(p7.FileName)
        mip0 = cast(p7, "IMassInertiaParam7")
        mode0, mass0 = int(mip0.MassSettingMode), float(mip0.Mass)
        p7.FileName = path
        p7.Update()
        replaced: dict[str, Any] = {"old_file": old}
        if mode0 != 0:
            # r3 cause 6 (lessons 25 / 30; s235): the instance's MANUAL mass (a catalogue item carries one)
            # survives the replace — the volume followed the new file, the mass stayed the old product's.
            # Back to the mass of the model, refreshed by a re-applied material (the same refresh as
            # _fresh_mass)
            p7n = cast(self._find_obj(ctx["d3"], target), "IPart7")
            mip1 = cast(p7n, "IMassInertiaParam7")
            if int(mip1.MassSettingMode) == mode0:
                mip1.MassSettingMode = 0
                p7n.SetMaterial(p7n.Material, p7n.Density)
                p7n.Update()
                replaced["manual_mass_dropped"] = {"mode": mode0, "mass_g": round(mass0, 3)}
        # pass 85 С bug / spike s343: the OTHER way an instance keeps its old mass — the mass bound to the INSTANCE
        # (MassFromSource False; a catalogue insertion makes one). The volume follows the new file, the mass does not
        # until «масса из источника» is switched back: set it and the new file's mass is counted
        p7n = cast(self._find_obj(ctx["d3"], target), "IPart7")
        mip1 = cast(p7n, "IMassInertiaParam7")
        if not bool(mip1.MassFromSource):
            mip1.MassFromSource = True
            p7n.Update()
            if bool(cast(cast(self._find_obj(ctx["d3"], target), "IPart7"), "IMassInertiaParam7").MassFromSource):
                replaced["mass_from_source_restored"] = True
        ctx["part"].RebuildModel(True)
        return {"created": [o], "extra": {"replaced": replaced}}

    @staticmethod
    def _asm_edited_embodiment(top: Any, res: Any) -> None:
        """Which embodiment of the assembly an edit went into (protocol 60), with a warning for the base one."""
        aem = try_cast(top, "IEmbodimentsManager")
        if aem is not None and aem.EmbodimentCount > 1:
            # protocol 60 (lesson 8 step 22, A32 / A40): -01 was created and not made current — the edit went into
            # the base embodiment, and -01 (dependent) followed it; the answer did not say which one was edited
            cur = int(aem.CurrentEmbodimentIndex)
            mark = clean(aem.GetEmbodimentMarking(cur, -1, False))
            res["assembly_embodiment"] = {"index": cur, "marking": mark}
            if cur == 0:
                res.setdefault("warnings", []).append(
                    f"edited in the assembly's BASE embodiment ({mark}): its dependent embodiments follow it. To "
                    "change one embodiment only, make it current first (embodiment action=activate)")

    @staticmethod
    def _asm_replace_report(res: Any, o: Any, pre_name: Any, path: str | None) -> None:
        """asm_edit(replace), after the stage: the new file and name are read back; a kept name, a dropped manual mass
        and a mass that did not follow the volume are said."""
        res["replaced"]["new_file"] = clean(cast(o, "IPart7").FileName)
        now_name = clean(cast(o, "IPart7").Name)
        res["replaced"]["name"] = now_name
        if pre_name and now_name == pre_name and os.path.splitext(os.path.basename(
                res["replaced"]["old_file"]))[0] != os.path.splitext(os.path.basename(path))[0]:
            # lesson 33 pass: the name of a catalogue instance stays («Болт М8x25 ГОСТ 15589-70»), so the
            # BOM and the specification keep naming the old standard
            res["note"] = ("the component keeps its old name «" + now_name + "» (a catalogue instance keeps "
                           "it in the assembly): asm_bom / spec_create will name the old product — check "
                           "the name and marking against the new file")
        if os.path.normcase(res["replaced"]["new_file"]) != os.path.normcase(path):
            raise KompasMcpError(Code.VERIFY_FAILED, "the component did not take the new file",
                                 details=res["replaced"])
        if res["replaced"].get("manual_mass_dropped"):
            res.setdefault("warnings", []).append(
                "the replaced component carried a manual mass ("
                f"{res['replaced']['manual_mass_dropped']['mass_g']} g): it was dropped, the mass now comes "
                "from the new file — check it against the product the file stands for")
        if res["replaced"].get("mass_from_source_restored"):
            res.setdefault("warnings", []).append(
                "the component's mass was bound to the INSTANCE (a catalogue insertion makes one): it is taken from "
                "the new file now — check the mass against the product the file stands for")
        m0, m1 = res["receipt"].get("metrics_before") or {}, res["receipt"].get("metrics_after") or {}
        if (m0.get("mass_kg") is not None and m0.get("mass_kg") == m1.get("mass_kg")
                and abs((m1.get("volume_mm3") or 0) - (m0.get("volume_mm3") or 0)) > 1e-6):
            # protocol 41 / false success: a catalogue bolt and washer changed the volume, the mass stayed
            # pass 65 (group B, B92; s251): a catalogue bolt replaced by a file with NO material keeps its old
            # mass (51,64 g against a smaller volume); the same file with a material is counted
            mat_now = clean(cast(cast(o, "IPart7"), "IPart7").Material or "")
            mode_now = int(cast(cast(o, "IMassInertiaParam7"), "IMassInertiaParam7").MassSettingMode)
            why = stale_mass_reason(mode_now, mat_now)
            res.setdefault("warnings", []).append(f"the assembly volume changed, its mass did not: {why}")

    @staticmethod
    def _asm_move_held(origin: list[float] | None, xa: Any, za: Any, res: Any, place0: Any) -> None:
        """asm_edit(move), after the stage: which of the asked coordinates the mates (or a fixed component) kept."""
        want = {"origin_mm": origin, "x_axis": xa, "z_axis": za}
        held = [k for k, v in want.items() if v is not None
                and any(abs(a - b) > 1e-4 for a, b in zip(res["placement"][k], v, strict=True))]
        if held:
            res["held_by_mates"] = held
            # protocol 63 (lesson 30, B18): «moved only where it is free» for a component that did not
            # move at all
            still = place0 is not None and all(
                all(abs(a - b) <= 1e-6 for a, b in zip(res["placement"][k], place0[k], strict=True))
                for k in ("origin_mm", "x_axis", "z_axis") if k in place0)
            res["note"] = ("mates (or fixed) keep these coordinates: " + (
                "the component did not move at all" if still else "the component moved only where it is "
                "free") + "; delete or change the mates to place it elsewhere")
