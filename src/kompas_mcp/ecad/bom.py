"""BOM reader: the BOM exports of P-CAD, Protel, Altium, OrCAD, Mentor and Cadence (the seven KOMPAS samples) into
one row per reference designator. No KOMPAS.

Every dialect becomes a table (header + rows); columns are mapped by name. Columns that map to nothing are kept per
row in `extra` and listed in `skipped_columns` — never dropped silently.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path

# canonical field -> header names (upper case) in priority order
COLUMNS: dict[str, tuple[str, ...]] = {
    # KiCad writes «Reference(s)», Delta Design (the owner's ECAD) — Russian headers; both are mapped like the rest
    "refdes": ("REFDES", "DESIGNATOR", "COMPONENTS", "REFERENCE", "REFS", "REF", "ПОЗ. ОБОЗН.",
               "ПОЗ. ОБОЗНАЧЕНИЕ", "ПОЗИЦИОННОЕ ОБОЗНАЧЕНИЕ"),
    # the full name (with the supply document) first: ПЭ3 «Наименование» is the element's name, not its value (pass 66)
    "name": ("DESCRIPTION", "COMPONENTNAME", "COMMENT", "PART NUMBER", "MFG ID", "COMP_DEVICE_TYPE",
             "НАИМЕНОВАНИЕ", "НАИМЕНОВАНИЕ ЭРИ"),
    "pattern": ("PATTERNNAME", "PATTERN", "PACKAGE", "FOOTPRINT", "ATTRIBUTES", "SYM_NAME", "КОРПУС",
                "ПОСАДОЧНОЕ МЕСТО"),
    # KiCad's BOM export names the value/designation column «Designation» while its designators are «Designator»
    "value": ("VALUE", "COMP_VALUE", "НОМИНАЛ", "DESIGNATION"),
    "count": ("COUNT", "QUANTITY", "QTY", "КОЛИЧЕСТВО", "КОЛ."),
    "height": ("COMPONENTHEIGHT",),
}
_RANGE = re.compile(r"^[A-ZА-Я]+\d+-[A-ZА-Я]*\d+$", re.I)


class BomError(ValueError):
    """The file is not a BOM this reader understands; the message lists what it saw."""


@dataclass
class BomRow:
    refdes: str
    name: str
    pattern: str
    value: str
    height_mm: float | None
    extra: dict[str, str] = field(default_factory=dict)


@dataclass
class Bom:
    dialect: str
    rows: list[BomRow]
    skipped_columns: list[str]
    declared_count: int | None  # sum of the file's own count column, None when it has none
    stated_total: int | None = None  # a total line of the file (Mentor), when it has one
    without_refdes: list[list[str]] = field(default_factory=list)  # data rows with no designator: for the answer


def _read(path: Path) -> str:
    raw = path.read_bytes()
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1251")


class _Cells(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.rows: list[list[str]] = []
        self._cell: list[str] | None = None

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag == "tr":
            self._close()  # a cell left open by the row above belongs to that row
            self.rows.append([])
        elif tag in ("td", "th"):
            self._close()
            self._cell = []

    def handle_endtag(self, tag: str) -> None:
        if tag in ("td", "th", "tr"):
            self._close()

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell.append(data)

    def _close(self) -> None:
        if self._cell is not None and self.rows:
            self.rows[-1].append(" ".join("".join(self._cell).replace("\xa0", " ").split()))
        self._cell = None


def _is_header(cells: list[str]) -> bool:
    up = {c.strip().upper() for c in cells}
    return any(n in up for n in COLUMNS["refdes"])


def _table_html(text: str) -> tuple[list[str], list[list[str]]]:
    p = _Cells()
    p.feed(text)
    p._close()
    for i, row in enumerate(p.rows):
        if _is_header(row):
            return row, [r for r in p.rows[i + 1:] if any(c.strip() for c in r)]
    raise BomError("HTML: no table row names a reference designator column")


def _table_fixed(lines: list[str], at: int) -> tuple[list[str], list[list[str]]]:
    head = lines[at]
    starts = [m.start() for m in re.finditer(r"(?:(?<=\s\s)|^)\S", head)]
    names = [head[a:b].strip() for a, b in zip(starts, starts[1:] + [None], strict=True)]
    ri = [n.upper() for n in names].index("REFDES")
    rows: list[list[str]] = []
    for line in lines[at + 1:]:
        if not line.strip():
            continue
        cells = [line[a:b].strip() if b else line[a:].strip() for a, b in zip(starts, starts[1:] + [None],
                                                                             strict=True)]
        if not cells[0] and rows:  # continuation: more designators of the row above, and the second line of a
            for k, c in enumerate(cells):  # cell (OrCAD: the value under «Attributes», pass 66 F-B1)
                if c:
                    sep = " " if k == ri else "\n"
                    rows[-1][k] = f"{rows[-1][k]}{sep}{c}" if rows[-1][k] else c
            continue
        rows.append(cells)
    return names, rows


def _table_delimited(lines: list[str]) -> tuple[list[str], list[list[str]]]:
    for i, line in enumerate(lines):
        delim = ";" if line.count(";") > line.count(",") else ","
        cells = next(csv.reader([line], delimiter=delim))
        if _is_header(cells):
            body = csv.reader(io.StringIO("\n".join(lines[i + 1:])), delimiter=delim)
            return cells, [r for r in body if any(c.strip() for c in r)]
    raise BomError("no header line with a reference designator column (RefDes, Designator, Components)")


def _dialect(header: list[str], kind: str) -> str:
    up = {h.strip().upper() for h in header}
    if kind != "delimited":
        return kind
    if up & {"REFERENCE", "REFS", "REF"}:
        return "kicad"
    if any(h.startswith(("ПОЗ", "НАИМЕНОВАНИЕ", "КОРПУС", "КОЛИЧЕСТВО")) for h in up):
        return "delta"
    if "COMPONENTNAME" in up:
        return "pcad"
    if "DESIGNATOR" in up:
        return "altium"
    if "COMPONENTS" in up:
        return "protel"
    return "csv"


def _split_refdes(text: str) -> list[str]:
    out = [t for t in re.split(r"[,;\s]+", text) if t]
    ranges = [t for t in out if _RANGE.match(t)]
    if ranges:                      # KiCad's «C1-C4» groups: expand, every reader downstream expects single ones
        out = [x for x in out if x not in ranges]
        for r in ranges:
            m = re.match(r"^([A-ZА-Я]+)(\d+)-([A-ZА-Я]*)(\d+)$", r, re.I)
            if m is None:
                raise BomError(f"cannot expand the designator range {r!r}")
            prefix, a, prefix2, b = m.group(1), int(m.group(2)), m.group(3), int(m.group(4))
            if prefix2 and prefix2.upper() != prefix.upper():
                raise BomError(f"the designator range {r!r} crosses prefixes")
            if b < a or b - a > 999:
                raise BomError(f"the designator range {r!r} is not an increasing run")
            out += [f"{prefix}{k}" for k in range(a, b + 1)]
    return out


def parse_bom(path: str | Path) -> Bom:
    text = _read(Path(path))
    lines = text.splitlines()
    if re.search(r"<table", text, re.I):
        header, rows, kind = *_table_html(text), "html"
    else:
        fixed = next((i for i, ln in enumerate(lines) if re.match(r"\s*Item\s{2,}", ln) and "RefDes" in ln), None)
        if fixed is not None:
            header, rows, kind = *_table_fixed(lines, fixed), "orcad"
        else:
            header, rows, kind = *_table_delimited(lines), "delimited"
    up = [h.strip().upper() for h in header]
    col: dict[str, int] = {}
    for key, names in COLUMNS.items():
        hit = next((up.index(n) for n in names if n in up), None)
        if hit is not None:
            col[key] = hit
    if "refdes" not in col:
        raise BomError(f"no reference designator column among {header}")
    name_cols = [up.index(n) for n in COLUMNS["name"] if n in up]
    used = set(col.values()) | set(name_cols)
    skipped = [header[i] for i in range(len(header)) if i not in used and header[i].strip() not in ("", "#", "Item")]
    kept = set(skipped) | {header[i] for i in name_cols}  # unpicked name columns stay per row too

    def cell(row: list[str], i: int | None) -> str:
        return row[i].strip() if i is not None and i < len(row) else ""

    out: list[BomRow] = []
    declared: int | None = 0 if "count" in col else None
    total: int | None = None
    lost: list[list[str]] = []
    for row in rows:
        if not cell(row, col["refdes"]):
            others = [cell(row, i) for i in range(len(row)) if i != col.get("count")]
            if "count" in col and cell(row, col["count"]) and not any(others):
                total = int(float(cell(row, col["count"]).replace(",", ".")))
            else:
                lost.append(row)
            continue
        if declared is not None and cell(row, col["count"]):
            declared += int(float(cell(row, col["count"]).replace(",", ".")))
        name = next((cell(row, i) for i in name_cols if cell(row, i)), "")
        extra = {header[i]: cell(row, i) for i in range(len(header)) if header[i] in kept and cell(row, i)}
        raw_h = cell(row, col.get("height"))
        if raw_h:
            extra["height_raw"] = raw_h  # units of the BOM's height are not stated in the file: never guessed
        pattern, value = cell(row, col.get("pattern")), cell(row, col.get("value"))
        if "\n" in pattern and not value:          # OrCAD «Attributes»: package, then the value on the next line
            pattern, value = pattern.split("\n", 1)
        pattern, value, name = (" ".join(x.split()) for x in (pattern, value, name))
        for ref in _split_refdes(cell(row, col["refdes"])):
            out.append(BomRow(ref, name, pattern, value, None, dict(extra)))
    if not out:
        raise BomError("the table has no rows with reference designators")
    return Bom(_dialect(header, kind), out, skipped, declared, total, lost)
