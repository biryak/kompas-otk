"""v1: assemblies — insert components from files, mate them, check collisions (spikes s15, s15b).

Faces of a component are taken with select(created_by=<component obj handle>): ModelObjects of the component's
IFeature7 come in ASSEMBLY coordinates and are accepted as mate references (s15).
"""

from __future__ import annotations

import math
import os
import re
from typing import Any

from ..ecad.refdes import split_refdes
from ..errors import Code, KompasMcpError
from .com_base import (
    DOC_TYPES,
    as_list,
    cast,
    clean,
    ksLUnMM,
    ksMUnKG,
    pythoncom,
    same_file,
    try_cast,
)
from .com_ecad import is_idf_board

o3d_derivPartArray = 41                                # «массив по образцу» (s75)
MATES = {"coincident": 0, "parallel": 1, "perpendicular": 2, "tangent": 3, "concentric": 4, "distance": 5,
         "angle": 6, "symmetric": 11}
MATE_KINDS = {v: k for k, v in MATES.items()}
ALIGN = {"closest": 0, "same": 1, "opposite": -1}
COLLISION_TYPES = {0: "intersection", 1: "touch", 2: "short_distance", 3: "thread_error"}


# component files of the ПОЛИНОМ «Стандартные изделия» catalogue live in its vault (s24, KOMPAS v25)
POLYNOM_VAULT = "\\polynomlib\\data\\vault\\"

