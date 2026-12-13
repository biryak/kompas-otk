"""ВП — ведомость покупных изделий (ГОСТ Р 2.106-2019, форма 5) of a printed board unit: one row per purchased item
(name), its quantity on the product and in all, grouped by the letter code of its designators (resistors, capacitors…)
with a blank line between groups, alphabetical inside a group. Pure layout: rows and their wrapped lines; the sheet
(A3, drawing tables) is made by backends/com_vp.py.

Columns and widths are those of the KOMPAS ВП style GRAPHIC_2023.LYT #11 (s267: 7, 60, 45, 70, 55, 70, 16 x4, 24 mm on
the 395 mm field of an A3 landscape sheet)."""

from __future__ import annotations

import re
import textwrap
from dataclasses import dataclass, field

from .refdes import duplicates, sort_refdes, split_refdes

COLUMNS = (("", 7.0), ("Наименование", 60.0), ("Код продукции", 45.0), ("Обозначение\nдокумента\nна поставку", 70.0),
           ("Поставщик", 55.0), ("Куда входит\n(обозначение)", 70.0), ("на из-\nделие", 16.0),
           ("в комп-\nлекты", 16.0), ("на ре-\nгулир.", 16.0), ("всего", 16.0), ("Приме-\nчание", 24.0))
QTY_FIRST, QTY_LAST = 6, 9          # the four «Количество» columns under one heading
HEADER_MM = 28.5                    # s267: the header of the KOMPAS style, read off its sheet
QTY_HEAD_MM = 9.0
LINE_MM = 8.0
CHARS_PER_MM = 38 / 110             # ПЭ3 measure (s263 / pass 66): letters of 3.5 mm in a cell
SUPPLIER_HEADER = re.compile(r"manufact|supplier|vendor|производит|поставщик", re.IGNORECASE)
DOC_HEADER = re.compile(r"документ\w* на поставку|supply doc", re.IGNORECASE)


def _chars(mm: float) -> int:
    return max(4, int(mm * CHARS_PER_MM))


@dataclass
class VpItem:
    ref: str
    name: str
    supplier: str = ""
    doc: str = ""


@dataclass
class VpLine:
    cells: list[str] = field(default_factory=lambda: [""] * len(COLUMNS))

    @property
    def blank(self) -> bool:
        return not any(self.cells[1:])

    @property
    def starts_row(self) -> bool:
        return bool(self.cells[QTY_FIRST])


@dataclass
class Vp:
    lines: list[VpLine]
    rows: int                       # purchased items (names)
    elements: int                   # designators counted
    refused: list[str] = field(default_factory=list)
    duplicates: list[str] = field(default_factory=list)
    without_name: list[str] = field(default_factory=list)


def _wrap(text: str, mm: float) -> list[str]:
    return textwrap.wrap(text, width=_chars(mm), break_long_words=True, break_on_hyphens=False) or [""]


def vp_lines(items: list[VpItem], where: str = "") -> Vp:
    """items: one per designator. Returns the table lines: a row per name in its letter group (groups in the order of
    ГОСТ 2.710 codes as sorted designators, a blank line between), quantity on the product = in all = the count of its
    designators; «в комплекты», «на регулир.» stay empty (not in a BOM)."""
    refused, good = [], {}
    for it in items:
        r = it.ref.strip().upper().rstrip("*")
        try:
            split_refdes(r)
        except ValueError:
            refused.append(it.ref)
            continue
        good.setdefault(r, it)
    dup = duplicates([it.ref.strip().upper().rstrip("*") for it in items
                      if it.ref.strip().upper().rstrip("*") in good])
    groups: dict[str, dict[str, list[str]]] = {}
    for r in sort_refdes(list(good)):
        groups.setdefault(split_refdes(r)[0], {}).setdefault(good[r].name.strip(), []).append(r)
    lines: list[VpLine] = []
    n_rows = 0
    for gi, (_code, names) in enumerate(groups.items()):
        if gi:
            lines.append(VpLine())
        for name in sorted(names, key=lambda s: (s == "", s.lower())):
            refs = names[name]
            first = good[refs[0]]
            cols = {1: _wrap(name, COLUMNS[1][1]), 3: _wrap(first.doc.strip(), COLUMNS[3][1]) if first.doc else [""],
                    4: _wrap(first.supplier.strip(), COLUMNS[4][1]) if first.supplier else [""],
                    5: _wrap(where.strip(), COLUMNS[5][1]) if where else [""]}
            height = max(len(v) for v in cols.values())
            for k in range(height):
                ln = VpLine()
                for c, v in cols.items():
                    ln.cells[c] = v[k] if k < len(v) else ""
                if k == 0:
                    ln.cells[QTY_FIRST] = ln.cells[QTY_LAST] = str(len(refs))
                lines.append(ln)
            n_rows += 1
    return Vp(lines, n_rows, len(good), refused, dup, [r for r in good if not good[r].name.strip()])


def number_lines(pages: list[list[VpLine]]) -> None:
    """«№ строки»: every line of every sheet numbered on, blank ones too (the form's own numbering)."""
    k = 0
    for page in pages:
        for ln in page:
            k += 1
            ln.cells[0] = str(k)


def paginate(lines: list[VpLine], first: int, following: int) -> list[list[VpLine]]:
    """Lines per sheet; a sheet neither starts nor ends with a blank line, a row's wrapped lines stay on one sheet."""
    pages: list[list[VpLine]] = []
    rest = list(lines)
    cap = first
    while rest:
        while rest and rest[0].blank:
            rest.pop(0)
        if not rest:
            break
        take = min(cap, len(rest))
        if take < len(rest):
            k = take
            while k > 1 and not rest[k].starts_row and not rest[k].blank:
                k -= 1
            take = k if k > 0 else take
        page = rest[:take]
        while page and page[-1].blank:
            page.pop()
        pages.append(page)
        rest = rest[take:]
        cap = following
    return pages
