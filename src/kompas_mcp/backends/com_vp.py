"""ВП — ведомость покупных изделий (ГОСТ Р 2.106-2019, форма 5) as drawing tables on A3 landscape sheets (plan 10-И
П2 tail; Р18 «таблицей на листах» carried from ПЭ3 A4 to ВП A3, s267: the KOMPAS ВП style GRAPHIC_2023 #11 loses the
four quantities of a free row after save + reopen, as the ПЭ3 styles did). s268: GRAPHIC.LYT 3 / 4 on A3 landscape give
the field 20…415 × 45…292 (first sheet, form 2) / to 20 (next, form 2а); every column is a one-column table of its own
width put edge to edge (no combining), «Количество» a one-cell table over the four quantity columns, «№ строки» a text
turned 90° in the first header cell."""

from __future__ import annotations

import os
import re
from typing import Any

from ..ecad.bom import parse_bom
from ..ecad.vp import (
    COLUMNS,
    DOC_HEADER,
    HEADER_MM,
    LINE_MM,
    QTY_FIRST,
    QTY_HEAD_MM,
    QTY_LAST,
    SUPPLIER_HEADER,
    VpItem,
    number_lines,
    paginate,
    vp_lines,
)
from ..errors import Code, KompasMcpError
from .com_base import cast, clean, sheet_frame
from .com_pe3 import TEXT_FIRST, TEXT_NEXT, _with_value, ksAlignLeft

ksFormatA3 = 3
LEFT_COLUMNS = (1, 3, 4, 5, 10)          # written from the left edge; numbers and quantities centred


def _first(extra: dict[str, str], header: re.Pattern[str]) -> str:
    return next((v for k, v in extra.items() if header.search(k)), "")


