"""KOMPAS's plain «Плотность материалов» table: `<install>\\Sys\\GRAPHIC.DNS` (owner decision Р7, 30.11).

The file is UTF-16 text: `{ group` / `}` lines and `name = density|kind` rows. It is what
IApplicationDialogs.ChoiceMaterial shows (the fallback of material_pick, spike s07), so a name from here is a name
KOMPAS itself would write. The server reads it on demand (cached by mtime), never copies it into the user's
materials_seen.json and never ships a copy. A missing or damaged file gives an empty table and a reason, not an
exception: the handbook picked by the user and the materials of opened models keep working.
"""

from __future__ import annotations

import functools
import hashlib
import math
import os
import re
from pathlib import Path
from typing import Any

SOURCE = "density_table"
SOURCE_RU = "таблица плотностей КОМПАС (Sys\\GRAPHIC.DNS)"
FILE_NAME = "graphic.dns"
MAX_DENSITY = 30.0              # g/cm³: osmium is 22.6; a bigger number is a damaged row, not a material

_ROW = re.compile(r"^(?P<name>.*\S)\s*=\s*(?P<dens>\d+(?:[.,]\d+)?)\s*(?:\|\s*\d+)?\s*$")
_GROUP = re.compile(r"^\{\s*(?P<title>.*?)\s*$")


def norm(text: str) -> str:
    """Search form: case, ё and runs of spaces do not matter («Сталь 10  ГОСТ» finds «Сталь 10 ГОСТ»). Never used
    for a stored name: «Сталь 10␣␣ГОСТ» (7.82, ПОЛИНОМ) and «Сталь 10␣ГОСТ» (7.856) are different materials."""
    return " ".join((text or "").casefold().replace("ё", "е").split())


def make_id(name: str, density: float | None = None) -> str:
    """'gd-' + name hash; the second row of the same name with another density hashes the density too."""
    key = name if density is None else f"{name}|{density!r}"
    return "gd-" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:8]


def decode(raw: bytes) -> str:
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16")
    if b"\x00" in raw[:64]:
        return raw.decode("utf-16-le")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1251")


def parse(text: str) -> tuple[list[dict[str, Any]], int]:
    """(entries in file order, number of non-empty lines that are neither a group line nor a valid row)."""
    out: list[dict[str, Any]] = []
    first: dict[str, float] = {}                    # name -> density of its first row
    seen_pairs: set[tuple[str, float]] = set()
    path: list[str] = []
    skipped = 0
    for line in text.replace("﻿", "").splitlines():
        s = line.strip()
        if not s:
            continue
        g = _GROUP.match(s)
        if g:
            path.append(g.group("title"))
            continue
        if "}" in s and "=" not in s:               # the closing line; a stray character in front of it is noise
            if path:
                path.pop()
            continue
        m = _ROW.match(s)
        if not m:
            skipped += 1
            continue
        name = m.group("name").strip()
        try:
            dens = float(m.group("dens").replace(",", "."))
        except ValueError:
            skipped += 1
            continue
        if not math.isfinite(dens) or not 0 < dens <= MAX_DENSITY:
            skipped += 1
            continue
        if (name, dens) in seen_pairs:              # the same row twice
            continue
        seen_pairs.add((name, dens))
        mid = make_id(name) if name not in first else make_id(name, dens)
        first.setdefault(name, dens)
        out.append({"material_id": mid, "kompas_name": name, "density_g_cm3": dens, "source": SOURCE,
                    "status": SOURCE, "source_ru": SOURCE_RU, "group": " / ".join(path)})
    return out, skipped


class Table:
    def __init__(self, items: list[dict[str, Any]], reason: str = "", path: Path | None = None, skipped: int = 0):
        self.items, self.reason, self.path, self.skipped = items, reason, path, skipped
        self.by_id = {m["material_id"]: m for m in items}
        self.keys = {(m["kompas_name"], m["density_g_cm3"]) for m in items}
        self.names = {m["kompas_name"] for m in items}
        self._norm = [(norm(m["kompas_name"]), m) for m in items]

    def search(self, query: str) -> list[dict[str, Any]]:
        q = norm(query)
        return [m for n, m in self._norm if not q or q in n or query == m["material_id"]]


EMPTY = Table([], "the density table is not read")


@functools.cache
def _installed_table() -> Path | None:
    """The table of the installed KOMPAS, found once (perf 29cd33f P3: the registry and the Sys folder cost 0.8 ms a
    read); a missing install is not cached for good — it is looked for again on the next call."""
    try:                                            # like threads.find_db: the install found through the registry
        from .com.install import find_install
        sys_dir = find_install().exe.parent.parent / "Sys"
    except Exception:  # noqa: BLE001 - no KOMPAS on this machine, or no registry: an empty table
        return None
    try:
        return next((p for p in sys_dir.iterdir() if p.name.lower() == FILE_NAME), sys_dir / "GRAPHIC.DNS")
    except OSError:
        return sys_dir / "GRAPHIC.DNS"


def table_path() -> Path | None:
    env = os.environ.get("KOMPAS_MCP_DENSITY_TABLE")
    if env:
        return Path(env)
    found = _installed_table()
    if found is None:
        _installed_table.cache_clear()
    return found


_cache: dict[Path, tuple[tuple[int, int], Table]] = {}


def load(path: Path | None = None) -> Table:
    """The table, re-read only when the file changed. Never raises."""
    p = path or table_path()
    if p is None:
        return Table([], "KOMPAS installation not found: the density table could not be located")
    try:
        st = p.stat()
    except OSError:
        return Table([], f"{p} not found", p)
    stamp = (st.st_mtime_ns, st.st_size)
    hit = _cache.get(p)
    if hit and hit[0] == stamp:
        return hit[1]
    try:
        items, skipped = parse(decode(p.read_bytes()))
    except (OSError, UnicodeError, ValueError) as e:
        tab = Table([], f"{p} could not be read: {type(e).__name__}", p)
    else:
        reason = "" if items else f"{p} holds no material rows"
        tab = Table(items, reason, p, skipped)
    _cache[p] = (stamp, tab)
    return tab
