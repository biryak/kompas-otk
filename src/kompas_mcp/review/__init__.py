"""Model review (G13, prompt review_model): a deterministic checklist computed from an inspect_model report.

The LLM explains and prioritises; this module decides WHAT is wrong, so the same model always yields the same
findings. Severities: error (the model is broken), warning (ЕСКД/project rules not met), info (worth a look).
"""

from __future__ import annotations

import re
from typing import Any

from .dimensions import (  # noqa: F401
    dimension_findings,
    dimension_layout_findings,
    gdt_findings,
    hole_count_findings,
    parse_tolerance_cells,
    tol_vs_model_findings,
)
from .drawing import (  # noqa: F401
    ALPHABET,
    FORBIDDEN_LETTERS,
    SPEC_SECTIONS_ORDER,
    TT_PLACEHOLDER,
    assembly_doc_code_findings,
    drawing_text_findings,
    sheet_form_findings,
    sheet_format_findings,
    spec_findings,
    tt_findings,
)
from .electrical import connectors_unmated, connectors_without_mate, electrical_findings, harness_vs_scheme  # noqa: F401
from .positions import is_refdes, position_findings, position_part_findings, position_spec_unnumbered_findings  # noqa: F401
from .scheme import pe3_findings, scheme_findings, scheme_vs_pe3_findings  # noqa: F401
from .set_data import set_data_xlsx, var_mismatch_findings, where_used  # noqa: F401

REVIEW_NEEDS = ["tree", "errors", "naming", "properties", "variables", "mass", "sketches", "bbox", "holes",
                "embodiment"]
DEEP_HOLE_LD = 10       # depth / diameter at which drilling needs a technologist's decision (shop rule, info only)
DEFAULT_PART_NAMES = {"", "деталь", "деталь без имени"}


