"""Own ГОСТ tables (plan 09 п. 2.3 «Да, вести», п. 2.4): values KOMPAS has no table of — normal linear sizes, grinding
grooves, centre holes, prismatic keyways, thread undercuts. Each table in data/gost/ was transcribed twice from the
text of the standard by independent passes and compared cell by cell; disagreements were settled on the scan
(data/gost/*.json «provenance»). Every answer carries the standard, its edition and the date of the check: a value
is quoted from here, never from memory."""

from __future__ import annotations

import json
import re
from functools import cache
from importlib import resources
from typing import Any

from .errors import Code, KompasMcpError

KINDS = ("normal_size", "groove", "center_hole", "keyway", "undercut")
_FILE = {"normal_size": "6636", "groove": "8820", "center_hole": "14034", "keyway": "23360", "undercut": "10549"}


@cache
def table(number: str) -> dict[str, Any]:
    text = resources.files("kompas_mcp.data").joinpath("gost", f"gost_{number}.json").read_text(encoding="utf-8")
    return json.loads(text)


def _source(d: dict[str, Any], part: str) -> dict[str, Any]:
    # perf 677a5c3: the method and the text sources (≈half of an answer) stay in data/gost/*.json «provenance»
    p = d.get("provenance") or {}
    return {"standard": d["standard"], "edition": d.get("edition"), "table": part, "checked_on": p.get("checked_on")}


def _num(s: str) -> float:
    return float(s.replace(",", "."))


def _cell(v: Any) -> Any:
    """'-' (no size in the standard) -> None; '2.0*' -> 2.0 (the footnote goes to the note)."""
    if isinstance(v, str):
        t = v.strip()
        if t in ("-", "—", "–", ""):
            return None
        m = re.fullmatch(r"(\d+(?:[.,]\d+)?)\*", t)
        if m:
            return _num(m.group(1))
    return v


def _offset(expr: Any, d: float | None) -> Any:
    """'d - 0,3' with d given -> the number; without d the expression as written."""
    if not isinstance(expr, str) or d is None:
        return expr
    m = re.fullmatch(r"\s*d\s*([+\-−])\s*(\d+(?:[.,]\d+)?)\s*", expr)
    if not m:
        return expr
    k = _num(m.group(2))
    return round(d - k if m.group(1) != "+" else d + k, 4)


def _row(cols: list[str], row: list[Any], d: float | None = None) -> dict[str, Any]:
    return {c: _offset(_cell(v), d) for c, v in zip(cols, row, strict=True)}


def lookup(kind: str, query: str) -> dict[str, Any]:
    if kind not in KINDS:
        raise KompasMcpError(Code.VALIDATION, f"kind: {' | '.join(KINDS)}")
    d = table(_FILE[kind])
    out = {"normal_size": _normal_size, "groove": _groove, "center_hole": _center_hole, "keyway": _keyway,
           "undercut": _undercut}[kind](d, (query or "").strip())
    out["kind"] = kind
    out["note"] = ("values of the server's own ГОСТ table (two independent passes over the standard's text); check "
                   "the edition in force at your enterprise" + (f"; {out['note']}" if out.get("note") else ""))
    return out


# ------------------------------------------------------------------------------------------------ ГОСТ 6636
def _normal_size(d: dict[str, Any], q: str) -> dict[str, Any]:
    m = re.fullmatch(r"(\d+(?:[.,]\d+)?)\s*(?:Ra\s*(5|10|20|40))?", q, flags=re.IGNORECASE)
    if not m:
        raise KompasMcpError(Code.VALIDATION, "normal_size query is a size in mm, optionally a row: '47.3', '47 Ra20'")
    v = _num(m.group(1))
    rows = [f"Ra{m.group(2)}"] if m.group(2) else ["Ra5", "Ra10", "Ra20", "Ra40"]
    res: dict[str, Any] = {}
    for r in rows:
        vals = d["rows"][r]
        below = max((x for x in vals if x <= v + 1e-9), default=None)
        above = min((x for x in vals if x >= v - 1e-9), default=None)
        res[r] = {"exact": below is not None and abs(below - v) < 1e-9, "below": below, "above": above}
    pref = next((r for r in ("Ra5", "Ra10", "Ra20", "Ra40") if r in res and res[r]["exact"]), None)
    return {"query_mm": v, "rows": res, "in_row": pref,
            "rule": "ГОСТ 6636 п. 4: prefer the row with the coarser step — Ra5 before Ra10, Ra20, Ra40",
            "source": _source(d, d.get("table") or "таблица п. 3")}


