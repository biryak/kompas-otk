"""Assemblies: the bill of materials, collisions between components and the smallest gaps."""

from __future__ import annotations

import math
import os
import re
from contextlib import nullcontext
from typing import Any

from ..errors import Code, KompasMcpError
from .com_asm import (
    COLLISION_TYPES,
    POLYNOM_VAULT,
)
from .com_base import (
    as_list,
    cast,
    clean,
    pythoncom,
    try_cast,
)


def _split_impossible(items: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The collisions whose value is larger than the overlap of the two parts' solid boxes are NOT intersections
    (KOMPAS gave a whole body's volume — F30-2, pass 82); they are returned apart so the report says ok while naming
    what to look at. Pure, so the split is tested without KOMPAS."""
    real = [x for x in items if not x.get("value_impossible")]
    suspected = [x for x in items if x.get("value_impossible")]
    return real, suspected


class AsmCheckOps:
    """Mixin for ComBackend: asm_bom, asm_check_collisions."""

    SECTIONS = ("Сборочные единицы", "Детали", "Стандартные изделия")

    BOM_LIMIT = 5000                                   # components walked at most (levels="all")

    def asm_bom(self, doc: str, levels: str = "top", embodiments: str = "current") -> dict[str, Any]:
        """Bill of materials grouped by ГОСТ Р 2.106-2019 sections (assemblies, parts, standard products); identical
        components (same designation, name, material) are counted. levels="all" (ESKD plan item 9, s41) walks the
        sub-assemblies: the quantity is per product, each row says where it is used (per unit of its parent) and
        its mass per piece (IPart7.Mass is in grams, s41). A sub-assembly is walked ONCE — also across embodiments
        — its other instances multiply the counts (perf a3b0670 P2, 5fd23b6); each property is read once.
        Components excluded from calculation are not counted. embodiments="all" (s42): the quantities of every
        embodiment of the top assembly, read through IEmbodiment.Part — the document is not switched or changed."""
        d, d3, top = self._assembly(doc)
        em = try_cast(top, "IEmbodimentsManager")
        state: dict[str, Any] = {"meta": {}, "cache": {}, "walked": 0}
        if not (embodiments == "all" and em is not None and em.EmbodimentCount > 1):
            return self._bom_of(doc, top, levels, state)
        by: dict[str, Any] = {}
        for i in range(em.EmbodimentCount):
            mark = clean(em.GetEmbodimentMarking(i, 0, False)) or str(i)
            by[mark] = self._bom_of(doc, cast(em.Embodiment(i).Part, "IPart7"), levels, state)
        rows: dict[tuple, dict[str, Any]] = {}
        for mark, r in by.items():
            for it in r["items"]:
                k = (it["section"], it["designation"], it["name"], it["material"])
                row = rows.get(k)
                if row is None:
                    row = rows[k] = {**it, "by_embodiment": {}}
                    row.pop("quantity", None)
                    if "used_in" in row:
                        row["used_in"] = list(row["used_in"])
                elif "used_in" in it:                  # «where used» of every embodiment, not only the first
                    row["used_in"] += [u for u in it["used_in"] if u not in row["used_in"]]
                row["by_embodiment"][mark] = it["quantity"]
        for row in rows.values():
            for mark in by:
                row["by_embodiment"].setdefault(mark, 0)
        first = next(iter(by.values()))
        order = {s: n for n, s in enumerate(self.SECTIONS)}
        res = {k: v for k, v in first.items() if k not in ("mass_of_parts_kg", "excluded_skipped")}
        res.update({"embodiments": list(by), "items": sorted(
            rows.values(), key=lambda r: (order[r["section"]], r["designation"], r["name"])),
            "total_components": {m: r["total_components"] for m, r in by.items()},
            "warnings": sorted({w for r in by.values() for w in r["warnings"]}),
            "note": first["note"].replace("in the CURRENT embodiment", "per embodiment")})
        if levels == "all":
            res["mass_of_parts_kg_by_embodiment"] = {m: r.get("mass_of_parts_kg") for m, r in by.items()}
        skipped = {m: r["excluded_skipped"] for m, r in by.items() if r.get("excluded_skipped")}
        if skipped:
            res["excluded_skipped"] = skipped
        return res

    def _bom_of(self, doc: str, top: Any, levels: str, state: dict[str, Any]) -> dict[str, Any]:
        meta: dict[tuple, dict[str, Any]] = state["meta"]     # rows by key: shared by the embodiments
        cache: dict[tuple, dict[tuple, int]] = state["cache"]  # sub-assembly -> its per-unit counts
        excluded = 0

        def contents(p7_parent: Any, parent: str, used: dict[tuple, dict[str, int]]) -> dict[tuple, int]:
            nonlocal excluded
            counts: dict[tuple, int] = {}
            parts = p7_parent.Parts
            try:                                        # ksExcludedAndUnloadParts: None when there are none,
                ex = p7_parent.PartsEx(2)               # a tuple of parts otherwise (live) -> Excluded is read
                any_excluded = bool(ex)                 # per component only then (perf 5fd23b6)
            except pythoncom.com_error:
                any_excluded = True
            for i in range(parts.Count):
                state["walked"] += 1
                if state["walked"] > self.BOM_LIMIT:
                    raise KompasMcpError(Code.VALIDATION, f"more than {self.BOM_LIMIT} distinct components walked",
                                         hint="levels='top' and walk sub-assemblies one by one")
                comp = parts.Part(i)
                if any_excluded and cast(comp, "IFeature7").Excluded:   # «исключить из расчёта»: not in the BOM
                    excluded += 1
                    continue
                p7 = cast(comp, "IPart7")
                fn, marking, name, detail = clean(p7.FileName), clean(p7.Marking), clean(p7.Name), bool(p7.Detail)
                material = clean(p7.Material) if detail else ""
                standard = bool(p7.Standard) or POLYNOM_VAULT in fn.lower()
                section = self.SECTIONS[2] if standard else self.SECTIONS[1] if detail else self.SECTIONS[0]
                # group as a specification does: by section + designation + name (+ material). FileName is NOT a
                # key: in an unsaved assembly every instance reads like '>>Деталь (Компонент) 3.m3d' (live)
                key = (section, marking, name, material)
                if key not in meta:
                    row = meta[key] = {"section": section, "designation": marking, "name": name,
                                       "material": material, "file": fn if not fn.startswith(">") else None}
                    if levels == "all":
                        try:
                            row["mass_kg"] = round(p7.Mass / 1000.0, 6)
                        except pythoncom.com_error:
                            row["mass_kg"] = None
                counts[key] = counts.get(key, 0) + 1
                if levels != "all":
                    continue
                w = used.setdefault(key, {})
                w[parent] = w.get(parent, 0) + 1
                if detail or standard:
                    continue
                sub_key = (marking, name)
                sub = cache.get(sub_key) if (marking or name) else None
                if sub is None:
                    sub_used: dict[tuple, dict[str, int]] = {}
                    sub = {"counts": contents(p7, marking or name, sub_used), "used": sub_used}
                    if marking or name:
                        cache[sub_key] = sub
                for k, n in sub["counts"].items():
                    counts[k] = counts.get(k, 0) + n
                for k, ws in sub["used"].items():         # a sub-assembly's «where used» is per its own unit
                    dst = used.setdefault(k, {})
                    for p, n in ws.items():
                        dst[p] = n
            return counts
        used: dict[tuple, dict[str, int]] = {}
        counts = contents(top, clean(top.Marking) or clean(top.Name), used)
        order = {s: n for n, s in enumerate(self.SECTIONS)}
        items = []
        for k, n in counts.items():
            row = {**meta[k], "quantity": n}
            if levels == "all":
                row["used_in"] = [{"in": p, "per_unit": c} for p, c in used.get(k, {}).items()]
            items.append(row)
        items.sort(key=lambda r: (order[r["section"]], r["designation"], r["name"]))
        warnings = [f"«{r['name']}» has no designation" for r in items
                    if not r["designation"] and r["section"] != self.SECTIONS[2]]
        res: dict[str, Any] = {"backend": "com", "doc": doc, "levels": levels, "items": items,
                               "designation": clean(top.Marking), "name": clean(top.Name),
                               "total_components": top.Parts.Count if levels == "top"
                               else sum(r["quantity"] for r in items),
                               "warnings": warnings,
                               "note": "sections from the component flags; a part file put into «Стандартные "
                                       "изделия» via part_set_properties(spec_section=…) is listed here as a detail "
                                       "— spec_create shows the final sections"}
        if excluded:
            res["excluded_skipped"] = excluded
        if levels == "all":
            leaf = [r for r in items if r["section"] != self.SECTIONS[0]]
            if all(r.get("mass_kg") is not None for r in leaf):
                res["mass_of_parts_kg"] = round(sum(r["mass_kg"] * r["quantity"] for r in leaf), 6)
            res["note"] += ("; quantities are per product in the CURRENT embodiment; component masses are as "
                            "KOMPAS last calculated them — asm_edit(action=rebuild) if a part was changed")
        return res

    PAIRWISE_LIMIT = 40

    def _collide(self, container: Any, group: list[Any], tolerance: bool = False,
                 threads: bool = True) -> list[tuple[int, float]]:
        """One interference run among `group` (Regime 0): [(type, value)], the temporary object deleted again.
        In the recalc mode Update() answers False and CalculateCollisions still computes (s168): the answer is read
        there, and a missing result is the failure."""
        col = container.Add()
        try:
            col.Regime = 0
            col.Objects1 = list(group)
            # lesson 18 (protocols 39, 46; s204): a cosmetic thread M14 in its tapped hole (Ø11.835) read 439 mm3 of
            # «intersection»; KOMPAS's «учитывать резьбу» counts the threaded joint as 0 — named apart below
            col.CheckThreads = threads
            if not col.Update() and not tolerance:
                raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS rejected the collision check", details=self._kerr())
            r = col.CalculateCollisions()
            if tolerance and r is None:
                raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS gave no collision result in the recalc mode",
                                     details=self._kerr())
            n = r.CollisionsCount if r is not None else 0
            return [(r.CollisionType(i), r.CollisionValue(i)) for i in range(n)]
        finally:
            try:
                cast(col, "IFeature7").Delete()
            except pythoncom.com_error:
                pass

    def _pair_overlap(self, d3: Any, top: Any, a: Any, b: Any) -> float:
        """The volume (mm³) two components share, 0 when they only touch: one interference run on the pair, with Undo
        off as in asm_check_collisions (the temporary object makes no entry). Perf c8d2d7d P3: boxes that do not
        meet share nothing — the (second-long on heavy parts) interference run is skipped."""
        try:
            ga = cast(a, "IPart7").GetGabarit(True, True)
            gb = cast(b, "IPart7").GetGabarit(True, True)
            if ga[0] and gb[0] and any(ga[1 + k] > gb[4 + k] + 1e-6 or gb[1 + k] > ga[4 + k] + 1e-6
                                       for k in range(3)):
                return 0.0
        except (pythoncom.com_error, TypeError, IndexError):
            pass                                   # no boxes: the run decides
        d3.EnableUndo = False
        try:
            return sum(v for t, v in self._collide(cast(top, "IMeasurementContainer").Collisions, [a, b])
                       if COLLISION_TYPES.get(t) == "intersection")
        finally:
            d3.EnableUndo = True

    @staticmethod
    def _solid_boxes(p7: Any) -> list[list[float]] | None:
        """The assembly boxes of a component's SOLID bodies (s296: IPart7.GetGabarit takes in the copied surfaces at
        any flags - the Окно's box spanned the whole panel; IBody7.GetGabarit is in the part's own coordinates, its
        8 corners go through the placement). None when no solid is read (a subassembly): the part's box decides."""
        try:
            m = list(cast(p7.Placement, "IPlacement3D").GetMatrix3D())       # rows X, Y, Z, origin
            out = []
            for b in as_list(cast(p7, "IFeature7").ResultBodies) or []:
                b7 = cast(b, "IBody7")
                if not b7.IsSolid:
                    continue
                g = [float(c) for c in b7.GetGabarit()[-6:]]
                pts = [[m[12 + k] + x * m[k] + y * m[4 + k] + z * m[8 + k] for k in range(3)]
                       for x in (g[0], g[3]) for y in (g[1], g[4]) for z in (g[2], g[5])]
                out.append([min(q[k] for q in pts) for k in range(3)] + [max(q[k] for q in pts) for k in range(3)])
            return out or None
        except (pythoncom.com_error, TypeError, IndexError, AttributeError):
            return None

    @classmethod
    def _impossible_volumes(cls, objs: list[Any], items: list[dict[str, Any]]) -> None:
        """Pass 71 (lesson 20, F70-A11; s293): with the sample's «Крышка лотка» (6 surfaces beside its solid) KOMPAS
        gave the WHOLE volume of the other part as the intersection (Низ 14 986 mm³ where the two boxes overlap by
        2 855). An intersection cannot exceed the overlap of the two parts' solids' boxes: such a value is marked, the
        bound given. Pass 72 (F72-A2, s296): a copied surface of Кнопки crosses the Окно's solid - KOMPAS gave the
        Окно's whole 72,045 while the solids are 33 mm apart; the parts' boxes (surfaces in) did not tell."""
        boxes: dict[int, Any] = {}

        def box(k: int) -> Any:
            if k not in boxes:
                p7 = cast(objs[k], "IPart7")
                boxes[k] = cls._solid_boxes(p7)
                if boxes[k] is None:
                    ok_, *g = p7.GetGabarit(True, True)
                    boxes[k] = [[float(c) for c in g]] if ok_ else None
            return boxes[k]
        for x in items:
            if "_ij" not in x or x.get("type") != "intersection" or float(x.get("value") or 0.0) <= 0.0:
                continue
            a, b = box(x["_ij"][0]), box(x["_ij"][1])
            if a is None or b is None:
                continue
            bound = 0.0
            for ba in a:
                for bb in b:
                    v = 1.0
                    for k in range(3):
                        v *= max(0.0, min(ba[k + 3], bb[k + 3]) - max(ba[k], bb[k]))
                    bound += v
            if float(x["value"]) > bound * (1 + 1e-6) + 1e-6:
                x["value_impossible"] = True
                x["box_overlap_mm3"] = round(bound, 3)

    def asm_check_collisions(self, doc: str, components: list[str] | None = None,
                             min_gap_mm: float | None = None, tolerance_recalc: Any = None) -> dict[str, Any]:
        """Interference check between components (Regime 0 = among the selected objects; all top-level components
        by default). Collision objects are BODIES whose .Part is the assembly itself (live), so the colliding
        components are named by re-checking pairs (up to PAIRWISE_LIMIT components). Temporary ICollision objects,
        deleted afterwards; no Undo entry; Changed kept. AssemblyAsOneObject=True crashes KOMPAS (s15b): unused.
        tolerance_recalc (R3 blocker 1, s168): the assembly is rebuilt at a «Пересчёт размеров» recalc for the check
        and put back (mode, current recalc); a document that is ALREADY in the mode is checked as it stands."""
        self._guard_modal()
        d, d3, top = self._assembly(doc)
        self._guard_exploded(d3, "the collision check")
        _, ref = self._resolve(doc)
        kd = cast(d3, "IKompasDocument")
        was_changed = bool(kd.Changed)
        in_mode = bool(d3.ToleranceMode)
        if min_gap_mm is not None and tolerance_recalc is not None:
            raise KompasMcpError(Code.VALIDATION, "min_gap_mm is not measured inside the tolerance_recalc window",
                                 hint="leave the recalc on (part_set_properties display={recalc}) and check the "
                                      "gaps in a call of their own", changed="no")
        parts = top.Parts
        objs = ([self._find_obj(d3, h) for h in components] if components
                else [parts.Part(i) for i in range(parts.Count)])
        if len(objs) < 2:
            raise KompasMcpError(Code.VALIDATION, "need at least two components")
        # plan 10-И П5 (s270): a board unit (a subassembly made from IDF) is checked by its parts — the ЭРИ against
        # the housing by designator; pairs inside one unit are the board's own design and are not checked
        group: list[int | None] = [None] * len(objs)
        units: list[dict[str, Any]] = []
        if not components:
            objs, group, units = self._expand_board_units(objs)
        owner = {id(o): units[g]["name"] for o, g in zip(objs, group, strict=True) if g is not None}

        def allowed(i: int, j: int) -> bool:
            return group[i] is None or group[i] != group[j]
        container = cast(top, "IMeasurementContainer").Collisions

        def run(group: list[Any]) -> list[tuple[int, float]]:
            return self._collide(container, group, tolerance=tol)

        def info(o: Any) -> dict[str, Any]:
            p7 = cast(o, "IPart7")
            r = {"name": clean(p7.Name), "marking": clean(p7.Marking)}
            if id(o) in owner:
                r["board_unit"] = owner[id(o)]
            try:
                r["obj"] = self._obj_handle(d3, ref, o)
            except (KompasMcpError, pythoncom.com_error):     # a part inside a subassembly may have no handle here
                pass
            return r

        tol = tolerance_recalc is not None or in_mode
        if tolerance_recalc is not None:
            window = self._recalc_window(d, d3, top, tolerance_recalc)
        else:
            cur = self._recalc_manager(d).CurrentRecalc if in_mode else None
            window = nullcontext({"recalc": clean(cur.Name) if cur is not None else "", "kind": "current",
                                  "mode_was_on": True} if in_mode else {})
        items: list[dict[str, Any]] = []
        named = False
        with window as tinfo:
            d3.EnableUndo = False
            try:
                found = run(objs)
                # perf efec0e4 P3: the pairs are counted, and listed only when they are named
                sizes = [group.count(k) for k in range(len(units))]
                n_pairs = len(objs) * (len(objs) - 1) // 2 - sum(k * (k - 1) // 2 for k in sizes)
                if found and n_pairs <= self.PAIRWISE_LIMIT * (self.PAIRWISE_LIMIT - 1) // 2:
                    pairs_all = [(i, j) for i in range(len(objs)) for j in range(i + 1, len(objs)) if allowed(i, j)]
                    named = True
                    infos: dict[int, dict[str, Any]] = {}       # perf f7c293a P3: info() once a component

                    def info_at(k: int) -> dict[str, Any]:
                        if k not in infos:
                            infos[k] = info(objs[k])
                        return infos[k]
                    for i, j in pairs_all:
                        for t, v in run([objs[i], objs[j]]):
                            items.append({"type": COLLISION_TYPES.get(t, str(t)), "a": info_at(i),
                                          "b": info_at(j), "value": v, "_ij": (i, j)})
                else:
                    items = [{"type": COLLISION_TYPES.get(t, str(t)), "value": v} for t, v in found]
                self._impossible_volumes(objs, items)
                # protocol 58 (B17): the overlap of a «joint» pair without KOMPAS's thread rule, in the same window
                for x in items:
                    if "_ij" in x and abs(float(x.get("value") or 0.0)) <= 1e-9:
                        i, j = x["_ij"]
                        x["_bare"] = round(sum(v for _t, v in self._collide(container, [objs[i], objs[j]],
                                                                            tolerance=tol, threads=False)), 4)
                if tol:
                    tinfo.update(self._component_boxes(objs))
            finally:
                d3.EnableUndo = True
                if not was_changed and not tinfo.get("created"):
                    cast(d3, "IKompasDocument1").SetChanged(False)
        # perf e8b8486 P3: s204 read the SAME CollisionType (0) for a threaded joint, a contact and an intersection —
        # the value 0 is what tells; it means a joint only while CheckTangent stays off (_collide never sets it)
        joints = [x for x in items if abs(float(x.get("value") or 0.0)) <= 1e-9]
        items = [x for x in items if x not in joints]
        for x in items:
            x.pop("_ij", None)
        # F30-2 (pass 82): KOMPAS answered a WHOLE BODY's volume for pairs where a copied surface of one component
        # crosses the other's solid — the answer marks those value_impossible; they are not intersections, so they
        # go apart (with the box bound) instead of turning ok to false and posing as collisions
        items, suspected = _split_impossible(items)
        out = {"backend": "com", "doc": doc, "checked": len(objs), "collision_count": len(items),
               "ok": not items, "collisions": items, "note": "value of an intersection is its volume in mm3"}
        if suspected:
            out["suspected"] = suspected
            out["note"] += ("; suspected: KOMPAS gave a whole body's volume (not an intersection) — the pair may "
                            "overlap by at most box_overlap_mm3, look at it in view_capture or a section")
        bad = list(suspected)
        if bad:
            names = "; ".join(f"{x['a']['name']} / {x['b']['name']}: {x['value']:.3f} > {x['box_overlap_mm3']}"
                              for x in bad[:4])
            out.setdefault("warnings", []).append(
                f"KOMPAS's intersection volume exceeds the overlap of the two parts' solids' boxes ({names}): it is "
                "not the intersection (KOMPAS gave a whole body's volume - seen when a copied surface of one part "
                "crosses the other's solid); the "
                "parts may still overlap, by at most box_overlap_mm3 - check with view_capture or a section")
        if joints:
            out["thread_joints"] = [{k: x[k] for k in ("a", "b") if k in x} or {"type": x["type"]} for x in joints]
            # protocol 58 (lesson 16, B17 [10]): a nut on 1 mm of the thread and 7 mm of the smooth shank was a
            # «joint» too — KOMPAS's rule counts the whole pair as one. The overlap without the rule is given, and
            # a warning: it is the thread's own overlap only when the thread is engaged over the hole's length
            for j, x in zip(out["thread_joints"], joints, strict=True):
                if "_bare" in x:
                    j["overlap_without_thread_mm3"] = x["_bare"]
            out["note"] += ("; thread_joints: a thread in a tapped hole — KOMPAS counts the pair as no interference "
                            "(its own «учитывать резьбу»)")
            out.setdefault("warnings", []).append(
                "KOMPAS's thread rule counts a threaded pair as a joint even when the thread is engaged only partly "
                "(a nut half on the smooth shank): compare overlap_without_thread_mm3 with the thread's own overlap "
                "(π/4·(D² − d1²) × the engaged length) — more is a real interference")
        if units:
            out["board_units"] = [{"name": u["name"], "parts": u["parts"]} for u in units]
            out["note"] += ("; a board unit is checked by its parts (the components by designator) against the rest; "
                            "pairs inside one unit are not checked")
        if items and not named:
            out["note"] += f"; more than {self.PAIRWISE_LIMIT} components: pairs not named (pass components=…)"
        if tol:
            if tinfo.get("created"):
                out["receipt"] = self._recalc_receipt(d, tinfo)
            if tinfo.get("warning"):
                out.setdefault("warnings", []).append(tinfo.pop("warning"))
            out["tolerance_recalc"] = tinfo
            out["note"] += ("; at the sizes of the recalc «" + tinfo["recalc"] + "», not the nominal ones"
                            + (" (the document was already in the recalc mode and stays so)"
                               if tolerance_recalc is None else "; the mode and the current recalc are put back"))
        if min_gap_mm is not None:
            out.update(self._min_gaps(d3, ref, top, objs, float(min_gap_mm), info, was_changed, allowed,
                                      {k: u["matrix"] for k, u in enumerate(units)}, group))
            # protocol 56 (lesson 17, A22): «these pairs touch» for a pair that only INTERSECTS — the least distance
            # is 0 for both; the pairs of the collision check are taken out
            hit = {frozenset((c.get("a", {}).get("name"), c.get("b", {}).get("name")))
                   for c in out.get("collisions", [])}
            if out.get("touching_pairs") and hit:
                out["touching_pairs"] = [p for p in out["touching_pairs"]
                                         if frozenset(x.strip() for x in p.split(" – ")) not in hit]
                if not out["touching_pairs"]:
                    out.pop("touching_pairs")
                    out.pop("touching_note", None)
            if in_mode:      # lesson 17 step 27 («Обрабатывать касания» in the mode): the model as it stands
                out["gap_note"] = ("measured on the assembly as it stands — «Пересчёт размеров» is on "
                                   f"(«{clean(self._recalc_manager(d).CurrentRecalc.Name)}»); "
                                   + out.get("gap_note", ""))
            out["ok"] = out["ok"] and not out["gaps"]
        return out

    GAP_BUDGET_S = 60.0

    def _min_gaps(self, d3: Any, ref: Any, top: Any, objs: list[Any], limit: float, info: Any,
                  was_changed: bool, allowed: Any = None, mats: dict[int, list[float]] | None = None,
                  group: list[int | None] | None = None) -> dict[str, Any]:
        """Plan 09 п. 3.1 (research 06 № 8): pairs of components closer than `limit` but not touching, by
        IPart7.Measurement3D between the components (s25), as the assembly stands (the recalc mode if on). Pairs
        whose boxes are farther apart than the limit are not measured; a contact (0 mm, a mate) is not a gap
        finding."""
        import time
        boxes = []
        for k, o in enumerate(objs):
            ok_, *g = cast(o, "IPart7").GetGabarit(True, True)
            gk = group[k] if group else None
            # s270: the box of a part inside a subassembly is in the subassembly's axes
            boxes.append((box_in(g, mats[gk]) if gk is not None and mats else g) if ok_ else None)

        pairs = [(i, j) for i, j in self._close_pairs(boxes, limit) if allowed is None or allowed(i, j)]
        gaps: list[dict[str, Any]] = []
        touching: list[str] = []
        measured = 0
        failed: list[str] = []
        until = time.monotonic() + self.GAP_BUDGET_S
        try:
            for i, j in pairs:
                if time.monotonic() > until:
                    break
                measured += 1
                try:
                    # s71: between two components Calculate returns -1 with Lmin right; a fresh measurement per
                    # pair, so a failed one reads its initial 0 (no gap), never the previous pair's value
                    m = cast(top.Measurement3D, "IMeasurement3D")
                    m.Object1, m.Object2 = objs[i], objs[j]
                    m.Calculate()
                    lmin = float(m.Lmin)
                except pythoncom.com_error:              # perf 490391c: a component without a body and the like
                    failed.append(f"{info(objs[i])['name']} – {info(objs[j])['name']}")
                    continue
                if 1e-6 < lmin < limit:
                    gaps.append({"a": info(objs[i]), "b": info(objs[j]), "gap_mm": round(lmin, 4)})
                elif lmin <= 1e-6:      # lesson 17: a pair touching anywhere reads 0 — a gap elsewhere hides
                    touching.append(f"{info(objs[i])['name']} – {info(objs[j])['name']}")
        finally:
            if not was_changed:
                cast(d3, "IKompasDocument1").SetChanged(False)
        gaps.sort(key=lambda g: g["gap_mm"])
        out: dict[str, Any] = {"min_gap_mm": limit, "gaps": gaps, "pairs_measured": measured,
                               "gap_note": self._gap_note(len(pairs), measured, failed)}
        if touching:
            out["touching_pairs"] = touching
            out["touching_note"] = ("these pairs touch (the least distance is 0), so a narrow gap elsewhere between "
                                    "them is not seen by this measurement")
        return out

    def _expand_board_units(self, objs: list[Any]) -> tuple[list[Any], list[int | None], list[dict[str, Any]]]:
        """Top-level components with each board unit (a subassembly holding a board part of asm_add_component(IDF):
        a part with no designator in a «…_ecad» folder with its source IDF) replaced by its own parts."""
        out: list[Any] = []
        group: list[int | None] = []
        units: list[dict[str, Any]] = []
        for k, o in enumerate(objs):
            p7 = cast(o, "IPart7")
            inner = [] if p7.Detail else [cast(p7.Parts.Item(i), "IPart7") for i in range(int(p7.Parts.Count))]
            if not any(not clean(q.Marking) and re.search(r"_ecad(_\d+)?$", os.path.basename(os.path.dirname(
                    clean(q.FileName))), re.I) and self._ecad_source(q) is not None for q in inner):
                out.append(o)
                group.append(None)
                continue
            units.append({"name": clean(p7.Name), "parts": len(inner), "top": k,
                          "matrix": list(cast(p7.Placement, "IPlacement3D").GetMatrix3D())})
            out += inner
            group += [len(units) - 1] * len(inner)
        return out, group, units

    @staticmethod
    def _close_pairs(boxes: list[Any], limit: float) -> list[tuple[int, int]]:
        """The pairs whose boxes ([x1, y1, z1, x2, y2, z2] or None = unknown) are within `limit`, the closest boxes
        first (perf 490391c: the time budget goes to the likely gaps of a big assembly)."""
        def dist(a: Any, b: Any) -> float:
            if a is None or b is None:
                return 0.0
            return math.sqrt(sum(max(0.0, a[k] - b[k + 3], b[k] - a[k + 3]) ** 2 for k in range(3)))
        # perf 6b1912f: sweep and prune along X — a far pair is never built (2 000 components: 5 s -> 0,04 s)
        known = sorted((i for i, b in enumerate(boxes) if b is not None), key=lambda i: boxes[i][0])
        out: list[tuple[float, int, int]] = []
        for p, i in enumerate(known):
            for j in known[p + 1:]:
                if boxes[j][0] - boxes[i][3] > limit:
                    break
                dd = dist(boxes[i], boxes[j])
                if dd <= limit:
                    out.append((dd, min(i, j), max(i, j)))
        unknown = [i for i, b in enumerate(boxes) if b is None]   # no box: measured with everything, first
        out += [(0.0, min(i, j), max(i, j)) for i in unknown for j in range(len(boxes)) if j != i
                and (j not in unknown or j > i)]
        return [(i, j) for _, i, j in sorted(out)]

    @staticmethod
    def _gap_note(n_pairs: int, measured: int, failed: list[str]) -> str:
        note = ("the sizes the model has now (nominal unless «Пересчёт размеров» is on); deformation is not taken into "
                "account; a contact (0 mm) is not listed")
        if measured < n_pairs:
            note += f"; time budget: {n_pairs - measured} of {n_pairs} close pairs not measured"
        if failed:
            note += f"; KOMPAS could not measure {len(failed)} pair(s): {', '.join(failed[:10])}"
        return note


def box_in(g: list[float], m: list[float]) -> list[float]:
    """An axis-aligned box [x1, y1, z1, x2, y2, z2] given in a subassembly's axes, in the assembly's: the box of its
    eight corners moved by the subassembly's IPlacement3D matrix (rows X, Y, Z axes, origin)."""
    xs, ys, zs = [], [], []
    for x in (g[0], g[3]):
        for y in (g[1], g[4]):
            for z in (g[2], g[5]):
                xs.append(x * m[0] + y * m[4] + z * m[8] + m[12])
                ys.append(x * m[1] + y * m[5] + z * m[9] + m[13])
                zs.append(x * m[2] + y * m[6] + z * m[10] + m[14])
    return [min(xs), min(ys), min(zs), max(xs), max(ys), max(zs)]
