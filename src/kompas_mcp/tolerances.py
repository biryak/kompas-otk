"""ISO/ГОСТ 25347 tolerance fields from KOMPAS's own database (read-only):
%ProgramData%\\ASCON\\KOMPAS-3D\\<ver>\\Databases\\tolerance.db.

Spike s11*: a variable's IVariable7.Tolerance='H7' is stored as text only — KOMPAS does not derive the deviations,
they must be written explicitly (HighDeviation/LowDeviation, mm). Part variables ignore tolerances altogether; only
feature variables (HasTolerance=True: hole diameter, extrusion depth, ...) keep them.
Tables `hole_<a>_<b>` / `shaft_<a>_<b>` cover sizes over a up to b mm; row = IT grade, column = fundamental
deviation letter (upper case = holes, lower case = shafts); a cell is "upper;lower" in micrometres.
"""

from __future__ import annotations

import os
import re
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

from .errors import Code, KompasMcpError

_FIELD_RE = re.compile(r"^([A-Za-z]{1,2})(\d{1,2}|01)$")


def find_db(version_hint: str | None = None) -> Path:
    env = os.environ.get("KOMPAS_MCP_TOLERANCE_DB")
    if env:
        return Path(env)
    base = Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "ASCON" / "KOMPAS-3D"
    cands = sorted(base.glob("*/Databases/tolerance.db"), key=lambda p: p.parts[-3])
    if version_hint:
        cands = [p for p in cands if p.parts[-3] == version_hint] or cands
    if not cands:
        raise KompasMcpError(Code.NOT_FOUND, "KOMPAS tolerance database (tolerance.db) not found",
                             hint=f"expected under {base}; set KOMPAS_MCP_TOLERANCE_DB")
    return cands[-1]


def resolve(field: str, nominal_mm: float, db: Path | None = None) -> dict[str, Any]:
    """'H7' at 50 -> {'upper_mm': 0.025, 'lower_mm': 0.0, 'kind': 'hole', ...}."""
    db = db or find_db()
    m = _FIELD_RE.match(field.strip())
    if not m:
        raise KompasMcpError(Code.VALIDATION, f"bad tolerance field {field!r}", hint="e.g. H7, h6, js9, k6, F8")
    letters, grade = m.group(1), m.group(2)
    kind = "hole" if letters[0].isupper() else "shaft"
    col = letters.upper() if kind == "hole" else letters.lower()
    d = abs(float(nominal_mm))
    with closing(sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)) as con:
        classes = {n for (n,) in con.execute(f"select name from {'Hole' if kind == 'hole' else 'Shaft'}"
                                             "ToleranceClasses")}
        if f"{col}{grade}" not in classes:
            raise KompasMcpError(Code.VALIDATION, f"{field!r} is not a {kind} tolerance field in KOMPAS",
                                 hint="hole fields are upper case (H7), shaft fields lower case (h6)")
        table = None
        for (name,) in con.execute("select name from sqlite_master where type='table'"):
            nums = re.fullmatch(rf"{kind}_(\d+)_(\d+)", name)
            if nums and int(nums[1]) < d <= int(nums[2]):
                table = name
                break
        if table is None:
            raise KompasMcpError(Code.VALIDATION, f"no KOMPAS tolerance table for size {d} mm")
        row = con.execute(f'select "{col}" from "{table}" where number=?', (grade,)).fetchone()
    if not row or not row[0] or ";" not in str(row[0]):
        raise KompasMcpError(Code.VALIDATION, f"{field} is not defined for size {d} mm in KOMPAS's table")
    up, lo = (float(x) / 1000.0 for x in str(row[0]).split(";"))
    return {"field": f"{col}{grade}", "kind": kind, "nominal_mm": d, "upper_mm": up, "lower_mm": lo,
            "table": table}