# ------------------------------------------------------------------------------------------------ ГОСТ 8820
def _in_range(rng: str, v: float) -> bool:
    t = rng.replace("≤", "<=").replace("£", "<=").replace("—", "-").replace("–", "-").replace(" ", "")
    t = t.replace(",", ".")
    if m := re.fullmatch(r"<=(\d+(?:\.\d+)?)", t):
        return v <= float(m.group(1))
    if m := re.fullmatch(r">(\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)", t):
        return float(m.group(1)) < v <= float(m.group(2))
    if m := re.fullmatch(r">(\d+(?:\.\d+)?)", t):
        return v > float(m.group(1))
    return False


def _groove(d: dict[str, Any], q: str) -> dict[str, Any]:
    m = re.fullmatch(r"(?:(\d+(?:[.,]\d+)?)\s*)?(outer|inner|flat)?", q, flags=re.IGNORECASE)
    if not m or not (m.group(1) or (m.group(2) or "").lower() == "flat"):
        raise KompasMcpError(Code.VALIDATION, "groove query: the ground diameter and outer|inner ('40 outer', "
                             "'25 inner'), or 'flat'")
    side = (m.group(2) or "outer").lower()
    t1, t1a, t2 = d["tables"]
    if side == "flat":
        return {"side": "flat", "grooves": [_row(t2["columns"], r) for r in t2["rows"]],
                "source": _source(d, t2["name"])}
    dia = _num(m.group(1))
    rows = []
    for r in t1["rows"]:
        if not _in_range(str(r[t1["columns"].index("d")]), dia):
            continue
        x = _row(t1["columns"], r, dia)
        if side == "outer":
            x.pop("d2", None)
        else:
            x.pop("d1", None)
        rows.append(x)
    out: dict[str, Any] = {"side": side, "d_mm": dia, "grooves": rows, "source": _source(d, t1["name"]),
                           "table_notes": t1.get("table_notes")}
    if side == "outer":
        out["version_4"] = [_row(t1a["columns"], r, dia) for r in t1a["rows"]]
        out["version_4_table"] = t1a["name"]
    out["note"] = "b of version 3 = b_isp_3; the standard allows several widths per range: the designer picks b"
    return out


# ------------------------------------------------------------------------------------------------ ГОСТ 14034
def _center_hole(d: dict[str, Any], q: str) -> dict[str, Any]:
    m = re.fullmatch(r"([A-Za-zА-Яа-я])\s*(M\s*\d+(?:[x×]\d+(?:[.,]\d+)?)?|\d+(?:[.,]\d+)?)", q, flags=re.IGNORECASE)
    if not m:
        raise KompasMcpError(Code.VALIDATION, "center_hole query: the form and d (A, B, T, C, E, R) or the thread "
                             "(F, H, P): 'A 2.5', 'B 4', 'F M10'",
                             hint="forms: " + ", ".join(t["form"] for t in d["tables"]))
    form = {"А": "A", "В": "B", "Т": "T", "С": "C", "Е": "E", "Р": "P", "Н": "H"}.get(m.group(1).upper(),
                                                                                          m.group(1).upper())
    t = next((x for x in d["tables"] if x["form"] == form), None)
    if t is None:
        raise KompasMcpError(Code.VALIDATION, f"no form {form} in {d['standard']}",
                             hint="forms: " + ", ".join(x["form"] for x in d["tables"]))
    key = m.group(2).replace(" ", "").replace("×", "x").upper()
    cols = t["columns"]
    if key.startswith("M"):
        if "d_thread" not in cols:
            raise KompasMcpError(Code.VALIDATION, f"form {form} is given by d, not by a thread")
        hit = [r for r in t["rows"] if str(r[cols.index("d_thread")]).replace("×", "x").upper().rstrip("*") == key]
    else:
        if "d" not in cols:
            raise KompasMcpError(Code.VALIDATION, f"form {form} is given by its thread ('{form} M10')")
        hit = [r for r in t["rows"] if abs(float(r[cols.index("d")]) - _num(key)) < 1e-9]
    if not hit:
        sizes = [r[cols.index("d_thread" if key.startswith("M") else "d")] for r in t["rows"]]
        raise KompasMcpError(Code.NOT_FOUND, f"{key} is not a size of form {form} in {d['standard']}",
                             hint=f"sizes: {sizes}")
    row = _row(cols, hit[0])
    out = {"form": form, "hole": row, "cone_angle_deg": t.get("cone_angle_deg"),
           "chamfer_angle_deg": t.get("chamfer_angle_deg"), "source": _source(d, t["source_table"] + ": " + t["name"])}
    if row.get("d_not_recommended"):
        out["note"] = "this d is in brackets in the standard: not recommended"
    return out


