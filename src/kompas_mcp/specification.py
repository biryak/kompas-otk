"""Specification (ГОСТ Р 2.106-2019) helpers that need no KOMPAS: section numbers of the default KOMPAS style and the
parser of KOMPAS's own specification xlsx export (s20)."""

from __future__ import annotations

from typing import Any

# ГОСТ Р 2.106-2019 sections as numbered by the default KOMPAS specification style (s20: parts = 20)
SPC_SECTIONS = {5: "Документация", 10: "Комплексы", 15: "Сборочные единицы", 20: "Детали",
                25: "Стандартные изделия", 30: "Прочие изделия", 35: "Материалы", 40: "Комплекты"}
XLSX_COLS = (("Поз", "position"), ("Обозн", "designation"), ("Наимен", "name"), ("Кол", "quantity"),
             ("Прим", "note"))


def positions_out_of_order(rows: list[dict[str, Any]]) -> list[str]:
    """Protocols 49, 50: KOMPAS numbers the positions of a sheet in the order of its rows. Rows listed with a number
    below an earlier one (13, 14, 17, 15, 16 ... of the answer right after spec_create) show numbering that is not
    final: the next change of the specification re-sorts and renumbers it. 'name (number after number)' per such row."""
    out: list[str] = []
    top = 0
    for r in rows:
        pos = str(r.get("position", "")).strip()
        if not pos.isdigit():
            continue
        if int(pos) < top:
            out.append(f"{r.get('name', '?')} ({pos} after {top})")
        top = max(top, int(pos))
    return out


def parse_spec_xlsx(grid: list[dict[int, str]]) -> list[dict[str, Any]] | None:
    """Rows of KOMPAS's specification xlsx (read_xlsx grid): header row, section title rows (only
    «Наименование»), item rows; a name-only row that is not a section continues the previous name. None when the
    layout is not recognised (the caller then falls back to the COM walk)."""
    if not grid:
        return None
    cols: dict[int, str] = {}
    for i, title in grid[0].items():
        key = next((k for p, k in XLSX_COLS if title.strip().startswith(p)), None)
        if key:
            cols[i] = key
    if not {"position", "designation", "name", "quantity"} <= set(cols.values()):
        return None
    sections = set(SPC_SECTIONS.values())
    out: list[dict[str, Any]] = []
    section = ""
    header = {i: v.strip() for i, v in grid[0].items()}
    for raw in grid[1:]:
        if {i: v.strip() for i, v in raw.items()} == header:     # the header repeated on a further sheet
            continue
        cells = {cols[i]: v.strip() for i, v in raw.items() if i in cols and v.strip()}
        if not cells:
            continue
        if set(cells) == {"name"}:
            if cells["name"] in sections:
                section = cells["name"]
            elif out:
                out[-1]["name"] = (out[-1].get("name", "") + " " + cells["name"]).strip()
            continue
        q = cells.pop("quantity", "")
        try:
            qty: Any = float(q.replace(",", ".")) if q else 0
            qty = int(qty) if float(qty).is_integer() else qty
        except ValueError:
            qty = q
        out.append({"section": section, **cells, "quantity": qty})
    return out
