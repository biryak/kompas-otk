"""Set (project_check) data export and the skeleton-vs-parts size check."""

from __future__ import annotations

import os
import re
from typing import Any


def set_data_xlsx(files: list[dict[str, Any]], path: Any) -> Any:
    """Plan 09 п. 4.3 (research 07, D11, D17): the set's models in one table for ПЗ and ТУ — designation, name,
    type, material, mass, overall box and the assemblies of the set that hold each (direct)."""
    from kompas_mcp.xlsx_lite import write_xlsx
    norm = os.path.normcase
    holders: dict[str, list[str]] = {}
    for f in files:
        for ln in f.get("links") or ():
            holders.setdefault(ln, []).append(f.get("designation") or f["file"])
    rows = []
    for f in sorted((f for f in files if f.get("type") in ("part", "assembly")),
                    key=lambda f: (f.get("type") != "assembly", f.get("designation") or f["file"])):
        box = f.get("box_mm")
        mass = f.get("mass_kg") if f.get("mass_kg") is not None else ""
        if f.get("mass_note") and mass != "":
            mass = f"{mass} (не сохранена)"
        rows.append([f.get("designation") or "", f.get("name") or "", "сборка" if f["type"] == "assembly" else "деталь",
                     f.get("material") or "", mass,
                     " × ".join(f"{v:g}" for v in box) if box else "",
                     ", ".join(sorted(set(holders.get(norm(f["path"]), [])))), f["file"]])
    write_xlsx(path, ["Обозначение", "Наименование", "Тип", "Материал", "Масса, кг", "Габарит, мм",
                      "Входит в", "Файл"], rows, sheet_name="Данные для ПЗ и ТУ",
               widths=[24, 30, 10, 30, 10, 22, 30, 30])
    return path


def where_used(files: list[dict[str, Any]], what: str) -> dict[str, Any]:
    """Plan 09 п. 3.5 (research 06 № 10, 12.1): where a part or an assembly of the set is used — by designation or
    file name: the assemblies that hold it (and the assemblies that hold those), the drawings made from it, the
    specifications that list its designation. Only the files read; a component inserted from outside the folder
    still counts (by its path)."""
    key = what.strip().lower()
    norm = os.path.normcase
    target = [f for f in files if f.get("type") in ("part", "assembly")
              and (key == (f.get("designation") or "").strip().lower() or key == f["file"].lower()
                   or key == os.path.splitext(f["file"])[0].lower())]
    out: dict[str, Any] = {"query": what, "found": [f["file"] for f in target]}
    if not target:
        return out
    paths = {norm(f["path"]) for f in target}
    des = {(f.get("designation") or "").strip().lower() for f in target} - {""}
    asm: dict[str, list[str]] = {}                   # assembly file -> what of ours it holds
    frontier = set(paths)
    while frontier:                                   # up the tree: an assembly holding one that holds the part
        nxt = set()
        for f in files:
            if f.get("type") != "assembly" or norm(f["path"]) in asm:
                continue
            hit = [x for x in f.get("links") or () if x in frontier]
            if hit:
                asm[norm(f["path"])] = [os.path.basename(x) for x in hit]
                nxt.add(norm(f["path"]))
        frontier = nxt
    by_path = {norm(f["path"]): f for f in files}
    out["assemblies"] = [{"file": by_path[p]["file"], "designation": by_path[p].get("designation") or "",
                          "holds": h, "direct": any(norm(x) in paths for x in by_path[p].get("links") or ())}
                         for p, h in sorted(asm.items())]
    # the drawings of it AND of the assemblies holding it (a changed part changes their sheets too): a drawing
    # matches by its views' model or — not associative sheets, ASCON's samples — by its designation («… СБ»)
    owners = {p: by_path[p] for p in paths | set(asm)}
    owner_des = {k: o["file"] for o in owners.values() if (k := (o.get("designation") or "").strip().lower())}

    def drawn(f: dict[str, Any]) -> dict[str, str] | None:
        for m in f.get("models") or ():
            if m in owners:
                return {"by": "model", "of": owners[m]["file"]}
        d = re.sub(r"\s*СБ\s*$", "", (f.get("designation") or "").strip(), flags=re.IGNORECASE).lower()
        return {"by": "designation", "of": owner_des[d]} if d in owner_des else None
    out["drawings"] = sorted(({"file": f["file"], **hit} for f in files if f.get("type") == "drawing"
                              and (hit := drawn(f))), key=lambda x: x["file"])
    out["drawing_paths"] = [f["path"] for f in files if f.get("type") == "drawing" and drawn(f)]  # drw_rebuild
    out["specifications"] = sorted(f["file"] for f in files if f.get("type") == "specification"
                                   and any((r.get("designation") or "").strip().lower() in des
                                           for r in f.get("rows") or ()))
    return out


def var_mismatch_findings(comps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Plan 09 п. 3.4: a size of the skeleton (a component named «Каркас» / «Скелет» / «Компоновка») or a variable
    marked «общая» in its note, with another value in another part of the same name. Equal sizes under equal names in
    unmarked parts are not compared: L of a shaft and L of a cover are different things."""
    skel = [c for c in comps if c.get("skeleton") and c.get("vars")]
    names: dict[str, str] = {}                        # variable -> where it is defined as shared
    for c in skel:
        for n in c["vars"]:
            names.setdefault(n, c["name"])
    for c in comps:
        for n in c.get("shared") or []:
            names.setdefault(n, c["name"])
    out = []
    for n, src in names.items():
        vals = {}
        for c in comps:
            v = (c.get("vars") or {}).get(n)
            if v is not None:
                vals.setdefault(c["name"], v)
        if len(vals) > 1 and max(vals.values()) - min(vals.values()) > 1e-6:
            shown = ", ".join(f"{k} {v:g}" for k, v in vals.items())
            out.append({"severity": "warning", "code": "VAR_MISMATCH", "message": f"«{n}» (shared, from {src}) "
                        f"differs between the parts: {shown}", "variable": n, "values": vals})
    return out[:20]
