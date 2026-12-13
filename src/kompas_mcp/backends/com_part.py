"""Part-modelling operations (PLAN §4–§6): each `_op_*` builds one feature inside StageOps._stage; `batch` runs
several in one container."""

from __future__ import annotations

from typing import Any

from ..errors import Code, KompasMcpError
from .com_base import (
    try_cast,
)


def batch_unknown_keys(fn: Any, args: dict[str, Any]) -> list[str]:
    """Keys a batch step gives that its operation does not take (none checked when it takes **kw)."""
    import inspect
    ps = inspect.signature(fn).parameters
    if any(p.kind is inspect.Parameter.VAR_KEYWORD for p in ps.values()):
        return []
    return sorted(k for k in args if k not in ps)


# ksCurveStyleEnum of the lines a drawing's geometry may take (plan 09 П.29 / gap Е7): основная, тонкая, осевая,
# штриховая, утолщённая (ГОСТ 2.303)
LINE_STYLES = {"main": 1, "thin": 2, "axis": 3, "dashed": 4, "thick": 7}




def table_file_problems(path: str) -> str | None:
    """The lines of a «Массив по таблице» file that are not three numbers (protocol 54), or None."""
    try:
        with open(path, encoding="utf-8-sig", errors="replace") as fh:
            lines = [ln.strip() for ln in fh]
    except OSError as e:
        return f"cannot read {path}: {e}"
    wrong = []
    for n, ln in enumerate(lines, 1):
        if not ln:
            continue
        parts = ln.split()                       # space or tab; «x;y» KOMPAS refuses (s186)
        try:
            [float(x) for x in parts]
        except ValueError:
            wrong.append(f"line {n} {ln!r}: numbers with a point, split by spaces or tabs")
            continue
        if len(parts) != 3:
            wrong.append(f"line {n} has {len(parts)} numbers")
    return "; ".join(wrong[:5]) if wrong else None


