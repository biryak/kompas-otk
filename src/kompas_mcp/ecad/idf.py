"""IDF 2.0/3.0 board file (.brd/.emn) reader: outline, holes, placements in mm. No KOMPAS."""
from __future__ import annotations

import shlex
from dataclasses import dataclass
from pathlib import Path

UNIT_MM = {"MM": 1.0, "THOU": 0.0254}
IDF_BOARD_EXT = (".emn", ".brd", ".idf", ".bdf")    # board files (asm_add_component builds a board unit from them)
KNOWN = {"HEADER", "BOARD_OUTLINE", "DRILLED_HOLES", "PLACEMENT"}


class IdfError(ValueError):
    """The file is not an IDF board file this reader understands; the message names the place."""


@dataclass(frozen=True)
class Hole:
    dia_mm: float
    x_mm: float
    y_mm: float
    plating: str
    assoc: str = "BOARD"           # the hole's owner part: BOARD, NOREFDES, PANEL or a designator (K7)
    kind: str = "OTHER"            # PIN, VIA, MTG, TOOL, OTHER
    owner: str = "UNOWNED"         # ECAD, MCAD, UNOWNED


@dataclass(frozen=True)
class Placement:
    package: str
    part: str
    refdes: str
    x_mm: float
    y_mm: float
    z_mm: float
    rot_deg: float
    side: str


@dataclass
class Board:
    name: str
    units: str
    thickness_mm: float
    outline: list[tuple[int, float, float, float]]  # loop, x_mm, y_mm, arc angle deg
    holes: list[Hole]
    placements: list[Placement]
    skipped: list[str]  # sections read past: they go to the answer, never silently
    outline_owner: str = "UNOWNED"   # ECAD | MCAD | UNOWNED (the .BOARD_OUTLINE line)


def _read(path: Path) -> str:
    raw = path.read_bytes()
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1251")


def _split(text: str) -> list[tuple[str, list[str], list[list[str]]]]:
    out: list[tuple[str, list[str], list[list[str]]]] = []
    name: str | None = None
    head: list[str] = []
    body: list[list[str]] = []
    for no, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.upper().startswith(".END_"):
            if name is None:
                raise IdfError(f"line {no}: {line} without its section")
            out.append((name, head, body))
            name = None
            continue
        if line.startswith(".") and name is None:
            toks = line[1:].split()
            name, head, body = toks[0].upper(), toks[1:], []
            continue
        if name is None:
            raise IdfError(f"line {no}: text outside a section")
        body.append(shlex.split(line, posix=True))
    if name is not None:
        raise IdfError(f"section .{name} is not closed")
    return out


def parse_board(path: str | Path) -> Board:
    secs = _split(_read(Path(path)))
    by = {}
    for name, head, body in secs:
        by.setdefault(name, []).append((head, body))
    if "HEADER" not in by or not by["HEADER"][0][1][0][0].upper().startswith("BOARD_FILE"):
        raise IdfError("no .HEADER with BOARD_FILE: not an IDF board file")
    hbody = by["HEADER"][0][1]
    name, units = hbody[1][0], hbody[1][1].upper()
    if units not in UNIT_MM:
        raise IdfError(f"units {units!r}: only MM and THOU")
    k = UNIT_MM[units]
    if "BOARD_OUTLINE" not in by:
        raise IdfError("no .BOARD_OUTLINE")
    ob = by["BOARD_OUTLINE"][0][1]
    oh = by["BOARD_OUTLINE"][0][0]
    owner = oh[0].upper() if oh and oh[0].upper() in ("ECAD", "MCAD", "UNOWNED") else "UNOWNED"
    thickness = float(ob[0][0]) * k
    outline = [(int(r[0]), float(r[1]) * k, float(r[2]) * k, float(r[3])) for r in ob[1:]]
    holes = [Hole(float(r[0]) * k, float(r[1]) * k, float(r[2]) * k, r[3].upper(),
                  *[str(v) for v in r[4:7]])
             for _h, b in by.get("DRILLED_HOLES", []) for r in b]
    places: list[Placement] = []
    for _h, b in by.get("PLACEMENT", []):
        if len(b) % 2:
            raise IdfError(".PLACEMENT has an odd number of lines")
        for a, p in zip(b[0::2], b[1::2], strict=True):
            z = float(p[2]) * k if len(p) >= 6 else 0.0
            rot, side = (p[3], p[4]) if len(p) >= 6 else (p[2], p[3])
            places.append(Placement(a[0], a[1], a[2], float(p[0]) * k, float(p[1]) * k, z,
                                    float(rot), side.upper()))
    skipped = sorted({n for n in by if n not in KNOWN})
    return Board(name, units, thickness, outline, holes, places, skipped, owner)