class AsmOps:
    """Mixin for ComBackend: components and mates. Relies on StageOps._stage/_ref_obj/_find_obj/_obj_handle and core
    helpers. Edits: AsmEditOps; the bill of materials and collisions: AsmCheckOps."""

    def _assembly(self, doc: str) -> tuple[Any, Any, Any]:
        d, ref = self._resolve(doc)
        if DOC_TYPES.get(cast(d, "IKompasDocument").DocumentType) != "assembly":
            raise KompasMcpError(Code.VALIDATION, "this operation needs an assembly (.a3d)",
                                 hint="doc_create(kind='assembly') or open an .a3d")
        d3, top = self._top_part(d)
        return d, d3, top

    def _comp_color(self, doc: str, d3: Any, target: str, color: str | None) -> dict[str, Any]:
        """The colour of ONE component (an instance, not its file), lesson 31 re-pass (probes 79b): UseColor = 0 FIRST,
        then Color (BGR), then IPart7.Update() — the other order, UseColor = 1 or no Update lose it. «source» gives
        the colour back to the part. view_capture draws no colours: the answer reads the value back."""
        if not color:
            raise KompasMcpError(Code.VALIDATION, "color needs '#RRGGBB' or 'source'")
        comp = self._find_obj(d3, target)
        p7 = cast(comp, "IPart7")
        cp = cast(p7, "IColorParam7")
        if color.lower() == "source":
            cp.UseColor = 2                        # the colour of the part's own file
        else:
            m = re.fullmatch(r"#?([0-9A-Fa-f]{2})([0-9A-Fa-f]{2})([0-9A-Fa-f]{2})", color)
            if not m:
                raise KompasMcpError(Code.VALIDATION, "color: '#RRGGBB' or 'source'")
            r, g, b = (int(x, 16) for x in m.groups())
            cp.UseColor = 0
            cp.Color = r | (g << 8) | (b << 16)
        p7.Update()
        got = int(cp.Color)
        hexed = f"#{got & 255:02X}{(got >> 8) & 255:02X}{(got >> 16) & 255:02X}"
        return {"backend": "com", "doc": doc, "component": clean(p7.Name), "color": hexed,
                "use_color": int(cp.UseColor),
                "note": "this instance only; the colour is saved with the assembly (doc_save); view_capture draws no "
                        "colours — read it back with inspect_model or look in KOMPAS"}

    def _comp_cut(self, doc: str, d3: Any, target: str, cut: bool) -> dict[str, Any]:
        """Lessons 31 step 28, 12 «Не разрезать» (s200): the property «Рассекать на разрезах» (id 50) of the component
        INSTANCE in the assembly, as the STRING «Нет» / «Да» — a bool is not taken; the part file's own value is
        overridden by the instance's «Да» (part_set_info cut_in_sections left the pin hatched). Sections of the
        assembly drawn after it leave the component uncut; drw_rebuild for those drawn before."""
        comp = self._find_obj(d3, target)
        p7 = cast(comp, "IPart7")
        kd = cast(d3, "IKompasDocument")
        pm = cast(self.app(), "IPropertyMng")
        prop = next((p for p in (pm.GetProperty(kd, i) for i in range(pm.PropertyCount(kd))) if int(p.Id) == 50),
                    None)
        if prop is None:
            raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS has no property «Рассекать на разрезах» here")
        keeper = cast(p7, "IPropertyKeeper")
        want = "Да" if cut else "Нет"
        before = keeper.GetPropertyValue(prop, None, True, True)[1]
        if not keeper.SetPropertyValue(prop, want, True):
            raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS did not take «Рассекать на разрезах»",
                                 details=self._kerr())
        p7.Update()
        got = keeper.GetPropertyValue(prop, None, True, True)[1]
        if str(got) != want:
            raise KompasMcpError(Code.VERIFY_FAILED, f"«Рассекать на разрезах» reads {got!r}, not {want!r}")
        return {"backend": "com", "doc": doc, "component": clean(p7.Name), "cut_in_sections": cut,
                "before": None if before is None else str(before) == "Да",
                "note": "this instance; save the assembly (doc_save): section VIEWS made after it (drw_add_section) "
                        "leave it uncut; a cut made IN a view (drw_add_local_cut) may still hatch it - check it "
                        "there. A section ALREADY on a drawing keeps its hatching — drw_rebuild does not redo it: "
                        "delete that view and drw_add_section again"}

    def _edit_part_in_place(self, doc: str, d3: Any, target: str, variables: dict[str, float] | None) -> dict[str, Any]:
        """«Редактировать на месте» (lesson 31 re-pass, probe 79): IPart7.BeginEdit(None) opens the component's part for
        edit in the assembly's context; variables are set, the part rebuilt, EndEdit(True) writes it back. ALL
        instances of the same file change, and the part's FILE changes at doc_save of the assembly."""
        if not variables:
            raise KompasMcpError(Code.VALIDATION, "edit_part needs variables: {name: value} of the component's part")
        comp = self._find_obj(d3, target)
        p7 = cast(comp, "IPart7")
        try:
            mass0 = float(p7.Mass)
        except pythoncom.com_error:
            mass0 = None
        ed = p7.BeginEdit(None)
        if ed is None:
            raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS did not open the component for editing",
                                 details=self._kerr())
        done: dict[str, float] = {}
        try:
            etop = cast(cast(ed, "IKompasDocument3D").TopPart, "IPart7")
            have = {clean(cast(v, "IVariable7").Name): cast(v, "IVariable7")
                    for v in as_list(cast(etop, "IFeature7").Variables(False, False))}
            for sub in as_list(cast(etop, "IFeature7").SubFeatures(0, False, False)):
                for v in as_list(cast(sub, "IFeature7").Variables(False, False)):
                    have.setdefault(clean(cast(v, "IVariable7").Name), cast(v, "IVariable7"))
            missing = sorted(set(variables) - set(have))
            if missing:
                raise KompasMcpError(Code.NOT_FOUND, f"the part has no variable(s) {missing}", changed="no",
                                     hint="names: inspect_model(sections=['variables']) of the part file",
                                     details={"names": sorted(have)[:60]})
            for name, val in variables.items():
                have[name].Value = float(val)
                done[name] = float(val)
            # no etop.RebuildModel here (perf ba1e419 P3, spike 29.11): EndEdit(True) rebuilds the component — the
            # assembly's volume and the part's mass followed in both live tests (own_colour…edited_in_place, 39)
        finally:
            p7.EndEdit(bool(done))
        cast(d3, "IKompasDocument3D").TopPart.RebuildModel(True)
        res: dict[str, Any] = {"backend": "com", "doc": doc, "component": clean(p7.Name), "set": done,
                               "note": "every instance of this part file changed; the part's file changes when the "
                                       "assembly is saved (doc_save)"}
        try:       # protocol 39 / false success: a count not tied to the variable — ok and the part is as it was
            mass1 = float(p7.Mass)
            res["mass_g"] = {"before": mass0, "after": mass1}
            if mass0 is not None and abs(mass1 - mass0) <= 1e-9 * max(1.0, abs(mass0)):
                res["warnings"] = [f"the part's mass did not change after setting {sorted(done)}: nothing in it that "
                                   "has a volume depends on these variables (a pattern's count or a hole's position "
                                   "must be tied to the variable) — check the picture or the counts"]
        except pythoncom.com_error:
            pass
        return res

    def _exploded(self, d3: Any) -> bool:
        """The assembly is saved in the EXPLODED state (IAssemblyDocument.DismantleMode, «разнесение»): ASCON's samples
        are. In it an insert, a delete, a replace and the collision check answer KOMPAS_ERROR without a reason or ok
        without saving (lesson 33 pass); the placement read is the exploded one."""
        try:
            return bool(cast(d3, "IAssemblyDocument").DismantleMode)
        except (pythoncom.com_error, AttributeError):
            return False

    def _guard_exploded(self, d3: Any, what: str) -> None:
        if self._exploded(d3):
            raise KompasMcpError(Code.VALIDATION, f"the assembly is in the exploded state (разнесение): {what} does "
                                 "not work in it, or is not kept", hint="asm_edit(action='explode_off') switches it "
                                 "off (it is saved with the assembly); explode_on puts it back",
                                 changed="no")

    def asm_add_component(self, doc: str, path: str, fixed: bool | None = None, embed: bool = False,
                          layout: bool = False, bom: str | None = None,
                          models_dir: str | None = None, refdes: str | None = None,
                          footprint: str | None = None) -> dict[str, Any]:
        """Insert a part/assembly FILE as a component at the assembly origin (place it with asm_mate). By default a
        LINK to the file (IParts7.AddFromFile ExternalFile=True); embed=True keeps a local copy inside the assembly
        (before 0.7.1 every component was a local copy: ExternalFile was False). refdes: the designator of this
        instance (IPart7.Marking, the file keeps its own — s253), e.g. a connector «XS1» of a harness (П8)."""
        if refdes is not None:
            try:
                split_refdes(refdes)
            except ValueError as e:
                raise KompasMcpError(Code.VALIDATION, f"refdes: {e}") from None
            refdes = refdes.strip()
        if footprint is not None:
            footprint = footprint.strip()
            if not refdes or not footprint or any(c.isspace() or ord(c) < 32 or c == '"' for c in footprint):
                raise KompasMcpError(Code.VALIDATION, "footprint: the ECAD package name of a component given refdes "
                                     "(one word, as in the ECAD library)")
        if not os.path.isfile(path):
            raise KompasMcpError(Code.NOT_FOUND, f"{path} does not exist")
        if is_idf_board(path):                     # plan 10-И П1: a printed board unit from ECAD (com_ecad)
            if embed or layout or fixed is False or refdes:
                raise KompasMcpError(Code.VALIDATION, "an IDF board takes bom / models_dir only (the board is "
                                     "fixed, its parts are linked files)")
            return self._ecad_board(doc, path, bom=bom, models_dir=models_dir)
        if bom or models_dir:
            raise KompasMcpError(Code.VALIDATION, "bom / models_dir are for an IDF board file (.emn/.brd/.idf)")
        _, d3_, _ = self._assembly(doc)
        self._guard_exploded(d3_, "inserting a component")

        def body(ctx: dict[str, Any]) -> dict[str, Any]:
            parts = ctx["part"].Parts
            n0 = parts.Count
            comp = parts.AddFromFile(path, not embed, True)
            if comp is None or parts.Count != n0 + 1:
                raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS did not insert the component", details=self._kerr())
            p7 = cast(comp, "IPart7")
            got = clean(p7.FileName)
            if not embed and not got.startswith(">") and not same_file(got, path):
                # protocol 39 / false success: after hours of work KOMPAS resolved the NAME «Втулка.m3d» to another
                # file it still knew and inserted that one (volume +937 097 instead of +5 706), ok and valid
                raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS inserted another file than asked: {got} instead of "
                                     f"{path}", hint="a file of the same name is known to KOMPAS from earlier work: "
                                     "restart KOMPAS (scripts/restart_kompas.py) or give the file a unique name; "
                                     "nothing was inserted", details={"asked": path, "got": got})
            # lesson 17 step 10 (protocol 56): KOMPAS fixes the FIRST component of an assembly itself; fixed not
            # given does the same, fixed=false leaves it free
            if fixed or (fixed is None and n0 == 0 and not layout):
                p7.Fixed = True
            if layout:             # protocol 41 / lesson 24: «компоновочная геометрия» is not a body of the assembly
                p7.IsLayoutGeometry = True
                if not p7.IsLayoutGeometry:
                    raise KompasMcpError(Code.VERIFY_FAILED, "KOMPAS did not take the layout-geometry flag")
            if refdes:         # as a board's ЭРИ (П1, s253, s265): the designator in «Обозначение» of the instance,
                p7.Marking = refdes          # no «Детали» row of its own; spec_create writes «Прочие изделия»: one
                p7.CreateSpcObjects = False  # row per name, the designators in the note (FOOTPRINT = the file)
                p7.Update()
                if clean(p7.Marking) != refdes:
                    raise KompasMcpError(Code.VERIFY_FAILED, f"KOMPAS did not keep the designator {refdes!r}")
                fp = self._footprint(cast(self.app(), "IPropertyMng"), cast(ctx["d"], "IKompasDocument"), create=True)
                # pass 67 F67-A2: the package of a key component is the user's (its ECAD footprint); without it the
                # file's name stands in and the answer says so
                pkg = footprint or os.path.splitext(os.path.basename(path))[0]
                cast(p7, "IPropertyKeeper").SetPropertyValue(fp, pkg, True)
            ctx["results"].append(comp)
            info: dict[str, Any] = {}

            def no_body() -> bool:     # plan 10-И П8: a harness part has no body until its first wire; asked by
                g = p7.GetGabarit(False, False)          # _stage only when the volume did not grow (perf fc7fd8b P3)
                info["no_body"] = not g[0] or float(g[4]) < float(g[1])     # no body: min 1e300 > max -1e300
                return info["no_body"]
            ctx["no_body"] = no_body
            if refdes:
                info["footprint"] = pkg
                if not footprint:
                    info["assumed"] = [f"ПРИНЯТО ИИ: корпус (FOOTPRINT) {refdes} = имя файла модели «{pkg}» — для "
                                       "выгрузки IDF задайте footprint (имя посадочного места в ECAD)"]
            info.update({"name": clean(p7.Name), "marking": clean(p7.Marking), "file": clean(p7.FileName),
                         "fixed": bool(p7.Fixed), "layout": bool(p7.IsLayoutGeometry),
                         "linked": not clean(p7.FileName).startswith(">")})
            return {"created": [comp], "extra": {"component": info}}     # no_body lands here after the check
        return self._stage(doc, "asm_add_component", body, None if layout else "volume_up")

    def asm_mate(self, doc: str, kind: str, obj1: str, obj2: str, value: float | None = None,
                 alignment: str | None = None, plane: str | None = None) -> dict[str, Any]:
        """Mate two references (faces/edges/axes/planes of components, topo:/obj: handles). symmetric: obj1 and obj2
        symmetric about `plane` (IMate3DSymmetry.Plane, s36) — centring by design intent instead of a distance."""
        if kind not in MATES:
            raise KompasMcpError(Code.VALIDATION, f"kind must be one of {', '.join(MATES)}")
        if (kind == "symmetric") != (plane is not None):
            raise KompasMcpError(Code.VALIDATION, "plane is required for kind='symmetric' and only for it")
        if kind in ("distance", "angle") and value is None:
            raise KompasMcpError(Code.VALIDATION, f"{kind} needs value (mm / degrees)")
        if alignment is not None and alignment not in ALIGN:
            raise KompasMcpError(Code.VALIDATION, "alignment: closest | same | opposite")
        _, d3_m, _ = self._assembly(doc)
        self._guard_exploded(d3_m, "a mate")      # lesson 33 re-pass: refused there without a reason
        pre: dict[str, dict[str, Any]] = {}         # the placements of the two components before the mate
        points = [False]                            # both references are vertices (set in body)

        def body(ctx: dict[str, Any]) -> dict[str, Any]:
            ctx["doc"] = doc
            invalid_before = set(self._invalid_mates(ctx["part"]))
            ref0 = self._resolve(doc)[1]
            for h in (obj1, obj2):
                try:
                    comp = cast(self._ref_obj(ctx, h), "IModelObject").Part
                    pre[self._obj_handle(d3_m, ref0, comp)] = self._placement(cast(comp, "IPart7"), full=True)
                except (pythoncom.com_error, AttributeError, TypeError, KompasMcpError):
                    pass
            m = ctx["part"].MateConstraints.Add(MATES[kind])
            if kind == "symmetric":
                m = cast(m, "IMate3DSymmetry")
                m.Plane = self._plane(ctx, plane)
            m.BaseObject1 = b1 = self._ref_obj(ctx, obj1)
            m.BaseObject2 = b2 = self._ref_obj(ctx, obj2)
            # pass 70 (B141): two vertices have no orientation - the «alignment was not given» warning did not apply
            points[0] = all(try_cast(b, "IVertex") is not None for b in (b1, b2))
            if value is not None:
                m.ParamValue = float(value)
            if alignment is not None:  # concentric takes it too (Г4, live s154: opposite turns the part by 180°)
                m.Alignment = ALIGN[alignment]
            if not m.Update() or not m.Valid:
                kerr = self._kerr()
                # plan 09 П.2 / gap А7: the rejected mate stayed in the assembly as an invalid record — a mate is
                # not a tree feature, so the stage rollback did not see it. Remove it here and say so.
                left = False
                try:
                    left = not cast(m, "IFeature7").Delete()
                except pythoncom.com_error:
                    left = True
                raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS rejected the {kind} mate (over-constrained or "
                                     "incompatible references?)",
                                     hint=("the rejected mate could NOT be removed: asm_edit(action='delete_mate')"
                                           if left else "the rejected mate was removed; the assembly is as before"),
                                     details={**(kerr or {}), "mate_left_in_assembly": left})
            broke = sorted(set(self._invalid_mates(ctx["part"])) - invalid_before)
            if broke:
                # live pass of lesson 31: a mate that was ok itself turned ANOTHER mate invalid (a bolt put upside
                # down against its washer) and the answer was ok — the stage rolls this one back
                raise KompasMcpError(Code.VERIFY_FAILED, f"the {kind} mate made other mates invalid: "
                                     f"{', '.join(broke)}", hint="the other references / alignment: "
                                     "alignment='same' or 'opposite', or mate the parts in another order")
            ctx["results"].append(m)
            return {"created": [m]}
        res = self._stage(doc, "asm_mate", body, None)
        # only the components this mate touches (perf 8639fd4: the whole list cost ≈2.3 s / 75 KB per mate on G18)
        d, d3, top = self._assembly(doc)
        _, ref = self._resolve(doc)
        m = cast(self._find_obj(d3, res["created"][0]), "IMateConstraint3D")
        touched = {h for h in self._mate_parts(d3, ref, m) if h}
        res["placement"] = [self._comp_info(d3, ref, self._find_obj(d3, h)) for h in sorted(touched)]
        res["note"] = "placement of the mated components; the whole assembly: inspect_model(sections=['components'])"
        owners = self._mate_parts(d3, ref, m)
        moved = [h for h in sorted(touched) if h in pre and
                 self._placement(cast(self._find_obj(d3, h), "IPart7"), full=True) != pre[h]]
        res["moved"] = moved
        if (owners[0] and owners[1] and owners[0] != owners[1] and owners[0] in pre and owners[1] in pre
                and owners[0] not in moved and owners[1] in moved):
            # protocol 41 / false success: obj1 stayed, the other component slid to it
            res.setdefault("warnings", []).append(
                f"the mate moved the component of obj2 ({owners[1]}), not that of obj1 ({owners[0]}): KOMPAS moves "
                "the free one — fix the one that must stay (asm_edit action='fix') before the mate")
        if kind == "tangent" and moved and owners[0] and owners[1] and owners[0] != owners[1]:
            # protocols 49, 50 (lesson 24): a tangent mate put a crank INSIDE the wall of a slot, ok and valid — KOMPAS
            # touches a cylinder and a plane from either side; the answer now measures what the pair shares
            try:
                shared = self._pair_overlap(d3, top, self._find_obj(d3, owners[0]), self._find_obj(d3, owners[1]))
            except (pythoncom.com_error, KompasMcpError):
                shared = 0.0
            if shared > 1e-3:
                other = ("alignment='same' or 'opposite' (not given now)" if alignment is None else
                         f"alignment='{'same' if alignment == 'opposite' else 'opposite'}' (given: {alignment})")
                res.setdefault("warnings", []).append(
                    f"after the tangent mate the two components share {shared:.3f} mm³ of material (a tangent pair "
                    f"only touches): KOMPAS put the component on the material side of the face. Delete this mate "
                    f"(asm_edit delete_mate) and repeat with {other}, the one that puts it on the other side")
        if alignment is None and kind == "coincident" and not points[0]:
            # live recheck Л1 (lesson 8): between two planes KOMPAS picked the opposite side and the component came
            # out turned 180° — the answer was ok and the mate valid
            res.setdefault("warnings", []).append(
                "alignment was not given: KOMPAS chose it — check the component's x_axis / z_axis in 'placement'; "
                "alignment='same' or 'opposite' decides it")
        return res

    STD_X, STD_Z = [1.0, 0.0, 0.0], [0.0, 0.0, 1.0]

    @classmethod
    def _placement(cls, p7: Any, full: bool = False) -> dict[str, Any]:
        """Component placement in assembly coordinates (s26): origin, plus the directions of its X and Z axes
        when the component is turned (or full=True). One GetMatrix3D: rows X, Y, Z, origin (perf 8639fd4)."""
        m = cast(p7.Placement, "IPlacement3D").GetMatrix3D()
        x, z = [round(v, 6) for v in m[0:3]], [round(v, 6) for v in m[8:11]]
        out: dict[str, Any] = {"origin_mm": [round(v, 6) for v in m[12:15]]}
        if full or x != cls.STD_X or z != cls.STD_Z:
            out["x_axis"], out["z_axis"] = x, z
        return out

    def _mate_parts(self, d3: Any, ref: Any, m: Any) -> list[str | None]:
        """obj: handles of the two components a mate binds."""
        out: list[str | None] = []
        for bo in (m.BaseObject1, m.BaseObject2):
            try:
                out.append(self._obj_handle(d3, ref, cast(bo, "IModelObject").Part))
            except (pythoncom.com_error, AttributeError, TypeError):
                out.append(None)
        return out

    @staticmethod
    def _component_vars(p7: Any) -> list[list[Any]]:
        """[value, variable, None | (name, has a tolerance)] of every variable of a component's features, read in the
        assembly (s70: no part opened). Only the value is read here; name and tolerance flags (≈4–8 calls) only for
        the variables a mate's ⌀ matches (perf 95c31d5 P2)."""
        rows: list[list[Any]] = []
        f7 = cast(p7, "IFeature7")
        for owner in [p7, *as_list(f7.SubFeatures(0, True, False))]:
            try:
                vs = as_list(cast(owner, "IFeature7").Variables(False, False))
            except pythoncom.com_error:
                continue
            rows += [[float(v.Value), v, None] for v in (cast(x, "IVariable7") for x in vs)]
        return rows

    SKELETON = ("каркас", "скелет", "компоновк", "skeleton", "layout")

    @staticmethod
    def _shared_vars(parts: Any, comps: list[dict[str, Any]], until: float) -> None:
        """Plan 09 п. 3.4 (research 06 п. 2.1): the shared sizes for the review's VAR_MISMATCH. The skeletons (a
        component named «Каркас» / «Скелет» / «Компоновка») are read first, every variable with its value; the other
        parts give names and notes, and values only for the skeleton's names and for variables noted «общая»
        (perf 53f9539). Standard fasteners are skipped. c["vars"] = {name: value}, c["shared"] = names noted shared,
        c["vars_unread"] when the review's budget ran out. A component's Variables(False, False) are its insertion
        variables in the assembly (v8, v9…); (False, True) its part's own (live). Once per file + name."""
        import time

        from .. import fasteners
        order = sorted(range(len(comps)), key=lambda i: not any(k in comps[i]["name"].lower() for k in AsmOps.SKELETON))
        wanted: set[str] = set()
        seen: dict[str, tuple[dict[str, float], list[str]]] = {}
        names_of: dict[int, set[str]] = {}
        for i in order:
            c = comps[i]
            skel = any(k in c["name"].lower() for k in AsmOps.SKELETON)
            if skel:
                c["skeleton"] = True
            elif fasteners.parse(c["name"]):
                continue
            if time.monotonic() > until:
                c["vars_unread"] = True
                continue
            p7 = cast(parts.Part(i), "IPart7")
            key = f"{clean(p7.FileName)}|{c['name']}"
            if key not in seen:
                vals: dict[str, float] = {}
                shared: list[str] = []
                names_of[i] = set()
                try:
                    for v in (cast(x, "IVariable7") for x in as_list(cast(p7, "IFeature7").Variables(False, True))):
                        name = clean(v.Name)
                        names_of[i].add(name)
                        if name.lower().startswith("req_"):
                            continue
                        note = clean(v.Note).lower()
                        mark = "общ" in note or "каркас" in note or "shared" in note
                        if mark:
                            shared.append(name)
                        if skel or mark or name in wanted:
                            vals[name] = float(v.Value)
                except pythoncom.com_error:
                    pass
                seen[key] = (vals, shared)
            vals, shared = seen[key]
            if skel:
                wanted.update(vals)
            wanted.update(shared)
            c["vars"] = vals                          # one dict per file + name: the pass below fills all copies
            if shared:
                c["shared"] = shared
        for c in comps:                               # no empty dicts in the answer
            if "vars" in c and not c["vars"]:
                del c["vars"]
        # a part read before the one that marked a name «общая» has that name without its value: read it now
        for i, names in names_of.items():
            missing = (names & wanted) - set(comps[i].get("vars") or {})
            if not missing or time.monotonic() > until:
                continue
            try:
                for v in (cast(x, "IVariable7") for x in
                          as_list(cast(parts.Part(i), "IFeature7").Variables(False, True))):
                    if clean(v.Name) in missing:
                        comps[i].setdefault("vars", {})[clean(v.Name)] = float(v.Value)
            except pythoncom.com_error:
                pass

    @staticmethod
    def _var_tolerance(row: list[Any]) -> tuple[str, bool]:
        """A sketch variable reads DeviationOn with +0 / +0 by default: that is no tolerance."""
        if row[2] is None:
            v = row[1]
            tol = bool(v.HasTolerance and (v.ToleranceOn or v.DeviationOn)
                       and (clean(v.Tolerance).strip() or v.HighDeviation or v.LowDeviation))
            row[2] = (clean(v.Name), tol)
        return row[2]

    def _fit_sides(self, m: Any, cache: dict[str, Any]) -> list[dict[str, Any]] | None:
        """Plan 09 п. 1.5 (s70): the two cylinders of a concentric mate — component, ⌀, and the variables of that
        size (value ⌀ or its radius) with and without a tolerance. None if a side is not a cylinder face."""
        sides = []
        for bo in (m.BaseObject1, m.BaseObject2):
            fc = try_cast(bo, "IFace")
            if fc is None or not fc.IsCylinder:
                return None
            r = float(fc.Radius)
            p7 = cast(cast(bo, "IModelObject").Part, "IPart7")
            key = clean(p7.FileName) or clean(p7.Name)
            if key not in cache:
                cache[key] = self._component_vars(p7)
            near = [self._var_tolerance(row) for row in cache[key]
                    if min(abs(row[0] - r), abs(row[0] - 2 * r)) <= 1e-3 * max(1.0, r)]
            sides.append({"component": clean(p7.Name), "diameter": round(2 * r, 4),
                          "toleranced": [n for n, t in near if t], "plain": [n for n, t in near if not t]})
        return sides

    FIT_BUDGET_S = 10.0                                # perf 95c31d5 P2: asm_components(light) times out at 60 s

    REVIEW_BUDGET_S = 15.0                             # perf 1db2230 P3: fits + degrees of freedom together

    def _mates(self, d3: Any, ref: Any, top: Any, broken_only: bool = False,
               fits: bool = False, until: float | None = None) -> list[dict[str, Any]]:
        import time
        out = []
        cache: dict[str, Any] = {}
        until = min(until or math.inf, time.monotonic() + self.FIT_BUDGET_S)
        mc = top.MateConstraints
        for i in range(mc.Count):
            m = cast(mc.MateConstraint3D(i), "IMateConstraint3D")
            valid = bool(m.Valid)
            if broken_only and valid:
                continue
            # plan 09 П.11 / gap Г7: an excluded mate looked like any other (valid, no mark) and still counted as
            # holding its components
            mf = try_cast(m, "IFeature7")
            excluded = bool(mf.Excluded) if mf is not None else False  # perf-ok: mates, not components
            if broken_only and excluded:
                continue
            row = {"obj": self._obj_handle(d3, ref, m), "name": clean(m.Name), "valid": valid,
                   "kind": MATE_KINDS.get(m.ConstraintType, m.ConstraintType),
                   "component_objs": self._mate_parts(d3, ref, m), "value": m.ParamValue}
            if excluded:
                row["excluded"] = True
            elif fits and valid and m.ConstraintType == MATES["concentric"]:
                if time.monotonic() > until:            # the rest named by FIT_NOT_ALL_CHECKED
                    row["fit_skipped"] = True
                else:
                    try:
                        sides = self._fit_sides(m, cache)
                    except pythoncom.com_error:
                        sides = None
                    if sides:
                        row["fit"] = sides
            out.append(row)
        return out

    def _comp_info(self, d3: Any, ref: Any, comp: Any, obj: str | None = None,
                   multi: dict[str, bool] | None = None) -> dict[str, Any]:
        p7 = cast(comp, "IPart7")
        ok, *g = p7.GetGabarit(True, True)
        # F30-3 (pass 82): IPart7.GetGabarit takes the copied SURFACES in at any flags (the Окно's box spanned the
        # whole panel, the Верх had 13 surfaces beside 2 solids), so the box of the component's SOLID bodies is given
        # when they are readable; a subassembly (no solid bodies of its own) keeps the part's box
        boxes = self._solid_boxes(p7)
        if boxes:
            bbox = {"min": [round(min(b[k] for b in boxes), 4) for k in range(3)],
                    "max": [round(max(b[k + 3] for b in boxes), 4) for k in range(3)]}
        else:
            bbox = {"min": g[:3], "max": g[3:]} if ok else None
        fn = clean(p7.FileName)
        item = {"obj": obj or self._obj_handle(d3, ref, comp), "name": clean(p7.Name), "marking": clean(p7.Marking),
                "file": fn, "fixed": bool(p7.Fixed), "standard": bool(p7.Standard),
                "bbox_mm": bbox, "placement": self._placement(p7)}
        # plan 09 П.32 / gap К1: which embodiment the component is. A file with one embodiment has one for every
        # instance: asked once per file in a list (perf: 205 components asked each cost +0.56 s, s102). A local copy
        # («>>Деталь (локальная) 7.m3d») has a name of its own per instance and no file to be an embodiment of
        if not fn.startswith(">>") and (multi is None or multi.get(fn, True)):
            em = try_cast(p7, "IEmbodimentsManager")
            n_emb = em.EmbodimentCount if em is not None else 0
            if multi is not None:
                multi[fn] = n_emb > 1
            if n_emb > 1:
                item["embodiments"] = {"count": n_emb, "current": em.CurrentEmbodimentIndex}
        if POLYNOM_VAULT in fn.lower():
            item["catalog"] = "polynom"               # inserted by the user from «Стандартные изделия» (s24)
        return item

    @staticmethod
    def _newer_component_files(d: Any, comps: list[dict[str, Any]]) -> list[str]:
        """Names of the component files saved later than the assembly file (a minute-level question: 1 s slack)."""
        path = d.PathName
        if not path or not os.path.isfile(path):
            return []
        t = os.path.getmtime(path) + 1
        files = {c.get("file") or "" for c in comps}
        return sorted(os.path.basename(f) for f in files if f and not f.startswith(">>") and os.path.isfile(f)
                      and os.path.getmtime(f) > t)

    def asm_components(self, doc: str, light: bool = False) -> dict[str, Any]:
        """light=True (the assembly review): only obj, name, fixed per component — no box, placement, file
        (perf 0072933 P3: ≈6 instead of ≈12 calls per component)."""
        d, d3, top = self._assembly(doc)
        _, ref = self._resolve(doc)
        parts = top.Parts
        # parts.Part(i): iterating the collection yields objects that do not QI to IPart7 (live)
        out = []
        try:                                            # ksExcludedAndUnloadParts: None when there are none, so
            any_excluded = bool(top.PartsEx(2))         # Excluded is read per component only then (perf 1d49309
        except pythoncom.com_error:                     # P2, as in asm_bom since d055091)
            any_excluded = True
        multi: dict[str, bool] = {}                     # file -> has several embodiments (asked once per file)
        # pass 66 F-A8: the package of a board unit's component (written by asm_add_component(IDF)) is read back
        fp = None if light else self._footprint(cast(self.app(), "IPropertyMng"), cast(d, "IKompasDocument"), False)
        for i in range(parts.Count):
            comp = parts.Part(i)
            if light:
                p7 = cast(comp, "IPart7")
                c = {"obj": self._obj_handle(d3, ref, comp), "name": clean(p7.Name), "fixed": bool(p7.Fixed)}
            else:
                c = self._comp_info(d3, ref, comp, multi=multi)
                if fp is not None and c["marking"]:
                    v = cast(comp, "IPropertyKeeper").GetPropertyValue(fp, None, True, True)[1]
                    if v:
                        c["footprint"] = clean(v)
            # plan 09 П.11 / gap Г7: excluded looked like any other
            cf = try_cast(comp, "IFeature7") if any_excluded else None
            if cf is not None and cf.Excluded:
                c["excluded"] = True
            out.append(c)
        names = {c["obj"]: c["name"] for c in out}
        import time
        until = time.monotonic() + self.REVIEW_BUDGET_S  # one budget for the review's fits and freedoms
        mates = self._mates(d3, ref, top, fits=light, until=until)   # the fit sides only for the review
        if light:                                      # plan 09 п. 3.3: what the mates leave free (the review)
            self._component_dof(d3, ref, top, out, mates, until=until)
            self._shared_vars(parts, out, until)       # plan 09 п. 3.4: the skeleton's sizes in every part
        mated: set[str] = set()
        for m in mates:                                # names from the list above, no extra COM reads (perf)
            objs = m.pop("component_objs")
            if not m.get("excluded"):                  # an excluded mate holds nothing
                mated.update(h for h in objs if h)
            m["components"] = [names.get(h) for h in objs]
        for c in out:                                  # neither fixed nor mated: can be dragged anywhere
            if not c["fixed"] and c["obj"] not in mated and not c.get("excluded"):
                c["free"] = True
        res = {"backend": "com", "doc": doc, "components": out, "mates": mates}
        newer = [] if light else self._newer_component_files(d, out)
        if newer:                                      # protocol 46 (lesson 17): stale placements, no word
            res["warnings"] = [
                f"the part file(s) {newer} were saved after this assembly: the placements shown are as the assembly "
                "was last saved, KOMPAS recomputes them on the next rebuild — asm_check_collisions (or any asm_edit) "
                "rebuilds, then read the components again"]
        if self._exploded(d3):
            res["exploded"] = True
            res["note"] = ("the assembly is saved EXPLODED: the placements and the box are the exploded ones; "
                           "asm_edit(action='explode_off') for the assembled state")
        return res


