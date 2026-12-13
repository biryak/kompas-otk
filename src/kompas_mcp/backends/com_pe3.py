"""ПЭ3 as drawing tables on A4 sheets (plan 10-И П2, decision Р18 of 03.12; spikes s255 drawing table, s262 text
document sheet styles, s252e why not a .spw). One .cdw: the first sheet in the text-document style with the form 2
title block (GRAPHIC.LYT 3, field down to 45 mm), the next sheets form 2а (style 4); on each a table of form 1 of
ГОСТ 2.701-2008 (20 / 110 / 10 / 45 mm, header 15, lines 8) at the top left corner of the field: two tables a
sheet, the header (row 15) and the lines (rows 8), because a table has one row height."""

from __future__ import annotations

import os
from typing import Any

from ..ecad.bom import parse_bom
from ..ecad.pe3 import COLUMNS, HEADER_MM, LINE_MM, paginate, pe3_lines
from ..errors import Code, KompasMcpError
from .com_base import cast, clean, sheet_frame

TEXT_FIRST, TEXT_NEXT = 3, 4         # GRAPHIC.LYT: text document, first sheet (form 2) / next sheets (form 2а), s262
ksFormatA4 = 4
ksAlignLeft = 0
GRID_MM = 5.0                        # the column grid of a table; every form 1 width is a multiple of it


def _with_value(name: str, value: str) -> str:
    """The name, and the value after it unless the name already holds it (spaces and case aside: «0,1 мкФ» is in
    «…-0,1мкФ±10%»)."""
    def norm(t: str) -> str:
        return "".join(t.lower().split())
    return f"{name} {value}" if name and value and norm(value) not in norm(name) else (name or value)


