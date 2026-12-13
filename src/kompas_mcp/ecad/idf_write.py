"""IDF 3.0 board file writer (the way back to ECAD): outline, holes, placements. No KOMPAS.

Writes no local path, no user or machine name: the header names the program only (as `export` does for STEP).
"""

from __future__ import annotations

import datetime as _dt
from pathlib import Path

from kompas_mcp.ecad.idf import UNIT_MM, Board


def _q(text: str) -> str:
    return f'"{text}"' if (not text or any(c.isspace() for c in text)) else text


def _n(v: float) -> str:
    return f"{v:.6f}".rstrip("0").rstrip(".") if v != int(v) else f"{v:.1f}"


def write_board(board: Board, path: str | Path, units: str = "MM") -> Path:
    units = units.upper()
    k = 1.0 / UNIT_MM[units]
    stamp = _dt.datetime.now(_dt.timezone.utc).strftime("%Y/%m/%d.%H:%M:%S")
    lines = [".HEADER", f'BOARD_FILE 3.0 "kompas-mcp" {stamp} 1', f"{_q(board.name)} {units}", ".END_HEADER",
             f".BOARD_OUTLINE {board.outline_owner}", _n(board.thickness_mm * k)]   # pass 69 F69-A2: was OWNED
    lines += [f"{loop} {_n(x * k)} {_n(y * k)} {_n(a)}" for loop, x, y, a in board.outline]
    lines += [".END_BOARD_OUTLINE", ".DRILLED_HOLES"]
    lines += [f"{_n(h.dia_mm * k)} {_n(h.x_mm * k)} {_n(h.y_mm * k)} {h.plating} {_q(h.assoc)} {h.kind} {h.owner}"
              for h in board.holes]
    lines += [".END_DRILLED_HOLES", ".PLACEMENT"]
    for p in board.placements:
        lines.append(f"{_q(p.package)} {_q(p.part)} {_q(p.refdes)}")
        lines.append(f"{_n(p.x_mm * k)} {_n(p.y_mm * k)} {_n(p.z_mm * k)} {_n(p.rot_deg)} {p.side} PLACED")
    lines.append(".END_PLACEMENT")
    out = Path(path)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out