# ------------------------------------------------------------------------------------------------ ГОСТ 23360
def _keyway(d: dict[str, Any], q: str) -> dict[str, Any]:
    m = re.fullmatch(r"(\d+(?:[.,]\d+)?)", q)
    if not m:
        raise KompasMcpError(Code.VALIDATION, "keyway query is the shaft diameter in mm: '32'")
    dia = _num(m.group(1))
    cols = d["columns"]
    hits = [r for r in d["rows"]
            if (r[0] < dia <= r[1]) or (r[0] == d["rows"][0][0] and r is d["rows"][0] and r[0] <= dia <= r[1])]
    if not hits:
        raise KompasMcpError(Code.NOT_FOUND, f"shaft ⌀{dia:g} is outside the table of {d['standard']} "
                             f"({d['rows'][0][0]:g}…{d['rows'][-1][1]:g} mm)")
    tol = d["table2_width_tolerances"]
    keys = []
    for r in hits:
        x = _row(cols, r)
        w = next((t for t in tol["rows"] if t[0] == x["b"]), None)
        if w:
            x["width_deviations"] = _row(tol["columns"], w)
        if (x["b"], x["h"]) in ((7, 7), (24, 14)):
            x["only_for"] = "cutting tools (note 5, Amendment 2)"
        keys.append(x)
    keys.sort(key=lambda x: "only_for" in x)
    return {"d_mm": dia, "key": keys[0], "also": keys[1:], "key_lengths_mm": d["lengths"],
            "source": _source(d, d.get("table") or "табл. 1, 2"),
            "note": "t1 — depth in the shaft, t2 — in the hub; the fit of the key (free, normal, tight) is the "
                    "designer's choice of the width deviations"}


# ------------------------------------------------------------------------------------------------ ГОСТ 10549
def _undercut(d: dict[str, Any], q: str) -> dict[str, Any]:
    m = re.fullmatch(r"(?:(M\s*\d+(?:[.,]\d+)?(?:\s*[x×]\s*(\d+(?:[.,]\d+)?))?)|P\s*(\d+(?:[.,]\d+)?))\s*"
                     r"(external|internal)?", q, flags=re.IGNORECASE)
    if not m:
        raise KompasMcpError(Code.VALIDATION, "undercut query: a metric thread or a pitch and external|internal: "
                             "'M20x1.5 external', 'M12 internal', 'P1.5 external'")
    side = (m.group(4) or "external").lower()
    dia: float | None = None
    if m.group(1):
        dm = re.match(r"M\s*(\d+(?:[.,]\d+)?)", m.group(1), flags=re.IGNORECASE)
        dia = _num(dm.group(1)) if dm else None
        if m.group(2):
            pitch = _num(m.group(2))
        else:
            from . import threads
            try:
                pitch = float(threads.resolve(m.group(1).replace(" ", ""), None, threads.find_db())["p"])
            except (KompasMcpError, KeyError, OSError) as e:
                raise KompasMcpError(Code.VALIDATION, f"give the pitch: '{m.group(1)}x1.5' ({e})") from e
    else:
        pitch = _num(m.group(3))
    parts: dict[str, Any] = {}
    for t in d["tables"]:
        if t.get("applies_to") != side:
            continue
        row = next((r for r in t["rows"] if abs(float(r[0]) - pitch) < 1e-9), None)
        if row is None:
            raise KompasMcpError(Code.NOT_FOUND, f"pitch {pitch:g} is not in {d['standard']}",
                                 hint=f"pitches: {[r[0] for r in t['rows']]}")
        key = {"type 1 normal (нормальная)": "type1_normal", "type 1 narrow (узкая)": "type1_narrow",
               "type 2": "type2", "runout/undercut-length": "runout", "chamfer": "chamfer"}.get(t["type"], t["type"])
        x = _row(t["columns"], row, dia)
        x.pop("P", None)
        parts[key] = x
    out: dict[str, Any] = {"pitch_mm": pitch, "side": side, **parts,
                           "source": _source(d, "табл. 1 (наружная резьба)" if side == "external"
                                             else "табл. 2 (внутренняя резьба)")}
    if dia is not None:
        out["d_mm"] = dia
    if side == "internal" and pitch in (0.5, 0.75):
        out["note"] = "the width f of these undercuts is given for diameters of 6 mm and more (footnote *)"
    return out
