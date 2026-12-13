"""ПЭ3 (перечень элементов, ГОСТ 2.701-2008, форма 1) laid out as lines of a table: no KOMPAS. Р18 (owner 03.12): the
list is a drawing table on A4 sheets, because the KOMPAS ПЭ3 styles drop «Кол.» of a row with no scheme geometry
(s252e).

Rules (ГОСТ 2.701-2008 п. 5.6): elements in groups by letter code, in the order of the codes, inside a group by
number; elements of one name with consecutive numbers in one line — two as «R1, R2», three and more as «R1…R3» — with
their quantity; one blank line between letter groups (room for changes); a name longer than the column goes on to the
next lines of the same row."""

from __future__ import annotations

import textwrap
from dataclasses import dataclass, field

from .refdes import duplicates, sort_refdes, split_refdes

# form 1 of ГОСТ 2.701-2008: column widths, mm (sum 185 = the A4 field inside the frame), header 15, lines 8
COLUMNS = (("Поз. обозна-\nчение", 20.0), ("Наименование", 110.0), ("Кол.", 10.0), ("Примечание", 45.0))
HEADER_MM = 15.0
LINE_MM = 8.0
NAME_CHARS = 38             # letters in 110 mm (s263: 44 wide ones get squeezed; pass 66: 40 touch the edge)
NOTE_CHARS = 15
ADJUST_NOTE = "Подбирают при регулировании"     # a designator with «*» (ГОСТ 2.702: elements chosen at adjustment)


@dataclass
class Pe3Line:
    ref: str = ""
    name: str = ""
    qty: str = ""
    note: str = ""

    @property
    def blank(self) -> bool:
        return not (self.ref or self.name or self.qty or self.note)


@dataclass
class Pe3:
    lines: list[Pe3Line]
    elements: int                                   # designators listed
    refused: list[str] = field(default_factory=list)       # not «letter code + number»: left out, said
    duplicates: list[str] = field(default_factory=list)    # met more than once: listed once, said
    without_name: list[str] = field(default_factory=list)  # no name in the source: listed with an empty name, said


def _wrap(text: str, width: int) -> list[str]:
    return textwrap.wrap(text, width=width, break_long_words=True, break_on_hyphens=False) or [""]


def _refs_text(run: list[str]) -> str:
    if len(run) == 1:
        return run[0]
    if len(run) == 2:
        return f"{run[0]}, {run[1]}"
    return f"{run[0]}…{run[-1]}"


def pe3_lines(items: list[tuple[str, str, str]]) -> Pe3:
    """items: (designator, name, note). Returns the table lines in ГОСТ order with runs, quantities and blank lines
    between letter groups."""
    refused, good, star = [], {}, set()
    for ref, name, note in items:
        r = ref.strip().upper()
        base = r.rstrip("*")            # «R4*»: chosen at adjustment — listed with its star and a note (pass 66)
        try:
            split_refdes(base)
        except ValueError:
            refused.append(ref)
            continue
        if base != r:
            star.add(base)
            note = note or ADJUST_NOTE
        good.setdefault(base, (name.strip(), (note or "").strip()))
    dup = duplicates([ref.strip().upper().rstrip("*") for ref, _, _ in items
                      if ref.strip().upper().rstrip("*") in good])
    order = sort_refdes(list(good))
    lines: list[Pe3Line] = []
    run: list[str] = []
    last_code = None

    def flush() -> None:
        if not run:
            return
        name, note = good[run[0]]
        names, notes = _wrap(name, NAME_CHARS), _wrap(note, NOTE_CHARS) if note else [""]
        shown = _refs_text([f"{r}*" if r in star else r for r in run])
        for k in range(max(len(names), len(notes))):
            lines.append(Pe3Line(shown if k == 0 else "", names[k] if k < len(names) else "",
                                 str(len(run)) if k == 0 else "", notes[k] if k < len(notes) else ""))
        run.clear()

    for ref in order:
        code, no = split_refdes(ref)
        prev = split_refdes(run[-1]) if run else None
        same = (prev is not None and prev[0] == code and prev[1] is not None and no is not None
                and prev[1] + 1 == no and good[run[-1]] == good[ref])
        if not same:
            flush()
            if last_code is not None and code != last_code:
                lines.append(Pe3Line())
        run.append(ref)
        last_code = code
    flush()
    return Pe3(lines, len(order), refused, dup, [r for r in order if not good[r][0]])


def paginate(lines: list[Pe3Line], first: int, following: int) -> list[list[Pe3Line]]:
    """Lines per sheet: `first` on the first sheet (form 2 title block), `following` on the others (form 2а). A
    sheet neither starts nor ends with a blank line; a name continued on the next lines is not torn between sheets
    when it fits on one."""
    pages: list[list[Pe3Line]] = []
    rest = list(lines)
    cap = first
    while rest:
        while rest and rest[0].blank:
            rest.pop(0)
        if not rest:
            break
        take = min(cap, len(rest))
        if take < len(rest):
            k = take                    # do not tear a row: step back to the line that starts it
            while k > 1 and not rest[k].ref and not rest[k].blank:
                k -= 1
            take = k if k > 0 else take
        page = rest[:take]
        while page and page[-1].blank:
            page.pop()
        pages.append(page)
        rest = rest[take:]
        cap = following
    return pages


@dataclass
class Pe3Row:
    """One element row of a ПЭ3 read back: its designators, its name (continuation lines joined) and «Кол.»."""
    text: str                               # the «Поз. обозначение» cell as written
    refs: list[str]                         # expanded; [] when the cell is not designators
    name: str = ""
    qty: int | None = None                  # None: empty or not a number


def pe3_read(rows: list[tuple[str, str, str, str]]) -> list[Pe3Row]:
    """The reverse of pe3_lines: table rows (designator, name, quantity, note) -> element rows. Header rows (the
    form's column titles) and blank lines are skipped; a line with no designator and no quantity continues the name
    of the row above (a name wrapped over lines)."""
    from .refdes import expand_runs
    out: list[Pe3Row] = []
    for ref, name, qty, _note in rows:
        ref, name, qty = (ref or "").strip(), (name or "").strip(), (qty or "").strip()
        if ref.replace("\n", "").replace("-", "").lower().startswith("поз") or name == "Наименование":
            continue
        if not ref and not qty:
            if name and out:
                out[-1].name = f"{out[-1].name} {name}".strip()
            continue
        try:
            refs = expand_runs(ref)
        except ValueError:
            refs = []
        out.append(Pe3Row(ref, refs, name, int(qty) if qty.isdigit() else None))
    return out
