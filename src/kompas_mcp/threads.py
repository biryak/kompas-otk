"""Thread standards from KOMPAS's own database (read-only):
%ProgramData%\\ASCON\\KOMPAS-3D\\<ver>\\Databases\\thread.db.

Spike s09c (KOMPAS 25): IThreadsParameters.Init(StandardFileName=<table name of thread.db>, d, p) fills the
standard and designation («M8», «Метрическая резьба ГОСТ 24705-2004 (ISO 724:1993)»); display names or the file
path are accepted silently but leave the thread without a standard. So the server resolves designations here and
passes the table name. No own thread list: what is not in KOMPAS's database is not offered.
"""

from __future__ import annotations

import os
import re
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

from .errors import Code, KompasMcpError

METRIC = "cil1_24705-2004"            # «Метрическая резьба ГОСТ 24705-2004 (ISO 724:1993)» — all pitches
METRIC_COARSE = "cil0_24705-2004 coarse"
_METRIC_RE = re.compile(r"^M(\d+(?:\.\d+)?)(?:X(\d+(?:\.\d+)?))?$")


def find_db(version_hint: str | None = None) -> Path:
    env = os.environ.get("KOMPAS_MCP_THREAD_DB")
    if env:
        return Path(env)
    base = Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "ASCON" / "KOMPAS-3D"
    cands = sorted(base.glob("*/Databases/thread.db"), key=lambda p: p.parts[-3])
    if version_hint:
        cands = [p for p in cands if p.parts[-3] == version_hint] or cands
    if not cands:
        raise KompasMcpError(Code.NOT_FOUND, "KOMPAS thread database (thread.db) not found",
                             hint=f"expected under {base}; set KOMPAS_MCP_THREAD_DB")
    return cands[-1]


def _normalise(designation: str) -> str:
    s = designation.strip().upper().replace(" ", "").replace(",", ".")
    s = s.replace("М", "M").replace("Х", "X").replace("×", "X").replace("*", "X")  # Cyrillic М/Х
    return s


def _connect(db: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)


def standards(db: Path) -> list[dict[str, Any]]:
    with closing(_connect(db)) as con:
        return [{"table": t, "name": n, "conic": bool(c)}
                for t, n, c in con.execute("select tablename, displayname, cone from description order by n")]


def resolve(designation: str, standard: str | None = None, db: Path | None = None) -> dict[str, Any]:
    """'M8' -> coarse pitch, 'M20x1.5' -> fine; other standards by exact title within `standard` (table name)."""
    db = db or find_db()
    s = _normalise(designation)
    with closing(_connect(db)) as con:
        names = dict(con.execute("select tablename, displayname from description"))
        table = standard or METRIC
        if table not in names:
            raise KompasMcpError(Code.VALIDATION, f"unknown thread standard {table!r}",
                                 hint="one of: " + "; ".join(f"{k} ({v})" for k, v in names.items()))
        m = _METRIC_RE.match(s)
        row = None
        if m and table == METRIC:
            d = float(m.group(1))
            p = float(m.group(2)) if m.group(2) else None
            if p is None:
                r = con.execute(f'select p from "{METRIC_COARSE}" where d=?', (d,)).fetchone()
                p = r[0] if r else None
            if p is not None:
                row = con.execute(f'select d, p, d1, title from "{table}" where d=? and abs(p-?)<1e-9',
                                  (d, p)).fetchone()
        else:
            for d, p, d1, title in con.execute(f'select d, p, d1, title from "{table}"'):
                if _normalise(title) == s:
                    row = (d, p, d1, title)
                    break
        if row is None:
            near = []
            if m:
                near = [t for (t,) in con.execute(f'select title from "{table}" where d=?', (float(m.group(1)),))]
            raise KompasMcpError(Code.VALIDATION, f"thread {designation!r} is not in KOMPAS standard {names[table]!r}",
                                 hint=("available: " + ", ".join(near)) if near else
                                 "check the designation (e.g. M8, M20x1.5) or pass another standard",
                                 details={"standard": table})
    d, p, d1, title = row
    d1 = float(d1)
    exact = float(d) - 1.0825317547305482 * float(p)        # ISO 724: D1 = D − 5/8·H, H = √3/2·P
    if abs(exact - d1) < 1e-3:
        # protocol 53 (V65: M20 — the table's 17.294, KOMPAS's own threaded hole 17.2936706 in both samples, −0.273
        # mm³ an operation): the table rounds the ISO minor diameter, KOMPAS builds the exact one
        d1 = exact
    return {"designation": title, "d": float(d), "p": float(p), "d1": d1, "table": table,
            "standard": names[table]}
