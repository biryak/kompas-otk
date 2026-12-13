"""Reading a model: the feature tree with its errors, and the pictures of a document (view_capture)."""

from __future__ import annotations

import base64
import hashlib
import os
import struct
from typing import Any

from ..errors import Code, KompasMcpError
from ..handles import ObjRef
from .com_base import (
    DEFAULT_NAME_RE,
    DOC_TYPES,
    TREE_PAGE,
    as_list,
    cast,
    clean,
    ksDocumentAssembly,
    ksDocumentPart,
    ksObjectRasterConvertParameters,
    ksRasterFormatPNG,
    o3d_edge,
    o3d_mateConstraintGroup,
    pythoncom,
    try_cast,
)


def _png_size(blob: bytes) -> tuple[int, int]:
    if blob[:8] == b"\x89PNG\r\n\x1a\n" and len(blob) >= 24:
        return struct.unpack(">II", blob[16:24])
    return 0, 0


class InspectOps:
    """Mixin for ComBackend: inspect_model and view_capture."""

    def _tree_errors(self, d3: Any, ref: Any, part: Any, tree: list[dict[str, Any]],
                     groups: list[tuple[dict[str, Any], Any]]) -> list[dict[str, Any]]:
        """Features that are not built. A folder of the tree («Сопряжения» of every assembly) reads Valid=False with
        error 0 while everything in it is fine (s-p9 on lesson 06: six valid mates) — plan 09 П.9 / gap Ж1: the
        false FEATURE_INVALID was on every assembly and hid the real broken mate. Such a folder is replaced by the
        items in it that are really broken, a mate by its own IMateConstraint3D.Valid."""
        folders = {id(r) for r, _ in groups}
        out = [t for t in tree if (not t["valid"] or t["error"]) and not t["excluded"] and id(t) not in folders]
        broken_mates: list[dict[str, Any]] | None = None
        for row, f in groups:
            if row.get("excluded"):
                # protocol 52 (lesson 1, V-35 [12]): an operation excluded from the calculation reads Valid=False and
                # shows no children — it came out here as «not built», four rows of false errors
                continue
            mate_folder = cast(f, "IModelObject").ModelObjectType == o3d_mateConstraintGroup
            kids = [] if mate_folder else as_list(f.SubFeatures(0, True, False))
            if not kids and not mate_folder:               # not a folder: a feature that is not built
                out.append(row)
                continue
            if broken_mates is None:
                try:
                    broken_mates = self._mates(d3, ref, part, broken_only=True)
                except (pythoncom.com_error, AttributeError):     # a part: no mates
                    broken_mates = []
            # the mates of their own folder are all in _mates already: no second walk (perf 1d49309 P3)
            seen = {m["name"] for m in broken_mates}
            for k in kids:
                kf = cast(k, "IFeature7")
                if kf.Excluded or (kf.Valid and not kf.ObjectError) or clean(kf.Name) in seen:
                    continue
                kid = cast(d3, "IKompasDocument1").GetObjectId(k, None)
                out.append({"obj": str(ObjRef(ref, kid)) if kid else None, "name": clean(kf.Name), "valid": False,
                            "error": int(kf.ObjectError), "excluded": False, "in": row["name"]})
        for m in broken_mates or []:
            out.append({"obj": m["obj"], "name": m["name"], "valid": False, "error": 0, "excluded": False,
                        "mate": m["kind"]})
        return out

    def _edges_section(self, part: Any, limit: int = 200) -> dict[str, Any]:
        """The part's edges with their geometry (gap F77-8, pass 77): curve type, length and ends — and the radius of
        a circle/arc. Sketch lines, the outlines of planes and points are left out (they are o3d_edge too, gap Г8);
        at most `limit` rows, the counts are of ALL of them."""
        raw = as_list(cast(part, "IFeature7").ModelObjects(o3d_edge))
        rows: list[dict[str, Any]] = []
        by_type: dict[str, int] = {}
        skipped = 0
        for e in raw:
            try:
                if not self._on_body(e, "edge"):
                    skipped += 1
                    continue
                d = self._describe_edge(e)
            except (pythoncom.com_error, AttributeError):
                continue
            by_type[d["curve_type"]] = by_type.get(d["curve_type"], 0) + 1
            if len(rows) < limit:
                rows.append({k: ([round(c, 4) for c in v] if isinstance(v, list) else
                                 (round(v, 4) if isinstance(v, float) else v))
                             for k, v in d.items() if k != "kind"})
        return {"total": len(raw) - skipped, "shown": len(rows), "by_type": by_type, "edges": rows}

    @staticmethod
    def _fragment_info(d: Any) -> dict[str, Any]:
        """What a fragment document carries of its own (verification 83): the drawn geometry counts and its texts —
        a .frw is a 2D document, its views are read by drw_read."""
        out: dict[str, Any] = {}
        try:
            coll = cast(d, "IKompasDocument2D").ViewsAndLayersManager.Views
            v = coll.ViewByNumber(0) or coll.ActiveView
            dc = cast(v, "IDrawingContainer")
            out["lines"] = len(as_list(dc.Objects(1)))
            out["circles"] = len(as_list(dc.Objects(2)))
            out["arcs"] = len(as_list(dc.Objects(3)))
        except (pythoncom.com_error, AttributeError):
            pass
        return out

    def inspect_model(self, doc: str, sections: list[str], page: int = 0, sizes: bool = True) -> dict[str, Any]:
        d, ref = self._resolve(doc)
        dtype = cast(d, "IKompasDocument").DocumentType
        if dtype in (1, 2):                                    # drawing (s30) or fragment (verification 83)
            # a FRAGMENT is a 2D document too: drw_read already handles it (no sheets, no stamp, one view), but
            # inspect_model sent it to the 3D path and answered «needs a part or assembly document» — its geometry,
            # texts and dimensions could not be read at all
            rep = self.drw_read(doc, geometry="review" in sections)
            if "review" in sections:                           # the cross-check reuses this walk (perf 7d3f5ef)
                rep["review"] = self.doc_review(doc, rep, sizes=sizes)
                for row in rep["views"]:                       # the review's own data, not for the answer
                    row.pop("axes", None)                      # (perf a451deb)
                    for dm in row.get("dimensions") or []:
                        dm.pop("points", None)
                        dm.pop("orientation", None)
            if dtype == 2:
                rep["fragment"] = self._fragment_info(d)
            return rep
        if dtype == 3:                                         # specification: rows (s33)
            return self.spec_read(doc)
        d3, part = self._top_part(d)
        kd1 = cast(d3, "IKompasDocument1")
        feat = cast(part, "IFeature7")
        out: dict[str, Any] = {"backend": "com", "doc": doc, "revision": self._rev(part, ref.key),
                               "type": DOC_TYPES.get(d.DocumentType)}
        if "tree" in sections or "errors" in sections or "naming" in sections:
            # plan 09 П.11 / gap Г7: SubFeatures(0, False, False) leaves out the features excluded from calculation —
            # an excluded chamfer vanished from the tree; Through=True adds them and nothing else (s-p11, 29 parts)
            subs = as_list(feat.SubFeatures(0, True, False))
            tree = []
            groups = []
            for i, s in enumerate(subs):
                f = cast(s, "IFeature7")
                kid = kd1.GetObjectId(s, None)
                row = {"obj": str(ObjRef(ref, kid)) if kid else None, "name": clean(f.Name),
                       "valid": bool(f.Valid), "error": int(f.ObjectError), "excluded": bool(f.Excluded), "index": i}
                tree.append(row)
                if not row["valid"] and not row["error"]:
                    groups.append((row, f))
                    if cast(s, "IModelObject").ModelObjectType == o3d_mateConstraintGroup:
                        # protocols 55, 56 (gap Ж1): the «Сопряжения» folder reads Valid=False always — empty, with
                        # three good mates, in ASCON's sample; its row says no folder state, the mates say theirs
                        row["valid"] = None
            if "tree" in sections:
                start = page * TREE_PAGE
                out["tree"] = tree[start:start + TREE_PAGE]
                out["tree_total"] = len(tree)
                out["tree_page"] = page
                ptr = self.__dict__.get("_pointer", {}).get(ref.key)
                if ptr:
                    # protocol 53 (V39): with the pointer up, the tree stopped at it, mass 0 / box 1e300, and
                    # nothing said the rest is rolled back, not deleted
                    out["pointer"] = ptr
            if "errors" in sections:
                out["errors"] = self._tree_errors(d3, ref, part, tree, groups)
            if "naming" in sections:
                out["naming"] = {"default_named": [t["name"] for t in tree if DEFAULT_NAME_RE.match(t["name"])]}
        if "mates" in sections and out.get("type") == "assembly":
            # plan 09 F8-26 (pass 78): the mates on their own, without the components walk — the obj: handles that
            # asm_edit(delete_mate) takes, the kind, the value and the two components (names, not handles)
            try:
                rows = self.asm_components(doc, light=True).get("mates") or []
            except (pythoncom.com_error, AttributeError):
                rows = []
            out["mates"] = [{k: m.get(k) for k in ("obj", "name", "kind", "value", "components", "valid",
                                                   "excluded") if m.get(k) is not None} for m in rows]
        if "variables" in sections:
            vs = []
            for v in as_list(feat.Variables(False, False)):
                v = cast(v, "IVariable7")
                item = {"name": clean(v.Name), "value": v.Value, "expression": clean(v.Expression),
                        "note": clean(v.Note), "external": bool(v.External)}
                try:
                    if v.HasTolerance and (v.ToleranceOn or v.DeviationOn):
                        item["tolerance"] = {"field": clean(v.Tolerance) or None, "upper_mm": v.HighDeviation,
                                             "lower_mm": v.LowDeviation}
                except pythoncom.com_error:
                    pass
                vs.append(item)
            out["variables"] = vs
        if "mass" in sections:
            out["mass"] = self._fresh_mass(d3, part, touch="auto")
            if (dtype == ksDocumentAssembly and not out["mass"].get("volume_mm3")
                    and int(part.Parts.Count or 0) > 0):
                # pass 90 / F38-2: an assembly whose component files are missing or not loaded reads 0 — the number
                # then looks like a reference value (a «working» sample copy was mistaken for the finished one)
                msg = (f"the volume is 0 with {int(part.Parts.Count)} component(s): their files were not found or not "
                       "loaded — check the component files (a tutorial's «Результат» copy is the finished one)")
                out["mass"]["warning"] = (f"{out['mass']['warning']}; {msg}" if out["mass"].get("warning") else msg)
            stale = self._asm_stale_components(d3, part, ref.key)
            if stale:    # Л7 (lessons 7, 12): a part saved after the assembly was read is not in its numbers yet
                out["mass"]["warning"] = (f"{len(stale)} component file(s) were saved after this assembly was read ("
                                          f"{', '.join(stale[:3])}{'…' if len(stale) > 3 else ''}): the mass may "
                                          "be the old one — KOMPAS takes a component saved in this session at once, "
                                          "a file changed elsewhere only at asm_edit(action='rebuild')")
            if dtype == ksDocumentAssembly and d3.ToleranceMode:      # R3 blocker 1 (s168): the mode is in the file
                w = ("the document is in the recalc mode «Пересчёт размеров»: the mass is at the sizes of the "
                     "current recalc, not the nominal ones (inspect_model sections=['recalcs'])")
                out["mass"]["warning"] = f"{out['mass']['warning']}; {w}" if out["mass"].get("warning") else w
        if "recalcs" in sections:                # R3 blocker 1 (lesson 17, s168)
            out["recalcs"] = self._recalcs_section(d)
        if "bodies" in sections:
            out["bodies"] = self._bodies(d3, part, ref)
        if "unfold" in sections:
            out["unfold"] = self._unfold_section(d, part)
        if "sketches" in sections:
            out["sketches"] = self._sketch_states(part, (ref.key, out["revision"]))
        if "holes" in sections:
            out["holes"] = self._holes_read(part)
        if "edges" in sections:                  # gap F77-8 (pass 77): the edges were only reachable through
            out["edges"] = self._edges_section(part)    # select's error list, never listed with their geometry
        if "harness" in sections:                # plan 10-И П8: connection points
            out["harness"] = self.harness_read(d3, part)
        if "stock" in sections:
            out["stock"] = self._stock(d3, part, out.get("mass"))
        if "bbox" in sections:
            # plan 09 П.34 / gap Г11 (3 lessons): the «full» gabarit (Full=True) takes sketches, planes and auxiliary
            # points in, so a 165 x 102 mm hammer read 157 x 50 x 30 as its bodies and a part without bodies ±250 mm.
            # Bodies only first (Full=False: the part's real size); the full one only when no body gives a size.
            ok, x1, y1, z1, x2, y2, z2 = part.GetGabarit(False, False)
            scope = "bodies"
            if not ok or (x2 - x1) + (y2 - y1) + (z2 - z1) < 1e-9:
                ok, x1, y1, z1, x2, y2, z2 = part.GetGabarit(True, True)
                scope = "all geometry (no body gives a size)"
            out["bbox_mm"] = {"min": [x1, y1, z1], "max": [x2, y2, z2], "size": [x2 - x1, y2 - y1, z2 - z1],
                              "scope": scope} if ok else None
        if "info" in sections:                  # backlog-next ПК3: not in «properties» — every review reads that one
            out["info"] = self._doc_info(cast(d, "IKompasDocument"))
        if "display" in sections:               # backlog-next ПК4 (s131)
            out["display"] = self._display_state(d3, part)
        if "properties" in sections:
            out["properties"] = {"marking": clean(part.Marking), "name": clean(part.Name),
                                 "material": clean(part.Material), "density_g_cm3": part.Density,
                                 "path": d.PathName or None}
            from .. import template_material
            if dtype != ksDocumentAssembly and template_material.is_template(out["properties"]["material"],
                                                                            part.Density):
                out["properties"]["material_from_template"] = True     # plan 09 П.11 / gap Ж9
            if dtype == ksDocumentPart:
                # protocol 55 (lesson 7 step 27): the section part_set_properties(spec_section) wrote was not read
                try:
                    descr = cast(d, "IKompasDocument3D").SpecificationDescriptions.Active
                    objs = cast(descr, "ISpecificationDescription").BaseObjects if descr is not None else None
                    sec = int(cast(objs.Item(0), "ISpecificationBaseObject").Section) if objs and objs.Count else 20
                    out["properties"]["spec_section"] = {20: "detail", 25: "standard", 30: "other"}.get(sec, str(sec))
                except pythoncom.com_error:
                    pass
        if "embodiment" in sections:
            em = try_cast(part, "IEmbodimentsManager")
            if em is not None:
                # gap К4: GetCurrentEmbodimentMarking(0, True) read empty; the list's call gives the full marking
                cur = em.CurrentEmbodimentIndex
                out["embodiment"] = {"count": em.EmbodimentCount, "current_index": cur,
                                     "current_marking": clean(em.GetEmbodimentMarking(cur, -1, False))
                                     if em.EmbodimentCount > 1 else ""}      # one embodiment: nothing to name
        return out

    # ----------------------------------------------------------------- capture
    # ksViewProjectionType: standard orientations of a 3D view (s25)
    VIEWS = {"front": 1, "back": 2, "top": 3, "bottom": 4, "left": 5, "right": 6, "iso": 7, "dimetric": 8}

    def view_capture(self, doc: str, size: int = 800, view: str = "current", fit: bool = False,
                     mark_findings: bool = False, sheet: int | None = None) -> dict[str, Any]:
        """PNG of the document. view/fit turn the user's view for the snapshot only (s25): orientation matrix,
        projection scale and the window zoom are saved before and restored after; no Undo entry, Changed kept.
        mark_findings (a drawing, plan 09 п. 1.6): the review's findings that have a place on the sheet are boxed
        and numbered on the picture; `marks` lists them by number."""
        d, _ = self._resolve(doc)
        if mark_findings:
            if cast(d, "IKompasDocument").DocumentType != 1:
                raise KompasMcpError(Code.VALIDATION, "mark_findings is for drawings")
            if view != "current" or fit:
                raise KompasMcpError(Code.VALIDATION, "mark_findings shows the whole sheet: without view / fit")
            prev = self.app().ActiveDocument        # the review and the marks make the drawing active: a READ
            try:                                     # leaves the user where they were (perf 03198e4)
                return self._capture_marked(d, size, self.doc_review(doc)["findings"])
            finally:
                if prev is not None:
                    try:
                        prev.Active = True
                    except pythoncom.com_error:
                        pass
        if sheet and (view != "current" or fit or mark_findings):
            raise KompasMcpError(Code.VALIDATION, "sheet is for the whole sheet of a drawing: without view / fit")
        if view == "current" and not fit:
            return self._capture(d, size, sheet or 1)
        if view != "current" and view not in self.VIEWS:
            raise KompasMcpError(Code.VALIDATION, f"view must be current or one of {', '.join(self.VIEWS)}")
        is3d = DOC_TYPES.get(cast(d, "IKompasDocument").DocumentType) in ("part", "assembly")
        if view != "current" and not is3d:
            raise KompasMcpError(Code.VALIDATION, "view orientations are for 3D models; use fit=true for drawings")
        self._guard_modal()
        self._guard_user_busy(d)
        kd = cast(d, "IKompasDocument")
        was_changed = bool(kd.Changed)
        fr0 = d.DocumentFrames(0)
        if fr0 is None:
            # protocol 61 (B73, B79): a fragment / drawing opened invisibly (own KOMPAS, b7cc761) has no window —
            # INTERNAL AttributeError; the raster of a 2D document is the whole sheet anyway
            if not is3d:
                return self._capture(d, size)
            raise KompasMcpError(Code.VALIDATION, "the model has no window to turn or fit", changed="no",
                                 hint="view_capture without view / fit shows it as it is")
        frame = cast(fr0, "IDocumentFrame")
        zx, zy, zs = frame.GetZoomScale()
        vpm = cast(d, "IKompasDocument3D1").ViewProjectionManager if is3d else None
        m0, s0 = (vpm.Matrix3D, vpm.Scale) if vpm is not None else (None, None)
        hidden0: dict[str, bool] = {}
        try:
            if view != "current":
                vp = next((vpm.ViewProjection(i) for i in range(vpm.Count)
                           if vpm.ViewProjection(i).ViewProjectonType == self.VIEWS[view]), None)
                if vp is None:
                    raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS has no {view!r} projection in this document")
                vp.Current = True
            if fit:
                frame.ZoomPrevNextOrAll(2)  # ksZoomAll
                if is3d:
                    self._fit_hide_aux(d, hidden0)
            out = self._capture(d, size)
        finally:
            d3 = cast(d, "IKompasDocument3D") if hidden0 else None
            for attr, was in hidden0.items():
                setattr(d3, attr, was)
            if vpm is not None:
                vpm.SetMatrix3D(m0, s0)
            frame.SetZoomScale(zx, zy, zs, True)
            if not was_changed:
                cast(d, "IKompasDocument1").SetChanged(False)
        out.update({"view": view, "fit": fit, "user_view_restored": True})
        return out

    FIT_HIDE = ("HideAllPlanes", "HideAllAxis", "HideAllAuxiliaryGeom")

    def _fit_hide_aux(self, d: Any, hidden: dict[str, bool]) -> None:
        """Pass 69 F69-A5 (s279): a 3D raster frames everything shown whatever the window's zoom, so fit=true of a
        board at x 96…170 mm had the origin planes in half the picture. Planes, axes and auxiliary geometry are
        hidden for the shot when the model has a body; `hidden` gets each switch AS it is set (perf 8b39e08: a
        failure on the second one left the first hidden), to be given back. Called after the
        window's zoom: a model just marked unchanged read an empty box (1e300…-1e300) before its first redraw."""
        d3 = cast(d, "IKompasDocument3D")
        try:
            ok, x1, y1, z1, x2, y2, z2 = cast(d3.TopPart, "IPart7").GetGabarit(False, False)
        except pythoncom.com_error:
            return
        if not ok or (x2 - x1) + (y2 - y1) + (z2 - z1) < 1e-9:
            return                               # no body: the auxiliary geometry is all there is to see
        for attr in self.FIT_HIDE:
            if not getattr(d3, attr):
                hidden[attr] = False
                setattr(d3, attr, True)

    CAPTURE_MAX_PX = 4000                      # a bigger frame is refused before rendering (s43: black / hang)

    CAPTURE_MIN_DPI = 8                         # an A0 sheet at size=400 is ≈8 dpi

    def _capture(self, d: Any, size: int, sheet: int = 1) -> dict[str, Any]:
        """One sheet of a 2D document of several sheets (pass 66 F-B4: KOMPAS gives a picture per sheet, sized
        for ALL of them side by side, so it is rendered again at the resolution that makes the chosen one `size`)."""
        out = self._capture_once(d, size, sheet)
        n = out.get("sheets", 1)
        if n > 1 and max(out["width"], out["height"]) < 0.8 * size and out.get("_res"):
            out = self._capture_once(d, size, sheet, resolution=min(600, int(out["_res"] * size
                                                                             / max(out["width"], out["height"]))))
        out.pop("_res", None)
        return out

    def _capture_once(self, d: Any, size: int, sheet: int = 1, resolution: int | None = None) -> dict[str, Any]:
        kd1 = cast(d, "IKompasDocument1")
        rp = cast(kd1.GetInterface(ksObjectRasterConvertParameters), "IRasterConvertParameters")
        rp.RasterFormat = ksRasterFormatPNG
        rp.ColorBPP = 24
        rp.ReturnResultAsArrayBytes = True
        # a 3D raster is the model at Scale × Resolution: a 1 m model at 96 dpi is ~3600 px and KOMPAS returns
        # such frames BLACK (s43); CalcRasterScale fits it into size × size (s43b). Scale is GLOBAL and sticky:
        # it is restored after the shot, and drawings keep the old resolution-only path (a drawing with a 3D-sized
        # scale hung KOMPAS in a live run). The predicted frame is checked BEFORE KOMPAS renders it.
        scale0 = rp.Scale
        is3d = DOC_TYPES.get(cast(d, "IKompasDocument").DocumentType) in ("part", "assembly")
        try:
            sc = None
            if is3d:
                rp.Resolution = 96
                try:
                    sc = rp.CalcRasterScale(d, int(size), int(size))
                except pythoncom.com_error:
                    sc = None
            if isinstance(sc, (int, float)) and sc > 0:
                rp.Scale = float(sc)
            else:                                   # drawings: 1:1 at a resolution from size (as before 0.7.1);
                rp.Scale = 1.0                      # Scale=0 is not taken back, so 1 is set explicitly (s43c)
                rp.Resolution = 96
                # plan 09 П.17 / gap Е4: the resolution was 96 × size / 800 whatever the sheet, so an A3 at
                # size=800 came out ≈1600 px. Now it is fitted so the longer side is `size`.
                try:
                    ok0, _, _, w0, h0 = rp.CalcRasterGabarits(d)
                except pythoncom.com_error:
                    ok0, w0, h0 = False, 0, 0
                if ok0 and max(w0, h0) > 0:
                    rp.Resolution = max(self.CAPTURE_MIN_DPI, min(600, int(96 * size / max(w0, h0))))
                else:
                    rp.Resolution = max(36, min(300, int(96 * size / 800)))
            try:
                ok, _, _, rw, rh = rp.CalcRasterGabarits(d)
            except pythoncom.com_error:
                ok, rw, rh = False, 0, 0
            if resolution:
                rp.Resolution = resolution
            res_used = int(rp.Resolution)
            try:
                ok, _, _, rw, rh = rp.CalcRasterGabarits(d)
            except pythoncom.com_error:
                ok, rw, rh = False, 0, 0
            if resolution and ok and max(rw, rh) > self.CAPTURE_MAX_PX:
                ok = False                          # the whole set of sheets may exceed it; one sheet does not
            if ok and max(rw, rh) > self.CAPTURE_MAX_PX:
                raise KompasMcpError(Code.VALIDATION, f"the snapshot would be {int(rw)}×{int(rh)} px; refused "
                                     "before KOMPAS renders it", hint="use a smaller size or view_capture(fit=true)")
            if not kd1.SaveAsToRasterFormat("", rp):
                raise KompasMcpError(Code.KOMPAS_ERROR, "raster export failed", details=self._kerr())
        finally:
            try:
                rp.Scale = scale0 if scale0 and scale0 > 0 else 1.0
            except pythoncom.com_error:
                pass
        raw = rp.ResultArrayBytes or b""
        n = 1
        if isinstance(raw, (tuple, list)):
            # protocol 60 (A66, A70): a document of several sheets comes back as one picture a sheet
            n = len(raw)
            if sheet > max(n, 1):
                raise KompasMcpError(Code.VALIDATION, f"the document has {n} sheet(s), sheet {sheet} asked")
            raw = raw[sheet - 1] if raw else b""
        elif sheet > 1:
            raise KompasMcpError(Code.VALIDATION, f"the document has one sheet, sheet {sheet} asked")
        blob = bytes(raw)
        if is3d and blob:          # pass 67 F-C11: with many documents open KOMPAS gave one model's picture for others
            kd0 = cast(d, "IKompasDocument")
            who = clean(kd0.PathName or "") or self._public(kd0)["doc"]
            sig = hashlib.sha1(blob).hexdigest()
            last = getattr(self, "_last_shot", None)
            self._last_shot = (who, sig, d)

            def box(doc3: Any) -> tuple[float, ...]:    # perf 9983792 P3: only when the pictures are equal
                try:
                    g = cast(doc3, "IKompasDocument3D").TopPart.GetGabarit(True, True)
                    return tuple(round(float(v), 3) for v in list(g)[1:]) if g[0] else ()
                except (pythoncom.com_error, AttributeError):
                    return ()
            # two empty parts or two copies of one model look the same: only another box is a picture mixed up
            same = last and last[1] == sig and last[0] != who
            if same and (b1 := box(d)) and (b0 := box(last[2])) and b1 != b0:
                raise KompasMcpError(Code.VERIFY_FAILED, "KOMPAS returned the same picture as for the previous "
                                     f"model ({os.path.basename(last[0]) or last[0]}): not this document's",
                                     changed="no",
                                     hint="close the documents not needed (many open windows) or restart KOMPAS, "
                                          "then repeat")
        w, h = _png_size(blob)
        out = {"backend": "com", "png_base64": base64.b64encode(blob).decode("ascii"), "width": w, "height": h,
               "_res": res_used}
        if n > 1:
            out.update(sheets=n, sheet=sheet)
        return out
