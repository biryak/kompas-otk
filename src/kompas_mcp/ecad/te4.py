"""Таблица соединений (ТЭ4) of a scheme, ГОСТ 2.702-2011 п. 5.4.23–5.4.25: no KOMPAS.

The graphs (5.4.24): «Обозначение провода», «Откуда идет», «Куда поступает», «Данные провода», «Примечание»
(«Соединения» is the alternative to the two address graphs and is not used). Their sizes are recommended (5.4.24,
note 1) and the form is the scheme's developer's: the widths here are the server's, on the 5 mm grid of a drawing
table, 185 mm in all — the field of an A4 sheet, the separate document 5.4.23 allows. Separate wires go in ascending
order of their numbers (5.4.25).

The wires come from the nets of the scheme (scheme.nets): the pins of a net in their order, each joined to the next by
one wire, numbered 1, 2, … through the nets."""

from __future__ import annotations

from dataclasses import dataclass

COLUMNS = (("Обозначение\nпровода", 20.0), ("Откуда идет", 40.0), ("Куда поступает", 40.0),
           ("Данные провода", 60.0), ("Примечание", 25.0))
HEADER_MM = 15.0
LINE_MM = 8.0


@dataclass
class Te4Line:
    wire: str
    src: str
    dst: str
    data: str = ""
    note: str = ""

    def row(self) -> tuple[str, str, str, str, str]:
        return self.wire, self.src, self.dst, self.data, self.note


def te4_lines(nets: list[list[str]], data: str = "") -> list[Te4Line]:
    """One line per wire: a net of n pins gives n − 1 wires, pin k to pin k + 1."""
    out: list[Te4Line] = []
    for net in nets:
        for a, b in zip(net, net[1:], strict=False):
            out.append(Te4Line(str(len(out) + 1), a, b, data))
    return out


def paginate(lines: list[Te4Line], first: int, following: int) -> list[list[Te4Line]]:
    if first < 1 or following < 1:
        raise ValueError("a sheet must hold a line")
    pages, rest, cap = [], list(lines), first
    while rest:
        pages.append(rest[:cap])
        rest, cap = rest[cap:], following
    return pages