def findings(rep: dict[str, Any], handbook_materials: set[str] | None = None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []

    def add(sev: str, code: str, msg: str, **kw: Any) -> None:
        out.append({"severity": sev, "code": code, "message": msg, **kw})

    cop = rep.get("coplanar") or []
    if cop:                         # lesson 30 passes: faces looking the same way and covering each other
        add("warning", "COPLANAR_FACES_OVERLAP", f"{len(cop)} pair(s) of flat faces look the same way, lie in "
            "one plane and cover each other (overlapping flaps or bodies): a bend or a cut on the wrong side?",
            at_mm=cop[0].get("at_mm"))
    emb = rep.get("embodiment") or {}
    if emb.get("count", 0) > 1:     # plan 09 П.32 / gap Ж8: the review read ONE embodiment and did not say which
        add("info", "EMBODIMENT_REVIEWED", f"the review read the current embodiment {emb.get('current_marking')} "
            f"(index {emb.get('current_index')} of {emb['count']}): the others are not checked — "
            "embodiment(activate) and review again", embodiment=emb.get("current_marking"))
    for t in rep.get("errors") or []:
        if t.get("mate"):                             # plan 09 П.9: the broken mate itself, not the «Сопряжения» folder
            add("error", "MATE_INVALID", f"the mate «{t['name']}» ({t['mate']}) cannot be satisfied: its components "
                "stay where they were", obj=t.get("obj"))
        else:
            add("error", "FEATURE_INVALID", f"«{t['name']}» is not built (error {t['error']})"
                + (f" in «{t['in']}»" if t.get("in") else ""), obj=t.get("obj"))
    tree = rep.get("tree") or []
    excluded = [t["name"] for t in tree if t.get("excluded")]
    if excluded:
        add("info", "FEATURES_EXCLUDED", f"{len(excluded)} feature(s) excluded from calculation", names=excluded)
    default_named = (rep.get("naming") or {}).get("default_named") or []
    if default_named:
        add("warning", "DEFAULT_NAMES", f"{len(default_named)} feature(s) keep KOMPAS default names; give "
            "meaningful names (feature_edit rename)", names=default_named)
    props = rep.get("properties") or {}
    if not (props.get("marking") or "").strip():
        add("warning", "NO_DESIGNATION", "the part has no designation (обозначение); take it from the user — "
            "never invent one (ГОСТ Р 2.201)")
    elif is_placeholder_designation(props.get("marking") or ""):
        add("warning", "DESIGNATION_PLACEHOLDER", f"the designation «{props['marking'].strip()}» is the server's "
            "documentation example, not a real one: take the designation from the user")
    if (props.get("name") or "").strip().lower() in DEFAULT_PART_NAMES:
        add("warning", "NO_NAME", "the part has no name (наименование)")
    mat = (props.get("material") or "").strip()
    if not mat:
        add("warning", "NO_MATERIAL", "no material assigned (material_pick)")
    elif props.get("material_from_template"):        # plan 09 П.11 / gap Ж9: it counted as chosen
        # protocol 57 (lesson 10, B03 / B12): «nobody chose it» after an explicit pick of the same material —
        # KOMPAS keeps no mark of a choice: asked, not stated
        add("warning", "MATERIAL_DEFAULT", f"the material «{mat}» is the one KOMPAS gives every new part from its "
            "settings — chosen on purpose? It goes to the title block and the mass: ask the user (material_pick)",
            material=mat)
    elif handbook_materials is not None and mat not in handbook_materials:
        add("info", "MATERIAL_UNVERIFIED", f"material «{mat}» was not taken from KOMPAS's handbook in this "
            "server's history; if it was typed by hand, re-pick it (material_pick)", material=mat)
    mass = rep.get("mass") or {}
    if mass.get("mass_setting_mode") not in (None, 0):
        add("warning", "MASS_MANUAL", "the mass is set manually, not calculated from geometry and density")
    if mass.get("volume_mm3") == 0:
        add("error", "NO_BODY", "the part has no solid body")
    out += requirement_findings(rep)
    no_note = [v["name"] for v in rep.get("variables") or [] if not v.get("external") and not (v.get("note") or "")
               .strip() and not v["name"].lower().startswith("req_")]
    if no_note:
        add("info", "VARIABLES_WITHOUT_NOTE", "part variables without a comment (note in Russian)", names=no_note)
    out += normal_size_findings(rep.get("variables") or [])
    sketches = rep.get("sketches") or []
    under = [s["name"] for s in sketches if s.get("constraints_state") not in ("fully_defined", None)]
    if under:
        add("info", "SKETCHES_UNDER_DEFINED", f"{len(under)} sketch(es) are not fully defined: their sizes are not "
            "driving dimensions, so the model is hard to change later (sketch_create dimensions / constraints)",
            names=under)
    comps = rep.get("components")
    if comps is not None:
        free = [c["name"] for c in comps if c.get("free")]
        if free:                                      # first 20 names (perf 0072933: 204 pins = 5 KB in one finding)
            add("warning", "COMPONENTS_FREE", f"{len(free)} component(s) are neither fixed nor mated: they can be "
                "dragged anywhere (asm_mate; symmetric for centring)", names=free[:20], count=len(free))
        ex_c = [c["name"] for c in comps if c.get("excluded")]
        ex_m = [m.get("name") for m in rep.get("mates") or [] if m.get("excluded")]
        if ex_c or ex_m:                              # plan 09 П.11 / gap Г7: they looked like any other
            add("info", "EXCLUDED_IN_ASSEMBLY", f"excluded from calculation: {len(ex_c)} component(s), {len(ex_m)} "
                "mate(s) — not in the BOM / not holding anything; turn back on with feature_edit(exclude=false)",
                components=ex_c[:20], mates=ex_m[:20])
        for m in rep.get("mates") or []:              # plan 09 п. 1.5 (s70, research 06 № 3.2)
            sides = m.get("fit") or []
            tol = [s for s in sides if s.get("toleranced")]
            if len(sides) == 2 and len(tol) == 1:
                a = tol[0]
                b = sides[1] if a is sides[0] else sides[0]
                why = (f"{', '.join(b['plain'])} there has none" if b.get("plain")
                       else "no variable sizes it there (its tolerance, if any, is only on its drawing)")
                add("warning", "FIT_HALF_ONLY", f"mate «{m.get('name')}»: ⌀{a['diameter']:g} of {a['component']} "
                    f"carries a tolerance ({', '.join(a['toleranced'])}), the mating ⌀{b['diameter']:g} of "
                    f"{b['component']} does not — {why}; a fit is given on both parts", mate=m.get("name"),
                    components=[a["component"], b["component"]], diameter=a["diameter"])
        moving = [c for c in comps if c.get("free_motions")]
        if moving:                                    # plan 09 п. 3.3: what the mates leave free (s74)
            shown = "; ".join(f"{c['name']} — {', '.join(_motion(x) for x in c['free_motions'])}"
                              + (f" (against {', '.join(c['free_against'])}, not fixed)" if c.get("free_against")
                                 else "") for c in moving[:5])
            add("info", "COMPONENT_DOF_OPEN", f"{len(moving)} component(s) still move after their mates: {shown}. "
                "If a part is meant to turn or slide, that is right; otherwise add a mate", count=len(moving),
                components=[{"name": c["name"], "free": c["free_motions"]} for c in moving[:20]])
        out += var_mismatch_findings(comps)
        unread = [c["name"] for c in comps if c.get("vars_unread")]
        if unread:                                    # perf 53f9539: the budget ran out before these parts
            add("info", "VARS_NOT_ALL_CHECKED", f"{len(unread)} part(s) were not checked against the skeleton's "
                "shared sizes (time budget)", names=unread[:20], count=len(unread))
        left = [m.get("name") for m in rep.get("mates") or [] if m.get("fit_skipped")]
        if left:                                      # perf 95c31d5 P2: the time budget of the fit read ran out
            add("info", "FIT_NOT_ALL_CHECKED", f"{len(left)} concentric mate(s) were not checked for a fit given on "
                "one part only (time budget)", names=left[:20], count=len(left))
        dist = [m.get("name") for m in rep.get("mates") or [] if m.get("kind") == "distance"]
        if dist:
            add("info", "DISTANCE_MATES", f"{len(dist)} distance mate(s): if a part is meant to be centred, a "
                "symmetric mate keeps it centred when sizes change", names=dist[:20], count=len(dist))
    holes = [s["name"] for s in sketches if s.get("cut_circles_only")]
    if holes:
        add("info", "HOLES_AS_SKETCH_CUTS", f"{len(holes)} cut(s) made from sketch circles: a hole feature "
            "(part_hole) carries diameter, depth, thread and drill point and goes to the drawing as a hole",
            names=holes)
    out += hole_findings(rep.get("holes") or [])
    order = {"error": 0, "warning": 1, "info": 2}
    out.sort(key=lambda f: order[f["severity"]])
    return out


_NOT_A_LENGTH = re.compile(r"^(n|z|k|i|cnt|count|num|qty|ang|angle|alpha|beta|gamma|req_)|_(n|count|deg|ang)$",
                           re.IGNORECASE)
_OTHER_RULE = re.compile(r"угол|°|град|колич|число|шт\b|ГОСТ|DIN|ISO|резьб|подшип|шпон|расч|из таблиц",
                         re.IGNORECASE)


def normal_size_findings(variables: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Plan 09 item 2.5: a size the designer chose (a part variable given as a number, not an expression) outside
    ГОСТ 6636 Ra40 — the widest row of normal linear sizes. Counts, angles and sizes that a note ties to another
    standard or a calculation are skipped; the rest is info: the designer decides."""
    from kompas_mcp import gost
    off = []
    for v in variables:
        name, val = v.get("name") or "", v.get("value")
        expr = (v.get("expression") or "").strip().replace(",", ".")
        if v.get("external") or not isinstance(val, (int, float)) or val <= 0 or _NOT_A_LENGTH.search(name):
            continue
        if expr and not re.fullmatch(r"[+-]?\d+(\.\d*)?", expr):
            continue                                  # an expression: the size follows another one
        if _OTHER_RULE.search(v.get("note") or ""):
            continue
        r = gost.lookup("normal_size", f"{float(val):g} Ra40")["rows"]["Ra40"]
        if not r["exact"]:
            off.append({"name": name, "value": float(val), "below": r["below"], "above": r["above"]})
    if not off:
        return []
    shown = ", ".join(f"{o['name']}={o['value']:g} ({o['below']:g} / {o['above']:g})" for o in off[:5])
    return [{"severity": "info", "code": "SIZE_NOT_IN_ROW", "message": f"{len(off)} size(s) chosen in the part "
             f"variables are not in ГОСТ 6636 Ra40 (normal linear sizes): {shown}; if a size follows another "
             "standard, a fit or a calculation, say so in its note", "sizes": off[:5], "count": len(off)}]


_PLACEHOLDER = re.compile(r"^\s*АБВГ\.\d{6}\.\d{3}")

def _axis(v: list[float]) -> str:
    for i, n in enumerate("XYZ"):
        if abs(abs(v[i]) - 1) < 1e-6:
            return n
    return "(" + ", ".join(f"{x:.3g}" for x in v) + ")"


def _motion(m: dict[str, Any]) -> str:
    if m["move"] == "translate":
        return f"slides along {_axis(m['direction'])}"
    return f"turns about {_axis(m['axis'])} through ({', '.join(f'{x:g}' for x in m['through'])})"


def is_placeholder_designation(des: str) -> bool:
    """The server's own examples (АБВГ.711141.001 in descriptions, АБВГ.301261.010 in prompts): «АБВГ» is the
    textbook placeholder for the organisation code, copied by a model or a newcomer as if it were a pattern."""
    return bool(_PLACEHOLDER.match(des or ""))


def hole_findings(holes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Holes and threads (ESKD plan item 8). Only geometry and KOMPAS's own thread table: a thread that runs to
    the bottom of a blind hole, a hole wider than its thread, a drill below the thread's minor diameter d1, a deep
    hole. The undercut / run-out size (ГОСТ 10549) and the radii and chamfer series (ГОСТ 10948) are not checked:
    KOMPAS has no table of them, and values from memory are not used."""
    out: list[dict[str, Any]] = []

    def add(sev: str, code: str, msg: str, name: str) -> None:
        out.append({"severity": sev, "code": code, "message": msg, "names": [name]})
    for h in holes:
        name, dia, th = h.get("name") or "?", h.get("diameter") or 0.0, h.get("thread")
        depth = h.get("depth")
        if th and th.get("internal"):
            des = th.get("designation") or "thread"
            if dia >= (th.get("d") or 0) - 1e-6:
                add("error", "THREAD_HOLE_TOO_WIDE", f"«{name}»: the hole Ø{dia:g} is not smaller than the thread "
                    f"{des} (d={th.get('d'):g}): nothing for the thread to be cut in", name)
            elif th.get("d1") and dia < th["d1"] - 1e-3:
                add("warning", "THREAD_HOLE_BELOW_D1", f"«{name}»: the hole Ø{dia:g} is below the minor diameter "
                    f"d1={th['d1']:g} of {des} ({th.get('d1_source')}); the tapping drill is the designer's or "
                    "technologist's choice", name)
            if depth is not None and not h.get("through") and th.get("length", 0) >= depth - 1e-6:
                add("warning", "THREAD_TO_BOTTOM", f"«{name}»: the thread {des} is {th['length']:g} mm long in a "
                    f"blind hole {depth:g} mm deep — no room for the tap's run-out; deepen the hole or shorten the "
                    "thread (undercut size per ГОСТ 10549 — by the designer)", name)
        if h.get("perpendicular") is False:
            add("info", "HOLE_OBLIQUE", f"«{name}» is drilled at an angle to its face: a spot face or a jig — the "
                "technologist decides", name)
        elif h.get("oblique_faces_deg"):
            add("info", "HOLE_OBLIQUE_FACE", f"«{name}»: the drill enters or leaves on a face at "
                f"{', '.join(f'{a:g}°' for a in h['oblique_faces_deg'])} to the hole: the drill runs off — a spot "
                "face or a boss square to the hole helps; the technologist decides", name)
        if depth is not None and dia > 0 and depth / dia >= DEEP_HOLE_LD:
            add("info", "HOLE_DEEP", f"«{name}»: depth {depth:g} mm is {depth / dia:.1f}×Ø{dia:g}: deep drilling — "
                "the technologist decides", name)
    return grouped(out)


def grouped(fs: list[dict[str, Any]], keep: int = 20) -> list[dict[str, Any]]:
    """One finding per code (perf dff19b7: 30 deep holes = 30 findings ≈ 6 KB): the first message as the example,
    the first `keep` names and the count."""
    by: dict[str, dict[str, Any]] = {}
    for f in fs:
        g = by.get(f["code"])
        if g is None:
            by[f["code"]] = {**f, "names": list(f.get("names") or [])}
            continue
        g["names"] += f.get("names") or []
    for g in by.values():
        n = len(g["names"])
        if n > 1:
            g["message"] = f"{n} items, e.g. " + g["message"]
            g["count"], g["names"] = n, g["names"][:keep]
    return list(by.values())


def summary(fs: list[dict[str, Any]]) -> dict[str, int]:
    s = {"error": 0, "warning": 0, "info": 0}
    for f in fs:
        s[f["severity"]] += 1
    return s


_REQ_BBOX = {"x": 0, "y": 1, "z": 2}


def requirement_findings(rep: dict[str, Any]) -> list[dict[str, Any]]:
    """ТЗ requirements kept in the product file as variables (engineer lifecycle review, item 5), checked on every
    review: req_mass_max_kg / req_mass_min_kg against the mass, req_bbox_<x|y|z>_max_mm against the box,
    req_cog_<x|y|z>_<max|min>_mm against the centre of mass (model coordinates, plan 09 п. 2.7),
    req_<var>_max / req_<var>_min / req_<var> against the variable <var>. The variable's note says where the
    requirement comes from (e.g. «ТЗ п. 3.2»). A variable whose note starts with «ПРИНЯТО» is an assumption the
    user has not confirmed yet."""
    import re
    out: list[dict[str, Any]] = []
    variables = {v["name"]: v for v in rep.get("variables") or []}
    mass = (rep.get("mass") or {}).get("mass_kg")
    size = ((rep.get("bbox_mm") or {}) or {}).get("size")
    cog = (rep.get("mass") or {}).get("center_mm")
    checked = 0

    def check(req: str, actual: float | None, limit: float, kind: str, what: str, note: str) -> None:
        nonlocal checked
        if actual is None:
            return
        checked += 1
        tol = 1e-6 * max(1.0, abs(limit))
        bad = ((kind == "max" and actual > limit + tol) or (kind == "min" and actual < limit - tol)
               or (kind == "eq" and abs(actual - limit) > tol))
        if bad:
            sign = {"max": "≤", "min": "≥", "eq": "="}[kind]
            out.append({"severity": "error", "code": "REQ_VIOLATED",
                        "message": f"{what} is {actual:.6g}, required {sign} {limit:g}"
                                   + (f" ({note})" if note else ""),
                        "requirement": req, "actual": round(actual, 6), "limit": limit})
    for name, v in variables.items():
        low = name.lower()
        note = (v.get("note") or "").strip()
        if note.upper().startswith("ПРИНЯТО"):
            out.append({"severity": "warning", "code": "ASSUMPTION_UNCONFIRMED", "message": f"«{name}» = "
                        f"{v.get('value')} was assumed, not given by the user: confirm it ({note})", "variable": name})
        if not low.startswith("req_"):
            continue
        limit = v.get("value")
        if not isinstance(limit, (int, float)):
            continue
        if low in ("req_mass_max_kg", "req_mass_min_kg"):
            check(name, mass, limit, "max" if "max" in low else "min", "mass, kg", note)
            continue
        m = re.fullmatch(r"req_bbox_([xyz])_(max|min)_mm", low)
        if m:
            check(name, size[_REQ_BBOX[m[1]]] if size else None, limit, m[2], f"size along {m[1].upper()}, mm", note)
            continue
        m = re.fullmatch(r"req_cog_([xyz])_(max|min)_mm", low)        # plan 09 п. 2.7: the centre of mass
        if m:
            check(name, cog[_REQ_BBOX[m[1]]] if cog else None, limit, m[2],
                  f"centre of mass {m[1].upper()}, mm (model coordinates)", note)
            continue
        m = re.fullmatch(r"req_(.+?)(?:_(max|min))?", name, flags=re.IGNORECASE)
        target = variables.get(m[1]) if m else None
        if target is None:
            out.append({"severity": "info", "code": "REQ_UNCHECKED", "message": f"requirement «{name}» names no "
                        "mass, box axis or variable of the model", "requirement": name})
            continue
        check(name, target.get("value"), limit, (m[2] or "eq").lower(), f"«{m[1]}»", note)
    if checked:
        out.append({"severity": "info", "code": "REQ_CHECKED", "message": f"{checked} requirement(s) of the ТЗ "
                    "checked against the model", "count": checked})
    return out


def set_findings(files: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Readiness of a document set (ESKD set plan, item 7): the matrix designation -> model / drawing /
    specification row, and the findings. Only what the files say; deciding what the set must contain (e.g. a part
    without a drawing marked БЧ, borrowed parts) stays with the designer."""
    import os
    import re
    out: list[dict[str, Any]] = []

    def add(sev: str, code: str, msg: str, **kw: Any) -> None:
        out.append({"severity": sev, "code": code, "message": msg, **kw})

    def base(des: str) -> str:                         # «АБВГ.301261.010 СБ» -> «АБВГ.301261.010»
        return re.sub(r"\s*(СБ|СП|ВО|ГЧ|МЧ|УЧ|ТЧ|ВП|ВС|ВД|ПЗ|ТУ)$", "", (des or "").strip())
    models = [f for f in files if f.get("type") in ("part", "assembly")]
    drawings = [f for f in files if f.get("type") == "drawing"]
    specs = [f for f in files if f.get("type") == "specification"]
    for f in files:
        if f.get("error"):
            add("warning", "SET_UNREADABLE", f"{f['path']}: {f['error']}")
    seen: dict[str, list[str]] = {}
    for m in models:
        if not m.get("designation"):
            add("warning", "SET_NO_DESIGNATION", f"{m['file']}: the model has no designation", file=m["file"])
            continue
        if is_placeholder_designation(m["designation"]):
            add("warning", "SET_DESIGNATION_PLACEHOLDER", f"{m['file']}: the designation {m['designation']} is the "
                "server's documentation example, not a real one", file=m["file"])
        seen.setdefault(m["designation"], []).append(m["file"])
    for des, fs in seen.items():
        if len(fs) > 1:
            add("error", "SET_DUPLICATE_DESIGNATION", f"{des} is used by {len(fs)} models: {', '.join(fs)}",
                designation=des)
    matrix = []
    spec_rows = {r.get("designation"): s["file"] for s in specs for r in s.get("rows") or [] if r.get("designation")}
    for des, fs in sorted(seen.items()):
        m = next(x for x in models if x.get("designation") == des)
        paths = {os.path.normcase(x["path"]) for x in models if x.get("designation") == des and x.get("path")}
        drw = [d for d in drawings if base(d.get("designation", "")) == des
               or paths & set(d.get("models") or [])]           # by the views' model too (П.11 / Б4)
        spc = [s for s in specs if base(s.get("designation", "")) == des]
        row = {"designation": des, "name": m.get("name"), "model": fs[0], "drawing": [d["file"] for d in drw],
               "specification": [s["file"] for s in spc], "in_specification_of": spec_rows.get(des)}
        matrix.append(row)
        if not drw:
            add("info", "SET_NO_DRAWING", f"{des} «{m.get('name')}» has no drawing in the set (fine if it is "
                "made without one, БЧ)", names=[des])
        if m["type"] == "assembly":
            if not any((d.get("designation") or "").rstrip().endswith("СБ") for d in drw):
                add("warning", "SET_NO_ASSEMBLY_DRAWING", f"{des}: no assembly drawing (СБ) in the set",
                    designation=des)
            if not spc:
                add("warning", "SET_NO_SPECIFICATION", f"{des}: no specification in the set", designation=des)
    # by the model the views show, not by the designation (plan 09 П.11 / gap Б4): a drawing whose model got a new
    # designation was neither stale nor in the matrix — the old designation in its title block matched nothing
    for d in drawings:
        for src in d.get("models") or []:
            mm = next((x for x in models if os.path.normcase(x["path"]) == src), None)
            if mm is None:
                continue
            if mm.get("mtime") and d.get("mtime") and mm["mtime"] > d["mtime"]:
                add("warning", "SET_DRAWING_STALE", f"{d['file']} is older than its model {mm['file']}: "
                    "drw_rebuild, check, save", designation=mm.get("designation") or base(d.get("designation", "")))
            if mm.get("designation") and base(d.get("designation", "")) != mm["designation"]:
                add("warning", "SET_DRAWING_DESIGNATION", f"{d['file']} shows the model {mm['file']} "
                    f"({mm['designation']}) but its title block says «{d.get('designation') or '—'}»: drw_rebuild "
                    "and drw_set_stamp(refresh=true)", designation=mm["designation"], file=d["file"])
    for s in specs:
        for r in s.get("rows") or []:
            if r.get("section") in ("Детали", "Сборочные единицы") and r.get("designation") \
                    and r["designation"] not in seen:
                add("info", "SET_ROW_WITHOUT_MODEL", f"{s['file']}: «{r.get('name')}» {r['designation']} has no model "
                    "in the set (borrowed or not added)", designation=r["designation"])
    literas = {d.get("litera") for d in drawings + specs if d.get("litera")}
    if len(literas) > 1:
        add("warning", "SET_LITERA_MIXED", f"the set carries different литеры: {', '.join(sorted(literas))}")
    for d in drawings + specs:
        missing = [k for k, v in (d.get("people") or {}).items() if not v and k in ("developer", "checker")]
        if missing:
            add("info", "SET_PEOPLE_EMPTY", f"{d['file']}: {', '.join(missing)} not filled", file=d["file"])
    out = [f for f in out if f["code"] != "SET_NO_DRAWING"] + grouped(   # perf 86c4473 / dff19b7
        [f for f in out if f["code"] == "SET_NO_DRAWING"])
    order = {"error": 0, "warning": 1, "info": 2}
    out.sort(key=lambda f: order[f["severity"]])
    return matrix, out
