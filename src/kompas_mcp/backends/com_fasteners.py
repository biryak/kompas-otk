"""Plan 09 item 3.2: the fastener audit of an assembly (s73) — read only. Component faces come in the component's
own coordinates; IPlacement3D.GetMatrix3D (rows X, Y, Z, origin) takes them to the assembly."""

from __future__ import annotations

import math
import time
from typing import Any

import pythoncom

from .. import fasteners, threads
from ..errors import Code, KompasMcpError
from .com_base import (
    as_list,
    cast,
    clean,
    kompas_major,
    normal_at,
    o3d_face,
)
from .com_base import (
    transform_point as _asm,
)
from .com_base import (
    vdot as _dot,
)
from .com_base import (
    vsub as _sub,
)

FASTENER_BUDGET_S = 60.0


def _dir(m: Any, v: Any) -> tuple[float, float, float]:
    return tuple(v[0] * m[k] + v[1] * m[4 + k] + v[2] * m[8 + k] for k in range(3))


class FastenerOps:
    """Mixin for ComBackend: asm_check_collisions(fasteners=…)."""

    @staticmethod
    def _cylinders(p7: Any) -> list[dict[str, Any]]:
        """The cylinders of a component in ITS OWN coordinates: radius, axis, centre, span ends, convex or not
        (s72: the normal points out of the material; s73: normal_at gives it at the point)."""
        out = []
        for o in as_list(cast(p7, "IFeature7").ModelObjects(o3d_face)):
            f = cast(o, "IFace")
            if not f.IsCylinder:
                continue
            r = float(f.Radius)
            u0, v0, v1 = f.ParamUMin, f.ParamVMin, f.ParamVMax
            a = tuple(float(x) for x in f.GetPoint(u0, v0)[1:])
            b = tuple(float(x) for x in f.GetPoint(u0, v1)[1:])
            n = normal_at(f, u0, v0)
            ln = math.dist(a, b)
            if ln < 1e-9:
                continue
            ax = tuple(x / ln for x in _sub(b, a))
            # the normal at a is radial: the axis is r behind it (convex) or r in front of it (concave)
            pm = tuple(float(x) for x in f.GetPoint((u0 + f.ParamUMax) / 2, v0)[1:])
            c_out = tuple(a[k] - r * n[k] for k in range(3))
            w = _sub(pm, c_out)
            al = _dot(w, ax)
            convex = abs(math.sqrt(max(_dot(w, w) - al * al, 0.0)) - r) < 1e-3 * max(1.0, r)
            c = c_out if convex else tuple(a[k] + r * n[k] for k in range(3))
            out.append({"r": r, "axis": ax, "c": c, "a": a, "b": b, "convex": convex})
        return out

    @staticmethod
    def _placed(cyls: list[dict[str, Any]], m: Any) -> list[dict[str, Any]]:
        """The same cylinders in the assembly, by the instance's matrix (perf 684f409: a hundred equal bolts were
        a hundred reads of one file)."""
        return [{**c, "axis": _dir(m, c["axis"]), "c": _asm(m, c["c"]), "a": _asm(m, c["a"]), "b": _asm(m, c["b"])}
                for c in cyls]

    def asm_fasteners(self, doc: str, engage_min_d: float | None = None, protrusion_min_p: float | None = None,
                      source: str = "") -> dict[str, Any]:
        if (engage_min_d or protrusion_min_p) and not source.strip():
            raise KompasMcpError(Code.VALIDATION, "a norm needs its source (the shop standard, the designer's word)")
        self._guard_modal()
        d, d3, top = self._assembly(doc)
        self._guard_user_busy(d)
        t_start = time.perf_counter()
        parts = top.Parts
        comps = []
        for i in range(parts.Count):
            p7 = cast(parts.Part(i), "IPart7")
            ok, *g = p7.GetGabarit(True, True)
            comps.append({"name": clean(p7.Name), "p7": p7, "m": cast(p7.Placement, "IPlacement3D").GetMatrix3D(),
                          "box": g if ok else None})
        local: dict[str, list[dict[str, Any]]] = {}       # by file + name: one read per part, not instance
        placed: dict[int, list[dict[str, Any]]] = {}

        def cyls(i: int) -> list[dict[str, Any]]:
            if i not in placed:
                p7 = comps[i]["p7"]
                try:
                    # POLYNOM's fasteners of every size share one template file (s73: Болт М12x40 and М8x25 both
                    # in PLib_Bolt_1_900.m3d) — the name, which carries the size, is part of the key
                    key = f"{clean(p7.FileName)}|{comps[i]['name']}" if clean(p7.FileName) else f"#{i}"
                    if key not in local:
                        local[key] = self._cylinders(p7)
                    placed[i] = self._placed(local[key], comps[i]["m"])
                except pythoncom.com_error:
                    placed[i] = []
            return placed[i]
        tdb = threads.find_db(kompas_major())
        thr: dict[str, dict[str, Any]] = {}
        rows, ok_names, skipped, unread = [], [], [], []
        for i, c in enumerate(comps):
            spec = fasteners.parse(c["name"])
            if not spec:
                continue
            if time.perf_counter() - t_start > FASTENER_BUDGET_S:
                skipped.append(c["name"])
                continue
            dnom = spec["d"]
            shank = [s for s in cyls(i) if s["convex"] and abs(2 * s["r"] - dnom) <= 0.1 * dnom]
            if not shank:
                unread.append(c["name"])
                continue
            ax, ctr = shank[0]["axis"], shank[0]["c"]
            ts = [_dot(_sub(p, ctr), ax) for s in shank for p in (s["a"], s["b"])
                  if abs(abs(_dot(s["axis"], ax)) - 1) < 1e-6]
            lo, hi = min(ts), max(ts)
            headed = spec["kind"] != "шпилька"
            if c["box"]:                                   # the head side: the box centre leans to it
                gc = [(c["box"][k] + c["box"][3 + k]) / 2 for k in range(3)]
                if _dot(_sub(gc, ctr), ax) > (lo + hi) / 2:
                    ax = tuple(-x for x in ax)
                    lo, hi = -hi, -lo
            key = f"M{dnom:g}" + (f"x{spec['pitch']:g}" if spec["pitch"] else "")
            if key not in thr:
                try:
                    thr[key] = threads.resolve(key, None, tdb)
                except KompasMcpError:
                    thr[key] = {}
            t = thr[key]
            if not t:
                unread.append(c["name"])
                continue
            holes = []
            reach = (hi - lo)
            for j, o in enumerate(comps):
                if j == i or not o["box"] or not self._line_hits_box(ctr, ax, lo - reach, hi + reach, o["box"]):
                    continue
                for h in cyls(j):
                    if h["convex"] or abs(abs(_dot(h["axis"], ax)) - 1) > 1e-6:
                        continue
                    w = _sub(h["c"], ctr)
                    al = _dot(w, ax)
                    if math.sqrt(max(_dot(w, w) - al * al, 0.0)) > 0.01:
                        continue                         # not coaxial
                    t0, t1 = sorted((_dot(_sub(h["a"], ctr), ax) - lo, _dot(_sub(h["b"], ctr), ax) - lo))
                    holes.append({"component": o["name"], "diameter": 2 * h["r"], "t0": t0, "t1": t1,
                                  "nut": fasteners.is_nut(o["name"])})
            row = fasteners.audit({"name": c["name"], "d": dnom, "shank_mm": hi - lo, "headed": headed}, holes,
                                  float(t["d1"]), float(t["p"]), engage_min_d, protrusion_min_p)
            if row["findings"]:
                rows.append(row)
            else:
                ok_names.append(c["name"])
        not_checked = ["clearance hole sizes against a standard (the diameters are listed)",
                       "nominal geometry only: tolerances and the thread run-out are not taken into account"]
        if unread:
            not_checked.append(f"{len(unread)} fastener(s) whose shank or thread could not be read: "
                               + ", ".join(sorted(set(unread))[:5]))
        if skipped:
            not_checked.append(f"{len(skipped)} fastener(s) after the time budget")
        return {"backend": "com", "doc": doc, "fasteners_checked": len(rows) + len(ok_names),
                "with_findings": rows[:50], "ok_count": len(ok_names), "ok_sample": sorted(set(ok_names))[:5],
                "norms": {k: v for k, v in (("engage_min_d", engage_min_d),
                                            ("protrusion_min_p", protrusion_min_p)) if v},
                **({"source": source} if source else {}), "not_checked": not_checked,
                "time_s": round(time.perf_counter() - t_start, 3)}

    @staticmethod
    def _line_hits_box(p: Any, ax: Any, t0: float, t1: float, box: list[float], grow: float = 1.0) -> bool:
        lo, hi = [x - grow for x in box[:3]], [x + grow for x in box[3:]]
        for k in range(3):
            if abs(ax[k]) < 1e-12:
                if not lo[k] <= p[k] <= hi[k]:
                    return False
                continue
            a, b = (lo[k] - p[k]) / ax[k], (hi[k] - p[k]) / ax[k]
            t0, t1 = max(t0, min(a, b)), min(t1, max(a, b))
            if t0 > t1:
                return False
        return True
