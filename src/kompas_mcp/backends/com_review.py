"""Reviews of 2D documents: a drawing against its model, a specification against its assembly."""

from __future__ import annotations

import os
import re
from typing import Any

from .. import threads
from ..errors import Code, KompasMcpError
from ..stamp_text import field_text
from .com_base import (
    as_list,
    cast,
    clean,
    kompas_major,
    ksDocumentAssembly,
    ksDocumentSpecification,
    o3d_face,
    pythoncom,
)
from .com_harness import FLAT_VIEW
from .com_pe3 import TEXT_FIRST

# the code of a document after the designation of its product (ГОСТ Р 2.102): «ОМТ-02.000 СБ»
DOC_CODE = re.compile(r"\s+(СБ|СП|ВО|ГЧ|МЧ|УЧ|ТЧ|МЭ|ЭСБ|ВП|ВС|ВД|ПЗ|ТУ|ПМ|РР|И\d*|Д\d*)\s*$")
REFDES_TEXT = re.compile(r"^[A-ZА-ЯЁ]{1,3}\d+\*?$")   # a designator text: VD1, R4*, XS2


class ReviewOps:
    """Mixin for ComBackend: doc_review and its findings."""

    # ---------------------------------------------------------------- cross-check (video review, task 1)
    @staticmethod
    def _num(text: str) -> float | None:
        m = re.search(r"-?\d+(?:[.,]\d+)?", text or "")
        return float(m.group(0).replace(",", ".")) if m else None

    @staticmethod
    def _scale_of(text: str) -> float | None:
        m = re.match(r"\s*(\d+(?:[.,]\d+)?)\s*:\s*(\d+(?:[.,]\d+)?)", text or "")
        if not m:
            return None
        a, b = (float(x.replace(",", ".")) for x in m.groups())
        return a / b if b else None

    def _open_by_path(self, path: str) -> Any | None:
        key = os.path.normcase(os.path.abspath(path or ""))
        for kd in self._iter_docs():
            if kd.PathName and os.path.normcase(os.path.abspath(kd.PathName)) == key:
                return kd
        return None

    def doc_review(self, doc: str, rep: dict[str, Any] | None = None, sizes: bool = True) -> dict[str, Any]:
        """Deterministic cross-check of a drawing or a specification against its model / assembly: the
        proofreader role (things a human misses), never a fix. Severities as in the model review."""
        d, _ = self._resolve(doc)
        t = cast(d, "IKompasDocument").DocumentType
        kind = "drawing"
        if t == 1:
            fs, kind = self._drawing_findings(doc, d, rep, sizes=sizes)
        elif t == 3:
            fs, kind = self._spec_findings(d), "specification"
        else:
            raise KompasMcpError(Code.VALIDATION, "doc_review works on drawings and specifications")
        order = {"error": 0, "warning": 1, "info": 2}
        fs.sort(key=lambda f: order[f["severity"]])
        s = {"error": 0, "warning": 0, "info": 0}
        for f in fs:
            s[f["severity"]] += 1
        return {"summary": s, "findings": fs, "kind": kind}

    @staticmethod
    def _sheet_kind(rep: dict[str, Any], ls0: Any) -> str:
        """«scheme» (УГО with the server's attribute, plan 10-И П7), «text_document» (the first sheet in the text
        document style 3 of GRAPHIC.LYT or of the default GRAPHIC_2023.LYT: ПЭ3, ТЭ4, ВП made as tables on sheets),
        «harness_flat» (the развёртка of a harness, its view «Развёртка жгута») or «drawing». The first three carry no
        roughness, technical requirements of a part, material or model."""
        if rep.get("scheme"):
            return "scheme"
        if any(str(v.get("name") or "") == FLAT_VIEW for v in rep.get("views") or []):
            return "harness_flat"                  # pass 67 F-C4: spec_create(form="harness_flat")
        lib = clean(ls0.LayoutLibraryFileName or "").replace("/", "\\").rsplit("\\", 1)[-1].lower()
        if lib in ("graphic.lyt", "graphic_2023.lyt") and int(ls0.LayoutStyleNumber or 0) == TEXT_FIRST:
            return "text_document"
        return "drawing"

    def _drawing_findings(self, doc: str, d: Any, rep: dict[str, Any] | None = None,
                          sizes: bool = True) -> tuple[list[dict[str, Any]], str]:
        """Uses the dimensions of drw_read's report (one walk over the views; perf 7d3f5ef P3). Returns the findings
        and the kind of the sheet (_sheet_kind)."""
        out: list[dict[str, Any]] = []

        def add(sev: str, code: str, msg: str, **kw: Any) -> None:
            out.append({"severity": sev, "code": code, "message": msg, **kw})
        kd = cast(d, "IKompasDocument")
        rep = rep or self.drw_read(doc, geometry=True)
        coll = self._views(d)
        assoc_views = self._dims_bound_findings(rep, coll, add, out)
        cells = {}
        ls0 = kd.LayoutSheets.Item(0)
        kind = self._sheet_kind(rep, ls0)
        part_like = kind == "drawing"
        st = ls0.Stamp
        for key, cid in (("name", 1), ("designation", 2), ("material", 3), ("mass", 5), ("scale", 6)):
            if st.IsCellPresent(cid):
                cells[key] = field_text(clean(st.Text(cid).Str))
        if assoc_views:
            self._stamp_vs_model_findings(assoc_views, cells, add, kd, sizes, out, d, rep, coll)
        td = cast(d, "IDrawingDocument").TechnicalDemand
        if not td.IsCreated or not clean(td.Text.Str).strip():
            if part_like:
                add("info", "NO_TECH_REQUIREMENTS", "no technical requirements: ask the user (heat treatment, "
                    "coating, unspecified tolerances — the model does not hold them)")
        else:
            off = self._tt_off_sheet(d, td)
            if off:   # plan 09 П.5 / gap А10: the review saw the text and said nothing about where it was
                add("error", "TT_OFF_SHEET", f"the technical requirements stick out of the frame: {off}",
                    box_mm=list(td.BlocksGabarits or ()))
        src0 = assoc_views[0][1].SourceFileName if assoc_views else ""
        is_asm = (src0 or "").lower().endswith(".a3d")
        sr = cast(cast(d, "IDrawingDocument").SpecRough, "ISpecRough")
        if not sr.IsCreated and not is_asm and part_like:   # П.9 / Ж2: an assembly drawing carries no roughness
            add("warning", "NO_GENERAL_ROUGHNESS", "no general roughness (неуказанная шероховатость, ГОСТ 2.309): ask "
                "the user and set it with drw_tech_requirements(general_roughness=…)")
        if part_like:
            n_rough = sum(cast(coll.ViewByNumber(r["number"]), "ISymbols2DContainer").Roughs.Count
                          for r in rep["views"] if not r.get("system"))
            add("info", "NOT_IN_MODEL", f"{n_rough} roughness sign(s) on the views; fits/tolerances of mating "
                "surfaces, heat treatment and coating are not in a 3D model either: confirm them with the user, a "
                "drawing made from the model alone is a draft")
        from ..review import assembly_doc_code_findings
        out += assembly_doc_code_findings(str(cells.get("designation") or ""), bool(is_asm))
        self._positions_vs_spec_findings(rep, is_asm, cells, src0, out, coll, add, d)
        from ..review import drawing_text_findings, scheme_findings, scheme_vs_pe3_findings
        if rep.get("scheme"):
            out += scheme_findings(rep["scheme"])
            # G-9: the перечень elements of the sheet's own ПЭ3 tables (a scheme drawing carries both)
            try:
                from ..ecad.pe3 import pe3_read
                rows = self._pe3_tables(d)
                got = pe3_read(rows) if rows else []
                if got:
                    out += scheme_vs_pe3_findings(rep["scheme"], got)
            except (pythoncom.com_error, KompasMcpError, AttributeError):
                pass
        if kind == "text_document":          # pass 66 F-B5: a ПЭ3's tables are read and checked
            tabs = cast(self._views(d).ViewByNumber(0), "ISymbols2DContainer").DrawingTables
            heads = (clean(cast(cast(cast(tabs.Item(i), "ITable").Cell(0, 0), "ITableCell").Text, "IText").Str)
                     for i in range(int(tabs.Count)) if int(cast(tabs.Item(i), "ITable").ColumnsCount) == 4)
            # perf e9413a2 P3: a ПЭ3's header first — a ВП / ТЭ4 does not pay for reading its every cell
            if any(t.replace(chr(10), "").replace("-", "").lower().startswith("поз") for t in heads):
                rows = self._pe3_tables(d)
                from ..ecad.pe3 import pe3_read
                from ..review import pe3_findings
                got = pe3_read(rows)
                out += pe3_findings(got)
                out.append({"severity": "info", "code": "PE3_CHECKED", "message": f"{len(got)} ПЭ3 rows read",
                            "count": len(got)})
        inv = field_text(clean(st.Text(19).Str)).strip() if st.IsCellPresent(19) else ""
        out += drawing_text_findings(rep, cells, assembly=is_asm, part=part_like,
                                     layout_library=clean(ls0.LayoutLibraryFileName or ""), original=bool(inv))
        with self._activated(d):                 # perf b60616a P3: one window switch for the four checks, not six
            for i in self._layout_issues(d, [iv.Number for iv, _ in assoc_views]):
                sev = "info" if i["code"] in ("VIEW_SCALE_NONSTANDARD", "VIEWS_TOO_CLOSE") else "warning"
                add(sev, i.pop("code"), i.pop("message"), **i)
            for i in self._annotation_issues(d):     # plan 09 В.2: leaders, signs, texts, dimensions off the frame
                add("error", i.pop("code"), i.pop("message"), **i)
            for i in self._dim_clash_issues(d, [iv.Number for iv, _ in assoc_views]):   # numbers on numbers
                add("warning", i.pop("code"), i.pop("message"), **i)
            for i in self._leader_clash_issues(d, [iv.Number for iv, _ in assoc_views]):   # Г5: leaders standing
                add("warning", i.pop("code"), i.pop("message"), **i)
        names = {r["number"]: r.get("name") for r in rep["views"]}
        for f in out:                     # «where» in the drawing's own words (plan 08, item 1.3)
            if "view" in f and "view_name" not in f and names.get(f["view"]):
                f["view_name"] = names[f["view"]]
        return out, kind

    @staticmethod
    def _dims_bound_findings(rep: dict[str, Any] | None, coll: Any, add: Any, out: Any) -> Any:
        """The views of a model (returned) and their dimensions: a view that lost its geometry, a text typed by hand,
        dimensions not bound to the model — named one by one, or once when none is bound (plan 09 П.10)."""
        assoc_views = []
        unbound: list[dict[str, Any]] = []
        n_bound = 0
        for row in rep["views"]:
            if row.get("system"):
                continue
            n = row["number"]
            if "model" in row:
                v = coll.ViewByNumber(n)
                av = cast(v, "IAssociationView")
                assoc_views.append((cast(v, "IView"), av))
                if not av.Valid:
                    add("error", "VIEW_INVALID", f"view {n} lost its model geometry", view=n)
            for dm in row["dimensions"]:
                kind, val = dm["kind"], dm["value"]
                if dm.get("typed_by_hand"):
                    shown = dm["typed_by_hand"] if isinstance(dm["typed_by_hand"], str) else ""
                    add("error", "DIM_TEXT_OVERRIDDEN", f"view {n}: a {kind} dimension shows «{shown}» typed by hand, "
                        f"the geometry measures {val:g} — it will not follow the model", view=n, shown=shown,
                        measured=val)
                elif "model" in row and not dm["associative"]:
                    unbound.append({"severity": "warning", "code": "DIM_NOT_BOUND", "message": f"view {n}: a {kind} "
                                    f"dimension {val:g} is not bound to the model geometry and will not follow its "
                                    "changes", "view": n, "value": val})
                elif "model" in row:
                    n_bound += 1
        if unbound and not n_bound:
            # plan 09 П.10 / gaps Ж3, Б5: ASCON's own drawings bind none of their dimensions — 14 of 14 and 21 of 23
            # findings were DIM_NOT_BOUND, the real ones drowned. Not one bound = the author's way of drawing: said
            # once; a sheet where some are bound and some not still names each loose one
            add("info", "DIMS_NEVER_BOUND", f"none of the {len(unbound)} dimensions on the model views is bound to the "
                "model (put on by the drawing's author by hand): they will not follow a change of the model — check "
                "them after every change", count=len(unbound), views=sorted({u["view"] for u in unbound}))
        else:
            out += unbound
        return assoc_views

    def _stamp_vs_model_findings(self, assoc_views: Any, cells: Any, add: Any, kd: Any, sizes: bool, out: Any, d: Any,
                                 rep: dict[str, Any] | None, coll: Any) -> None:
        """What the title block says against the model of the main view: scale, a stale or missing model, sizes not
        shown, name / designation / material, mass, threads, holes, chamfers and fits."""
        main = assoc_views[0][0]
        sc = self._scale_of(cells.get("scale", ""))
        if sc is not None and abs(sc - main.Scale) > 1e-6:
            add("warning", "STAMP_SCALE", f"the title block says {cells['scale']}, the main view is drawn at "
                f"{main.Scale:g}", stamp=cells["scale"], view_scale=main.Scale)
        src = assoc_views[0][1].SourceFileName
        m = self._open_by_path(src) if src else None
        missing = bool(src) and not os.path.isfile(src)
        stale = bool(src and not missing and kd.PathName and not kd.Changed and os.path.isfile(kd.PathName)
                     and os.path.getmtime(src) > os.path.getmtime(kd.PathName) + 1)
        if stale:
            # plan 09 П.11 / gap Б4: after «Нет» to «Перестроить чертеж?» the sheet kept the old picture and the
            # review gave the same findings as before the change of the model
            add("warning", "DRAWING_STALE", f"the model {os.path.basename(src)} was saved after this drawing: the "
                "views and dimensions may show the old model (drw_rebuild)", model=os.path.basename(src))
        # п. 1.2: from the file, open or not; not for the release check (info only, a copy per model). Not on a
        # stale sheet (perf 95c31d5 P2): its findings would be about the old picture, and closing the visible
        # copy makes the drawing active again — KOMPAS then asks «Перестроить чертеж?»
        if sizes and not stale and src and not missing and src.lower().endswith(".m3d"):
            out += self._size_not_shown(add, d, src, rep)
        if missing:
            add("error", "MODEL_MISSING", f"the model {os.path.basename(src)} of the views does not exist")
        elif m is None:
            add("info", "MODEL_NOT_OPEN", f"open {os.path.basename(src or '')} to compare the title block with it")
        else:
            part = cast(cast(m, "IKompasDocument3D").TopPart, "IPart7")
            model = {"name": clean(part.Name), "designation": clean(part.Marking), "material": clean(part.Material)}
            self._stamp_fields_findings(cells, model, add, m, part)
            self._stamp_mass_findings(cells, m, add)
            if m.Changed:
                add("warning", "MODEL_UNSAVED", "the model has unsaved changes: the drawing shows the saved file")
            self._thread_findings(add, part, rep)
            if any("отв" in (dm.get("prefix") or "") for r in rep["views"] for dm in r["dimensions"]):
                from ..review import hole_count_findings  # holes counted only when the sheet says «N отв.»
                out += hole_count_findings(rep, self._hole_counts(part))
            if m.DocumentType != ksDocumentAssembly:
                self._chamfer_findings(add, part, rep)
                self._fit_findings(add, part, rep, coll)

    @staticmethod
    def _stamp_fields_findings(cells: Any, model: Any, add: Any, m: Any, part: Any) -> None:
        """Designation, name and material of the title block against the model; the material of every new part."""
        for key in ("designation", "name", "material"):
            # a long name is wrapped in the cell («Стержень с / резьбой»), and an assembly drawing adds the
            # name of the document on its own line («Держатель / Сборочный чертеж»): either reading counts
            # a sortament is a fraction in the cell: «Круг $d6-h11 ГОСТ 7417-75;40X13 ГОСТ 5949-75$» is
            # the model's «Круг 6-h11 ГОСТ 7417-75/40X13 ГОСТ 5949-75» (ASCON «Стержень»)
            text_ = re.sub(r"\$[a-z]?([^;$]*);([^$]*)\$", r"\1/\2", cells.get(key, ""))
            lines = [ln.strip() for ln in text_.split("\n") if ln.strip()]
            want = " ".join(model[key].split())
            if key == "designation":      # plan 09 П.9 / gap Е9: «ОМТ-02.000 СБ» is right on an assembly
                shown_as = {DOC_CODE.sub("", lines[0]) if lines else ""}               # drawing
            else:
                shown_as = {" ".join(" ".join(lines).split()), " ".join(lines[0].split()) if lines else ""}
                joined = " ".join(" ".join(lines).split())
                rest = joined[len(want):].strip().lower() if want and joined.startswith(want + " ") else ""
                if key == "name" and rest and re.search(r"чертеж|схем|спецификац|габарит", rest):
                    shown_as.add(want)       # recheck E: a wrapped name + the document name «Сборочный чертеж»
            if lines and want and want not in shown_as:
                add("warning", "STAMP_VS_MODEL", f"title block {key} «{cells[key]}» differs from the model "
                    f"«{model[key]}» (drw_rebuild / drw_set_stamp refresh)", field=key)
        from .. import template_material
        if (cells.get("material") and m.DocumentType != ksDocumentAssembly
                and template_material.is_template(model["material"], part.Density)):
            # plan 09 П.11 / gap Ж9: «Сталь 10» of KOMPAS's settings went to the title block of every part
            # nobody chose a material for, with its mass
            add("warning", "STAMP_MATERIAL_DEFAULT", f"the material «{model['material']}» in the title block "
                "is the one KOMPAS gives every new part: chosen on purpose? (KOMPAS keeps no mark of whether "
                "it was chosen); the mass follows it",
                material=model["material"])

    def _stamp_mass_findings(self, cells: Any, m: Any, add: Any) -> None:
        """The mass in the title block against the model's (the model is not changed): rounded to zero, or another."""
        text = cells.get("mass", "")
        mm = self._num(text)
        unit = re.search(r"\d\s*(кг|г|т)\b", text)
        k_unit = {"г": 0.001, "т": 1000.0}.get(unit[1] if unit else "", 1.0)   # «25,47 г» (ASCON, 07)
        if mm is not None:
            mm *= k_unit
            d3 = cast(m, "IKompasDocument3D")
            real = self._fresh_mass(d3, d3.TopPart, touch=False)["mass_kg"]   # never change the model
            # plan 09 П.9 / gap Е14: «0.03» for 0.02544 kg is KOMPAS rounding to the decimals it shows, not
            # a difference; «0» for a 4.92 g part said nothing at all and was not named
            dm = re.search(r"\d[.,](\d+)", text)
            step = 10.0 ** -(len(dm[1]) if dm else 0) * k_unit
            if real and mm == 0:
                add("warning", "STAMP_MASS_ZERO", f"the title block says {text.strip() or '0'} kg for a "
                    f"part of {real:.4g} kg: the mass is rounded away — more decimals in the mass format or "
                    "the mass in grams with its unit", stamp=mm, model=round(real, 6))
            elif real and abs(mm - real) > max(step / 2 + 1e-9, 0.01 * real, 0.0005):
                add("warning", "STAMP_MASS", f"title block mass {mm:g} kg, model {real:.4g} kg",
                    stamp=mm, model=round(real, 6))

    def _positions_vs_spec_findings(self, rep: dict[str, Any] | None, is_asm: Any, cells: Any, src0: Any, out: Any,
                                    coll: Any, add: Any, d: Any = None) -> None:
        """Assembly drawing: the position leaders against the specification that is open (by the designation, else by
        the assembly it is attached to) or, for a hand-drawn assembly drawing, against its OWN specification on the
        sheet; and the part under each arrow."""
        # assembly drawing: positions vs the specification (engineer lifecycle review, item 4). A hand-drawn СБ has
        # no model in its views, but its leaders are read all the same — verification 88 found the review silent there
        leaders = [{**p, "view": r["number"]} for r in rep["views"] for p in r.get("positions") or []]
        positions = [p["text"] for p in leaders]       # read by drw_read (П.12): one walk
        if positions or is_asm:
            mark = cells.get("designation", "").split("\n")[0].strip()
            base = mark[:-2].strip() if mark.upper().endswith("СБ") else mark
            specs, by_model = [], []
            want = os.path.normcase(os.path.abspath(src0)) if src0 else ""
            for sk in self._iter_docs():
                if sk.DocumentType != ksDocumentSpecification:
                    continue
                st2 = sk.LayoutSheets.Item(0).Stamp
                sm = field_text(clean(st2.Text(2).Str)).strip() if st2.IsCellPresent(2) else ""
                if base and sm.removesuffix("СП").strip() == base:
                    specs.append(sk)
                elif want:
                    # protocols 51, 54 (lesson 31, ЛУ-3): the open specification of the drawing's assembly had another
                    # designation in its title block — SPEC_NOT_OPEN, and a leader «4» on the bolt (position 2)
                    # went unseen. The specification the views' assembly is attached to is the one
                    try:
                        if any(os.path.normcase(os.path.abspath(a.get("file", ""))) == want
                               for a in self._attached(sk) if a.get("file")):
                            by_model.append(sk)
                    except pythoncom.com_error:
                        pass
            if not specs:
                specs = by_model
            rows_own: list[dict[str, Any]] = []
            if not specs and d is not None and not is_asm:
                # a hand-drawn assembly drawing carries its OWN specification on the sheet (spec_edit(on_sheet=true))
                try:
                    descr, _made = self._drawing_descr(d)
                    rows_own = self._spec_rows_com(d, descr=descr) if descr is not None else []
                except (KompasMcpError, pythoncom.com_error):
                    rows_own = []
                if not rows_own:
                    add("info", "SPEC_NOT_OPEN", f"open the specification {base} or put the drawing's own one on the "
                        "sheet to check the positions against it")
                    return
            if len(specs) == 1:
                from ..review import position_findings, position_part_findings
                rows, _ = self._spec_rows(specs[0])
                descr = cast(specs[0], "ISpecificationDocument").SpecificationDescriptions.Active
                if descr is not None:   # the xlsx export leaves out rows just added through the API (dabc209)
                    rows = rows + self._free_rows(cast(descr, "ISpecificationDescription"))[0]
                from ..review import position_spec_unnumbered_findings
                out += position_spec_unnumbered_findings(positions, rows)
                out += position_findings(positions, [str(r.get("position", "")) for r in rows if r.get("position")])
                # the part under each arrow is looked up only here, where the specification is there to compare
                # with (perf 1d49309 P2: up to 25 FindFace per leader)
                leaders = []
                for r in rep["views"]:
                    if "model" in r and r.get("positions"):
                        v = coll.ViewByNumber(r["number"])
                        leaders += [{**p, "view": r["number"]} for p in self._positions_read(
                            cast(v, "IView"), cast(v, "IAssociationView"), cast(v, "IDrawingContainer"), parts=True)]
                if any("points_at" in p for p in leaders):
                    out += position_part_findings(leaders, rows)
                elif leaders:
                    add("info", "POSITION_TARGETS_NOT_CHECKED", f"open the assembly {os.path.basename(src0)} to check "
                        "which part each leader points at")
            elif not positions:
                refs = [t["text"] for r in rep["views"] for t in r.get("texts") or [] if REFDES_TEXT.match(t["text"])]
                if len(refs) >= 2:              # pass 66 C-8: a board unit is marked by designators (ГОСТ 2.109)
                    add("info", "POSITIONS_BY_DESIGNATORS", f"the components are marked by {len(refs)}+ designators "
                        "(drw_add_positions(refdes)), not by position leaders")
                else:
                    add("info", "NO_POSITIONS", "an assembly drawing without position leaders (drw_add_positions)")
            elif rows_own:
                from ..review import position_findings, position_spec_unnumbered_findings
                out += position_spec_unnumbered_findings(positions, rows_own)
                out += position_findings(positions, [str(r.get("position", "")) for r in rows_own
                                                     if r.get("position")])
            else:
                add("info", "SPEC_NOT_OPEN", f"open the specification {base} to check the positions against it")

    # «0,5×45°» as KOMPAS keeps it in the suffix: «@4~45@1~» (× and ° as codes, s30) or the plain characters
    _CHAMFER_SUFFIX = re.compile(r"(?:@4~|[xх×])\s*(\d+(?:[.,]\d+)?)\s*(?:@1~|°)")

    def _chamfer_findings(self, add: Any, part: Any, rep: dict[str, Any]) -> None:
        """A chamfer dimension of a chamfer that is excluded from calculation (plan 09 П.11 / gap Б4, 07#14: the
        lesson excluded «Фаска 1», the sheet kept «0,5×45° 2 фаски» and nobody said so). Only excluded chamfer
        features are compared: a chamfer drawn in a sketch (a revolved shaft) has no feature, so «no feature of
        this size» alone would be a false finding."""
        dims = [(dm["value"], float(m[1].replace(",", "."))) for row in rep["views"] if "model" in row
                for dm in row.get("dimensions") or [] if dm["kind"] == "linear"
                and (m := self._CHAMFER_SUFFIX.search(dm.get("suffix") or ""))]
        if not dims:
            return
        live, gone = [], []
        try:
            ch = cast(part, "IModelContainer").Chamfers
            for i in range(ch.Count):
                c = ch.Chamfer(i)
                c7 = cast(c, "IChamfer")
                sizes = {round(float(c7.Distance1), 3), round(float(c7.Distance2 or 0), 3)} - {0.0}
                (gone if cast(c, "IFeature7").Excluded else live).append((clean(c7.Name), sizes))
        except pythoncom.com_error:
            return
        for val, ang in dims:
            v = round(float(val), 3)
            if any(v in s for _, s in live):
                continue
            names = [n for n, s in gone if v in s]
            if names:
                add("warning", "CHAMFER_DIM_EXCLUDED", f"the chamfer dimension {v:g}×{ang:g}° on the drawing shows "
                    f"«{names[0]}», which is excluded from calculation in the model: the chamfer is not on the part",
                    value=v, feature=names[0])

    def _fit_findings(self, add: Any, part: Any, rep: dict[str, Any], coll: Any) -> None:
        """Plan 09 п. 1.5 (spikes s68, s69): a ⌀ with a fit field (k6, H7 …) whose cylinder carries no roughness sign
        on any view — FIT_WITHOUT_ROUGHNESS. The bridge: a bound dimension's / sign's IParametriticConstraint.Partner
        (the view objects it stands on, silhouettes included) matched by Reference with
        IAssociationView.AssociationObjects of the part's cylinder faces; only cylinders are asked."""
        fits = [(r["number"], dm) for r in rep["views"] if "model" in r for dm in r.get("dimensions") or []
                if isinstance(dm.get("tolerance"), str) and dm["tolerance"].strip() and dm.get("associative")]
        if not fits:
            return
        # only the cylinders of the fits' radii are asked: AssociationObjects costs ≈6 ms a call, all faces and
        # edges of a G14-size part would be ≈40 s (perf 2a5a12f); a sign matters only on those cylinders
        radii = {round(dm["value"] / 2, 4) for _, dm in fits}
        cyl = []
        for f in self._fit_candidate_faces(part):
            face = cast(f, "IFace")
            if face.IsCylinder and any(abs(float(face.Radius) - r) <= 1e-3 * max(1.0, r) for r in radii):
                cyl.append((f, float(face.Radius)))
        if not cyl:
            return

        def partners(o: Any) -> set[int]:
            out: set[int] = set()
            for c in as_list(cast(o, "IDrawingObject1").Constraints):
                for p in as_list(cast(c, "IParametriticConstraint").Partner):
                    out.add(int(cast(p, "IDrawingObject").Reference))
            return out
        fit_faces: list[tuple[int, dict[str, Any], set[int]]] = []
        rough_faces: set[int] = set()
        for r in rep["views"]:
            if "model" not in r:
                continue
            v = coll.ViewByNumber(r["number"])
            want = {dm["ref"] for n, dm in fits if n == r["number"]}
            roughs = cast(v, "ISymbols2DContainer").Roughs
            if not want and not roughs.Count:
                continue
            av = cast(v, "IAssociationView")
            face_of: dict[int, set[int]] = {}           # view object -> the cylinders it shows
            for k, (f, _rad) in enumerate(cyl):
                try:
                    for o in as_list(av.AssociationObjects(f)):
                        face_of.setdefault(int(cast(o, "IDrawingObject").Reference), set()).add(k)
                except pythoncom.com_error:
                    continue
            for k in range(roughs.Count):
                for ref in partners(roughs.Rough(k)):
                    rough_faces |= face_of.get(ref, set())
            if want:
                dc = cast(v, "IDrawingContainer")
                for t in (9, 13):
                    for o in as_list(dc.Objects(t)):
                        ref = int(cast(o, "IDrawingObject").Reference)
                        if ref in want:
                            dm = next(x for n, x in fits if n == r["number"] and x["ref"] == ref)
                            faces = {k for p in partners(o) for k in face_of.get(p, set())
                                     if abs(2 * cyl[k][1] - dm["value"]) <= 1e-3 * max(1.0, dm["value"])}
                            fit_faces.append((r["number"], dm, faces))
        for n, dm, faces in fit_faces:
            if faces and not faces & rough_faces:
                add("warning", "FIT_WITHOUT_ROUGHNESS", f"view {n}: the fit surface ⌀{dm['value']:g}{dm['tolerance']} "
                    "has no roughness sign on any view (a mating surface: its roughness is given on it, not by the "
                    "general sign)", view=n, ref=dm["ref"], value=dm["value"], tolerance=dm["tolerance"])

    @staticmethod
    def _fit_candidate_faces(part: Any) -> list[Any]:
        """The faces a fit cylinder can be on: those of extrusions, revolutions and holes (perf f8a264c: not a walk
        over every face of the part on each review). A fillet's or a pattern copy's cylinder is not asked — a fit
        there is missed, never wrongly named."""
        out: list[Any] = []

        def take(feat: Any) -> None:
            out.extend(as_list(cast(feat, "IFeature7").ModelObjects(o3d_face)))
        try:
            for x in as_list(cast(part, "IFeature7").SubFeatures(0, True, False)):
                if cast(x, "IModelObject").ModelObjectType in (24, 25, 26, 27, 28, 29):  # base/boss/cut extr./rot.
                    take(x)
            hs = cast(part, "IModelContainer").Holes3D
            for i in range(hs.Count):
                take(hs.Hole3D(i))
        except pythoncom.com_error:
            return list(as_list(cast(part, "IFeature7").ModelObjects(o3d_face)))
        return out

    def _size_not_shown(self, add: Any, d: Any, src: str, rep: dict[str, Any]) -> list[dict[str, Any]]:
        """Plan 09 п. 1.2 (research 06 № 7.6): a sketch or operation dimension of the part (read from a copy of its
        file, п. 1.1) that no view of it shows — by its ends along the measured direction, a ⌀ by centre and radius.
        One info finding with the variables: the sizes of the model are the design intent, the drawing may give
        them from other bases (plan 08 critique: no finding per size). Returns the DIM_TOL_VS_MODEL findings of п. 1.5:
        the same rows, the toleranced variables against the drawn dimensions that show them."""
        from ..review import tol_vs_model_findings
        try:
            rows, _ = self._model_dims_read(src)
        except KompasMcpError:
            return []
        # one walk over the views (perf 95c31d5 P3): with the refs only when a variable carries a tolerance
        any_tol = any(r.get("tol") for r in rows)
        hits = self._shown_where(d, src, refs=any_tol)
        where = (lambda r: next((n for n, _ in hits(r)), None)) if any_tol else hits
        gone = [r for r in rows if r["kind"] in ("linear", "diameter", "radius")
                and (r.get("p1") or r.get("centre")) and where(r) is None]
        # a shaft step's radius shown as ⌀ (radius_value): the variable's tolerance is a radius', not the ⌀'s
        gone_ids = {id(r) for r in gone}
        tol = [r for r in rows if r.get("tol") and not r.get("radius_value") and (r.get("p1") or r.get("centre"))
               and id(r) not in gone_ids]
        pairs = []
        if tol:
            by_ref = {(v["number"], dm.get("ref")): dm for v in rep["views"] for dm in v.get("dimensions") or []}
            for r in tol:
                for n, ref in hits(r):
                    dm = by_ref.get((n, ref))
                    if dm is not None and abs(float(dm["value"]) - r["value"]) <= 1e-3 * max(1.0, r["value"]):
                        pairs.append((n, dm, r))
        if gone:
            names = [f"{r.get('variable') or '?'} = {r['value']:g}" + (" (⌀)" if r.get("diameter_sign") else "")
                     for r in gone]
            add("info", "MODEL_SIZE_NOT_SHOWN", f"{len(gone)} size(s) of the model are on no view: "
                f"{', '.join(names[:12])}{' …' if len(names) > 12 else ''} — check them yourself "
                "(drw_add_dimension from_model=true puts them)", count=len(gone),
                variables=[r.get("variable") for r in gone])
        return tol_vs_model_findings(pairs)

    @staticmethod
    def _hole_counts(part: Any) -> dict[float, int]:
        """⌀ -> number of holes: the hole features and their pattern / mirror copies (a copy reads Diameter 0 under
        its source's name, plan 09 П.9). No faces are walked (that is _holes_read's cost)."""
        names: dict[str, float] = {}
        copies: dict[str, int] = {}
        try:
            hs = cast(part, "IModelContainer").Holes3D
            for i in range(hs.Count):
                h3 = cast(hs.Hole3D(i), "IHole3D")
                name = clean(h3.Name)
                if h3.Diameter < 1e-9:
                    copies[name] = copies.get(name, 0) + 1
                else:
                    names[name] = round(h3.Diameter, 4)
        except pythoncom.com_error:
            return {}
        out: dict[float, int] = {}
        for name, d in names.items():
            out[d] = out.get(d, 0) + 1 + copies.get(name, 0)
        return out

    def _thread_findings(self, add: Any, part: Any, rep: dict[str, Any]) -> None:
        """Threads of the model (holes and shafts) vs thread dimensions on the drawing (plan 08, item 2.10): a
        dimension with the prefix «M» per thread diameter. Read from ISymbols3DContainer.Threads: FindThread on a
        hole's face finds nothing while a drawing is the active document (live, s46)."""
        model: dict[float, list[str]] = {}
        pitches: dict[float, set[float]] = {}
        try:
            ths = cast(part, "ISymbols3DContainer").Threads
            for i in range(ths.Count):
                tp = cast(ths.Thread(i), "IThreadsParameters")
                dia = float(tp.Diameter or 0)          # read once (perf 3aa04ad)
                if dia:
                    d0 = round(dia, 3)
                    model.setdefault(d0, []).append(clean(tp.Designation) or f"M{dia:g}")
                    pitches.setdefault(d0, set()).add(round(float(tp.Pitch), 3))
        except pythoncom.com_error:
            return
        shown = [dm for row in rep["views"] for dm in row.get("dimensions", [])
                 if (dm["kind"] == "diameter" and (dm.get("prefix") or "").strip().upper() in ("M", "М"))
                 or (dm["kind"] in ("diameter", "linear") and dm.get("thread_sign"))]
        on_drawing = {round(float(dm["value"]), 3) for dm in shown}
        # plan 09 П.4 / gap А11: «M42» on the drawing of an M42×2 thread was taken as matching — only the diameter
        # was compared. No pitch on the dimension = the coarse one (ГОСТ 2.311), from KOMPAS's thread table.
        coarse: dict[float, float | None] = {}
        db: Any = None                                 # thread.db located once per review (perf 3aa04ad)
        for dm in shown:
            d0 = round(float(dm["value"]), 3)
            if d0 not in pitches:
                continue
            m = re.match(r"\s*[xх×]\s*(\d+(?:[.,]\d+)?)", dm.get("suffix") or "")
            if m:
                p_dim: float | None = float(m[1].replace(",", "."))
            else:
                if d0 not in coarse:
                    try:
                        db = db or threads.find_db(kompas_major())
                        coarse[d0] = threads.resolve(f"M{d0:g}", None, db)["p"]
                    except Exception:  # noqa: BLE001  (no coarse pitch for this diameter: nothing to compare)
                        coarse[d0] = None
                p_dim = coarse[d0]
            if p_dim is not None and round(p_dim, 3) not in pitches[d0]:
                text = f"M{d0:g}{dm.get('suffix') or ''}".replace(".", ",")
                add("error", "THREAD_DIM_PITCH", f"the thread dimension {text} on the drawing means the pitch "
                    f"{p_dim:g} mm, the model's thread is {', '.join(sorted(set(model[d0])))} — the pitch differs",
                    value=d0, pitch_on_drawing=p_dim, model=sorted(set(model[d0])))
        for d, names in sorted(model.items()):
            if d not in on_drawing:
                add("warning", "THREAD_NOT_DIMENSIONED", f"the model's thread {names[0]} (×{len(names)}) has no "
                    "thread dimension on the drawing (drw_add_dimension kind=thread)", thread=names[0])
        for d in sorted(on_drawing - set(model)):
            add("warning", "THREAD_DIM_VS_MODEL", f"a thread dimension M{d:g} on the drawing matches no threaded "
                "hole of the model", value=d)

    def _spec_findings(self, d: Any) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []

        def add(sev: str, code: str, msg: str, **kw: Any) -> None:
            out.append({"severity": sev, "code": code, "message": msg, **kw})
        rows, source = self._spec_rows(d)
        from ..review import spec_findings
        out.extend(spec_findings(rows))
        for r in rows:
            if r.get("section") in ("Детали", "Сборочные единицы") and not r.get("designation"):
                add("warning", "SPEC_NO_DESIGNATION", f"row «{r.get('name', '?')}» has no designation")
        # the attached assembly: IAttachedDocument.Name reads "" after spec_create (live), so the open assembly is
        # found by the designation in the specification's title block
        st = cast(d, "IKompasDocument").LayoutSheets.Item(0).Stamp
        mark = field_text(clean(st.Text(2).Str)).strip() if st.IsCellPresent(2) else ""
        mark = mark.removesuffix("СП").strip() if mark.endswith("СП") else mark
        if not mark:
            add("info", "SPEC_NO_DESIGNATION_IN_STAMP", "the title block has no designation: the assembly cannot be "
                "found to compare the rows with")
            return out
        cands = [kd for kd in self._iter_docs() if kd.DocumentType == ksDocumentAssembly
                 and clean(cast(cast(kd, "IKompasDocument3D").TopPart, "IPart7").Marking).strip() == mark]
        if len(cands) != 1:
            add("info", "ASSEMBLY_NOT_OPEN" if not cands else "ASSEMBLY_AMBIGUOUS",
                f"open the assembly {mark} (exactly one) to compare the rows with its components")
            return out
        a = cands[0]
        bom = self.asm_bom(self._public(a)["doc"])["items"]

        def by_key(rows: list[dict[str, Any]]) -> dict[tuple[str, str], float]:
            spec: dict[tuple[str, str], float] = {}
            for r in rows:
                # protocols 49, 59 (lesson 25): rows of «Прочие изделия» (a motor, bearings) were left out — three
                # false SPEC_ROW_MISSING about rows on the sheet
                if r.get("section") in ("Детали", "Сборочные единицы", "Стандартные изделия", "Прочие изделия"):
                    k = (r.get("designation", ""), r.get("name", ""))
                    spec[k] = spec.get(k, 0) + (r.get("quantity") or 0)
            return spec
        spec = by_key(rows)
        model = {}
        from ..review import is_refdes
        for it in bom:
            # pass 67 F-C8: a component with a scheme designator («XS1») is one «Прочие изделия» row by its name
            k = ("" if is_refdes(it["designation"]) else it["designation"], it["name"])
            model[k] = model.get(k, 0) + it["quantity"]
        if source == "xlsx" and any(k not in spec or abs(spec[k] - q) > 1e-9 for k, q in model.items()):
            # plan 09 П.9 / gap Ж5: right after spec_edit KOMPAS's xlsx export of the unsaved specification left
            # out the rows from the model — three false SPEC_ROW_MISSING about rows on the sheet. Read them again.
            spec = by_key(self._spec_rows_com(d))
        for k, q in model.items():
            if k not in spec:
                add("error", "SPEC_ROW_MISSING", f"«{k[1]}» {k[0]} is in the assembly ({q} pcs) but not in the "
                    "specification (re-attach/rebuild it)", designation=k[0], name=k[1])
            elif abs(spec[k] - q) > 1e-9:
                add("error", "SPEC_QUANTITY", f"«{k[1]}» {k[0]}: specification {spec[k]:g}, assembly {q:g}",
                    designation=k[0], name=k[1])
        for k in spec:
            if k not in model:
                add("warning", "SPEC_ROW_EXTRA", f"«{k[1]}» {k[0]} is in the specification but not in the assembly",
                    designation=k[0], name=k[1])
        if a.Changed:
            add("warning", "ASSEMBLY_UNSAVED", "the assembly has unsaved changes: the specification follows the file")
        return out
