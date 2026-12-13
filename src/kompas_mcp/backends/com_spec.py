"""Specifications (.spw): rows read from KOMPAS, creation from an assembly, free rows and a part's section."""

from __future__ import annotations

import os
import re
import shutil
from typing import Any

from ..ecad.refdes import group_runs, sort_refdes
from ..errors import Code, KompasMcpError
from ..specification import SPC_SECTIONS, parse_spec_xlsx, positions_out_of_order
from ..stamp_text import field_text
from .com_base import (
    INSTALL,
    as_list,
    cast,
    clean,
    ksDocumentAssembly,
    ksDocumentPart,
    ksDocumentSpecification,
    pythoncom,
    try_cast,
)
from .com_export import _staging

SPEC_SECTION_OF = {"detail": 20, "standard": 25, "other": 30}
SPC_COLUMNS = {1: "format", 2: "zone", 3: "position", 4: "designation", 5: "name", 6: "quantity", 7: "note"}


ERI_SECTION = "Прочие изделия"


POSITIONS_AT_SAVE = ("KOMPAS counts the position numbers (with the reserve rows between sections) when the "
                     "specification is saved: the positions read before doc_save are provisional (a row read 2 "
                     "showed 4) — doc_save, then read them with inspect_model")


def designators_only(note: str) -> bool:
    """A note made of designators and their runs only: «VD1…VD13, X1, X2» (the server's board rows)."""
    parts = [p.strip() for p in note.replace("…", ",").replace("-", ",").split(",")]
    return bool(note.strip()) and all(re.fullmatch(r"[A-ZА-ЯЁ]{1,3}\d+\*?", p) for p in parts if p)


