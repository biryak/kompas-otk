"""The title block and the document's code: reading and writing the stamp cells, the inventory numbers of a set,
the original mark, the mass cell format."""

from __future__ import annotations

import os
import re
from typing import Any

from ..errors import Code, KompasMcpError
from ..stamp_cells import ASSOCIATIVE_CELLS, STAMP_ALIASES
from ..stamp_text import field_text
from .com_base import (
    DOC_TYPES,
    DOCS_3D,
    DOCS_WITH_STAMP,
    cast,
    clean,
    ksDocumentAssembly,
    ksDocumentDrawing,
    ksDocumentSpecification,
    ksHideMessageNo,
    pythoncom,
    try_cast,
)


class StampOps:
    """Mixin for ComBackend: drw_set_stamp, stamp_get, set_inventory, doc_original."""

    # ---------------------------------------------------------------- title block
    def _drawing(self, doc: str, op: str = "") -> tuple[Any, Any]:
        d, ref = self._resolve(doc)
        kd = cast(d, "IKompasDocument")
        if kd.DocumentType not in DOCS_WITH_STAMP:  # drawing, specification
            if op:          # protocol 59 (A103): drw_rebuild of an assembly answered about the title block
                raise KompasMcpError(Code.VALIDATION, f"{op} works on drawings (.cdw); the document is of type "
                                     f"{DOC_TYPES.get(kd.DocumentType)}", changed="no",
                                     hint="pass the drawing's handle (doc_list)")
            raise KompasMcpError(Code.VALIDATION, f"{DOC_TYPES.get(kd.DocumentType)} has no title block",
                                 hint="drw_set_stamp works on drawings (.cdw) and specifications")
        return d, kd

    def _associative(self, d: Any) -> bool:
        if try_cast(d, "IKompasDocument2D") is None:        # a specification: no views (protocol 44, step 37: the
            return False                                     # name cell answered COM 0x80004002 here, s195)
        # lesson 10 pass (recipe 17): a view WITHOUT a model (drw_blank_view) is an IAssociationView with no source
        # file — a drawing of hand-drawn views takes every cell of the title block by hand; so does a drawing whose
        # views were all destroyed (perf be908e5)
        views = self._views(d)
        return any(self._model_view(views.View(i)) is not None for i in range(views.Count))

    @staticmethod
    def _cell_id(key: str | int) -> int:
        if isinstance(key, int) or str(key).isdigit():
            return int(key)
        if key not in STAMP_ALIASES:
            raise KompasMcpError(Code.VALIDATION, f"unknown title-block cell {key!r}",
                                 hint="use a cell number or one of: " + ", ".join(STAMP_ALIASES))
        return STAMP_ALIASES[key]

    def set_inventory(self, paths: list[str], data: bool = False) -> dict[str, Any]:
        """Read a document set for the readiness report (ESKD set plan, item 7): per file its type, designation,
        name, литера, filled people/archive cells, mtime; the source models of a drawing; the rows of a
        specification. Files already open are read as they are; the others are opened INVISIBLY and READ-ONLY, with
        «Нет» to «Перестроить чертеж?», and closed right after reading — the user's documents are never changed."""
        app = self.app()
        open_by = {os.path.normcase(kd.PathName): kd for kd in self._iter_docs() if kd.PathName}
        out = []
        with self._answering(app, ksHideMessageNo):               # «Нет» to any question
            for p in paths:
                key = os.path.normcase(p)
                kd = open_by.get(key)
                opened = False
                try:
                    if kd is None:
                        d = app.Documents.Open(p, False, True)         # invisible, read-only
                        if d is None:
                            out.append({"path": p, "error": "KOMPAS could not open it"})
                            continue
                        kd, opened = cast(d, "IKompasDocument"), True
                    row = self._set_row(kd, p)
                    if data and kd.DocumentType in DOCS_3D:     # plan 09 п. 4.3: mass, box, material
                        row.update(self._set_data(kd, users=not opened))
                    out.append(row)
                except pythoncom.com_error as e:
                    out.append({"path": p, "error": str(e)[:200]})
                finally:
                    if opened:
                        try:
                            kd.Close(0)
                        except pythoncom.com_error:
                            pass
        return {"backend": "com", "files": out}

    def _set_data(self, kd: Any, users: bool = False) -> dict[str, Any]:
        """Mass (kg, KOMPAS's МЦХ), overall box (mm) and material of a model, for the ПЗ / ТУ table. A document the
        user has open is read as it is — never refreshed (perf c38ded7 P2: SetMaterial + Update on a changed model
        made its drawing ask «Перестроить чертеж?» later); a changed one gets a note instead."""
        d3 = cast(kd, "IKompasDocument3D")
        part = cast(d3.TopPart, "IPart7")
        out: dict[str, Any] = {"material": clean(part.Material).strip()}
        try:
            m = self._fresh_mass(d3, part, touch=False if users else "auto")
            out["mass_kg"] = m.get("mass_kg")
        except (pythoncom.com_error, KompasMcpError):
            out["mass_kg"] = None
        if users and kd.Changed:
            out["mass_note"] = "open with unsaved changes: the mass is KOMPAS's last one; save it, run again"
        ok, x1, y1, z1, x2, y2, z2 = part.GetGabarit(True, True)
        out["box_mm"] = [round(x2 - x1, 2), round(y2 - y1, 2), round(z2 - z1, 2)] if ok else None
        return out

    def _set_row(self, kd: Any, path: str) -> dict[str, Any]:
        t = DOC_TYPES.get(kd.DocumentType, str(kd.DocumentType))
        row: dict[str, Any] = {"path": path, "file": os.path.basename(path), "type": t,
                               "mtime": round(os.path.getmtime(path), 3) if os.path.isfile(path) else None}
        if kd.DocumentType in DOCS_3D:
            part = cast(cast(kd, "IKompasDocument3D").TopPart, "IPart7")
            row["designation"], row["name"] = clean(part.Marking).strip(), clean(part.Name).strip()
            if kd.DocumentType == ksDocumentAssembly:   # plan 09 п. 3.5: its components' files (direct ones)
                try:
                    ext = cast(kd, "IKompasDocument1").ExternalFilesNames(False) or ()
                except pythoncom.com_error:
                    ext = ()
                row["links"] = sorted({os.path.normcase(f) for f in ext
                                       if os.path.splitext(f)[1].lower() in (".m3d", ".a3d")})
            return row
        st = kd.LayoutSheets.Item(0).Stamp

        def cell(c: int) -> str:
            return field_text(clean(st.Text(c).Str)).strip() if st.IsCellPresent(c) else ""
        row["designation"], row["name"] = cell(2).split("\n")[0].strip(), cell(1).split("\n")[0].strip()
        row["litera"] = "".join(cell(c) for c in (40, 41, 42))
        row["people"] = {k: bool(cell(c)) for k, c in (("developer", 110), ("checker", 111), ("tech_control", 112),
                                                      ("norm_control", 114), ("approved", 115))}
        row["inventory_original"] = cell(19) or None
        if kd.DocumentType == ksDocumentDrawing:
            row["models"] = sorted({os.path.normcase(av.SourceFileName) for _, av in self._model_views(kd)
                                    if av.SourceFileName})
        elif kd.DocumentType == ksDocumentSpecification:
            rows, _ = self._spec_rows(kd)
            row["rows"] = [{k: r.get(k) for k in ("section", "designation", "name", "quantity")} for r in rows]
        return row

    def doc_original(self, doc: str) -> dict[str, Any]:
        """Is this drawing / specification an ORIGINAL taken into the archive (графа 19 «Инв. № подл.» filled)?
        Then the AI only reads it: changes go through a change notice by people (ESKD set review, item 1)."""
        d, _ = self._resolve(doc)
        kd = cast(d, "IKompasDocument")
        if kd.DocumentType not in DOCS_WITH_STAMP:
            return {"original": False, "not_2d": True}
        st = kd.LayoutSheets.Item(0).Stamp
        inv = field_text(clean(st.Text(19).Str)).strip() if st.IsCellPresent(19) else ""
        return {"original": bool(inv), "inventory": inv or None}

    def stamp_get(self, doc: str, sheet: int = 0) -> dict[str, Any]:
        _, kd = self._drawing(doc)
        n_sheets = int(kd.LayoutSheets.Count)
        if not 0 <= int(sheet) < n_sheets:       # protocol 54 (A10): sheet=1 of a one-sheet drawing was INTERNAL
            raise KompasMcpError(Code.VALIDATION, f"sheet {sheet}: the document has {n_sheets} sheet(s), numbered "
                                 f"from 0", changed="no")
        st = kd.LayoutSheets.Item(sheet).Stamp
        cells = {}
        for cid in sorted(set(STAMP_ALIASES.values())):
            if st.IsCellPresent(cid):
                cells[str(cid)] = field_text(clean(st.Text(cid).Str))
        return {"backend": "com", "doc": doc, "sheet": sheet, "cells": cells, "aliases": STAMP_ALIASES}

    # ГОСТ Р 2.102 document codes: СБ, ВО, ТЧ, ГЧ, МЭ, МЧ, УЧ, Э3, ПЗ …
    DOC_CODE_RE = re.compile(r"^[А-ЯЁ]{1,3}\d{0,2}$")

    P_DESIGNATION, P_NAME = 4, 5                       # IProperty.Id of «Обозначение», «Наименование» (s-p26)

    def _doc_props(self, kd: Any) -> tuple[Any, Any, Any]:
        pm = cast(self.app(), "IPropertyMng")
        props = {int(pm.GetProperty(kd, i).Id): pm.GetProperty(kd, i) for i in range(pm.PropertyCount(kd))}
        return cast(kd, "IPropertyKeeper"), props[self.P_DESIGNATION], props[self.P_NAME]

    def _doc_code_read(self, kd: Any) -> dict[str, str]:
        """The document code and the document's name of a drawing («СБ», «Сборочный чертеж»), from its own
        properties (s-p26: «Обозначение» is a complex value with base + documentNumber; «Наименование» holds the
        document's name as its second line after «@/»)."""
        keeper, pd, pn = self._doc_props(kd)
        out: dict[str, str] = {}
        xd = keeper.GetComplexPropertyValue(pd)[0] or ""
        m = re.search(r'id="documentNumber" value="([^"]*)"', xd)
        if m and m.group(1).strip():
            out["code"] = m.group(1).strip()
        b = re.search(r'id="base" value="([^"]*)"', xd)
        if b:
            out["base"] = b.group(1)
        name = str(keeper.GetPropertyValue(pn, None, True, True)[1] or "")
        if "@/" in name:
            out["name_base"], out["doc_name"] = name.split("@/", 1)
        else:
            out["name_base"] = name
        return out

    def _doc_code_write(self, kd: Any, code: str | None, doc_name: str | None, base: str | None = None,
                        name_base: str | None = None) -> None:
        """Plan 09 П.26 / gap Е9 (4 lessons): «… СБ» and «Сборочный чертеж» could not be put in the title block of
        an associative drawing at all. KOMPAS keeps them in the drawing's own properties; writing them (the only
        way through API7, s-p26c) detaches the two cells from the model, so drw_rebuild writes them again on the
        model's current designation and name."""
        keeper, pd, pn = self._doc_props(kd)
        if code is not None:
            xd = keeper.GetComplexPropertyValue(pd)[0] or ""
            if 'id="documentNumber"' not in xd:
                raise KompasMcpError(Code.CAPABILITY_MISSING, "this drawing's designation has no document-code part")
            if base is not None:
                xd = re.sub(r'(id="base" value=")[^"]*', lambda m: m.group(1) + base, xd)
            xd = re.sub(r'(id="documentNumber" value=")[^"]*', lambda m: m.group(1) + code, xd)
            xd = re.sub(r'(id="documentDelimiter" value=")[^"]*', lambda m: m.group(1) + (" " if code else ""), xd)
            if not keeper.SetComplexPropertyValue(pd, xd):
                raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS did not take the document code", details=self._kerr())
        if doc_name is not None or name_base is not None:
            cur = str(keeper.GetPropertyValue(pn, None, True, True)[1] or "")
            nb, _, dn = cur.partition("@/")
            nb = name_base if name_base is not None else nb
            dn = doc_name if doc_name is not None else dn
            if not keeper.SetPropertyValue(pn, f"{nb}@/{dn}" if dn else nb, True):
                raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS did not take the document name", details=self._kerr())

    SEE_TABLE_RE = re.compile(r"См\.?\s*табл\.?", re.IGNORECASE)

    MASS_UNITS = {"g": 0, "kg": 1}

    def _stamp_mass_format(self, d: Any, unit: str | None, digits: int | None, rebuild: bool = True
                           ) -> dict[str, Any]:
        """Lesson 6 (r3 cause 11, s247): the stamp's mass «25,44 г» instead of «0,03» - the drawing's own settings
        (IDrawingDocumentSettings.SheetStampMassUnit / SheetStampMassDigitsCount), not a cell."""
        if unit is not None and unit not in self.MASS_UNITS:
            raise KompasMcpError(Code.VALIDATION, f"mass_unit: {' | '.join(self.MASS_UNITS)}")
        if digits is not None and not (isinstance(digits, int) and not isinstance(digits, bool) and 0 <= digits <= 6):
            raise KompasMcpError(Code.VALIDATION, "mass_digits: 0..6 decimals")
        ss = cast(cast(d, "IKompasDocument").DocumentSettings, "IDrawingDocumentSettings")
        before = {"unit": {v: k for k, v in self.MASS_UNITS.items()}.get(int(ss.SheetStampMassUnit)),
                  "digits": int(ss.SheetStampMassDigitsCount)}
        with self._undo_2d(d):
            if unit is not None:
                ss.SheetStampMassUnit = self.MASS_UNITS[unit]
            if digits is not None:
                ss.SheetStampMassDigitsCount = int(digits)
            if rebuild:                      # with cells the stamp's own refresh follows (perf 3223329 P3)
                cast(d, "IKompasDocument2D1").RebuildDocument()
        after = {"unit": {v: k for k, v in self.MASS_UNITS.items()}.get(int(ss.SheetStampMassUnit)),
                 "digits": int(ss.SheetStampMassDigitsCount)}
        if (unit is not None and after["unit"] != unit) or (digits is not None and after["digits"] != digits):
            raise KompasMcpError(Code.VERIFY_FAILED, f"the stamp's mass format reads back {after}")
        return {"before": before, "after": after}

    def drw_set_stamp(self, doc: str, cells: dict[str, str], sheet: int = 0, refresh: bool = True,
                      mass_unit: str | None = None, mass_digits: int | None = None) -> dict[str, Any]:
        self._guard_modal()
        d, kd = self._drawing(doc)
        if kd.ReadOnly:
            raise KompasMcpError(Code.VALIDATION, "the document is open read-only")
        self._guard_user_busy(d)
        if mass_unit is not None or mass_digits is not None:
            fmt = self._stamp_mass_format(d, mass_unit, mass_digits, rebuild=not cells)
            if not cells:
                return {"backend": "com", "doc": doc, "mass_format": fmt, "stamp": self.stamp_get(doc, sheet)}
            res = self.drw_set_stamp(doc, cells, sheet, refresh)
            res["mass_format"] = fmt
            return res
        cells = dict(cells)
        code = cells.pop("doc_code", None)
        doc_name = cells.pop("doc_name", None)
        if code is not None:
            code = str(code).strip()
            if code and not self.DOC_CODE_RE.match(code):
                raise KompasMcpError(Code.VALIDATION, f"doc_code {code!r}: a ГОСТ Р 2.102 code such as СБ, ВО, ТЧ, "
                                     "МЭ, Э3 (empty removes it)")
        st = kd.LayoutSheets.Item(sheet).Stamp
        if (code is not None or doc_name is not None) and any(self._cell_id(k) in (1, 2) for k in cells):
            # protocols 49, 61 (lesson 33, С55): the designation + its code in one call — CAPABILITY_MISSING, the
            # code was written first into a designation not there yet; the cells go first, then the code
            res = self.drw_set_stamp(doc, cells, sheet, refresh)
            extra = {k: v for k, v in (("doc_code", code), ("doc_name", doc_name)) if v is not None}
            res_c = self.drw_set_stamp(doc, extra, sheet, refresh)
            res["before"] = {**res_c["before"], **res["before"]}
            res["after"] = {**res["after"], **res_c["after"]}
            res["note"] = res_c["note"]
            return res
        if code is not None or doc_name is not None:
            before_c = {"name": clean(st.Text(1).Str), "designation": clean(st.Text(2).Str)}
            if code and before_c["designation"].endswith(code):
                # protocol 51 (lesson 31): «…001СБ» + doc_code «СБ» went ok as «…001СБ СБ»
                raise KompasMcpError(Code.VALIDATION, f"the designation {before_c['designation']!r} already ends with "
                                     f"{code!r}: the code would be doubled",
                                     hint="the model's own designation carries it; doc_code='' removes a code of the "
                                          "drawing's own", changed="no")
            with self._undo_2d(d):
                self._doc_code_write(kd, code, None if doc_name is None else str(doc_name).strip())
                st.Update()
            after_c = {"name": clean(st.Text(1).Str), "designation": clean(st.Text(2).Str)}
            if code and not after_c["designation"].endswith(code):
                raise KompasMcpError(Code.VERIFY_FAILED, "the designation cell does not end with the code",
                                     details={"read_back": after_c})
            res_c = {"backend": "com", "doc": doc, "sheet": sheet, "before": before_c, "after": after_c,
                     "note": "the code and the document name are the drawing's own; drw_rebuild keeps them on the "
                             "model's designation and name"}
            if not cells:
                return res_c
            res = self.drw_set_stamp(doc, cells, sheet, refresh)
            res["before"].update(before_c)
            res["after"].update(after_c)
            return res
        ids = {k: self._cell_id(k) for k in cells}
        assoc = self._associative(d)
        # plan 09 П.26 / gap Е9: a group drawing (исполнения in a table) has «См. табл.» in the mass cell
        # (ГОСТ 2.104). Live: written over the model's mass it stays through RebuildViews and drw_rebuild.
        # protocol 54 (lesson 11 step 61, ТУСУР: «масса без галочки» — the mass cell left empty): an empty mass is
        # written over the model's like «См. табл.»
        see_table = {k for k, c in ids.items() if c == 5 and (self.SEE_TABLE_RE.fullmatch(str(cells[k]).strip())
                                                                or not str(cells[k]).strip())}
        bad = [k for k, c in ids.items() if assoc and c in ASSOCIATIVE_CELLS and k not in see_table]
        if bad:
            raise KompasMcpError(Code.VALIDATION, f"cells {bad} come from the model in an associative drawing",
                                 hint="set designation/name/material in the model (part_set_properties, "
                                      "material_pick), then drw_set_stamp(refresh=true); «СБ» and «Сборочный "
                                      "чертеж» are doc_code and doc_name")
        missing = [k for k, c in ids.items() if not st.IsCellPresent(c)]
        if missing:
            raise KompasMcpError(Code.VALIDATION, f"cells {missing} are not in this title block")
        before = {k: clean(st.Text(c).Str) for k, c in ids.items()}
        with self._undo_2d(d):
            for k, c in ids.items():
                st.Text(c).Str = str(cells[k])
            st.Update()
            if refresh:
                dd = try_cast(d, "IDrawingDocument")
                if dd is not None:
                    dd.RebuildViews()
        after = {k: clean(st.Text(c).Str) for k, c in ids.items()}
        wrong = {k: after[k] for k in cells if after[k] != str(cells[k])}
        if wrong:
            raise KompasMcpError(Code.VERIFY_FAILED, "title block cells did not read back as written",
                                 details={"read_back": wrong})
        res = {"backend": "com", "doc": doc, "sheet": sheet, "cells": {k: ids[k] for k in cells},
               "before": before, "after": after, "associative_drawing": assoc}
        if see_table and assoc:
            empty = any(not str(cells[k]).strip() for k in see_table)
            res["note"] = ("the mass cell is left empty over the model's mass" if empty else
                           "«См. табл.» replaces the model's mass in this cell; give the masses of the embodiments in "
                           "the table on the sheet")
        return res