class Pe3Ops:
    """Mixin for ComBackend: pe3_create."""

    def _a4_sheets(self, kd: Any, paginate_by: Any, header_mm: float, line_mm: float) -> tuple[list, list]:
        """A text document of A4 sheets: the first in form 2, the next in form 2а (s262); `paginate_by(first,
        following)` gives the pages for the lines a sheet holds under a header."""
        sheets = kd.LayoutSheets
        s0 = cast(sheets.Item(0), "ILayoutSheet")
        lib = clean(s0.LayoutLibraryFileName)
        s0.LayoutStyleNumber = float(TEXT_FIRST)
        s0.Update()
        _x0, ytop, ybot = sheet_frame(s0)
        first = int((ytop - ybot - header_mm) // line_mm)
        s_next = (ytop - 20.0 - header_mm)        # form 2а: the field ends 20 mm from the sheet bottom (s262)
        pages = paginate_by(first, int(s_next // line_mm))
        sheet_objs = [s0]
        for _ in pages[1:]:
            s = cast(sheets.Add(), "ILayoutSheet")
            s.LayoutLibraryFileName = lib
            s.LayoutStyleNumber = float(TEXT_NEXT)
            f = cast(s.Format, "ISheetFormat")
            f.Format, f.VerticalOrientation = ksFormatA4, True
            if not s.Update():
                raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS did not add a sheet", details=self._kerr())
            sheet_objs.append(s)
        return pages, sheet_objs

    def _pe3_items_from_assembly(self, assembly: str) -> list[tuple[str, str, str]]:
        a, _ = self._resolve(assembly)
        if cast(a, "IKompasDocument").DocumentType in (1, 2):      # plan 10-И П7: the ПЭ3 of a scheme
            sc = self.scheme_read(a)
            if not sc:
                raise KompasMcpError(Code.NOT_FOUND, "the drawing has no УГО inserted with a designator",
                                     hint="drw_draw(insert, refdes=…, name=…) puts them on the scheme")
            return [(e["ref"], e["name"], "") for v in sc["views"] for e in v["elements"]]
        if cast(a, "IKompasDocument").DocumentType != 5:
            raise KompasMcpError(Code.VALIDATION, "assembly must be an assembly (.a3d) or a scheme (.cdw)")
        parts = cast(a, "IKompasDocument3D").TopPart.Parts
        out = []
        for i in range(int(parts.Count)):
            p7 = cast(parts.Item(i), "IPart7")
            ref = clean(p7.Marking)
            if ref:
                out.append((ref, clean(p7.Name), ""))
        return out

    def _pe3_table(self, tabs: Any, rows: list[tuple[str, ...]], row_h: float, x: float, y: float,
                   what: str, left: tuple[int, ...] = (), columns: tuple[tuple[str, float], ...] = COLUMNS) -> None:
        """One drawing table of form 1: a grid of 5 mm columns combined in every row RIGHT to left into 20 / 110 /
        10 / 45 (s263: CellsFormat.Width does nothing; combining left to right shifts the indexes of the last row);
        the texts go in after all combining. A text with a line break goes on two lines of its cell; the columns in
        `left` are written from the left edge (ITextLine.Align, a cell centres by default)."""
        spans = [round(w / GRID_MM) for _, w in columns]
        tab = tabs.Add(len(rows), sum(spans), row_h, GRID_MM, 0)
        if tab is None:
            raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS did not make the {what}", details=self._kerr())
        dt, tb = cast(tab, "IDrawingTable"), cast(tab, "ITable")
        dt.X, dt.Y = x, y
        for r in range(len(rows)):
            c1 = sum(spans) - 1
            for s in reversed(spans):
                tb.Range(r, c1 - s + 1, r, c1).CombineCells()
                c1 -= s
        if int(tb.ColumnsCount) != len(columns):
            raise KompasMcpError(Code.KOMPAS_ERROR, f"the {what}: KOMPAS left {int(tb.ColumnsCount)} columns "
                                 f"after combining, not {len(columns)}", details=self._kerr())
        for r, vals in enumerate(rows):
            for c, val in enumerate(vals):
                if val:
                    first, *more = val.split("\n")
                    tx = cast(cast(tb.Cell(r, c), "ITableCell").Text, "IText")
                    tx.Str = first
                    for ln in more:
                        cast(tx.Add(), "ITextLine").Str = ln
                    if c in left:
                        for tl in tx.TextLines or ():          # a tuple of ITextLine
                            cast(tl, "ITextLine").Align = ksAlignLeft
        if not dt.Update():
            raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS rejected the {what}", details=self._kerr())

    def pe3_create(self, path: str, assembly: str | None = None, bom: str | None = None) -> dict[str, Any]:
        if (assembly is None) == (bom is None):
            raise KompasMcpError(Code.VALIDATION, "ПЭ3 needs bom (a BOM file) or assembly (a board unit), one of them")
        self._guard_modal()
        bom_info: dict[str, Any] | None = None
        if bom:
            b = parse_bom(bom)
            items = [(r.refdes, _with_value(r.name, r.value), "") for r in b.rows]
            bom_info = {"dialect": b.dialect, "rows": len(b.rows)}
            if b.declared_count is not None and b.declared_count != len(b.rows):
                bom_info["count_column_differs"] = {"sum_of_count_column": b.declared_count,
                                                    "designators": len(b.rows)}
            if b.without_refdes:
                bom_info["rows_without_designator"] = b.without_refdes
        else:
            items = self._pe3_items_from_assembly(assembly)
        if not items:
            raise KompasMcpError(Code.NOT_FOUND, "no element with a designator in the source")
        pe3 = pe3_lines(items)
        h = self.doc_create("drawing", {"format": "A4"})["document"]["doc"]
        d, _ = self._resolve(h)
        kd = cast(d, "IKompasDocument")
        try:
            pages, sheet_objs = self._a4_sheets(kd, lambda first, nxt: paginate(pe3.lines, first, nxt), HEADER_MM,
                                                LINE_MM)
            tabs = cast(self._views(d).ViewByNumber(0), "ISymbols2DContainer").DrawingTables
            placed = []
            for k, (page, s) in enumerate(zip(pages, sheet_objs, strict=True)):
                sx, sy, _ = sheet_frame(s)
                self._pe3_table(tabs, [tuple(t for t, _ in COLUMNS)], HEADER_MM, sx, sy,
                                f"header of sheet {k + 1}")
                self._pe3_table(tabs, [(ln.ref, ln.name, ln.qty, ln.note) for ln in page], LINE_MM, sx,
                                sy - HEADER_MM, f"table of sheet {k + 1}", left=(0, 1, 3))
                placed.append({"sheet": k + 1, "lines": len(page), "at": [round(sx, 2), round(sy, 2)]})
            h = self.doc_save(h, path)["document"]["doc"]
        except BaseException:
            try:
                kd.Close(0)
            except Exception:  # noqa: BLE001  (the error above is what matters)
                pass
            raise
        res: dict[str, Any] = {
            "backend": "com", "doc": h, "path": path, "form": "ПЭ3, ГОСТ 2.701-2008 форма 1 (таблица на листах A4)",
            "sheets": len(pages), "tables": placed, "elements": pe3.elements, "lines": len(pe3.lines),
            "note": "title block (drw_set_stamp): наименование изделия + «Перечень элементов», обозначение с кодом "
                    "ПЭ3 — со слов пользователя; the picture: view_capture"}
        if pe3.refused:
            res["refused_designators"] = pe3.refused
        if pe3.without_name:
            res["without_name"] = pe3.without_name
        if pe3.duplicates:
            res["duplicate_designators"] = pe3.duplicates
        if bom_info:
            res["bom"] = bom_info
        if assembly:
            res["source"] = os.path.basename(clean(cast(self._resolve(assembly)[0], "IKompasDocument").PathName))
        return res