class SpecOps:
    """Mixin for ComBackend: specification documents."""

    # ---------------------------------------------------------------- specification (s20)
    def _spec_rows(self, d: Any) -> tuple[list[dict[str, Any]], str]:
        """Rows as KOMPAS shows them. Fast path: KOMPAS's own xlsx export (already merged, a few COM calls) parsed
        locally — G18 (205 instances): the COM walk took 6.3 of 8.1 s of spec_create. Falls back to the walk.
        Returns (rows, source) with source "xlsx" or "com" so a slow fallback is visible (perf 79a4d0b)."""
        descr = cast(d, "ISpecificationDocument").SpecificationDescriptions.Active
        if descr is None:
            return [], "none"
        stage = _staging()
        try:
            from ..xlsx_lite import read_xlsx
            descr = cast(descr, "ISpecificationDescription")
            ep = descr.ExportParameters
            ep.Format = 0                                      # ksSpecificationExportXLSX
            f = stage / "spec.xlsx"
            if descr.Export(str(f), ep) and f.is_file():
                rows = parse_spec_xlsx(read_xlsx(f, all_sheets=True))   # perf 8405599: every sheet
                if rows is not None:
                    return rows, "xlsx"
        except Exception:  # noqa: BLE001
            pass
        finally:
            shutil.rmtree(stage, ignore_errors=True)
        return self._spec_rows_com(d), "com"

    def _spec_rows_com(self, d: Any, descr: Any = None) -> list[dict[str, Any]]:
        """Rows of the active specification description (or of `descr`: a DRAWING's own specification is not a .spw
        document, so it is passed in). KOMPAS keeps one base object per component INSTANCE; the sheet merges equal
        ones, and so do we (same section + position + designation + name, quantities summed)."""
        if descr is None:
            descr = cast(d, "ISpecificationDocument").SpecificationDescriptions.Active
        if descr is None:
            return []
        descr = cast(descr, "ISpecificationDescription")
        objs = descr.BaseObjects
        rows: dict[tuple, dict[str, Any]] = {}
        # plan 11 G-8: the «Формат» column (type 1) is read too — KOMPAS fills it from the part's DRAWING, so a
        # model row usually has none; whatever it has is shown instead of pretending the column is empty
        want = {"format", "position", "designation", "name", "quantity", "note"}
        layout: tuple[int, list[tuple[int, str]], int | None] | None = None  # (count, [(index, key)], designation)
        for i in range(objs.Count):
            o = cast(objs.Item(i), "ISpecificationBaseObject")
            section = o.Section
            cols = o.Columns
            n = cols.Count
            got: dict[int, Any] = {}                      # column objects fetched in this pass (perf 74e0f68)

            def col(j: int, got: dict[int, Any] = got, cols: Any = cols) -> Any:
                if j not in got:
                    got[j] = cast(cols.Item(j), "ISpecificationColumn")
                return got[j]
            if layout is not None and layout[0] == n and layout[2] is not None and col(layout[2]).ColumnType != 4:
                layout = None                             # another column order (custom style/section): remap
            if layout is None or layout[0] != n:          # the style's column order is fixed: map it once
                idx = []
                for j in range(n):
                    key = SPC_COLUMNS.get(col(j).ColumnType)
                    if key in want and key not in {k for _, k in idx}:
                        idx.append((j, key))
                layout = (n, idx, next((j for j, k in idx if k == "designation"), None))
            cells = {key: clean(col(j).Text.Str) for j, key in layout[1]}
            k = (section, cells.get("position", ""), cells.get("designation", ""), cells.get("name", ""))
            try:
                qty = float(cells.get("quantity") or 0)
            except ValueError:
                qty = 0.0
            row = rows.get(k)
            if row is None:
                row = rows[k] = {"section": SPC_SECTIONS.get(section, str(section)),
                                 **{c: v for c, v in cells.items() if v and c != "quantity"}, "quantity": 0}
                row["_order"] = (section, int(cells["position"]) if cells.get("position", "").isdigit()
                                 else 10**6, cells.get("designation", ""))
            row["quantity"] += int(qty) if qty.is_integer() else qty
        out = sorted(rows.values(), key=lambda r: r["_order"])
        for r in out:
            del r["_order"]
        return out

    def part_spec_section(self, doc: str, section: str) -> dict[str, Any]:
        """Put a PART into a specification section through its own specification object (s21): a ready fastener
        file becomes a «Стандартное изделие». IPart7.Standard is read-only (assignments are ignored, s21). The
        object's name/designation columns are synchronised with the part's properties. Not in Undo."""
        if section not in SPEC_SECTION_OF:
            raise KompasMcpError(Code.VALIDATION, "spec_section: " + " | ".join(SPEC_SECTION_OF))
        self._guard_modal()
        d, _ = self._resolve(doc)
        self._guard_user_busy(d)
        kd = cast(d, "IKompasDocument")
        if kd.DocumentType != ksDocumentPart:
            raise KompasMcpError(Code.VALIDATION, "spec_section applies to parts (.m3d)")
        if kd.ReadOnly:
            raise KompasMcpError(Code.VALIDATION, "the document is open read-only")
        _, part = self._top_part(d)
        sds = cast(d, "IKompasDocument3D").SpecificationDescriptions
        descr = sds.Active
        if descr is None:
            sys_dir = INSTALL.bin_dir.parent / "Sys"
            lyt = next((sys_dir / n for n in ("GRAPHIC_2023.LYT", "GRAPHIC.LYT") if (sys_dir / n).is_file()), None)
            if lyt is None:
                raise KompasMcpError(Code.KOMPAS_ERROR, "no specification style library (Sys\\GRAPHIC*.LYT)")
            descr = sds.Add(str(lyt), 1, "")
            if descr is None:
                raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS could not add a specification description",
                                     details=self._kerr())
        objs = cast(descr, "ISpecificationDescription").BaseObjects
        num = SPEC_SECTION_OF[section]
        names = {v: k for k, v in SPEC_SECTION_OF.items()}
        if objs.Count:
            o = cast(objs.Item(0), "ISpecificationBaseObject")
            before = names.get(o.Section, SPC_SECTIONS.get(o.Section, str(o.Section)))
            if o.Section != num:
                o.SetSection(num)
        else:
            before = None                                  # KOMPAS default: a part goes to «Детали»
            o = objs.Add(num, 1)
            if o is None:
                raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS could not add a specification object",
                                     details=self._kerr())
            o = cast(o, "ISpecificationBaseObject")
        cols = o.Columns
        for ctype, val in ((4, clean(part.Marking)), (5, clean(part.Name))):
            col = cols.Column(ctype, 1, 0)
            if col is not None:
                cast(col, "ISpecificationColumn").Text.Str = val
        try:
            o.SyncronizeWithProperties = True
        except pythoncom.com_error:
            pass
        if not o.Update() or o.Section != num:
            raise KompasMcpError(Code.VERIFY_FAILED, f"the specification object is not in section {num}",
                                 details={"section": o.Section})
        return {"backend": "com", "doc": doc, "spec_section": {"before": before, "after": section},
                "spec_name": clean(part.Name), "undo_supported": False,
                "note": "save the part; assemblies/specifications pick the section up from the file"}

    def spec_create(self, assembly: str, path: str) -> dict[str, Any]:
        """New specification (.spw) with the SAVED assembly attached: KOMPAS fills the sections (ГОСТ Р 2.106-2019) from
        the components' designations/names and the title block from the assembly (s20). Saved to `path`."""
        self._guard_modal()
        a, _ = self._resolve(assembly)
        ka = cast(a, "IKompasDocument")
        if ka.DocumentType != ksDocumentAssembly:
            raise KompasMcpError(Code.VALIDATION, "spec_create needs an assembly (.a3d)")
        asm_path = ka.PathName
        if not asm_path:
            raise KompasMcpError(Code.VALIDATION, "the assembly has never been saved", hint="doc_save it first")
        warnings = []
        asm_was_changed = bool(ka.Changed)
        if ka.Changed:
            warnings.append("the assembly has UNSAVED changes: the specification follows the saved file")
        em = try_cast(self._top_part(a)[1], "IEmbodimentsManager")
        if em is not None and em.EmbodimentCount > 1:      # plan 09 П.30 / gap И5: a group one was made as a simple one
            warnings.append(f"the assembly has {em.EmbodimentCount} embodiments: this is a SIMPLE specification of "
                            "the current one; a group specification (all embodiments in columns) is not made by the "
                            "server")
        self._old_attached = []
        kept, closed_old = self._spec_rows_to_keep(path)
        old_attached = list(self._old_attached)
        created = self.doc_create("specification")
        h = created["document"]["doc"]
        warnings += created.get("warnings", [])
        sd, _ = self._resolve(h)
        try:
            # protocol 44 / false success: documents attached BEFORE the first save are not kept in the file (the
            # reopened specification had none; the ones attached to an already saved file are): save, then attach
            h = self.doc_save(h, path)["document"]["doc"]
            sd, _ = self._resolve(h)
            sdoc = cast(sd, "ISpecificationDocument")
            if sdoc.AttachedDocuments.AddDocument(asm_path, True, True, "") is None:
                raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS could not attach the assembly",
                                     details=self._kerr())
            reattached: list[str] = []
            for f in old_attached:                 # the old file's other attached documents come along
                if os.path.normcase(f) != os.path.normcase(asm_path) and os.path.isfile(f):
                    if sdoc.AttachedDocuments.AddDocument(f, True, True, "") is not None:
                        reattached.append(f)
            if reattached:
                warnings.append(f"{len(reattached)} document(s) attached to the replaced specification were attached "
                                "again: " + ", ".join(os.path.basename(f) for f in reattached))
            try:
                sdoc.RebuildDocument()
            except pythoncom.com_error:
                pass
            cast(sd, "IKompasDocument1").SetChanged(True)      # attaching alone does not mark the file as changed
            saved = self.doc_save(h)
            h = saved["document"]["doc"]
            if not asm_was_changed and ka.Changed:       # the link made after the first save flags the assembly changed
                cast(ka, "IKompasDocument1").SetChanged(False)
            # protocol 63 (lesson 30, B43 → B47): the position numbers live in the assembly's specification objects;
            # its drawings read the SAVED assembly — drw_rebuild changed the leaders' numbers without a word

            eri = self._board_eri_rows(a)
            if kept or eri:
                # plan 09 П.30 / gap И2: the rows added by spec_edit used to vanish with the old file
                again = [{k: v for k, v in r.items() if k in ("section", "name", *self.SPEC_FIELDS)}
                         for r in kept if r.get("name")]
                # a «Прочие изделия» row of designators only is one this server wrote for the board's components:
                # the new board's rows replace it (a component that left the board does not come back)
                again = eri + [r for r in again if not (eri and r.get("section") == ERI_SECTION
                                                        and designators_only(str(r.get("note", ""))))]
                # lesson 33 re-pass: a row the model gives now (a component with spec_section=other) was put back too —
                # «мотор» and «6411» twice. What the new specification already has is not added again.
                try:
                    have = {(r.get("section"), " ".join(str(r.get("name", "")).split()))
                            for r in self._spec_rows(self._resolve(h)[0])[0]}
                    again = [r for r in again if (r.get("section"), " ".join(str(r["name"]).split())) not in have]
                except (pythoncom.com_error, KompasMcpError):
                    pass
                try:
                    if again:
                        self.spec_edit(h, add=again)
                    saved = self.doc_save(h, path)
                except KompasMcpError as e:       # perf d41dc8b P2: the old file is gone, the rows must not be
                    raise KompasMcpError(e.code, e.message, e.hint or "add these rows again with spec_edit",
                                         {**e.details, "rows_to_add_again": again}, e.changed) from None
        except Exception:
            try:
                self._close_tracked(sd)
            except (pythoncom.com_error, KompasMcpError):
                pass
            raise
        h = saved["document"]["doc"]
        d, _ = self._resolve(h)
        kd = cast(d, "IKompasDocument")
        rows, rows_source = self._spec_rows(d)
        if positions_out_of_order(rows):
            # protocols 49, 50 (lessons 25, 30): the numbers right after the creation were not those after the next
            # change + save (13 = M8 bolt, 14 = M12, then 13 = M12, 14 = M8): leaders put by them got other parts. One
            # more rebuild and save, and the rows read again; what is still out of order is said
            try:
                cast(d, "ISpecificationDocument").RebuildDocument()
            except pythoncom.com_error:
                pass
            cast(d, "IKompasDocument1").SetChanged(True)
            saved = self.doc_save(h)
            h = saved["document"]["doc"]
            d, _ = self._resolve(h)
            kd = cast(d, "IKompasDocument")
            rows, rows_source = self._spec_rows(d)
            late = positions_out_of_order(rows)
            if late:
                warnings.append(
                    f"the position numbers are not in the order of the rows ({'; '.join(late[:4])}): KOMPAS renumbers "
                    "a specification at its next change, so these numbers are provisional — change or save the "
                    "specification once more and read it again (inspect_model) before putting position leaders by them")
        st = kd.LayoutSheets.Item(0).Stamp
        stamp = {k: field_text(clean(st.Text(cid).Str)) for k, cid in (("name", 1), ("designation", 2))
                 if st.IsCellPresent(cid)}
        if not rows:
            warnings.append("the specification is empty: the components have no specification objects")
        free = ("Стандартные изделия", "Прочие изделия", "Материалы")
        warnings += [f"row «{r.get('name', '?')}» has no designation" for r in rows
                     if not r.get("designation") and r["section"] not in free]
        res = {"backend": "com", "document": saved["document"], "saved_to": saved["saved_to"],
               "assembly": asm_path, "rows": rows, "rows_source": rows_source, "stamp": stamp,
               "sheets": kd.LayoutSheets.Count,
               "note": "xlsx/ods/pdf: export(formats=['xlsx'], ['ods'] or ['pdf']); "
                       "other title-block cells: drw_set_stamp; the position numbers are kept in the assembly too — "
                       "doc_save it, then drw_rebuild its drawings: they take the numbers from the saved file"}
        if closed_old:
            warnings.append("the old specification was open in KOMPAS (no unsaved changes): its window was closed "
                            "to replace the file")
        if eri:
            res["board_items"] = {"section": ERI_SECTION, "rows": len(eri),
                                  "components": sum(int(r["quantity"]) for r in eri),
                                  "note": "the components with designators (ЭРИ, connectors): one row per name, "
                                          "designators in «Примечание» (they are left out of «Детали», pass 66 "
                                          "F-A6)"}
        if kept:
            res["kept_free_rows"] = len(kept)
            warnings.append(f"{len(kept)} free row(s) of the replaced specification (Документация, Прочие изделия, "
                            "Материалы, Комплекты) were put back; delete the unwanted with spec_edit")
        if warnings:
            res["warnings"] = warnings
        return res

    def _board_eri_rows(self, a: Any) -> list[dict[str, Any]]:
        """Rows of «Прочие изделия» for the components of a printed board unit (asm_add_component(IDF): a designator,
        a FOOTPRINT, no specification objects of their own, s265): one row per name, the designators in the note."""
        fp = self._footprint(cast(self.app(), "IPropertyMng"), cast(a, "IKompasDocument"), False)
        if fp is None:
            return []
        by_name: dict[str, list[str]] = {}
        parts = self._top_part(a)[1].Parts
        for i in range(int(parts.Count)):
            p7 = cast(parts.Item(i), "IPart7")
            ref = clean(p7.Marking)
            if not ref or bool(p7.CreateSpcObjects):
                continue
            if not cast(p7, "IPropertyKeeper").GetPropertyValue(fp, None, True, True)[1]:
                continue
            by_name.setdefault(clean(p7.Name) or ref, []).append(ref)
        rows = []
        for name, refs in by_name.items():
            refs = sort_refdes(refs)
            rows.append({"section": ERI_SECTION, "name": name, "quantity": len(refs),
                         "note": ", ".join(group_runs(refs, sep="…")), "_first": refs[0]})
        order = sort_refdes([r["_first"] for r in rows])
        rows.sort(key=lambda r: order.index(r["_first"]))
        for r in rows:
            del r["_first"]
        return rows

    def _spec_rows_to_keep(self, path: str) -> tuple[list[dict[str, Any]], bool]:
        """Free rows of the specification file about to be replaced (spec_create(overwrite=true)) and whether the
        user's open window of it was closed. The file is read from KOMPAS when open, else opened read-only for the
        moment. One open with unsaved changes is refused BEFORE anything is closed (perf d41dc8b P1: a `finally`
        closed it without saving). Nothing to keep when there is no such file."""
        if not os.path.isfile(path):
            return [], False
        d = self._find_open(path)
        opened = None
        if d is None:
            opened = self.doc_open(path, read_only=True)["document"]["doc"]
            d = self._resolve(opened)[0]
        kd = cast(d, "IKompasDocument")
        if kd.DocumentType != ksDocumentSpecification:
            if opened is not None:
                self._close_tracked(d)
            return [], False
        if opened is None and kd.Changed:
            raise KompasMcpError(Code.VALIDATION, "the specification to replace is open with unsaved changes",
                                 hint="save or close it (doc_save / doc_close) and call spec_create again",
                                 changed="no")
        try:
            descr = cast(d, "ISpecificationDocument").SpecificationDescriptions.Active
            rows = self._free_rows(cast(descr, "ISpecificationDescription"))[0] if descr is not None else []
            try:        # live recheck ПС2 (07, 08): the documents attached to the old file (drawings, parts) were lost
                # s144: IAttachedDocuments.Item(i) returns the LAST attached document for every i (an attached assembly
                # reads as {} or as a duplicate): only what reads back is carried over, once each
                self._old_attached = list(dict.fromkeys(a["file"] for a in self._attached(d) if a.get("file")))
            except (pythoncom.com_error, AttributeError):
                self._old_attached = []
        finally:
            if opened is not None:
                self._close_tracked(d)      # opened here, read-only: nothing to lose
        if opened is None:
            self._close_tracked(d)          # the user's, unchanged: the file is replaced next and must not stay open
        return rows, opened is None

    # ---------------------------------------------------------------- specification rows (s33)
    FREE_SECTIONS = {5: "Документация", 30: "Прочие изделия", 35: "Материалы", 40: "Комплекты"}
    # plan 09 П.30 / gap И8: in a specification with NO attached document nothing comes from a model, so the sections
    # a model fills are manual too (s109: a row of a model and a row added by hand carry the same properties)
    MANUAL_SECTIONS = {15: "Сборочные единицы", 20: "Детали", 25: "Стандартные изделия"}

    def _attached(self, d: Any) -> list[dict[str, str]]:
        """Documents attached to the specification (IAttachedDocuments): the models its rows come from."""
        att = cast(d, "ISpecificationDocument").AttachedDocuments
        out = []
        for i in range(att.Count):
            a = cast(att.Item(i), "IAttachedDocument")
            out.append({k: clean(v) for k, v in (("marking", a.Marking), ("file", a.Name)) if clean(v)})
        return out

    def _spec_sections(self, d: Any) -> dict[int, str]:
        n = cast(d, "ISpecificationDocument").AttachedDocuments.Count
        return {**self.FREE_SECTIONS, **({} if n else self.MANUAL_SECTIONS)}

    SPEC_FIELDS = {"designation": 4, "name": 5, "quantity": 6, "note": 7, "format": 1, "zone": 2}

    def _spec_descr(self, doc: str) -> tuple[Any, Any]:
        d, _ = self._resolve(doc)
        if cast(d, "IKompasDocument").DocumentType != ksDocumentSpecification:
            raise KompasMcpError(Code.VALIDATION, "not a specification (.spw)")
        descr = cast(d, "ISpecificationDocument").SpecificationDescriptions.Active
        if descr is None:
            raise KompasMcpError(Code.KOMPAS_ERROR, "the specification has no active description")
        return d, cast(descr, "ISpecificationDescription")

    def _drawing_descr(self, d: Any) -> tuple[Any, bool]:
        """The drawing's own specification description (ISpecificationDescription), made on first use with the
        library of the sheet's layout (GRAPHIC_2023.LYT); (descr, made_now). On an assembly drawing KOMPAS fills it
        with the objects of the components in the associative views, positions included (s194)."""
        sds = cast(d, "IKompasDocument2D").SpecificationDescriptions
        descr = sds.Active if sds.Count else None
        if descr is not None:
            return cast(descr, "ISpecificationDescription"), False
        lyt = clean(cast(d, "IKompasDocument").LayoutSheets.Item(0).LayoutLibraryFileName or "")
        if not lyt or not os.path.isfile(lyt):
            lyt = os.path.join(self._kompas_dir(), "Sys", "GRAPHIC_2023.LYT")
        descr = sds.Add(lyt, 1, "")
        if descr is None:
            raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS did not make the drawing's specification",
                                 details=self._kerr())
        return cast(descr, "ISpecificationDescription"), True

    def _link_positions(self, d: Any, leaders: list[tuple[str, Any]]
                        ) -> tuple[list[bool], str | None, list[dict[str, str]]]:
        """r3-blockers 9, 10 (s194, s194b): each position leader goes into the specification object of the drawing
        that has its number (IncludeGeometry). KOMPAS then holds the number as a field of the object
        («^(#1~2)key=…;prop=position…~», as in ASCON's samples): when the specification orders the rows anew and the
        drawing is rebuilt, the leaders follow. A leader whose number no object has stays plain text. A description
        made here and left with no link is deleted again. Returns (linked per leader, why none could be linked)."""
        try:
            descr, made = self._drawing_descr(d)
        except (KompasMcpError, pythoncom.com_error) as e:
            return [False] * len(leaders), f"the drawing has no specification to link to ({e})", []
        by_pos: dict[str, Any] = {}
        want = {label for label, _ in leaders}
        bo = descr.BaseObjects
        for i in range(int(bo.Count)):
            if want <= by_pos.keys():        # perf 51b33d3 P3: G18 has 205 objects, ≈ 5 COM each
                break
            try:
                o = cast(bo.Item(i), "ISpecificationBaseObject")
                p = clean(cast(o.Columns.Column(3, 1, 0), "ISpecificationColumn").Text.Str).strip()
            except pythoncom.com_error:
                continue
            if p and p not in by_pos:
                by_pos[p] = o
        linked = []
        for label, ld in leaders:
            o = by_pos.get(label)
            ok = False
            if o is not None:
                try:
                    ok = bool(o.IncludeGeometry((ld,), False)) and bool(o.Update())
                except pythoncom.com_error:
                    ok = False
            linked.append(ok)
        if made and not any(linked):
            try:
                descr.Delete()
            except pythoncom.com_error:
                pass
        # protocol 54 (A54 / A55 / A58): «make the specification first» was said while the assembly's components
        # already carried positions from an earlier specification — the numbers the objects have are named
        have = sorted(by_pos, key=lambda p: (len(p), p))
        tail = " — a leader is linked to the component whose position is its number"
        if all(linked):
            why = None
        elif have:
            why = f"the components in the drawing's specification carry positions {have}" + tail
        else:
            why = "the components carry no positions yet: spec_create on the saved assembly gives them" + tail
        rows = []          # the linked objects' own designation and name: what the arrow should point at
        for label, ok in zip((lb for lb, _ in leaders), linked, strict=True):
            if ok and label in by_pos:
                try:
                    cols = by_pos[label].Columns
                    rows.append({"position": label,
                                 **{k: clean(cast(cols.Column(ct, 1, 0), "ISpecificationColumn").Text.Str)
                                    for k, ct in (("designation", 4), ("name", 5))}})
                except pythoncom.com_error:
                    pass
        return linked, why, rows

    def _spec_in_drawing(self, doc: str, d: Any, add: Any, edit: Any, delete: Any, reserve: Any,
                         attach: list[str] | None, link: list[dict[str, Any]] | None = None,
                         on_sheet: bool | None = None) -> dict[str, Any]:
        """The specification of a DRAWING (recipes 13, 14 of tutorials/22; lessons 10–13): a «Детали» object (a .m3d)
        or «Сборочные единицы» object (an .a3d) with its file attached; the rows read back. The description is made
        on the first call. Free rows, edit and delete stay with specification documents; the RESERVE rows are taken
        here too (pass 80): KOMPAS counts the blank rows between sections in the position numbers, so the sample's
        bolt stood at 8 instead of 6 — reserve={"Детали": 0} is the cure."""
        if add or edit or delete or reserve:
            # pass 80 (lesson 12): KOMPAS takes a drawing table's reserve rows but does NOT recount its position
            # numbers (live: 2 blank rows, the standard product stayed at position 3 after save and reopen), so a
            # reserve here would look done and change nothing — the cure for the sample's bolt 8 → 6 is the .spw of
            # the same data (spec_edit on a specification document), which does recount on save
            raise KompasMcpError(Code.VALIDATION, "a drawing's own specification takes attach only (files .m3d → "
                                 "«Детали», .a3d → «Сборочные единицы»); the reserve rows change the position numbers "
                                 "of a specification document (.spw) only", hint="free rows: a specification document "
                                 "(doc_create(kind='specification'))")
        if not (attach or link or on_sheet is not None):
            raise KompasMcpError(Code.VALIDATION, "give attach (.m3d / .a3d files), link or on_sheet")
        self._guard_modal()
        attach = attach or []
        for p in attach:
            if not os.path.isfile(p) or not p.lower().endswith((".m3d", ".a3d", ".cdw")):
                raise KompasMcpError(Code.VALIDATION, f"attach: an existing .m3d, .a3d or .cdw file, not {p}")
        skipped: list[str] = []
        linked_now: list[dict[str, Any]] = []
        with self._undo_2d(d):
            descr, _ = self._drawing_descr(d)
            bo = descr.BaseObjects
            have: set[str] = set()                    # lesson 33 re-pass: the same file twice made the row twice
            for i in range(bo.Count):
                try:
                    ad = cast(bo.Item(i), "ISpecificationBaseObject").AttachedDocuments
                    have |= {os.path.normcase(os.path.abspath(clean(cast(ad.Item(k), "IAttachedDocument").Name)))
                             for k in range(ad.Count)}
                except pythoncom.com_error:
                    pass
            for p in attach:
                if os.path.normcase(os.path.abspath(p)) in have:
                    skipped.append(os.path.basename(p))
                    continue
                have.add(os.path.normcase(os.path.abspath(p)))
                code = 15 if p.lower().endswith(".a3d") else 20
                o = cast(bo.Add(code, 1), "ISpecificationBaseObject")
                if o.AttachedDocuments.AddDocument(p, True, True, "") is None or not o.Update():
                    raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS did not attach {os.path.basename(p)}",
                                         details=self._kerr())
            if on_sheet is not None:
                # r3 cause 3 (lessons 12 Г, 22/5 steps 77-78, s219): «Спецификация на листе» - the table is drawn on
                # the sheet by the layout's frame, positions are counted
                descr.ShowOnSheet = bool(on_sheet)
                descr.Update()
                if on_sheet and int(bo.Count):
                    self._count_positions(bo)
                if bool(descr.ShowOnSheet) != bool(on_sheet):
                    raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS did not change the table on the sheet",
                                         details=self._kerr())
            if link:
                linked_now = self._link_geometry(d, bo, link)
        rows = []
        for i in range(bo.Count):
            o = cast(bo.Item(i), "ISpecificationBaseObject")
            row: dict[str, Any] = {}
            # pass 76 / lesson 12: the «Формат» column of a row (KOMPAS fills it for an attached DRAWING from that
            # drawing's sheet, e.g. «A3») was not read, so a spec on a sheet seemed to have no formats at all
            for key, ct in (("position", 3), ("designation", 4), ("name", 5), ("quantity", 6), ("format", 1)):
                try:
                    t = clean(cast(o.Columns.Column(ct, 1, 0), "ISpecificationColumn").Text.Str)
                except pythoncom.com_error:
                    continue
                if t or key != "position":
                    row[key] = t
            # «Показать состав объекта»: the drawn objects included into it (their refs)
            try:
                geo = tuple(o.Geometry or ())
                comp = [int(cast(g, "IDrawingObject").Reference) for g in geo[:40]]
            except pythoncom.com_error:
                geo, comp = (), []
            if comp:
                row["composition"] = comp
                if len(geo) > len(comp):
                    row["composition_total"] = len(geo)
            rows.append(row)
        res: dict[str, Any] = {"backend": "com", "doc": doc, "rows": rows,
                               "note": "the drawing's own specification (subordinate mode); save the drawing "
                                       "(doc_save)"}
        warn: list[str] = []
        if on_sheet:
            # pass 64 (group B, B53): the table lay over the technical requirements and a view with no word
            warn.append("the table stands where KOMPAS puts it (above the title block, on the right) and moves no "
                        "view or text: look at view_capture, and keep that field free")
        if len(attach) > 1:
            # pass 64 (group B, B54): positions follow the order the objects were made in, the table is sorted by
            # designation — attached 043, 042, 041 gave 1, 2, 3 against a table 3, 2, 1
            warn.append("positions are numbered in the order the files were attached, the table is sorted by "
                        "designation: attach in the order of the designations to have them agree")
        if warn:
            # perf f203355 P3: a standing warning stops being read — these are advice, so they go to the note
            res["note"] = f"{res['note']}; " + "; ".join(warn)
        if on_sheet is not None:
            res["on_sheet"] = bool(on_sheet)
        if linked_now:
            res["linked"] = linked_now
        if skipped:
            res.setdefault("warnings", []).append(f"already attached, not attached again: {', '.join(skipped)}")
        return res

    @staticmethod
    def _count_positions(bo: Any) -> None:
        """s221: the table on the sheet shows 1, 2, … but the objects' position cells read empty until KOMPAS counts
        the positions — which a NEW object does (Update, ShowOnSheet and RebuildDocument do not). A blank object is
        added and deleted at once; the numbers stay."""
        def blank() -> bool:
            for k in range(int(bo.Count)):
                try:
                    if not clean(cast(cast(bo.Item(k), "ISpecificationBaseObject").Columns.Column(3, 1, 0),
                                      "ISpecificationColumn").Text.Str).strip():
                        return True
                except pythoncom.com_error:
                    continue
            return False
        if not blank():
            return
        tmp = cast(bo.Add(20, 1), "ISpecificationBaseObject")
        try:
            tmp.Update()
        finally:
            tmp.Delete()

    @staticmethod
    def _spec_index(bo: Any) -> list[tuple[Any, tuple[str, str, str]]]:
        """[(object, (designation, position, name))] of a drawing's specification: the columns are read once per call
        (perf b963134 P3-2: once per item was 24 positions x 24 objects x 3 columns)."""
        out = []
        for i in range(int(bo.Count)):
            o = cast(bo.Item(i), "ISpecificationBaseObject")
            cells = []
            for ct in (4, 3, 5):
                try:
                    cells.append(clean(cast(o.Columns.Column(ct, 1, 0), "ISpecificationColumn").Text.Str).strip())
                except pythoncom.com_error:
                    cells.append("")
            out.append((o, (cells[0], cells[1], cells[2])))
        return out

    def _spec_object_of(self, bo: Any, key: str, index: list[tuple[Any, tuple[str, str, str]]] | None = None) -> Any:
        """The object of a drawing's specification named by its designation, its position number or its name."""
        key = str(key).strip()
        found = [o for o, cells in (index if index is not None else self._spec_index(bo)) if key in cells]
        if len(found) != 1:
            raise KompasMcpError(Code.NOT_FOUND if not found else Code.VALIDATION,
                                 f"{'no' if not found else 'several'} specification object «{key}» in the drawing",
                                 hint="object = the designation (or the position number, or the name) of a row of "
                                      "the drawing's specification; spec_edit(attach) makes them")
        return found[0]

    def _link_geometry(self, d: Any, bo: Any, link: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """r3 cause 3 (lesson 22/5, s219): the drawn objects `refs` (any view, the sheet too) are included into the
        object `object`: its composition now («Показать состав» = rows[].composition). clear=true first empties it."""
        pool: dict[int, Any] = {}
        want = {int(r) for it in link for r in (it.get("refs") or ()) if isinstance(r, (int, float))}
        coll = cast(cast(d, "IKompasDocument2D").ViewsAndLayersManager, "IViewsAndLayersManager").Views
        for k in range(int(coll.Count)):
            if not want or want <= pool.keys():
                break
            for o in as_list(cast(coll.View(k), "IDrawingContainer").Objects(0)):
                ref = int(cast(o, "IDrawingObject").Reference)
                if ref in want:
                    pool[ref] = o
        index = self._spec_index(bo)
        out = []
        for i, it in enumerate(link):
            bad = set(it) - {"object", "refs", "clear"}
            if bad or not it.get("object") or not (it.get("refs") or it.get("clear")):
                raise KompasMcpError(Code.VALIDATION, f"link[{i}]: {{object, refs, clear?}}"
                                     + (f" - unknown {sorted(bad)}" if bad else ""))
            refs = [int(r) for r in it.get("refs") or []]
            lost = [r for r in refs if r not in pool]
            if lost:
                raise KompasMcpError(Code.NOT_FOUND, f"link[{i}]: no drawn objects with ref {lost}",
                                     hint="refs come from drw_draw / inspect_model of the drawing", changed="no")
            o = self._spec_object_of(bo, it["object"], index)
            if it.get("clear"):
                o.ClearGeometry()
            if refs and not o.IncludeGeometry(tuple(pool[r] for r in refs), False):
                raise KompasMcpError(Code.KOMPAS_ERROR, f"link[{i}]: KOMPAS did not include the objects",
                                     details=self._kerr())
            if not o.Update():
                raise KompasMcpError(Code.KOMPAS_ERROR, f"link[{i}]: KOMPAS did not update the object",
                                     details=self._kerr())
            out.append({"object": str(it["object"]), "included": len(refs), "composition": len(o.Geometry or ())})
        return out

    def _kompas_dir(self) -> str:
        """The folder of the running KOMPAS (the one with the Sys folder in it)."""
        full = clean(self.app().FullName)
        return os.path.dirname(os.path.dirname(full)) if full.lower().endswith(".exe") else full

    def _spec_row(self, o: Any, sec: int) -> dict[str, Any]:
        cols = o.Columns
        row: dict[str, Any] = {"id": str(int(o.UniqueNumber)), "section": SPC_SECTIONS[sec]}
        for key, ct in (("position", 3), *self.SPEC_FIELDS.items()):
            try:
                c = cols.Column(ct, 1, 0)                          # None: the section has no such column
                if c is None:
                    continue
                t = clean(cast(c, "ISpecificationColumn").Text.Str)
            except pythoncom.com_error:
                continue
            if t:
                row[key] = t
        return row

    def _free_rows(self, descr: Any, sections: dict[int, str] | None = None
                   ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """Rows of the free sections with their ids (UniqueNumber) and their objects by id. Two COM calls for any
        other row (s33b: rows from the attached model and free rows carry the same properties — the section is
        what tells them apart)."""
        objs = descr.BaseObjects
        rows, index = [], {}
        for i in range(objs.Count):
            o = cast(objs.Item(i), "ISpecificationBaseObject")
            sec = o.Section
            if sec not in (sections or self.FREE_SECTIONS):
                continue
            row = self._spec_row(o, sec)
            rows.append(row)
            index[row["id"]] = o
        return rows, index

    def spec_read(self, doc: str) -> dict[str, Any]:
        d, descr = self._spec_descr(doc)
        rows, source = self._spec_rows(d)
        # always walk: KOMPAS's xlsx export leaves out free rows added through the API until the document is
        # reopened (live 0.6.0 run; Update() did not help), so the perf 441198c P3 shortcut is withdrawn
        free_rows = self._free_rows(descr, self._spec_sections(d))[0]
        seen = {(r.get("section"), r.get("designation", ""), r.get("name", "")) for r in rows}
        rows = rows + [{k: v for k, v in r.items() if k != "id"} for r in free_rows
                       if (r["section"], r.get("designation", ""), r.get("name", "")) not in seen]
        out: dict[str, Any] = {
            "backend": "com", "doc": doc, "type": "specification", "rows": rows, "rows_source": source,
            "free_rows": free_rows, "reserve_rows": self._spec_reserve(descr), "attached": self._attached(d),
            "note": "free_rows (Документация, Прочие изделия, Материалы, Комплекты; with no attached model also "
                    "Сборочные единицы, Детали, Стандартные изделия) are edited with spec_edit by id; "
                    "otherwise those rows come from the attached model"}
        # perf c8d2d7d P3: positions the user typed on free rows (out of order on purpose) are not a sign of the
        # renumbering the warning is about: only the rows that are not free rows are judged
        free_keys = {(r["section"], r.get("designation", ""), r.get("name", "")) for r in free_rows}
        late = positions_out_of_order([r for r in rows if (r.get("section"), r.get("designation", ""),
                                                           r.get("name", "")) not in free_keys])
        if late:           # protocols 49, 50: numbers of a specification KOMPAS has not renumbered yet
            out["warnings"] = [f"the position numbers are not in the order of the rows ({'; '.join(late[:4])}): KOMPAS "
                               "renumbers a specification at its next change, so these numbers are provisional — do "
                               "not put position leaders by them before the specification is changed and saved once"]
        if cast(d, "IKompasDocument").Changed and any(r.get("position") for r in rows):
            # pass 71 (lesson 12, B55-B57; s289): after spec_edit(add) the bolt read 2 (6), after doc_save 4 (8) -
            # KOMPAS counts the positions (reserve rows between sections) only when the document is saved
            out.setdefault("warnings", []).append(POSITIONS_AT_SAVE)
        return out

    def _spec_reserve(self, descr: Any, new: dict[str, int] | None = None, check_only: bool = False
                      ) -> dict[str, int]:
        """Blank reserve rows after each section (ISpecificationTuningSection.ReserveStringCount, s110; KOMPAS
        default 2): read, and set the given ones. Plan 09 П.30 / gap И4."""
        by_num = {v: k for k, v in SPC_SECTIONS.items()}
        if new:
            bad = sorted(set(new) - set(by_num))
            if bad or any(not isinstance(n, int) or isinstance(n, bool) or not 0 <= n <= 20 for n in new.values()):
                raise KompasMcpError(Code.VALIDATION, "reserve: {section name: 0..20 blank rows}",
                                     hint="sections: " + ", ".join(by_num))
        if check_only:
            return {}
        tun = cast(descr.SpecificationTuning, "ISpecificationTuning")
        secs = tun.Sections
        out: dict[str, int] = {}
        changed = False
        for i in range(secs.Count):
            sc = secs.Item(i)
            name = SPC_SECTIONS.get(int(sc.Number))
            if name is None:
                continue
            if new and name in new and sc.ReserveStringCount != new[name]:
                sc.ReserveStringCount = int(new[name])
                changed = True
            out[name] = int(sc.ReserveStringCount)
        if changed and not tun.Update():
            raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS did not take the reserve rows", details=self._kerr())
        if new:
            wrong = {k: out.get(k) for k, v in new.items() if out.get(k) != v}
            if wrong:
                raise KompasMcpError(Code.VERIFY_FAILED, f"reserve rows read back {wrong}")
        return out

    def spec_edit(self, doc: str, add: list[dict[str, Any]] | None = None, edit: list[dict[str, Any]] | None = None,
                  delete: list[str] | None = None, reserve: dict[str, int] | None = None,
                  attach: list[str] | None = None, link: list[dict[str, Any]] | None = None,
                  on_sheet: bool | None = None) -> dict[str, Any]:
        """Add / change / delete rows of the free sections (s33). KOMPAS keeps no Undo for specification objects:
        the result carries `before` for an explicit revert. One walk over the objects; afterwards only the touched
        rows are read back (perf 441198c P2)."""
        d0, _r0 = self._resolve(doc)
        if cast(d0, "IKompasDocument").DocumentType == 1:         # a DRAWING: the subordinate-mode specification
            return self._spec_in_drawing(doc, d0, add, edit, delete, reserve, attach, link, on_sheet)
        if link or on_sheet is not None:
            raise KompasMcpError(Code.VALIDATION, "link and on_sheet are for a drawing's own specification")
        d, descr = self._spec_descr(doc)
        self._guard_modal()
        if cast(d, "IKompasDocument").ReadOnly:
            raise KompasMcpError(Code.VALIDATION, "the document is open read-only")
        add, edit, delete = add or [], edit or [], [str(x) for x in (delete or [])]
        if not (add or edit or delete or reserve or attach):
            raise KompasMcpError(Code.VALIDATION, "nothing to do: give add, edit, delete, reserve or attach")
        if attach:      # perf 1e525d3 P2: the files are checked now, the documents are attached after all the input
            for p in attach:
                if not os.path.isfile(p):
                    raise KompasMcpError(Code.NOT_FOUND, f"no file {p}")
        if reserve:
            self._spec_reserve(descr, dict(reserve), check_only=True)
        secs = self._spec_sections(d)
        # the sections of the model's rows close once a document is attached: the input is judged by that state
        by_name = {v: k for k, v in secs.items() if not (attach and k in self.MANUAL_SECTIONS)}
        for r in add:
            if r.get("section") not in by_name:
                raise KompasMcpError(Code.VALIDATION, f"section must be one of {sorted(by_name)}",
                                     hint="rows of parts, assemblies and standard items come from the attached "
                                          "model; only a specification with no attached document takes them by hand")
            if not r.get("name"):
                raise KompasMcpError(Code.VALIDATION, "every added row needs a name")
        for r in (*add, *edit):
            bad = set(r) - set(self.SPEC_FIELDS) - {"section", "id"}
            if bad:
                raise KompasMcpError(Code.VALIDATION, f"unknown row fields {sorted(bad)}",
                                     hint="designation, name, quantity, note, format, zone")
        before, index = self._free_rows(descr, secs)
        missing = [x for x in [*(str(r.get("id")) for r in edit), *delete] if x not in index]
        if missing:
            raise KompasMcpError(Code.NOT_FOUND, f"no free specification rows {missing}",
                                 hint="ids come from inspect_model on the specification (free_rows)")
        sections = {r["id"]: next(k for k, v in secs.items() if v == r["section"]) for r in before}
        by_name = {v: k for k, v in secs.items()}
        attached_now = reserve_now = None
        if attach:       # plan 09 П.30 / gap И3: a document could not be attached to an existing specification
            att = cast(d, "ISpecificationDocument").AttachedDocuments
            have = {os.path.normcase(a["file"]) for a in self._attached(d) if a.get("file")}
            todo = [p for p in dict.fromkeys(attach) if os.path.normcase(p) not in have]
            # protocol 55 (lesson 7, A15 / A30): an attached model given again came back as an empty answer
            again = [os.path.basename(p) for p in dict.fromkeys(attach) if os.path.normcase(p) in have
                     and not str(p).lower().endswith(".cdw")]
            n0 = att.Count
            for p in todo:
                if att.AddDocument(p, True, True, "") is None:
                    raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS could not attach {p}", details={
                        **self._kerr(), "attached_now": self._attached(d)})
            attached_now = self._attached(d)
            if len(attached_now) != n0 + len(todo):
                raise KompasMcpError(Code.VERIFY_FAILED, "the attached documents do not read back",
                                     details={"attached": attached_now})
        doc_rows: list[dict[str, Any]] = []
        doc_dupes: list[str] = []
        for p in dict.fromkeys(a for a in attach or [] if str(a).lower().endswith(".cdw")):
            # r3-blockers 26, lesson 7 steps 8, 33 (s195): a «Документация» object with the drawing attached fills
            # itself from the drawing's title block (designation + code, «Name. Document name», format) and follows it
            o = cast(descr.BaseObjects.Add(5, 1), "ISpecificationBaseObject")
            if o.AttachedDocuments.AddDocument(p, True, True, "") is None or not o.Update():
                o.Delete()
                raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS did not make the «Документация» row of {p}",
                                     details=self._kerr())
            row = self._spec_row(o, 5)
            if row.get("designation") and any(r.get("designation") == row["designation"] for r in before
                                              if r.get("section") == "Документация"):
                o.Delete()
                doc_dupes.append(row["designation"])
                continue
            doc_rows.append(row)
        if reserve:
            reserve_now = self._spec_reserve(descr, reserve)

        def fill(o: Any, r: dict[str, Any]) -> None:
            cols = o.Columns
            for key, ct in self.SPEC_FIELDS.items():
                if key in r and r[key] is not None:
                    c = cols.Column(ct, 1, 0)
                    if c is None:
                        raise KompasMcpError(Code.VALIDATION, f"this section has no {key} column")
                    cast(c, "ISpecificationColumn").Text.Str = str(r[key])
            if not o.Update():
                raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS rejected the specification row", details=self._kerr())
        for r in edit:
            fill(index[str(r["id"])], r)
        for x in delete:
            if not index[x].Delete():
                raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS did not delete row {x}", details=self._kerr())
        added, objs = [], descr.BaseObjects
        for r in add:
            o = cast(objs.Add(by_name[r["section"]], 1), "ISpecificationBaseObject")
            fill(o, r)
            rid = str(int(o.UniqueNumber))
            added.append(rid)
            index[rid], sections[rid] = o, by_name[r["section"]]
        changed = [self._spec_row(index[i], sections[i]) for i in [*(str(r["id"]) for r in edit), *added]]
        now = {r["id"]: r for r in changed}
        problems = [f"row {r['id']}: {k} reads {now[str(r['id'])].get(k)!r}" for r in edit
                    for k in self.SPEC_FIELDS if k in r and r[k] is not None and now[str(r["id"])].get(k) != str(r[k])]
        problems += [f"added row {i}: {k} reads {now[i].get(k)!r}" for r, i in zip(add, added, strict=True)
                     for k in self.SPEC_FIELDS if k in r and r[k] is not None and now[i].get(k) != str(r[k])]
        if problems:
            raise KompasMcpError(Code.VERIFY_FAILED, "the specification did not read back: " + "; ".join(problems),
                                 details={"before": before, "changed": changed})
        res: dict[str, Any] = {"backend": "com", "doc": doc, "added": added + [r["id"] for r in doc_rows],
                               "deleted": delete,
                               "changed_rows": changed}
        if reserve_now:
            res["reserve_rows"] = reserve_now
        if added or delete or reserve_now:
            res.setdefault("warnings", []).append(POSITIONS_AT_SAVE)
        if attached_now is not None:
            res["attached"] = attached_now
            if doc_rows:
                res["documentation_rows"] = doc_rows
                res["note"] = ("a «Документация» row per attached drawing, filled from its title block and linked to "
                               "it (a new name or code in the drawing shows here)")
            if doc_dupes:
                res.setdefault("warnings", []).append(f"«Документация» already has {doc_dupes}: no second row made")
            if again:
                res.setdefault("warnings", []).append(f"already attached, not attached again: {', '.join(again)}")
            if not any(str(a.get("file", "")).lower().endswith((".m3d", ".a3d")) for a in attached_now) and not any(
                    r.get("section") not in ("Документация", None) for r in self._spec_rows_com(d)):
                # protocol 40 / false success: three drawings attached, ok, the page had one «Документация» row.
                # Protocols 49, 61 (lesson 33): an assembly drawing whose objects are bound to rows brought its
                # «Детали» too — the warning is given only when the page really has nothing but documents
                res.setdefault("warnings", []).append(
                    "no model (.m3d / .a3d) is attached and the page has only «Документация» rows: the rows of parts, "
                    "assemblies and standard items come from model files (or from a drawing whose objects are "
                    "bound to rows); read the specification back with inspect_model before relying on it")
        return {**res,
                "receipt": {"undo_supported": False, "before": before,
                            "undo_note": "KOMPAS keeps no Undo for specification rows: to revert, delete the added "
                                         "ids and re-add/re-edit from 'before'"}}
