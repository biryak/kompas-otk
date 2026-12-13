"""STEP/IGES import helpers (G15): source length units from the file itself, and a staging copy.

Spike s10/s10b (KOMPAS 25): `Documents.Open(<file>.stp|.igs)` imports without dialogs and converts units
correctly, but writes `<stem>.m3d` NEXT TO THE SOURCE — so the server always imports from a copy in a staging
folder (never touches the user's/PDM folder). `IKompasDocument3D1.ConvertFromAdditionFormat` returns True yet
leaves the part empty — not used.
"""

from __future__ import annotations

import os
import re
import shutil
import tempfile
import uuid
from pathlib import Path
from typing import Any

IMPORT_EXT = {".stp": "step", ".step": "step", ".igs": "iges", ".iges": "iges"}

_SI_PREFIX = {"": ("m", 1000.0), "MILLI": ("mm", 1.0), "CENTI": ("cm", 10.0), "DECI": ("dm", 100.0),
              "MICRO": ("um", 0.001), "KILO": ("km", 1e6)}
_CONV = {"INCH": ("inch", 25.4), "FOOT": ("ft", 304.8), "MIL": ("mil", 0.0254), "YARD": ("yd", 914.4)}
# IGES global parameter 14 (unit flag)
_IGES_UNITS = {1: ("inch", 25.4), 2: ("mm", 1.0), 4: ("ft", 304.8), 5: ("mi", 1609344.0), 6: ("m", 1000.0),
               7: ("km", 1e6), 8: ("mil", 0.0254), 9: ("um", 0.001), 10: ("cm", 10.0), 11: ("uin", 0.0000254)}


def kind_of(path: str | Path) -> str | None:
    return IMPORT_EXT.get(Path(path).suffix.lower())


def step_units(text: str) -> list[dict[str, Any]]:
    """Length units declared in a STEP file (one per representation context; usually one)."""
    out: list[dict[str, Any]] = []
    flat = re.sub(r"\s+", "", text.upper())
    # an SI unit referenced only as the base of a conversion (INCH = 25.4 * mm) is not the file's unit
    bases = set(re.findall(r"LENGTH_MEASURE_WITH_UNIT\(LENGTH_MEASURE\([^)]*\),(#\d+)\)", flat))
    for eid, ent in re.findall(r"(#\d+)=\(([^;]*?LENGTH_UNIT\(\)[^;]*?)\);", flat):
        if eid in bases and "CONVERSION_BASED_UNIT" not in ent:
            continue
        m = re.search(r"SI_UNIT\((?:\.(\w+)\.|\$),\.METRE\.\)", ent)
        if m:
            name, mm = _SI_PREFIX.get(m.group(1) or "", (f"{m.group(1)}metre", None))
            out.append({"unit": name, "mm_per_unit": mm})
            continue
        m = re.search(r"CONVERSION_BASED_UNIT\('([^']+)'", ent)
        if m:
            name, mm = _CONV.get(m.group(1).strip(), (m.group(1).strip().lower(), None))
            out.append({"unit": name, "mm_per_unit": mm})
    uniq = []
    for u in out:
        if u not in uniq:
            uniq.append(u)
    return uniq


def _iges_params(global_section: str) -> list[str]:
    """Split the IGES global section honouring its own delimiters and Hollerith strings (nH...)."""
    s = global_section
    pd, rd = ",", ";"
    if s.startswith("1H"):
        pd = s[2]
        rest = s[4:] if s[3:4] == pd else s[3:]
        if rest.startswith("1H"):
            rd = rest[2]
    params, cur, i = [], "", 0
    while i < len(s):
        m = re.match(r"(\d+)H", s[i:])
        if m and cur.strip() == "":
            n = int(m.group(1))
            start = i + len(m.group(0))
            cur = s[start:start + n]
            i = start + n
            continue
        ch = s[i]
        if ch == pd or ch == rd:
            params.append(cur.strip())
            cur = ""
            if ch == rd:
                break
        else:
            cur += ch
        i += 1
    return params


def iges_units(text: str) -> list[dict[str, Any]]:
    glob = "".join(line[:72] for line in text.splitlines() if len(line) >= 73 and line[72] == "G")
    p = _iges_params(glob)
    if len(p) < 15:
        return []
    try:
        flag = int(float(p[13]))
    except ValueError:
        return []
    if flag == 3:  # unit given by name in parameter 15
        name = p[14].strip().upper()
        known = {"IN": "inch", "INCH": "inch", "MM": "mm", "FT": "ft", "M": "m", "CM": "cm", "KM": "km"}
        unit = known.get(name, name.lower())
        mm = {u: f for u, f in _IGES_UNITS.values()}.get(unit)
        return [{"unit": unit, "mm_per_unit": mm}]
    unit, mm = _IGES_UNITS.get(flag, (f"flag {flag}", None))
    return [{"unit": unit, "mm_per_unit": mm}]


def source_units(path: str | Path) -> list[dict[str, Any]]:
    kind = kind_of(path)
    if kind is None:
        return []
    with open(path, encoding="latin-1", errors="replace") as f:
        text = f.read(4_000_000) if kind == "iges" else f.read()
    return step_units(text) if kind == "step" else iges_units(text)


def staging_dir() -> Path:
    base = os.environ.get("KOMPAS_MCP_IMPORT_DIR") or os.path.join(tempfile.gettempdir(), "kompas-mcp-import")
    d = Path(base) / uuid.uuid4().hex[:8]
    d.mkdir(parents=True, exist_ok=True)
    return d


def stage(path: str | Path) -> Path:
    """Copy the source into a fresh staging folder; KOMPAS writes the converted .m3d next to it."""
    dst = staging_dir() / Path(path).name
    shutil.copy2(path, dst)
    return dst