def face_turn_deg(f: Any, v: float, n: int = 12) -> float:
    """The angle (deg) a cylindrical face spans round its axis at parameter v — U runs over the FACE's own angle, not
    a full turn (protocol 57, lesson 2: a sector face read 3.6° per 1 % where it was 0.45°). Points along U, the
    centre of the circle through three of them, the turns between successive radius vectors summed."""
    import math as _m
    us = [f.ParamUMin + (f.ParamUMax - f.ParamUMin) * k / n for k in range(n + 1)]
    pts = [f.GetPoint(u, v)[1:] for u in us]
    a, b, c = pts[0], pts[n // 2], pts[-1]
    ab = [b[i] - a[i] for i in range(3)]
    ac = [c[i] - a[i] for i in range(3)]
    nrm = [ab[1] * ac[2] - ab[2] * ac[1], ab[2] * ac[0] - ab[0] * ac[2], ab[0] * ac[1] - ab[1] * ac[0]]
    nn = sum(x * x for x in nrm)
    if nn < 1e-18:                               # a full circle's ends meet: a turn
        return 360.0
    ab2, ac2 = sum(x * x for x in ab), sum(x * x for x in ac)

    def cross(p: list[float], q: list[float]) -> list[float]:
        return [p[1] * q[2] - p[2] * q[1], p[2] * q[0] - p[0] * q[2], p[0] * q[1] - p[1] * q[0]]
    t1, t2 = cross(nrm, ab), cross(ac, nrm)
    ctr = [a[i] + (ac2 * t1[i] + ab2 * t2[i]) / (2 * nn) for i in range(3)]
    total = 0.0
    for p, q in zip(pts, pts[1:], strict=False):
        r1 = [p[i] - ctr[i] for i in range(3)]
        r2 = [q[i] - ctr[i] for i in range(3)]
        d = sum(x * y for x, y in zip(r1, r2, strict=True)) / ((sum(x * x for x in r1) * sum(x * x for x in r2)) ** 0.5
                                                               or 1.0)
        total += _m.degrees(_m.acos(max(-1.0, min(1.0, d))))
    return total

def refused_chain_fallback(f: Any, objs: list[Any], n_given: int, budget: int = 12) -> tuple[list[Any], bool]:
    """s181 (lesson 2 «Вкладыш» К16): KOMPAS refused the whole tangent chain (error 38) where it builds the given
    edges and most of the chain. First the chain without ONE of the edges it added, the farthest first (К16: one
    «other» edge where the chain leaves the groove's floor; without it 11 of 12 build); then grown one edge at a
    time from the given ones, an edge staying if the rounding still builds. perf c606c7d P3: `budget` counts every
    f.Update (the final one too); the first phase takes at most half of it so the second still runs on a long
    chain; a refused set is not rebuilt back — the next try sets its own edges. Returns (edges, built)."""
    for k in list(range(len(objs) - 1, n_given - 1, -1))[:budget // 2]:
        budget -= 1
        f.BaseObjects = objs[:k] + objs[k + 1:]
        if f.Update():
            return objs[:k] + objs[k + 1:], True
    keep = objs[:n_given]
    last_ok = False
    for e in objs[n_given:]:
        if budget <= 1:                          # one Update is kept for the final set
            break
        budget -= 1
        f.BaseObjects = [*keep, e]
        last_ok = bool(f.Update())
        if last_ok:
            keep.append(e)
    if last_ok:
        return keep, True                        # the last try was the kept set itself
    f.BaseObjects = keep
    return keep, bool(f.Update())


def edge_ends(edges: list[Any]) -> list[list[list[float]] | None]:
    """Both ends of each edge in mm; None for an edge KOMPAS no longer reads (GetPoint answers False: s208)."""
    out: list[list[list[float]] | None] = []
    for e in edges:
        ed = try_cast(e, "IEdge")
        pts = [ed.GetPoint(end) for end in (True, False)] if ed is not None else []
        out.append([[round(float(c), 3) for c in p[1:]] for p in pts] if pts and all(p[0] for p in pts) else None)
    return out


class PartOps:
    """Mixin for ComBackend: batch - several part operations in one call. The operations themselves: PartSketchOps,
    PartExtrudeOps, PartEdgeOps, PartPatternOps, PartSurfaceOps, PartHoleOps."""

    # ---------------------------------------------------------------- batch: one stage, one Ctrl+Z
    _BATCH_OPS = {"sketch": "_op_sketch", "extrude": "_op_extrude", "revolve": "_op_revolve",
                  "fillet_chamfer": "_op_fillet_chamfer", "shell": "_op_shell", "pattern": "_op_pattern",
                  "aux_plane": "_op_aux", "hole": "_op_hole", "sweep": "_op_sweep", "loft": "_op_loft",
                  "thread": "_op_thread", "rib": "_op_rib", "draft": "_op_draft", "body": "_op_body"}

    def batch(self, doc: str, ops: list[dict[str, Any]], dry_run: bool = False) -> dict[str, Any]:
        if not ops:
            raise KompasMcpError(Code.VALIDATION, "ops is empty")

        def body(ctx: dict[str, Any]) -> dict[str, Any]:
            ctx["doc"] = doc
            # volume before the current boss/cut step: the stage snapshot until a step changes the volume
            # (sketches and planes do not; perf ea2b340 P3), then measured again only when a boss/cut comes
            vol: float | None = ctx["before"]["volume_mm3"]
            for i, o in enumerate(ops):
                o = dict(o)
                kind = o.pop("op", None)
                if kind not in self._BATCH_OPS:
                    raise KompasMcpError(Code.VALIDATION, f"ops[{i}]: unknown op {kind!r}",
                                         hint="one of " + ", ".join(self._BATCH_OPS))
                if kind == "sketch":                   # same default as sketch_create (video review, task 2)
                    o.setdefault("parametric", True)
                    o.setdefault("auto_dimensions", True)
                if "operation" in o and kind != "body":   # 'op' names the batch step, so boss/cut travels as
                    o["op"] = o.pop("operation")          # 'operation' (a body step's boolean keeps the name)
                solid = kind in ("extrude", "revolve", "sweep", "loft")
                if solid and vol is None:
                    vol = self._fresh_mass(ctx["d3"], ctx["part"], touch=True)["volume_mm3"]
                fn = getattr(self, self._BATCH_OPS[kind])
                bad = batch_unknown_keys(fn, o)
                if bad:            # perf 729d3f8: a misspelt key ended in TypeError -> INTERNAL
                    raise KompasMcpError(Code.VALIDATION, f"ops[{i}] ({kind}): unknown {bad}",
                                         hint="the keys of the matching tool (e.g. part_extrude for extrude)")
                try:
                    ctx["results"].append(fn(ctx, **o))
                except KompasMcpError as e:
                    raise KompasMcpError(e.code, f"ops[{i}] ({kind}): {e.message}", e.hint, e.details) from None
                if solid:
                    # plan 09 П.1 / gap А2: a single part_extrude checks that a cut removes material, a batch did
                    # not — a cut beside the part answered ok and left an empty feature
                    now = self._fresh_mass(ctx["d3"], ctx["part"], touch=True)["volume_mm3"]
                    dv, tol = now - vol, 1e-6 * max(1.0, vol)
                    op = o.get("op")
                    cut = op in ("cut", "intersect")
                    if op == "intersect" and (now <= tol or dv >= -tol):      # perf d72e7c5 P3.1: its own wording
                        raise KompasMcpError(Code.VERIFY_FAILED, f"ops[{i}] ({kind}): " + (
                            "nothing overlaps the body: the intersect would leave no material" if now <= tol else
                            "the new feature encloses the whole body, so the intersect cuts nothing off"))
                    if (cut and dv >= -tol) or (not cut and dv <= tol):
                        raise KompasMcpError(Code.VERIFY_FAILED,
                                             f"ops[{i}] ({kind}): expected the volume to "
                                             f"{'shrink' if cut else 'grow'}, it changed by {dv:.6g} mm3 "
                                             f"({'cut went outside the material? ' if cut else ''}try "
                                             "direction='reverse')")
                    vol = now
                elif kind in ("fillet_chamfer", "shell", "pattern", "hole", "thread", "rib", "draft", "body"):
                    vol = None   # these change the volume too: measure again before the next boss/cut
            return {"created": list(ctx["results"])}

        return self._stage(doc, "batch", body, None, dry_run=dry_run)
