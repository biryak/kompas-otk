"""The catalogue of a KOMPAS fragment library (.lfr, plan 10-И П7, Э16, s273): its folders and fragments read from
the file, no KOMPAS. A fragment is inserted by «<library>|<folder>|…|<fragment>» (s273: the form KOMPAS takes in
IInsertionsManager.AddDefinition and ksExistFragmentInLibrary; «\\» or «/» between the parts are not found).

The catalogue sits at the end of the file as records «06 01 <parent i16> <kind> 01 <length i16> <name cp1251>»:
kind 4 — a folder, 8 — a fragment; a folder's own number is the parent of the record right after it (its «Comments
file», kind 1). s273: every path read here is found by ksExistFragmentInLibrary in the four libraries of KOMPAS v25."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

FOLDER, FRAGMENT = 4, 8
_REC = re.compile(rb"\x06\x01(..)([\x01\x04\x08])\x01(..)", re.S)
ROWS = 40
_CAT: dict[tuple[str, float], list[Entry]] = {}   # perf d0b1f84 P3: a library's catalogue per (path, mtime)


@dataclass(frozen=True)
class Entry:
    path: str          # «folder|…|fragment»
    kind: int


def catalogue(data: bytes) -> list[Entry]:
    """The fragments (and folders) of a library, in the file's order."""
    recs: list[tuple[int, int, str]] = []          # parent, kind, name
    for m in _REC.finditer(data):
        n = int.from_bytes(m.group(3), "little")
        if not 1 <= n <= 255:
            continue
        raw = data[m.end():m.end() + n]
        if len(raw) < n:
            continue
        name = raw.decode("cp1251", "replace")
        if any(ord(c) < 32 for c in name) or "|" in name:
            continue
        recs.append((int.from_bytes(m.group(1), "little"), m.group(2)[0], name))
    paths: dict[int, str] = {0: ""}
    out: list[Entry] = []
    for i, (parent, kind, name) in enumerate(recs):
        if kind == 1 or parent not in paths:
            continue
        path = f"{paths[parent]}|{name}" if paths[parent] else name
        if kind == FOLDER:
            nxt = recs[i + 1] if i + 1 < len(recs) else None
            if nxt is None or nxt[1] != 1:
                continue
            paths[nxt[0]] = path
        out.append(Entry(path, kind))
    return out


def catalogue_of(p: Path) -> list[Entry]:
    """The catalogue of a library file, read once per process and file version (an unread one too: empty)."""
    key = (str(p).lower(), p.stat().st_mtime)
    if key not in _CAT:
        _CAT[key] = catalogue(p.read_bytes())
    return _CAT[key]


def libs_dir() -> Path | None:
    """KOMPAS's Libs folder: KOMPAS_MCP_LIBS, else Program Files/ASCON/KOMPAS-3D v*/Libs (the newest)."""
    env = os.environ.get("KOMPAS_MCP_LIBS")
    if env:
        return Path(env) if Path(env).is_dir() else None
    base = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "ASCON"
    cands = sorted(base.glob("KOMPAS-3D v*/Libs"))
    return cands[-1] if cands else None


def libraries() -> list[Path]:
    d = libs_dir()
    return sorted(p for p in d.iterdir() if p.suffix.lower() == ".lfr") if d else []


def resolve(ref: str) -> tuple[Path, str]:
    """«ELECTRO.LFR|folder|name» (a library of KOMPAS's Libs by its file name, or a full path) -> (file, inner path).
    ValueError naming what is wrong."""
    lib, sep, inner = ref.partition("|")
    if not sep or not inner.strip():
        raise ValueError("fragment: «<library>.lfr|<folder>|…|<name>»")
    p = Path(lib.strip())
    if not p.is_absolute():
        d = libs_dir()
        hit = [x for x in libraries() if x.name.lower() == p.name.lower()] if d else []
        if not hit:
            raise ValueError(f"library {lib!r} is not among KOMPAS's libraries "
                             f"({', '.join(x.name for x in libraries()) or 'none found'})")
        p = hit[0]
    if p.suffix.lower() != ".lfr" or not p.is_file():
        raise ValueError(f"library {lib!r}: an existing .lfr file")
    inner = "|".join(x.strip() for x in inner.split("|"))
    frags = {e.path for e in catalogue_of(p) if e.kind == FRAGMENT}
    if frags and inner not in frags:          # an unread catalogue (Shapes_and_signs: UTF-16 names): KOMPAS checks
        near = sorted(x for x in frags if x.rsplit("|", 1)[-1] == inner.rsplit("|", 1)[-1])[:5]
        raise ValueError(f"no fragment {inner!r} in {p.name}" + (f"; the same name: {near}" if near else ""))
    return p, inner


def search(query: str) -> dict:
    """Fragments of KOMPAS's libraries whose «library|path» holds every word of the query (case ignored)."""
    words = query.lower().split()
    hits = []
    for p in libraries():
        for e in catalogue_of(p):
            ref = f"{p.name}|{e.path}"
            if e.kind == FRAGMENT and all(w in ref.lower() for w in words):
                hits.append(ref)
    return {"kind": "fragment", "count": len(hits), "candidates": hits[:ROWS],
            **({"truncated": f"first {ROWS} of {len(hits)}: narrow `query`"} if len(hits) > ROWS else {})}
