"""УГО of the KOMPAS-Электрик base on this machine (plan 10-И П7, owner 04.12 «из базы Электрика», s272): the base is
read only, a symbol is decoded from its own binary record into drw_draw objects (the fragment's mm) and its pins. No
KOMPAS here; the .frw is made by the backend into a local folder, never into the repository.

The record (table UGO, column UGO; s272 — 586 of the 741 symbols of v25 Express decode, their lines, circles and
arcs lie within 2.5 px of the base's own WMF preview at 96 dpi; the text positions within 4 px):
  i32 version 4 · GUID 16 · i32 0 · i32 pins · pins × (double x, double y, i32 id) · 16 bytes of flags ·
  two doubles · byte 0 · i32 object id · i32 count · count records, each [i32 type][i32 index 1…count][byte 0]:
    1 line    4 doubles x1 y1 x2 y2, i32 style
    2 circle  3 doubles xc yc r, i32 style
    3 arc     5 doubles xc yc r a1 a2 (deg), 8 bytes unused, i16 direction (+1 counter-clockwise, −1 clockwise),
              i32 style
    4 text    20 bytes of size, i32 flag, 16 bytes, i32 lines; per line: i32 kind (0x8000 bit: a literal text,
              otherwise a field Electric fills — designator, terminal, address…), i32, i32 id, i32 0, cp1251 text
              \\0, i32 0, font \\0 («GOST type A»), double height, double width factor, double 0, i32 flags; then
              448 bytes: the text's left baseline point in the 8 orientations of the symbol, the first is the
              symbol's own.
A symbol with any other record, another font, a literal text over several lines or a number that is not a size is
refused by name — never drawn in part. Electric's fields are not drawn: the server puts the designator itself."""

from __future__ import annotations

import math
import os
import sqlite3
import struct
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DECODER = 1                     # in the name of the generated .frw: a new decoder makes them again
STYLES = {1: "main", 2: "thin", 3: "axis", 4: "dashed", 7: "thick"}     # KOMPAS's system line styles
FONT = b"GOST type A"
TEXT_TAIL = 448
LITERAL = 0x8000
MAX_ABS_MM = 1000.0
ROWS = 40                       # select(kind=ugo) rows in one answer


class UgoUnsupported(ValueError):
    """The record has something the decoder does not know: the symbol is refused whole."""


@dataclass
class Ugo:
    guid: str
    pins: dict[str, tuple[float, float]]
    objects: list[dict[str, Any]] = field(default_factory=list)
    fields: int = 0             # Electric's own text fields, not drawn


def _mm(v: float, what: str) -> float:
    if not math.isfinite(v) or abs(v) > MAX_ABS_MM:
        raise UgoUnsupported(f"{what}: {v!r} is no size in mm")
    r = round(v, 6)
    return 0.0 if r == 0 else r


def _style(st: int, what: str) -> str:
    if st not in STYLES:
        raise UgoUnsupported(f"{what}: line style {st} unknown")
    return STYLES[st]


def _cstr(b: bytes, o: int, what: str) -> tuple[bytes, int]:
    e = b.find(b"\0", o)
    if e < 0:
        raise UgoUnsupported(f"{what}: text not terminated")
    return b[o:e], e + 1


def decode(b: bytes) -> Ugo:
    """The symbol as drw_draw objects (fragment mm) and its pins named «1»…«n» in the base's order."""
    try:
        return _decode(b)
    except (struct.error, IndexError) as e:
        raise UgoUnsupported(f"record cut short ({e})") from None