class VpOps:
    """Mixin for ComBackend: vp_create."""

    def _vp_table(self, tabs: Any, x: float, y: float, w: float, row_h: float, texts: list[str], what: str,
                  left: bool = False) -> None:
        tab = tabs.Add(len(texts), 1, row_h, w, 0)
        if tab is None:
            raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS did not make the {what}", details=self._kerr())
        dt, tb = cast(tab, "IDrawingTable"), cast(tab, "ITable")
        dt.X, dt.Y = x, y
        for r, val in enumerate(texts):
            if val:
                first, *more = val.split("\n")
                tx = cast(cast(tb.Cell(r, 0), "ITableCell").Text, "IText")
                tx.Str = first
                for ln in more:
                    cast(tx.Add(), "ITextLine").Str = ln
                if left:
                    for tl in tx.TextLines or ():
                        cast(tl, "ITextLine").Align = ksAlignLeft
        if not dt.Update():
            raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS rejected the {what}", details=self._kerr())

    def _vp_items(self, assembly: str | None, bom: str | None) -> tuple[list[VpItem], dict[str, Any] | None]:
        if bom:
            b = parse_bom(bom)
            info: dict[str, Any] = {"dialect": b.dialect, "rows": len(b.rows)}
            if b.without_refdes:
                info["rows_without_designator"] = b.without_refdes
            return [VpItem(r.refdes, _with_value(r.name, r.value), _first(r.extra, SUPPLIER_HEADER),
                           _first(r.extra, DOC_HEADER)) for r in b.rows], info
        return [VpItem(ref, name) for ref, name, _ in self._pe3_items_from_assembly(str(assembly))], None

    def vp_create(self, path: str, assembly: str | None = None, bom: str | None = None,
                  where: str | None = None) -> dict[str, Any]:
        if (assembly is None) == (bom is None):
            raise KompasMcpError(Code.VALIDATION, "ВП needs bom (a BOM file) or assembly (a board unit), one of them")
        self._guard_modal()
        items, bom_info = self._vp_items(assembly, bom)
        if not items:
            raise KompasMcpError(Code.NOT_FOUND, "no element with a designator in the source")
        vp = vp_lines(items, where or "")
        h = self.doc_create("drawing", {"format": "A3"})["document"]["doc"]
        d, _ = self._resolve(h)
        kd = cast(d, "IKompasDocument")
        try:
            sheets = kd.LayoutSheets
            s0 = cast(sheets.Item(0), "ILayoutSheet")
            lib = clean(s0.LayoutLibraryFileName)
            s0.LayoutStyleNumber = float(TEXT_FIRST)
            f0 = cast(s0.Format, "ISheetFormat")
            f0.Format, f0.VerticalOrientation = ksFormatA3, False
            s0.Update()

            _, ytop, ybot = sheet_frame(s0)
            first = int((ytop - ybot - HEADER_MM) // LINE_MM)
            pages = paginate(vp.lines, first, int((ytop - 20.0 - HEADER_MM) // LINE_MM))
            number_lines(pages)
            sheet_objs = [s0]
            for _ in pages[1:]:
                s = cast(sheets.Add(), "ILayoutSheet")
                s.LayoutLibraryFileName = lib
                s.LayoutStyleNumber = float(TEXT_NEXT)
                f = cast(s.Format, "ISheetFormat")
                f.Format, f.VerticalOrientation = ksFormatA3, False
                if not s.Update():
                    raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS did not add a sheet", details=self._kerr())
                sheet_objs.append(s)
            tabs = cast(self._views(d).ViewByNumber(0), "ISymbols2DContainer").DrawingTables
            placed, turned = [], []
            for k, (page, s) in enumerate(zip(pages, sheet_objs, strict=True)):
                sx, sy, _ = sheet_frame(s)
                x = sx
                for c, (head, w) in enumerate(COLUMNS):
                    what = f"column {c + 1} of sheet {k + 1}"
                    if QTY_FIRST <= c <= QTY_LAST:
                        if c == QTY_FIRST:
                            qw = sum(cw for _, cw in COLUMNS[QTY_FIRST:QTY_LAST + 1])
                            self._vp_table(tabs, x, sy, qw, QTY_HEAD_MM, ["Количество"], f"«Количество» {what}")
                        self._vp_table(tabs, x, sy - QTY_HEAD_MM, w, HEADER_MM - QTY_HEAD_MM, [head],
                                       f"header {what}")
                    else:
                        self._vp_table(tabs, x, sy, w, HEADER_MM, [head], f"header {what}")
                    self._vp_table(tabs, x, sy - HEADER_MM, w, LINE_MM, [ln.cells[c] for ln in page], what,
                                   left=c in LEFT_COLUMNS)
                    x += w
                turned.append({"type": "text", "x": round(sx + 5.2, 3), "y": round(sy - HEADER_MM + 2, 3),
                               "text": "№ строки", "height": 3.5, "angle": 90})
                placed.append({"sheet": k + 1, "lines": len(page), "at": [round(sx, 2), round(sy, 2)]})
            self.drw_draw(h, 0, turned)
            h = self.doc_save(h, path)["document"]["doc"]
        except BaseException:
            try:
                kd.Close(0)
            except Exception:  # noqa: BLE001  (the error above is what matters)
                pass
            raise
        empty = [n for n, c in (("Код продукции", 2), ("Обозначение документа на поставку", 3), ("Поставщик", 4),
                                ("Куда входит", 5)) if not any(ln.cells[c] for ln in vp.lines)]
        res: dict[str, Any] = {
            "backend": "com", "doc": h, "path": path,
            "form": "ВП, ГОСТ Р 2.106-2019 форма 5 (таблица на листах A3; ширины колонок — стиль КОМПАС "
                    "GRAPHIC_2023 №11)",
            "sheets": len(pages), "tables": placed, "items": vp.rows, "elements": vp.elements, "lines": len(vp.lines),
            "note": "«в комплекты», «на регулир.» empty (not in a BOM); title block (drw_set_stamp): наименование "
                    "изделия + «Ведомость покупных изделий», обозначение с кодом ВП — со слов пользователя"}
        if empty:
            res["empty_columns"] = empty
            res["empty_note"] = "not in the source: fill them on the user's words (a new vp_create with where=…, " \
                                "or by hand in the cells)"
        if vp.refused:
            res["refused_designators"] = vp.refused
        if vp.without_name:
            res["without_name"] = vp.without_name
        if vp.duplicates:
            res["duplicate_designators"] = vp.duplicates
        if bom_info:
            res["bom"] = bom_info
        if assembly:
            res["source"] = os.path.basename(clean(cast(self._resolve(assembly)[0], "IKompasDocument").PathName))
        return res