class EmbodimentOps:
    """v1: embodiments (исполнения, ГОСТ 2.113; spike s16). Variables and properties set while an embodiment is
    active belong to THAT embodiment. Created inside our undo container an embodiment is removed by one Ctrl+Z
    with the tree intact (live G17). Switching is not recorded in Undo — as in KOMPAS's own UI. NO undo barrier
    here: the first barrier toggled IPart7.Marking, which with several embodiments rewrote the BASE marking to
    '…-01' (the barrier is a temporary plane now, but creating an embodiment needs none: it is in Undo)."""

    def _emb(self, doc: str) -> tuple[Any, Any, Any]:
        d, _ = self._resolve(doc)
        d3, part = self._top_part(d)
        return d3, part, cast(part, "IEmbodimentsManager")

    @staticmethod
    def _emb_mass_kg(e: Any) -> float | None:
        """Mass of one embodiment in kg. IPart7.Mass is in the units its МЦХ was last set to — grams until our
        _fresh_mass set kg on the embodiment that was current, so one list mixed 0,002636 and 2,747 (plan 09 П.6 /
        gap К4). Read the МЦХ with the units set, without touching the model."""
        if e is None:
            return None
        try:
            mip = cast(e, "IMassInertiaParam7")
            mip.LengthUnits, mip.MassUnits = ksLUnMM, ksMUnKG
            mip.Calculate()
            return round(float(mip.Mass), 9)
        except pythoncom.com_error:
            return None

    def _emb_list(self, em: Any) -> list[dict[str, Any]]:
        out = []
        for i in range(em.EmbodimentCount):
            e = em.Embodiment(i)
            out.append({"index": i, "marking": clean(em.GetEmbodimentMarking(i, -1, False)),
                        "number": clean(em.GetEmbodimentMarking(i, 2, False)),
                        "current": i == em.CurrentEmbodimentIndex, "mass_kg": self._emb_mass_kg(e)})
        return out

    def embodiment(self, doc: str, action: str = "list", number: str | None = None,
                   index: int | None = None) -> dict[str, Any]:
        d3, part, em = self._emb(doc)
        if action == "list":
            return {"backend": "com", "doc": doc, "embodiments": self._emb_list(em)}
        if action == "create":
            if not number or not str(number).strip("-").isdigit():
                raise KompasMcpError(Code.VALIDATION, "number must be like '01' (ГОСТ 2.113: -01, -02 …)")
            num = str(number).strip("-").zfill(2)
            existing = {e["number"].strip("-") for e in self._emb_list(em)}
            if num in existing:
                raise KompasMcpError(Code.VALIDATION, f"embodiment -{num} already exists")
            n0 = em.EmbodimentCount

            def body(ctx: dict[str, Any]) -> dict[str, Any]:
                base = clean(em.GetEmbodimentMarking(0, 1, False)) or clean(ctx["part"].Marking)
                if not em.AddEmbodiment(0, True, base, num, ""):
                    raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS did not add the embodiment", details=self._kerr())
                return {}
            res = self._stage(doc, "embodiment_create", body, None)
            if em.EmbodimentCount != n0 + 1:
                raise KompasMcpError(Code.VERIFY_FAILED, "embodiment count did not grow")
            res["note"] = ("the new embodiment is a dependent copy of the BASE (initial) embodiment, not of the "
                           "current one; its parent and the dependent / independent kind are not settable here")
            cur = int(em.CurrentEmbodimentIndex)
            res["current_embodiment"] = cur
            if cur != em.EmbodimentCount - 1:
                res["note"] += f". The current embodiment is index {cur}: activate the new one before editing it"
        elif action == "activate":
            if index is None or not 0 <= index < em.EmbodimentCount:
                raise KompasMcpError(Code.VALIDATION, f"index must be 0..{em.EmbodimentCount - 1}")

            def body(ctx: dict[str, Any]) -> dict[str, Any]:
                em.SetCurrentEmbodiment(int(index))
                ctx["part"].RebuildModel(True)
                return {}
            res = self._stage(doc, "embodiment_activate", body, None)
            if em.CurrentEmbodimentIndex != index:
                raise KompasMcpError(Code.VERIFY_FAILED, "the embodiment did not become current")
        elif action == "delete":
            # plan 09 П.32 / gap К2: a wrongly made embodiment could not be removed (s100: IEmbodimentsManager)
            if index is None or not 0 <= index < em.EmbodimentCount:
                raise KompasMcpError(Code.VALIDATION, f"index must be 0..{em.EmbodimentCount - 1}")
            if index == 0:
                raise KompasMcpError(Code.VALIDATION, "embodiment 0 is the base part: it cannot be deleted")
            n0 = em.EmbodimentCount

            def body(ctx: dict[str, Any]) -> dict[str, Any]:
                if not em.DeleteEmbodiment(int(index)):
                    raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS did not delete the embodiment",
                                         details=self._kerr())
                ctx["part"].RebuildModel(True)
                return {}
            res = self._stage(doc, "embodiment_delete", body, None)
            em = self._emb(doc)[2]            # s101: the manager read 0 right after deleting the CURRENT embodiment
            if em.EmbodimentCount != n0 - 1:
                raise KompasMcpError(Code.VERIFY_FAILED, "the embodiment is still there")
        elif action == "renumber":
            if index is None or not 0 < index < em.EmbodimentCount:
                raise KompasMcpError(Code.VALIDATION, f"index must be 1..{em.EmbodimentCount - 1} (not the base part)")
            if not number or not str(number).strip("-").isdigit():
                raise KompasMcpError(Code.VALIDATION, "number must be like '02' (ГОСТ 2.113: -01, -02 …)")
            num = str(number).strip("-").zfill(2)
            if num in {e["number"].strip("-") for e in self._emb_list(em) if e["index"] != index}:
                raise KompasMcpError(Code.VALIDATION, f"embodiment -{num} already exists")

            def body(ctx: dict[str, Any]) -> dict[str, Any]:
                if not em.SetEmbodimentMarking(int(index), 2, num):
                    raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS did not change the embodiment number",
                                         details=self._kerr())
                return {}
            res = self._stage(doc, "embodiment_renumber", body, None)
            if clean(em.GetEmbodimentMarking(int(index), 2, False)).strip("-") != num:
                raise KompasMcpError(Code.VERIFY_FAILED, "the embodiment number did not read back as written")
        else:
            raise KompasMcpError(Code.VALIDATION, "action: list | create | activate | delete | renumber")
        res["embodiments"] = self._emb_list(em)
        if action in ("activate", "create", "delete", "renumber"):
            # gap К4: the stage compared tree positions, so the features of the other embodiment read as «new»;
            # switching or adding an embodiment creates no feature
            res["receipt"]["new_features"] = []
        if action == "activate":  # creation inside our undo container IS one Ctrl+Z (live G17); switching is not
            res["receipt"]["undo_supported"] = False
            res["receipt"]["undo_note"] = ("Ctrl+Z does not switch the embodiment back (as in KOMPAS itself); "
                                           "activate the previous one explicitly.")
        return res