def _decode(b: bytes) -> Ugo:
    if struct.unpack_from("<i", b, 0)[0] != 4:
        raise UgoUnsupported("record version is not 4")
    guid = b[4:20].hex()
    n = struct.unpack_from("<i", b, 24)[0]
    if not 0 < n <= 500:
        raise UgoUnsupported("its record has no pin list where the server reads one (a layout it does not decode; "
                             "draw this symbol as an own .frw with pins)")
    o = 28
    pins: dict[str, tuple[float, float]] = {}
    for k in range(n):
        x, y, _ = struct.unpack_from("<ddi", b, o)
        pins[str(k + 1)] = (_mm(x, f"pin {k + 1}"), _mm(y, f"pin {k + 1}"))
        o += 20
    o += 32
    if b[o] != 0:
        raise UgoUnsupported("its record goes on past the pin list in a layout the server does not decode (draw "
                             "this symbol as an own .frw with pins)")
    _, count = struct.unpack_from("<ii", b, o + 1)
    o += 9
    if not 0 < count <= 10000:
        raise UgoUnsupported(f"{count} objects")
    out = Ugo(guid, pins)
    for idx in range(1, count + 1):
        t, k = struct.unpack_from("<ii", b, o)
        if k != idx or b[o + 8] != 0:
            raise UgoUnsupported(f"object {idx} is not where the one before ends")
        p = o + 9
        w = f"object {idx}"
        if t == 1:
            x1, y1, x2, y2, st = struct.unpack_from("<ddddi", b, p)
            out.objects.append({"type": "line", "x1": _mm(x1, w), "y1": _mm(y1, w), "x2": _mm(x2, w),
                                "y2": _mm(y2, w), "style": _style(st, w)})
            o = p + 36
        elif t == 2:
            xc, yc, r, st = struct.unpack_from("<dddi", b, p)
            out.objects.append({"type": "circle", "xc": _mm(xc, w), "yc": _mm(yc, w), "r": _radius(r, w),
                                "style": _style(st, w)})
            o = p + 28
        elif t == 3:
            xc, yc, r, a1, a2 = struct.unpack_from("<5d", b, p)
            d, st = struct.unpack_from("<hi", b, p + 48)
            if d not in (1, -1):
                raise UgoUnsupported(f"{w}: arc direction {d}")
            out.objects.append({"type": "arc", "xc": _mm(xc, w), "yc": _mm(yc, w), "r": _radius(r, w),
                                "a1": _angle(a1, w), "a2": _angle(a2, w), "ccw": d == 1, "style": _style(st, w)})
            o = p + 54
        elif t == 4:
            o = _text(b, o, w, out)
        else:
            raise UgoUnsupported(f"{w}: kind {t} unknown")
    if o > len(b):
        raise UgoUnsupported("record cut short")
    return out


def _radius(r: float, w: str) -> float:
    v = _mm(r, w)
    if v <= 0:
        raise UgoUnsupported(f"{w}: radius {r!r}")
    return v


def _angle(a: float, w: str) -> float:
    if not math.isfinite(a) or abs(a) > 3600:
        raise UgoUnsupported(f"{w}: angle {a!r}")
    return round(a, 6)


def _text(b: bytes, o: int, w: str, out: Ugo) -> int:
    nl = struct.unpack_from("<i", b, o + 49)[0]
    if not 0 < nl <= 64:
        raise UgoUnsupported(f"{w}: {nl} text lines")
    p = o + 53
    lines: list[tuple[int, str, float]] = []
    for _ in range(nl):
        kind = struct.unpack_from("<i", b, p)[0]
        raw, p = _cstr(b, p + 16, w)
        p += 4
        font, p = _cstr(b, p, w)
        if font != FONT:
            raise UgoUnsupported(f"{w}: font {font.decode('latin-1')!r}")
        h = struct.unpack_from("<d", b, p)[0]
        p += 28
        txt = raw.decode("cp1251")
        lines.append((kind, txt, h))
    x, y = struct.unpack_from("<dd", b, p)
    lit = [(txt, h) for kind, txt, h in lines if kind & LITERAL and txt]
    if lit:
        if len(lines) > 1:
            raise UgoUnsupported(f"{w}: a literal text over {len(lines)} lines")
        txt, h = lit[0]
        if any(ord(c) < 32 for c in txt):
            raise UgoUnsupported(f"{w}: text {txt!r} with control characters")
        if not (math.isfinite(h) and 0.5 <= h <= 50):
            raise UgoUnsupported(f"{w}: text height {h!r}")
        out.objects.append({"type": "text", "x": _mm(x, w), "y": _mm(y, w), "text": txt, "height": round(h, 3)})
    else:
        out.fields += len(lines)
    return p + TEXT_TAIL


