"""IDF 2.0/3.0 library file (.pro/.emp) reader: package outlines and heights in mm. No KOMPAS."""

from __future__ import annotations

import shlex
from dataclasses import dataclass, field
from pathlib import Path

from kompas_mcp.ecad.idf import UNIT_MM, IdfError, _read, _split

KINDS = ("ELECTRICAL", "MECHANICAL")


@dataclass
class Package:
    package: str
    part: str
    kind: str  # ELECTRICAL | MECHANICAL
    height_mm: float
    outline: list[tuple[int, float, float, float]]  # loop, x_mm, y_mm, arc angle deg
    props: dict[str, str] = field(default_factory=dict)


def parse_library(path: str | Path) -> dict[tuple[str, str], Package]:
    """Packages by (package, part) — the pair a board's .PLACEMENT names."""
    secs = _split(_read(Path(path)))
    if not secs or secs[0][0] != "HEADER" or not secs[0][2] or not secs[0][2][0][0].upper().startswith("LIBRARY_FILE"):
        raise IdfError("no .HEADER with LIBRARY_FILE: not an IDF library file")
    out: dict[tuple[str, str], Package] = {}
    for name, _head, body in secs[1:]:
        if name not in KINDS:
            continue
        if not body or len(body[0]) < 4:
            raise IdfError(f".{name}: the first line must be 'package part units height'")
        pkg, part, units, height = body[0][:4]
        k = UNIT_MM.get(units.upper())
        if k is None:
            raise IdfError(f".{name} {pkg}: units {units!r}: only MM and THOU")
        outline: list[tuple[int, float, float, float]] = []
        props: dict[str, str] = {}
        for row in body[1:]:
            if row[0].upper() == "PROP":
                props[row[1] if len(row) > 1 else ""] = row[2] if len(row) > 2 else ""
                continue
            outline.append((int(row[0]), float(row[1]) * k, float(row[2]) * k, float(row[3])))
        out[(pkg, part)] = Package(pkg, part, name, float(height) * k, outline, props)
    return out


def find_package(lib: dict[tuple[str, str], Package], package: str, part: str) -> tuple[Package | None, bool]:
    """The library entry of a placement and whether it is exact.

    Some exporters (Protel, OrCAD samples) write one entry per package, not per (package, part): then the
    package's entry stands in and the second value is False — the caller says so in its answer.
    """
    hit = lib.get((package, part))
    if hit is not None:
        return hit, True
    same = [p for (pkg, _part), p in lib.items() if pkg == package]
    return (same[0], False) if same else (None, False)


def write_library_subset(src: str | Path, keep: set[tuple[str, str]], out: str | Path) -> list[tuple[str, str]]:
    """The entries of library `src` whose (package, part) is in `keep`, copied as they are (the header too) into
    `out` — the .emp an exported board names (pass 69: ECAD and the reader need it next to the .emn). The pairs
    written, in the source's order."""
    text = _read(Path(src))
    blocks: list[list[str]] = []
    cur: list[str] | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if cur is None:
            if line.startswith(".") and not line.upper().startswith(".END_"):
                cur = [raw]
            continue
        cur.append(raw)
        if line.upper().startswith(".END_"):
            blocks.append(cur)
            cur = None
    if not blocks or not blocks[0][0].strip().upper().startswith(".HEADER"):
        raise IdfError("no .HEADER: not an IDF library file")
    kept, lines = [], list(blocks[0])
    for b in blocks[1:]:
        if b[0].strip()[1:].split()[0].upper() not in KINDS or len(b) < 3:
            continue
        toks = shlex.split(b[1].strip(), posix=True)
        if len(toks) >= 2 and (toks[0], toks[1]) in keep:
            kept.append((toks[0], toks[1]))
            lines += b
    Path(out).write_text(chr(10).join(lines) + chr(10), encoding="utf-8")
    return kept
