"""The material KOMPAS gives a new part from its own settings («Сталь 10 ГОСТ 1050-2013» out of the box).

Plan 09 П.11 / gap Ж9: a part nobody chose a material for carries this one, the review counted it as chosen, and
the title block got a material and a mass that are not the designer's. KOMPAS's API does not expose the setting;
the server reads it off every new part it creates (doc_create) and keeps the last one per user, so a review in a
later session still knows it. A material picked from the handbook differs in its text (ПОЛИНОМ puts two spaces
before «ГОСТ», s-p11 on the tutorial parts), so the same steel chosen on purpose is not taken for the default.
"""

from __future__ import annotations

import contextlib
import json
import os
from pathlib import Path
from typing import Any


def _path() -> Path:
    if os.environ.get("KOMPAS_MCP_TEMPLATE_MATERIAL"):
        return Path(os.environ["KOMPAS_MCP_TEMPLATE_MATERIAL"])
    return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "kompas-mcp" / "template_material.json"


_cache: dict[str, Any] | None = None
_stamp: float | None = None


def get() -> dict[str, Any] | None:
    """{"material", "density_g_cm3"} or None when no part was created by the server yet."""
    global _cache, _stamp
    p = _path()
    try:
        m = p.stat().st_mtime
    except OSError:
        return None
    if m != _stamp:
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        _cache, _stamp = (data if isinstance(data, dict) and data.get("material") else None), m
    return _cache


def remember(material: str, density: float) -> None:
    if not material:
        return
    cur = get()
    if cur and cur.get("material") == material and abs(float(cur.get("density_g_cm3") or 0) - density) < 1e-6:
        return
    p = _path()
    with contextlib.suppress(OSError):
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps({"material": material, "density_g_cm3": density}, ensure_ascii=False),
                       encoding="utf-8")
        tmp.replace(p)


def is_template(material: str, density: float | None) -> bool:
    t = get()
    if not t or not material or material != t["material"]:
        return False
    return density is None or abs(float(density) - float(t.get("density_g_cm3") or 0)) < 1e-3
