"""Plan 09 item 3.3: the degrees of freedom components keep after their mates (s74) — read only. Mate base objects
(faces, planes of components, vertices, straight edges) come in their component's coordinates; the component's
GetMatrix3D (rows X, Y, Z, origin) takes them to the assembly."""

from __future__ import annotations

import math
import time
from typing import Any

import pythoncom

from .. import dof
from .com_base import cast, normal_at, try_cast
from .com_base import transform_point as _asm

DOF_BUDGET_S = 10.0


def _dir(m: Any, v: Any) -> tuple[float, float, float]:
    return dof._unit(tuple(v[0] * m[k] + v[1] * m[4 + k] + v[2] * m[8 + k] for k in range(3)))


def to_local(m: Any, p: Any) -> list[float]:
    """An assembly point -> the component's own coordinates (m: GetMatrix3D, rows X, Y, Z, origin)."""
    d = [p[k] - m[12 + k] for k in range(3)]
    return [sum(d[j] * m[4 * k + j] for j in range(3)) for k in range(3)]


def to_assembly(m: Any, desc: dict[str, Any]) -> dict[str, Any]:
    """A select description read in a component's coordinates -> the assembly's: points (point, start, end) moved,
    the normal turned (protocol 52, lesson 17)."""
    out = dict(desc)
    for key in ("point", "start", "end"):
        if key in out:
            out[key] = list(_asm(m, out[key]))
    if "normal" in out:
        out["normal"] = [round(c, 6) for c in _dir(m, out["normal"])]
    return out


def _local_geometry(o: Any) -> dict[str, Any] | None:
    """plane / line / point of a mate's base object in its component's coordinates; None = not modelled."""
    f = try_cast(o, "IFace")
    if f is not None:
        u0, v0, v1 = f.ParamUMin, f.ParamVMin, f.ParamVMax
        p = tuple(float(x) for x in f.GetPoint(u0, v0)[1:])
        if f.IsPlanar:
            return {"kind": "plane", "n": normal_at(f, u0, v0), "p": p}
        if f.IsCylinder:
            r = float(f.Radius)
            q = tuple(float(x) for x in f.GetPoint(u0, v1)[1:])
            ax = dof._unit(tuple(q[k] - p[k] for k in range(3)))
            n = normal_at(f, u0, v0)
            pm = tuple(float(x) for x in f.GetPoint((u0 + f.ParamUMax) / 2, v0)[1:])
            c = tuple(p[k] - r * n[k] for k in range(3))               # convex: the axis behind the normal
            w = tuple(pm[k] - c[k] for k in range(3))
            al = dof._dot(w, ax)
            if abs(math.sqrt(max(dof._dot(w, w) - al * al, 0.0)) - r) > 1e-3 * max(1.0, r):
                c = tuple(p[k] + r * n[k] for k in range(3))
            return {"kind": "line", "a": ax, "p": c}
        return None
    pl = try_cast(o, "IPlane3D")
    if pl is not None:
        srf = pl.Surface
        u, v = (srf.ParamUMin + srf.ParamUMax) / 2, (srf.ParamVMin + srf.ParamVMax) / 2
        p = [float(c) for c in srf.GetPoint(u, v) if not isinstance(c, bool)][-3:]
        n = [float(c) for c in srf.GetNormal(u, v) if not isinstance(c, bool)][-3:]
        return {"kind": "plane", "n": dof._unit(tuple(n)), "p": tuple(p)}
    vx = try_cast(o, "IVertex")
    if vx is not None:
        _, x, y, z = vx.GetPoint()
        return {"kind": "point", "p": (float(x), float(y), float(z))}
    e = try_cast(o, "IEdge")
    if e is not None and e.IsStraight:
        a = tuple(float(x) for x in e.GetPoint(True)[1:])
        b = tuple(float(x) for x in e.GetPoint(False)[1:])
        return {"kind": "line", "a": dof._unit(tuple(b[k] - a[k] for k in range(3))), "p": a}
    return None


class DofOps:
    """Mixin for ComBackend: free motions of components in asm_components(light) — the assembly review."""

    def _component_dof(self, d3: Any, ref: Any, top: Any, comps: list[dict[str, Any]],
                       mates: list[dict[str, Any]], until: float | None = None) -> None:
        """Adds c["free_motions"] (what is left, relative to its mate partners) to every component that is not fixed
        and has valid mates; c["free_partial"] when a mate of it is not modelled (then no verdict), c["free_against"]
        the partners that are not fixed themselves."""
        by_obj = {c["obj"]: c for c in comps}
        fixed = {c["obj"] for c in comps if c.get("fixed")}
        rows: dict[str, list[list[float]]] = {}
        partners: dict[str, set[str]] = {}
        partial: set[str] = set()
        mats: dict[str, Any] = {}
        until = min(until or math.inf, time.monotonic() + DOF_BUDGET_S)
        mc = top.MateConstraints
        if mc.Count != len(mates):
            return                                            # the list is not the collection: no verdict
        top_file = cast(top, "IPart7").FileName
        for k, row in enumerate(mates):
            objs = row.get("component_objs") or []
            if row.get("excluded") or not row.get("valid") or len(objs) != 2:
                continue
            movers = [o for o in objs if o in by_obj and o not in fixed]
            if not movers:
                continue
            if time.monotonic() > until:
                partial.update(movers)
                continue
            m = cast(mc.MateConstraint3D(k), "IMateConstraint3D")     # only for a mate that matters (perf 1db2230)
            geo = []
            try:
                for bo, owner in zip((m.BaseObject1, m.BaseObject2), objs, strict=True):
                    g = _local_geometry(bo)
                    if g is None:
                        break
                    if owner in by_obj:                       # a component's own coordinates -> the assembly
                        if owner not in mats:
                            p7 = cast(cast(bo, "IModelObject").Part, "IPart7")
                            mats[owner] = cast(p7.Placement, "IPlacement3D").GetMatrix3D()
                        mt = mats[owner]
                        g = {**g, "p": _asm(mt, g["p"]), **({"n": _dir(mt, g["n"])} if "n" in g else {}),
                             **({"a": _dir(mt, g["a"])} if "a" in g else {})}
                    elif cast(cast(bo, "IModelObject").Part, "IPart7").FileName != top_file:
                        g = None                              # a part inside a sub-assembly: not modelled
                        break                                 # (the assembly's own planes are in its coordinates)
                    geo.append(g)
            except pythoncom.com_error:
                geo = []
            r = dof.mate_rows(row.get("kind", ""), *geo) if len(geo) == 2 else None
            for o in movers:
                if r is None:
                    partial.add(o)
                    continue
                rows.setdefault(o, []).extend(r)
                partners.setdefault(o, set()).update(x for x in objs if x != o)
        for o, rr in rows.items():
            c = by_obj[o]
            if o in partial:
                c["free_partial"] = True
                continue
            c["free_motions"] = dof.free_motions(rr)
            loose = sorted(by_obj[p]["name"] for p in partners.get(o, ()) if p in by_obj and p not in fixed)
            if c["free_motions"] and loose:
                c["free_against"] = loose
