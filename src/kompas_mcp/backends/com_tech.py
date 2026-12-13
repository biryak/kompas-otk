"""Plan 09 item 2.6: technology checks of a part (thin walls, small inner radii, deep narrow slots) by the user's
thresholds — read only, like inspect_check: no tree change, no Undo entry, the Changed flag is kept (s72)."""

from __future__ import annotations

import math
import time
from typing import Any

import pythoncom

from .. import tech
from ..errors import Code, KompasMcpError
from ..handles import TopoRef
from .com_base import as_list, cast, normal_at, o3d_face

TECH_BUDGET_S = 60.0                                  # reading faces + measuring candidates


class TechOps:
    """Mixin for ComBackend: inspect_check(tech=…)."""

    @staticmethod
    def _tech_face(o: Any) -> dict[str, Any] | None:
        f = cast(o, "IFace")
        pts = []
        for e in as_list(f.LimitingEdges):
            e = cast(e, "IEdge")
            for s in (True, False):
                _, x, y, z = e.GetPoint(s)
                pts.append((float(x), float(y), float(z)))
        if not pts:
            return None
        u0, u1, v0, v1 = f.ParamUMin, f.ParamUMax, f.ParamVMin, f.ParamVMax
        if f.IsPlanar:
            _, px, py, pz = f.GetPoint(u0, v0)
            return {"kind": "plane", "n": tech._unit(normal_at(f, u0, v0)), "p": (px, py, pz), "pts": pts}
        if not f.IsCylinder:
            return None
        r = float(f.Radius)
        # s72: the normal points out of the material; s73: normal_at gives it AT the point
        p0 = tuple(float(c) for c in f.GetPoint(u0, v0)[1:])
        pv = tuple(float(c) for c in f.GetPoint(u0, v1)[1:])
        p1 = tuple(float(c) for c in f.GetPoint(u1, v0)[1:])
        axis = tech._unit(tech._sub(pv, p0))
        n = tech._unit(normal_at(f, u0, v0))
        if abs(tech._dot(n, axis)) > 1e-3:
            return None
        c_out = tuple(p0[i] - r * n[i] for i in range(3))       # convex: the axis is behind the normal
        pm = tuple(float(c) for c in f.GetPoint((u0 + u1) / 2, v0)[1:])

        def off_axis(c: tuple[float, ...]) -> float:
            d = tech._sub(pm, c)
            a = tech._dot(d, axis)
            return abs(math.sqrt(max(tech._dot(d, d) - a * a, 0.0)) - r)
        concave = off_axis(c_out) > 1e-3 * max(1.0, r)
        c = tuple(p0[i] + r * n[i] for i in range(3)) if concave else c_out
        if off_axis(c) > 1e-3 * max(1.0, r):
            return None                                     # the normal is not at p0: cannot tell the side
        return {"kind": "cyl", "r": r, "axis": axis, "c": c, "concave": concave,
                "full": math.dist(p0, p1) < 1e-6, "pts": pts}

    def tech_check(self, doc: str, wall_min_mm: float | None = None, inner_radius_min_mm: float | None = None,
                   slot_depth_ratio_max: float | None = None, source: str = "") -> dict[str, Any]:
        if not (wall_min_mm or inner_radius_min_mm or slot_depth_ratio_max):
            raise KompasMcpError(Code.VALIDATION, "give at least one threshold: wall_min_mm, inner_radius_min_mm, "
                                 "slot_depth_ratio_max — from the user or the shop standard, never guessed")
        if not source.strip():
            raise KompasMcpError(Code.VALIDATION, "source of the thresholds is required (the shop standard, the "
                                 "technologist's word)")
        self._guard_modal()
        d, ref = self._resolve(doc)
        self._guard_user_busy(d)
        d3, part = self._top_part(d)
        kd = cast(d3, "IKompasDocument")
        was_changed = bool(kd.Changed)
        t0 = time.perf_counter()
        raw = as_list(cast(part, "IFeature7").ModelObjects(o3d_face))
        faces: list[dict[str, Any]] = []
        objs: list[Any] = []
        unread = done = 0
        for o in raw:
            if time.perf_counter() - t0 > TECH_BUDGET_S / 2:
                break
            done += 1
            try:
                fd = self._tech_face(o)
            except pythoncom.com_error:
                fd = None
            if fd is None:
                unread += bool(cast(o, "IFace").IsPlanar or cast(o, "IFace").IsCylinder)
                continue
            faces.append(fd)
            objs.append(o)
        rev = self._rev(part, ref.key)
        for k in [k for k in self._topo if k[0] == ref.key and k[1] != rev]:
            del self._topo[k]
        store = self._topo.setdefault((ref.key, rev), [])
        base = len(store)
        store.extend(objs)

        def topo(i: int) -> str:
            return str(TopoRef(ref, rev, base + i))
        measured = 0

        def lmin(i: int, j: int) -> float | None:
            nonlocal measured
            if time.perf_counter() - t0 > TECH_BUDGET_S:
                return None
            measured += 1
            try:
                m = cast(part.Measurement3D, "IMeasurement3D")       # a fresh object per pair (s71)
                m.Object1, m.Object2 = objs[i], objs[j]
                m.Calculate()
                return float(m.Lmin)
            except pythoncom.com_error:
                return None
        found: list[dict[str, Any]] = []
        skipped = 0
        try:
            if inner_radius_min_mm:
                by_r: dict[float, dict[str, Any]] = {}
                for x in tech.inner_radii(faces, inner_radius_min_mm):      # one finding per radius
                    g = by_r.setdefault(x["radius_mm"], {"code": "INNER_RADIUS_SMALL", "radius_mm": x["radius_mm"],
                                                         "depth_mm": 0.0, "faces": [],
                                                         "limit_mm": inner_radius_min_mm})
                    g["faces"].append(topo(x["face"]))
                    g["depth_mm"] = max(g["depth_mm"], x["depth_mm"])
                found += list(by_r.values())
            if wall_min_mm:
                for x in tech.wall_candidates(faces, wall_min_mm):
                    i, j = x["faces"]
                    lm = lmin(i, j)
                    if lm is None:
                        skipped += 1
                        continue
                    if lm < wall_min_mm - 1e-9:
                        found.append({"code": "WALL_THIN", "faces": [topo(i), topo(j)], "what": x["what"],
                                      "thickness_mm": round(lm, 4), "limit_mm": wall_min_mm})
            if slot_depth_ratio_max:
                nb: dict[int, set[int]] | None = None
                for x in tech.slot_candidates(faces, slot_depth_ratio_max):
                    i, j = x["faces"]
                    a, b, w = faces[i], faces[j], x["width_mm"]
                    big = max(max(tech._dot(p, e) for p in a["pts"]) - min(tech._dot(p, e) for p in a["pts"])
                              for e in tech._basis(a["n"]))
                    if big / w <= slot_depth_ratio_max:
                        continue                              # even the longest side is not deep enough
                    if time.perf_counter() - t0 > TECH_BUDGET_S:
                        skipped += 1
                        continue
                    fa, fb = cast(objs[i], "IFace"), cast(objs[j], "IFace")
                    if nb is None:
                        nb = tech.neighbours(faces)
                    near = nb.get(i, set()) & nb.get(j, set())        # by shared edge ends; KOMPAS confirms
                    joined = [k for k in sorted(near)
                              if faces[k]["kind"] == "plane" and abs(tech._dot(faces[k]["n"], a["n"])) < 1e-6
                              and cast(objs[k], "IFace").IsConnectedWith(fa)
                              and cast(objs[k], "IFace").IsConnectedWith(fb)]
                    best = None
                    for q in tech.pick_floor([faces[k] for k in joined]):
                        dep = tech.slot_depth(a, b, faces[joined[q]])
                        if dep is not None and (best is None or dep > best[1]):
                            best = (joined[q], dep)
                    if best and best[1] / w > slot_depth_ratio_max + 1e-9:
                        found.append({"code": "SLOT_DEEP", "faces": [topo(i), topo(j)], "floor": topo(best[0]),
                                      "width_mm": round(w, 4), "depth_mm": round(best[1], 4),
                                      "ratio": round(best[1] / w, 3), "limit": slot_depth_ratio_max})
        finally:
            if not was_changed:
                cast(d3, "IKompasDocument1").SetChanged(False)
        not_checked = ["sharp inner corners without a fillet", "slots without a floor (through slots)",
                       "faces other than planes and cylinders"]
        if unread:
            not_checked.append(f"{unread} face(s) whose sides could not be read")
        if done < len(raw):
            not_checked.append(f"{len(raw) - done} face(s) not read (time budget)")
        if skipped:
            not_checked.append(f"{skipped} candidate pair(s) not measured (time budget)")
        return {"backend": "com", "doc": doc, "revision": rev, "source": source,
                "thresholds": {k: v for k, v in (("wall_min_mm", wall_min_mm),
                                                 ("inner_radius_min_mm", inner_radius_min_mm),
                                                 ("slot_depth_ratio_max", slot_depth_ratio_max)) if v},
                "faces_read": len(faces), "pairs_measured": measured, "findings": found,
                "not_checked": not_checked, "time_s": round(time.perf_counter() - t0, 3),
                "note": "by the nominal geometry; a draft for the technologist, who decides"}
