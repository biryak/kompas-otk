"""Document information and what the window shows: the properties of a document, draw modes, hidden kinds of
objects, the model cut by a plane, orientations."""

from __future__ import annotations

import re
from typing import Any

from ..errors import Code, KompasMcpError
from .com_base import (
    DOCS_3D,
    cast,
    clean,
    flag,
    pythoncom,
    try_cast,
)
from .com_stage import PLANES


class DisplayOps:
    """Mixin for ComBackend: part_set_info, doc_display."""

    # backlog-next ПК3 (s130): the document's own properties that the title block and the file's «Сведения» show
    INFO_PROPS = {"author": 11, "organization": 12, "comment": 13, "developer": 21, "checker": 22, "approver": 23,
                  "tech_control": 24, "norm_control": 25, "litera": 55, "cut_in_sections": 50}

    INFO_READ_ONLY = {"created": 18, "modified": 19, "file": 17, "full_path": 16}

    def _doc_info(self, kd: Any) -> dict[str, Any]:
        """Author, organisation, comment, developer / checker / approver, controls, litera, «cut in sections» and the
        dates of the file (read-only). An empty or unset property is left out."""
        pm = cast(self.app(), "IPropertyMng")
        by_id = {int(pm.GetProperty(kd, i).Id): pm.GetProperty(kd, i) for i in range(pm.PropertyCount(kd))}
        keeper = cast(kd, "IPropertyKeeper")
        out: dict[str, Any] = {}
        for name, pid in {**self.INFO_PROPS, **self.INFO_READ_ONLY}.items():
            if pid not in by_id:
                continue
            try:
                ok, val = keeper.GetPropertyValue(by_id[pid], None, True, True)[:2]
            except pythoncom.com_error:
                continue
            if ok and val not in (None, ""):
                out[name] = val if isinstance(val, bool) else str(val)
        return out

    def _doc_info_write(self, kd: Any, info: dict[str, Any]) -> dict[str, Any]:
        bad = sorted(set(info) - set(self.INFO_PROPS))
        if bad:
            raise KompasMcpError(Code.VALIDATION, f"unknown info key(s) {bad}", hint=", ".join(self.INFO_PROPS))
        pm = cast(self.app(), "IPropertyMng")
        by_id = {int(pm.GetProperty(kd, i).Id): pm.GetProperty(kd, i) for i in range(pm.PropertyCount(kd))}
        keeper = cast(kd, "IPropertyKeeper")
        for key, val in info.items():
            val = bool(val) if key == "cut_in_sections" else str(val)
            if not keeper.SetPropertyValue(by_id[self.INFO_PROPS[key]], val, True):
                raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS did not take {key}", details=self._kerr())
        got = self._doc_info(kd)
        def want(k: str, v: Any) -> Any:
            return bool(v) if k == "cut_in_sections" else str(v)
        wrong = {k: got.get(k) for k, v in info.items() if got.get(k) != want(k, v)}
        if wrong:
            raise KompasMcpError(Code.VERIFY_FAILED, "the document properties did not read back as written",
                                 details={"read_back": wrong}, changed="yes")
        return got

    def part_set_info(self, doc: str, info: dict[str, Any]) -> dict[str, Any]:
        """Document properties by name (see INFO_PROPS). Not in Undo (properties are not); the receipt-like answer
        has the values before and after."""
        self._guard_modal()
        d, _ = self._resolve(doc)
        self._guard_user_busy(d)
        kd = cast(d, "IKompasDocument")
        if kd.DocumentType not in DOCS_3D:
            raise KompasMcpError(Code.VALIDATION, "info is for a part or an assembly")
        if kd.ReadOnly:
            raise KompasMcpError(Code.VALIDATION, "the document is open read-only")
        before = self._doc_info(kd)
        after = self._doc_info_write(kd, info)
        res = {"backend": "com", "doc": doc, "info_before": before, "info_after": after,
               "note": "not undone by Ctrl+Z; the model is marked changed — save it"}
        if "cut_in_sections" in info:           # live recheck Л7 (lesson 12): not what a section of an assembly reads
            res["warnings"] = ["cut_in_sections is the PART file's property; a section of an ASSEMBLY reads the "
                               "instance's own value — asm_edit(action='no_cut', target=<component>)"]
        return res

    # backlog-next ПК4 / Г8 (s131): how the model is shown — the lessons switch these by hand
    DRAW_MODES = {"wireframe": 0, "hidden_removed": 1, "hidden_thin": 2, "shaded": 3}     # ViewMode

    SCHEMES = {"user": 0, "z_axonometric": 1, "y_axonometric": 2, "x_axonometric": 3, "z90_iso": 4, "y90_iso": 5,
               "x90_iso": 6}                                                              # ksViewProjectionScheme

    HIDE_ALL = {"planes": "HideAllPlanes", "sketches": "HideAllSketches", "axes": "HideAllAxis",
                "threads": "HideAllThreads", "surfaces": "HideAllSurfaces", "curves": "HideAllCurves",
                "auxiliary": "HideAllAuxiliaryGeom", "control_points": "HideAllControlPoints",
                "designations": "HideAllDesignations", "dimensions": "HideAllDimensions"}

    def _display_state(self, d3: Any, part: Any) -> dict[str, Any]:
        names = {v: k for k, v in self.DRAW_MODES.items()}
        schemes = {v: k for k, v in self.SCHEMES.items()}
        out: dict[str, Any] = {"draw_mode": names.get(d3.DrawMode, d3.DrawMode),
                               "shaded_wireframe": bool(d3.ShadedWireframe)}
        try:
            sc = cast(d3, "IKompasDocument3D1").ViewProjectionManager.ViewProjectionScheme
            out["scheme"] = schemes.get(sc, sc)
        except pythoncom.com_error:
            pass
        try:
            vpm = cast(d3, "IKompasDocument3D1").ViewProjectionManager
            out["saved_orientations"] = [clean(vpm.ViewProjection(i).Name) for i in range(vpm.Count)
                                         if vpm.ViewProjection(i).ViewProjectonType == 10
                                         and not clean(vpm.ViewProjection(i).Name).startswith("#")]
        except pythoncom.com_error:
            pass
        out["hide_all"] = {k: bool(getattr(d3, attr)) for k, attr in self.HIDE_ALL.items()}
        cp = try_cast(part, "IColorParam7")
        if cp is not None:
            c = int(cp.Color)
            out["color"] = f"#{c & 255:02X}{(c >> 8) & 255:02X}{(c >> 16) & 255:02X}"
        out["hidden_objects"] = [clean(cast(f, "IFeature7").Name) for f in self._features(part)
                                 if cast(f, "IModelObject").Hidden]
        m = try_cast(d3, "IDynamicCrossSectionsManager")
        if m is not None:                                  # R3 blocker 15 (s180): «сечение модели»
            try:
                out["section"] = {"on": bool(m.DynamicCrossSectionModeOn), "count": int(m.DynamicCrossSectionsCount)}
            except pythoncom.com_error:
                pass
        return out

    SECTION_NAME = "Сечение (MCP)"

    def _show_section(self, d3: Any, part: Any, section: Any) -> None:
        """R3 blocker 15 (lesson 2 «Вкладыш» К30; s180): the model shown cut by a plane — IDynamicCrossSection with
        one step «по смещённой плоскости» (AddStep 1; its IPlane3DByOffset: base plane, offset). reverse shows the
        other part (ReverseDirection is an ACTION, not a property). Display only: the geometry is not changed. The
        section the server made is reused by its name; the user's own sections are left alone. false: mode off."""
        m = try_cast(d3, "IDynamicCrossSectionsManager")
        if m is None:
            raise KompasMcpError(Code.CAPABILITY_MISSING, "this document has no model sections")
        if section is False:
            m.DynamicCrossSectionModeOn = False
            return
        if not isinstance(section, dict) or set(section) - {"plane", "offset", "reverse"}:
            raise KompasMcpError(Code.VALIDATION, "section: {plane: XY|ZX|ZY|obj:, offset: mm, reverse: bool} or false")
        plane = str(section.get("plane", "XY"))
        if plane.upper() in PLANES:
            base = part.DefaultObject(PLANES[plane.upper()])
        elif plane.startswith("obj:"):
            base = self._find_obj(d3, plane)
        else:
            raise KompasMcpError(Code.VALIDATION, "section.plane: XY | ZX | ZY | obj: a plane")
        # IDynamicCrossSection.Delete answers True and the section stays (live): the server's own is reused —
        # its steps go, a new one comes
        mine = [cast(m.DynamicCrossSection(i), "IDynamicCrossSection") for i in range(m.DynamicCrossSectionsCount)]
        mine = [x for x in mine if clean(x.Name) == self.SECTION_NAME]
        if mine:
            s = mine[0]
            for i in reversed(range(s.StepsCount)):
                s.Step(i).Delete()
        else:
            s = cast(m.AddDynamicCrossSection(), "IDynamicCrossSection")
            s.Name = self.SECTION_NAME
        prm = cast(s.AddStep(1).Parameters, "IDynamicCrossSectionStepParametersByOffsetPlane")
        po = cast(prm.OffsetPlane, "IPlane3DByOffset")
        po.BasePlane = base
        po.Offset = float(section.get("offset", 0.0))
        if section.get("reverse"):
            prm.ReverseDirection()
        if not s.Update():
            raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS did not build the section", details=self._kerr())
        m.CurrentDynamicCrossSection = s
        m.DynamicCrossSectionModeOn = True
        if not m.DynamicCrossSectionModeOn:
            raise KompasMcpError(Code.VERIFY_FAILED, "the section mode did not switch on")

    def doc_display(self, doc: str, draw_mode: str | None = None, shaded_wireframe: bool | None = None,
                    scheme: str | None = None, hide_all: dict[str, bool] | None = None,
                    hide: list[str] | None = None, show: list[str] | None = None,
                    color: str | None = None, orientation: str | None = None,
                    save_orientation: str | None = None, section: Any = None, recalc: Any = None,
                    recalc_current: Any = None) -> dict[str, Any]:
        """Display settings of a part / assembly (not geometry: no Undo entry, the model is not changed). Read back."""
        self._guard_modal()
        d, _ = self._resolve(doc)
        d3, part = self._top_part(d)
        before = self._display_state(d3, part)
        if draw_mode is not None:
            if draw_mode not in self.DRAW_MODES:
                raise KompasMcpError(Code.VALIDATION, "draw_mode: " + " | ".join(self.DRAW_MODES))
            d3.DrawMode = self.DRAW_MODES[draw_mode]
        if shaded_wireframe is not None:
            d3.ShadedWireframe = bool(shaded_wireframe)
        if scheme is not None:
            if scheme not in self.SCHEMES:
                raise KompasMcpError(Code.VALIDATION, "scheme: " + " | ".join(self.SCHEMES))
            cast(d3, "IKompasDocument3D1").ViewProjectionManager.ViewProjectionScheme = self.SCHEMES[scheme]
        if orientation is not None or save_orientation:
            vpm = cast(d, "IKompasDocument3D1").ViewProjectionManager
            rows = [cast(vpm.ViewProjection(i), "IViewProjection7") for i in range(vpm.Count)]
            if orientation is not None:
                # backlog-next (live recheck П1): the document's view itself turns and STAYS — the lessons switch to
                # «Изометрия» or to a saved orientation by hand; view_capture(view=…) turns it for one snapshot only
                want = self.VIEWS.get(orientation)
                vp = next((v for v in rows if (want is not None and v.ViewProjectonType == want)
                           or clean(v.Name) == orientation), None)
                if vp is None:
                    raise KompasMcpError(Code.VALIDATION, f"no orientation {orientation!r}",
                                         hint=" | ".join([*self.VIEWS, *[clean(v.Name) for v in rows
                                                                          if v.ViewProjectonType == 10
                                                                          and not clean(v.Name).startswith("#")]]))
                vp.Current = True
            if save_orientation:
                if any(clean(v.Name) == save_orientation for v in rows):
                    raise KompasMcpError(Code.VALIDATION, f"an orientation named {save_orientation!r} exists")
                new = cast(vpm.Add(), "IViewProjection7")
                new.Name = save_orientation
                new.SetMatrix3D(list(vpm.Matrix3D))          # the current view, as the user sees it now
                if not new.Update():
                    raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS did not save the orientation", details=self._kerr())
        # protocol 36 / false success: «auxiliary» hides every group at once and «dimensions» hides the designations
        # with them, so five keys hid all ten and the call answered ok — the master flag goes first, the rest after it
        for k in (hide_all or {}):
            if k not in self.HIDE_ALL:
                raise KompasMcpError(Code.VALIDATION, f"hide_all: {k!r}", hint=" | ".join(self.HIDE_ALL))
        for k in sorted(hide_all or {}, key=lambda kk: kk != "auxiliary"):
            setattr(d3, self.HIDE_ALL[k], flag(hide_all, k))
        for handles, hidden in ((hide or [], True), (show or [], False)):
            for h in handles:
                obj_h = self._find_obj(d3, h)
                cast(obj_h, "IModelObject").Hidden = hidden
                p7 = try_cast(obj_h, "IPart7")
                if p7 is not None:        # lesson 33 re-pass (probe): the picture follows after Update
                    p7.Update()
        if color is not None:
            cp = cast(part, "IColorParam7")
            if color.lower() in ("default", "auto", ""):
                color = "#909090"                    # KOMPAS's grey of a new part (s131: UseColor is always on)
            m = re.fullmatch(r"#?([0-9A-Fa-f]{2})([0-9A-Fa-f]{2})([0-9A-Fa-f]{2})", color)
            if not m:
                raise KompasMcpError(Code.VALIDATION, "color: '#RRGGBB' or 'default'")
            r, g, b = (int(x, 16) for x in m.groups())
            cp.Color = r | (g << 8) | (b << 16)
            cp.UseColor = True
        if section is not None:
            self._show_section(d3, part, section)
        recalc_now = None
        if (recalc is not None or recalc_current is not None) and cast(d3, "IKompasDocument").DocumentType != 5:
            raise KompasMcpError(Code.VALIDATION, "recalc («Пересчёт размеров») is an assembly's", changed="no")
        if recalc_current is not None:
            recalc_now = self._recalc_current(d, d3, part, recalc_current)
        if recalc is not None:
            recalc_now = self._recalc_keep(d, d3, part, recalc)
        after = self._display_state(d3, part)
        asked = {k: v for k, v in (("draw_mode", draw_mode), ("shaded_wireframe", shaded_wireframe),
                                   ("scheme", scheme)) if v is not None}
        wrong = {k: after.get(k) for k, v in asked.items() if after.get(k) != v}
        if color is not None and after.get("color", "").upper() != "#" + color.lstrip("#").upper():
            wrong["color"] = after.get("color")
        for k, v in (hide_all or {}).items():
            if after["hide_all"].get(k) != bool(v):
                wrong[f"hide_all.{k}"] = after["hide_all"].get(k)
        if wrong.get("shaded_wireframe") is True and shaded_wireframe is False:
            # live recheck ПБ9 (s131): KOMPAS reads ShadedWireframe True however it is set — the flag is not switchable
            raise KompasMcpError(Code.CAPABILITY_MISSING, "KOMPAS keeps «полутоновое с каркасом» on: the API does "
                                 "not switch it off", hint="draw_mode='shaded' is accepted; the wire frame on top "
                                 "stays — a manual step", changed="yes")
        if wrong:
            raise KompasMcpError(Code.VERIFY_FAILED, "the display settings did not read back as set",
                                 details={"read_back": wrong, "before": before}, changed="yes")
        res = {"backend": "com", "doc": doc, "display_before": before, "display_after": after,
               "note": "view settings: not in Undo, not in the model's geometry"
                       + ("" if color is not None else "; view_capture shows them")}
        if recalc_now is not None:
            res["recalc"] = recalc_now
            # protocol 56 (A16–A20): «off» was answered «the assembly IS at the limits now»
            res["note"] = ("«Пересчёт размеров» stays on: the assembly IS at the limits now (mass, collisions, "
                           "drawings after drw_rebuild); recalc='off' puts the nominal sizes back"
                           if recalc_now.get("tolerance_mode") else
                           "«Пересчёт размеров» is off: the assembly is at its nominal sizes")
            if recalc_now.get("created"):     # protocol 56 (A17): a new user recalc stays in the model for good
                res.setdefault("warnings", []).append(
                    f"a new user recalc «{recalc_now.get('recalc')}» was added to the model: KOMPAS has no call that "
                    "deletes it — the user removes it (Управление → Пересчёт размеров) if it is not wanted")
        notes = []
        if hide or show:           # the model's picture follows (IPart7.Update, live test); drawings are rebuilt
            notes.append("hide / show changes the model's picture; a drawing of this assembly shows it after "
                         "drw_rebuild")
        if color is not None:      # recheck E Л6 / s163: view_capture draws no colours at all (a part's too)
            notes.append("the colour is set and reads back, but view_capture does not draw colours: look at it in "
                         "KOMPAS, not in the snapshot")
        if hide_all:
            extra = sorted(k for k, on in after["hide_all"].items()
                           if on and not before["hide_all"].get(k) and not hide_all.get(k))
            if extra:
                notes.append(f"KOMPAS also hid {extra}: «auxiliary» hides every group, «dimensions» hides the "
                             "designations too — set a group back with hide_all={group: false}")
        if notes:
            res["warnings"] = notes
        return res