# ------------------------------------------------------------------------------------------------- the base

def find_db() -> Path | None:
    """The base of KOMPAS-Электрик: KOMPAS_MCP_ELECTRIC_DB, else %PUBLIC%/Documents/ASCON/KOMPAS-Electric*/
    bdk_SQLite.db (the newest folder name last)."""
    env = os.environ.get("KOMPAS_MCP_ELECTRIC_DB")
    if env:
        return Path(env) if Path(env).is_file() else None
    base = Path(os.environ.get("PUBLIC", r"C:\Users\Public")) / "Documents" / "ASCON"
    cands = sorted(base.glob("KOMPAS-Electric*/bdk_SQLite.db"))
    return cands[-1] if cands else None


def _connect(db: Path) -> sqlite3.Connection:
    con = sqlite3.connect(f"{db.as_uri()}?mode=ro", uri=True)
    con.text_factory = lambda x: x.decode("utf-8", "replace")
    return con


_ROWS: dict[tuple[str, float], list[tuple[str, str, bytes]]] = {}


def _rows(db: Path) -> list[tuple[str, str, bytes]]:
    """The base's symbols, read once per process and file version (perf 5985d00 P3: one load per insert read the
    whole table, 50 УГО in one drw_draw ≈ 0.5 s)."""
    key = (str(db), db.stat().st_mtime)
    if key not in _ROWS:
        _ROWS.clear()
        _ROWS[key] = _read_rows(db)
    return _ROWS[key]


def _read_rows(db: Path) -> list[tuple[str, str, bytes]]:
    with closing(_connect(db)) as con:
        sec = dict(con.execute("select ID, NAME from BUGO").fetchall())
        return [(str(sec.get(bid, "")).strip(), str(name or "").strip(), blob)
                for name, bid, blob in con.execute("select NAME, BUGO_ID, UGO from UGO order by BUGO_ID, NAME")]


def ref_of(section: str, name: str) -> str:
    return f"{section}: {name}"


def search(query: str, db: Path) -> dict[str, Any]:
    """Symbols whose «section: name» holds every word of the query (case ignored); each with its pins or why it is
    not drawn."""
    words = query.lower().split()
    hits = []
    for section, name, blob in _rows(db):
        ref = ref_of(section, name)
        if all(x in ref.lower() for x in words):
            row: dict[str, Any] = {"ugo": ref}
            try:
                u = decode(blob)
                row["pins"] = {k: list(v) for k, v in u.pins.items()}
            except UgoUnsupported as e:
                row["not_drawn"] = str(e)
            hits.append(row)
    return {"kind": "ugo", "count": len(hits), "candidates": hits[:ROWS],
            **({"truncated": f"first {ROWS} of {len(hits)}: narrow `query`"} if len(hits) > ROWS else {})}


def load(ref: str, db: Path) -> tuple[Ugo, str]:
    """«section: name» (or a name found once) -> the decoded symbol and its full reference. ValueError: not found,
    found in several sections, or not drawn (the reason)."""
    ref = ref.strip()
    rows = _rows(db)
    hit = [r for r in rows if ref_of(r[0], r[1]) == ref] or [r for r in rows if r[1] == ref]
    if not hit:
        raise ValueError(f"УГО {ref!r} is not in the KOMPAS-Электрик base")
    if len(hit) > 1:
        raise ValueError(f"УГО {ref!r} is in several sections: " + "; ".join(ref_of(s, n) for s, n, _ in hit))
    section, name, blob = hit[0]
    full = ref_of(section, name)
    try:
        return decode(blob), full
    except UgoUnsupported as e:
        raise ValueError(f"УГО {full!r} is not drawn: {e}") from None
