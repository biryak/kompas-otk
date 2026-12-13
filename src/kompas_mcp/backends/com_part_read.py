"""Read-only reports on a part: bodies, holes with their threads, the stock (заготовка) estimate."""

from __future__ import annotations

import math
from typing import Any

from .com_base import (
    as_list,
    cast,
    clean,
    kompas_major,
    o3d_face,
    pythoncom,
    try_cast,
)


class PartReadOps:
    """Mixin for ComBackend: the part sections of inspect_model."""

    def _bodies(self, d3: Any, part: Any, ref: Any) -> list[dict[str, Any]]:
        out = []
        for b in as_list(cast(part, "IFeature7").ResultBodies):
            b7 = try_cast(b, "IBody7")
            if b7 is None:
                continue
            g = b7.GetGabarit()
            out.append({"obj": self._handle_of(d3, ref, b), "name": clean(b7.Name),
                        # ПВ.2: a surface (no volume, no mass) is told from a solid
                        "kind": "solid" if b7.IsSolid else "surface",
                        "bbox_mm": [round(x, 6) for x in g[1:]]})
        return out

    @staticmethod
    def _hole_form_read(h3: Any, ht: int) -> dict[str, Any]:
        """IHole3D.HoleType 1-4 (s-p20) with its sizes."""
        hp = h3.HoleParameters
        try:
            if ht == 1:
                p = cast(hp, "ISpotfacingHoleParameters")
                return {"form": "counterbore", "counterbore": {"diameter": round(p.SpotfacingDiameter, 4),
                                                               "depth": round(p.SpotfacingDepth, 4)}}
            if ht == 2:
                p = cast(hp, "ICountersinkHoleParameters")
                return {"form": "countersink", "countersink": {"diameter": round(p.CountersinkDiameter, 4),
                                                               "angle": round(p.CountersinkAngle, 4)}}
            if ht == 3:
                p = cast(hp, "ICountersinkSpotfacingHoleParameters")
                return {"form": "countersink_counterbore",
                        "counterbore": {"diameter": round(p.SpotfacingCountersinkDiameter, 4),
                                        "depth": round(p.SpotfacingDepth, 4)},
                        "countersink": {"angle": round(p.CountersinkAngle, 4)}}
            if ht == 4:
                p = cast(hp, "IConicHoleParameters")
                return {"form": "cone", "cone": {"diameter": round(p.ConicDiameter, 4),
                                                 "angle": round(p.ConicAngle, 4)}}
            if ht == 5:
                return {"form": "library"}
        except pythoncom.com_error:
            pass
        return {"form": f"type {ht}"}

    def _holes_read(self, part: Any) -> list[dict[str, Any]]:
        """Hole features with their threads for the review (ESKD plan item 8, spike s40): diameter, depth, drill
        point; the cosmetic thread on the hole's cylinder (IThreads.FindThread) with designation, pitch, length and
        the minor diameter d1 from KOMPAS's own thread table (thread.db) — the source of the checks."""
        from .. import threads
        try:
            hs = cast(part, "IModelContainer").Holes3D
            ths = cast(part, "ISymbols3DContainer").Threads
        except pythoncom.com_error:
            return []
        db = None
        d1s: dict[str, float | None] = {}
        out = []
        copies: dict[str, int] = {}
        for i in range(hs.Count):
            try:
                hole = hs.Hole3D(i)
                h3 = cast(hole, "IHole3D")
                if h3.Diameter < 1e-9:
                    # a copy made by a pattern or a mirror: it reads Diameter 0 and Perpendicular False under the
                    # name of its source — plan 09 П.9 / gap Ж7, false HOLE_OBLIQUE on every copy (lessons 09, 11)
                    copies[clean(h3.Name)] = copies.get(clean(h3.Name), 0) + 1
                    continue
                row: dict[str, Any] = {"name": clean(h3.Name), "diameter": round(h3.Diameter, 4),
                                       "through": h3.DepthType == 1}
                if not row["through"]:
                    row["depth"] = round(h3.Depth, 4)
                ht = int(h3.HoleType)
                if ht:                                    # plan 09 П.20: the form of the hole's entry
                    row.update(self._hole_form_read(h3, ht))
                disp = cast(hole, "IHoleDisposal")
                axis = None
                if not disp.Perpendicular:
                    row["perpendicular"] = False      # drilled at an angle to its face (s42)
                elif row["through"]:                  # only a through hole has an exit (perf 5fd23b6)
                    base = cast(disp.BaseSurface, "IFace")
                    if base.IsPlanar:                 # on a round face the normal is not the axis (5fd23b6)
                        ok, *n = base.GetNormal(0.5, 0.5)
                        axis = n if ok else None
                tilt: list[float] = []
                for f in as_list(cast(hole, "IFeature7").ModelObjects(o3d_face)):
                    face = cast(f, "IFace")
                    if not face.IsCylinder or abs(face.Radius * 2 - h3.Diameter) > 1e-3:
                        continue
                    if axis is not None:              # planar entry / exit faces not square to the axis (s42);
                        for g in as_list(face.ConnectedFaces):     # every piece of a cylinder cut by a slot
                            g = cast(g, "IFace")
                            if g.IsPlanar:
                                ok, *m = g.GetNormal(0.5, 0.5)
                                if ok:
                                    dot = min(1.0, abs(sum(a * b for a, b in zip(axis, m, strict=True))))
                                    deg = math.degrees(math.acos(dot))
                                    if deg > 1.0 and round(deg, 1) not in tilt:
                                        tilt.append(round(deg, 1))
                    if "thread" in row:
                        continue
                    t = ths.FindThread(f)
                    if t is None:
                        continue
                    t = cast(t, "IThread")
                    tp = cast(t, "IThreadsParameters")
                    th = {"name": clean(t.Name), "designation": clean(tp.Designation), "d": tp.Diameter,
                          "p": tp.Pitch, "length": round(t.Lenght, 4), "internal": bool(tp.Internal)}
                    des = th["designation"]
                    if des not in d1s:                 # ten M6 holes: one lookup (perf dff19b7)
                        try:
                            db = db or threads.find_db(kompas_major())
                            d1s[des] = threads.resolve(des, None, db)["d1"]
                        except Exception:  # noqa: BLE001 - not a metric thread of the default table: no d1 check
                            d1s[des] = None
                    if d1s[des] is not None:
                        th["d1"], th["d1_source"] = d1s[des], "KOMPAS thread.db"
                    row["thread"] = th
                if tilt:
                    row["oblique_faces_deg"] = tilt
                out.append(row)
            except pythoncom.com_error:
                continue
        for row in out:
            if row["name"] in copies:
                row["copies"] = copies.pop(row["name"])
        out += [{"name": n, "copies": c, "source_not_found": True} for n, c in copies.items()]
        return out

    def _stock(self, d3: Any, part: Any, mass: dict[str, Any] | None = None) -> dict[str, Any]:
        """Data for the blank (ESKD plan item 9, TK-14): material, mass, the overall box; a part whose largest
        cylinder spans two box sides is round — Ø × L. The ENVELOPE (box or cylinder, no allowances) and the part
        mass over it: allowances, the stock size from the assortment and the real utilisation are the
        technologist's."""
        m = mass or self._fresh_mass(d3, part, touch="auto")   # the mass section of this report if built (5fd23b6)
        ok, x1, y1, z1, x2, y2, z2 = part.GetGabarit(True, True)
        if not ok:
            return {"error": "no overall box"}
        size = [x2 - x1, y2 - y1, z2 - z1]
        out: dict[str, Any] = {"material": m["material"], "density_g_cm3": m["density_g_cm3"],
                               "mass_kg": round(m["mass_kg"], 6), "box_mm": [round(v, 3) for v in size]}
        # round only if two box sides are equal and a cylinder of that diameter exists: the box decides first,
        # then the faces are walked to the first such cylinder (perf 5fd23b6)
        pair = next(((i, j) for i, j in ((0, 1), (0, 2), (1, 2))
                     if abs(size[i] - size[j]) <= max(0.01, 1e-4 * size[i])), None)
        dia = 0.0
        if pair is not None:
            want = size[pair[0]]
            for f in as_list(cast(part, "IFeature7").ModelObjects(o3d_face)):
                face = cast(f, "IFace")
                if face.IsCylinder and abs(2 * face.Radius - want) <= max(0.01, 1e-4 * want):
                    dia = want
                    break
        if dia > 0:
            length = size[({0, 1, 2} - set(pair)).pop()]
            vol = math.pi * dia * dia / 4 * length
            out["shape"], out["diameter_mm"], out["length_mm"] = "round", round(dia, 3), round(length, 3)
        else:
            vol = size[0] * size[1] * size[2]
            out["shape"] = "prismatic"
        env = vol * (m["density_g_cm3"] or 0) / 1e6
        if env > 0:
            out["envelope_mass_kg"] = round(env, 6)
            out["mass_over_envelope"] = round(m["mass_kg"] / env, 3)
        out["note"] = ("envelope without allowances: the stock size from the assortment, allowances and the real "
                       "utilisation (КИМ) are the technologist's")
        return out
