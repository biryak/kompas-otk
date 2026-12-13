"""ТЭ4 — таблица соединений of a scheme (plan 10-И П7; ГОСТ 2.702-2011 п. 5.4.23–5.4.25) as drawing tables on A4
sheets, the separate document 5.4.23 allows: the way of the ПЭ3 (Р18, s255, s262, s263). The wires are those of
the scheme's nets (scheme_read)."""

from __future__ import annotations

import os
from typing import Any

from ..ecad.te4 import COLUMNS, HEADER_MM, LINE_MM, paginate, te4_lines
from ..errors import Code, KompasMcpError
from .com_base import cast, clean, sheet_frame


class Te4Ops:
    """Mixin for ComBackend: te4_create."""

    def te4_create(self, path: str, assembly: str, wire_data: str = "") -> dict[str, Any]:
        self._guard_modal()
        a, _ = self._resolve(assembly)
        if cast(a, "IKompasDocument").DocumentType not in (1, 2):
            raise KompasMcpError(Code.VALIDATION, "ТЭ4 is made from a scheme drawing (assembly = the .cdw)")
        sc = self.scheme_read(a)
        if not sc:
            raise KompasMcpError(Code.NOT_FOUND, "the drawing has no УГО inserted with a designator",
                                 hint="drw_draw(insert, refdes=…) puts them on the scheme, wires as line segments")
        nets = [n for v in sc["views"] for n in v["nets"]]
        lines = te4_lines(nets, wire_data.strip())
        if not lines:
            raise KompasMcpError(Code.NOT_FOUND, "the scheme has no wire joining two pins",
                                 hint="inspect_model of the drawing: scheme.nets, unconnected_pins")
        h = self.doc_create("drawing", {"format": "A4"})["document"]["doc"]
        d, _ = self._resolve(h)
        kd = cast(d, "IKompasDocument")
        try:
            pages, sheet_objs = self._a4_sheets(kd, lambda first, nxt: paginate(lines, first, nxt), HEADER_MM,
                                                LINE_MM)
            tabs = cast(self._views(d).ViewByNumber(0), "ISymbols2DContainer").DrawingTables
            placed = []
            for k, (page, s) in enumerate(zip(pages, sheet_objs, strict=True)):
                sx, sy, _ = sheet_frame(s)
                self._pe3_table(tabs, [tuple(t for t, _ in COLUMNS)], HEADER_MM, sx, sy,
                                f"header of sheet {k + 1}", columns=COLUMNS)
                self._pe3_table(tabs, [ln.row() for ln in page], LINE_MM, sx, sy - HEADER_MM,
                                f"table of sheet {k + 1}", left=(3, 4), columns=COLUMNS)
                placed.append({"sheet": k + 1, "lines": len(page), "at": [round(sx, 2), round(sy, 2)]})
            h = self.doc_save(h, path)["document"]["doc"]
        except BaseException:
            try:
                kd.Close(0)
            except Exception:  # noqa: BLE001  (the error above is what matters)
                pass
            raise
        res: dict[str, Any] = {
            "backend": "com", "doc": h, "path": path,
            "form": "ТЭ4, ГОСТ 2.702-2011 п. 5.4.24 (графы; размеры рекомендуемые — ширины сервера), таблица на "
                    "листах A4",
            "sheets": len(pages), "tables": placed, "wires": len(lines), "nets": len(nets),
            "source": os.path.basename(clean(cast(a, "IKompasDocument").PathName)),
            "note": "a net of n pins is n − 1 wires, pin to the next pin in the net's order, numbered 1… through the "
                    "nets; «Данные провода» = wire_data (марка, сечение — со слов пользователя); title block "
                    "(drw_set_stamp): «Таблица соединений», обозначение с кодом ТЭ4 — со слов пользователя"}
        unc = [p for v in sc["views"] for p in v.get("unconnected_pins", [])]
        if unc:
            res["unconnected_pins"] = unc
        if not wire_data.strip():
            res["wire_data_empty"] = True
        return res
