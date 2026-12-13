"""Sketches: constraints and dimensions - references to sketch objects, automatic constraints, a dimension with its
variable, what holds a point, removing constraints."""

from __future__ import annotations

import math
from typing import Any

from ..errors import Code, KompasMcpError
from .com_base import as_list, cast, clean, ksHideMessageYes
from .com_sketch import (
    CONSTRAINTS,
    _partner,
    _seg_xy,
    entity_fillet,
    ksCDimWithVariable,
    ksCFixedDim,
    ksCHorizontal,
    ksCMergePoints,
    ksCVertical,
    outline,
)


class SketchConstraintOps:
    """Mixin for ComBackend: the constraints and dimensions of a sketch."""

    @staticmethod
    def _new_constraint(obj: Any, ctype: int, index: int = -1, partner: Any = None, pindex: int = -1,
                        var: str | None = None, axis: Any = None) -> bool:
        c = cast(cast(obj, "IDrawingObject1").NewConstraint(), "IParametriticConstraint")
        c.ConstraintType = ctype
        if index >= 0:
            c.Index = index
        if partner is not None:
            c.Partner = partner
            c.PartnerIndex = pindex
        if axis is not None:
            c.Axis = axis
        if var:
            c.Variable = var
        return bool(c.Create())

    @staticmethod
    def _input_segments(e: dict[str, Any]) -> list[tuple[float, float, float, float]]:
        t = e.get("type")
        if t == "line":
            return [(e["x1"], e["y1"], e["x2"], e["y2"])]
        rounded = entity_fillet(e)
        if rounded is not None:
            return rounded[0]
        if t == "rect":
            x, y, w, h = e["x"], e["y"], e["w"], e["h"]
            pts = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
            return [(*p, *q) for p, q in zip(pts, pts[1:] + pts[:1], strict=True)]
        if t == "polyline":
            pts = [tuple(p) for p in e["points"]]
            return [(*p, *q) for p, q in zip(pts, pts[1:] + (pts[:1] if e.get("closed", True) else []),
                                             strict=False)]
        return []

    def _auto_constraints(self, objs: dict[str, list[Any]], entities: dict[str, dict[str, Any]]) -> int:
        """Joins of consecutive sides of rects/closed polylines and horizontal/vertical for axis-parallel lines —
        decided from the input coordinates (perf 83c4d86 P3: no COM read-back)."""
        n = 0
        for eid, parts in objs.items():
            e = entities.get(eid)
            if e is None:                    # drawn before (x0 …): its joins are KOMPAS's already
                continue
            segs = self._input_segments(e)
            if not segs:
                continue
            sides, arcs = parts[:len(segs)], parts[len(segs):]
            for s, (x1, y1, x2, y2) in zip(sides, segs, strict=True):
                if abs(y1 - y2) < 1e-9 and abs(x1 - x2) > 1e-9:
                    n += self._new_constraint(s, ksCHorizontal)
                elif abs(x1 - x2) < 1e-9 and abs(y1 - y2) > 1e-9:
                    n += self._new_constraint(s, ksCVertical)
            rounded = entity_fillet(e)
            if rounded is not None:
                # s61: ends merged and the arc tangent to BOTH its sides (one tangency left it under-defined), one
                # radius for all corners (equal_radius to the first arc)
                joined = set()
                for a, spec in zip(arcs, rounded[1], strict=True):
                    si, so = sides[spec["in"]], sides[spec["out"]]
                    n += self._new_constraint(si, ksCMergePoints, 1, a, 1 if spec["left"] else 2)
                    n += self._new_constraint(a, ksCMergePoints, 2 if spec["left"] else 1, so, 0)
                    n += self._new_constraint(si, 15, -1, a, -1) + self._new_constraint(a, 15, -1, so, -1)
                    if a is not arcs[0]:
                        n += self._new_constraint(a, 8, -1, arcs[0], -1)
                    joined.add(spec["in"])
                pairs = [(sides[k], sides[k + 1]) for k in range(len(sides) - 1) if k not in joined]
                if outline(e)[1] and len(sides) - 1 not in joined:
                    pairs.append((sides[-1], sides[0]))
                for a, b in pairs:                     # straight corners
                    n += self._new_constraint(a, ksCMergePoints, 1, b, 0)
                continue
            if len(parts) > 1:
                pairs = list(zip(parts, parts[1:], strict=False))
                if e.get("type") == "rect" or e.get("closed", True):
                    pairs.append((parts[-1], parts[0]))
                for a, b in pairs:
                    n += self._new_constraint(a, ksCMergePoints, 1, b, 0)
        return n

    @staticmethod
    def _check_angle_orientation(a: Any, b: Any, spec: dict[str, Any]) -> None:
        """An angle size is oriented: counter-clockwise from line a to line b (spike s36, protocol 37). Drawn the other
        way round (b is 300° from a) with 60 asked, the solver did not refuse — it mirrored the drawn fan and answered
        fully defined. Refused here, with the way out."""
        try:
            v = spec.get("value")
            if v is None and spec.get("expr") is not None:
                v = float(str(spec["expr"]).replace(",", "."))
            if not isinstance(v, (int, float)) or isinstance(v, bool):
                return
            ax1, ay1, ax2, ay2 = _seg_xy(a)
            bx1, by1, bx2, by2 = _seg_xy(b)
        except Exception:  # noqa: BLE001  (not two segments / an expression: nothing to compare)
            return
        ta = math.atan2(ay2 - ay1, ax2 - ax1)
        tb = math.atan2(by2 - by1, bx2 - bx1)
        drawn = math.degrees(tb - ta) % 360.0
        if abs(drawn) < 1e-6 or abs(drawn - 180.0) < 1e-6:
            return
        if (drawn - 180.0) * (float(v) % 360.0 - 180.0) < 0:
            raise KompasMcpError(Code.VALIDATION, f"angle {spec.get('a')} -> {spec.get('b')}: the lines are drawn "
                                 f"{drawn:.1f}° counter-clockwise from a to b, the size asks {float(v):g}°: KOMPAS "
                                 "would mirror the drawing", hint="the angle runs counter-clockwise from a to b: "
                                 "swap a and b, or draw b on the other side of a")
        want = float(v) % 360.0
        other = (180.0 - drawn) % 360.0
        if abs(want - drawn) > 30.0 and abs(want - other) < 5.0:
            # protocol 53 (lesson 2 «Вкладыш», K43): a side drawn «down-left» made 124.6° with the base line, the size
            # asked 55 (the angle on the OTHER side of the line): ok, fully defined — and KOMPAS turned the side over
            # (the bottom 35.85 instead of 14.15)
            raise KompasMcpError(Code.VALIDATION, f"angle {spec.get('a')} -> {spec.get('b')}: the lines as drawn (by "
                                 f"their directions) make {drawn:.1f}°, the size asks {float(v):g}° — the angle on "
                                 "the other side of a line: KOMPAS would turn the line over",
                                 hint=f"draw one of the lines from its other end, or ask {drawn:.4g}° (180° − "
                                      f"{float(v):g}°) for the same picture")

    def _dimension(self, view: Any, objs: dict[str, list[Any]], spec: dict[str, Any], var: str,
                   kinds: dict[str, str]) -> Any:
        sym = cast(view, "ISymbols2DContainer")
        t = spec.get("type")
        off = float(spec.get("offset", 10.0))
        if t in ("length", "horizontal", "vertical"):
            if t == "length":
                seg, _ = self._sk_ref(objs, spec.get("of", ""), "c", kinds)
                try:
                    x1, y1, x2, y2 = _seg_xy(seg)
                except Exception as e:  # noqa: BLE001
                    raise KompasMcpError(Code.VALIDATION, "a length dimension needs a line segment") from e
                orient = 0
                a = b = None
            else:
                a, ia = self._sk_ref(objs, spec.get("a", ""), "p", kinds)
                b, ib = self._sk_ref(objs, spec.get("b", ""), "p", kinds)
                x1, y1 = self._point_xy(a, ia)
                x2, y2 = self._point_xy(b, ib)
                orient = 1 if t == "horizontal" else 2
            ld = sym.LineDimensions.Add()
            ld.X1, ld.Y1, ld.X2, ld.Y2 = x1, y1, x2, y2
            mx, my = (x1 + x2) / 2, (y1 + y2) / 2
            if orient == 1:
                ld.X3, ld.Y3 = mx, max(y1, y2) + off
            elif orient == 2:
                ld.X3, ld.Y3 = max(x1, x2) + off, my
            else:
                ln = math.hypot(x2 - x1, y2 - y1) or 1.0
                ld.X3, ld.Y3 = mx - (y2 - y1) / ln * off, my + (x2 - x1) / ln * off
            ld.Orientation = orient
            ld.Update()
            if a is None:
                cast(ld, "IDrawingObject1").Associate()
            else:  # explicit points: Associate() may pick other geometry at the same place
                self._new_constraint(ld, ksCMergePoints, 0, a, ia)
                self._new_constraint(ld, ksCMergePoints, 1, b, ib)
            dim = ld
        elif t in ("diameter", "radius"):
            curve, _ = self._sk_ref(objs, spec.get("of", ""), "c", kinds)
            dim = (sym.DiametralDimensions if t == "diameter" else sym.RadialDimensions).Add()
            dim.BaseObject = curve
            dim.Angle = float(spec.get("angle", 45.0))
            dim.Update()
        elif t == "angle":
            # s58: IAngleDimensions.Add needs the type (ksDrADimension = 10; without it: type mismatch); the angle
            # between two lines, driving with its variable like the others
            curve, _ = self._sk_ref(objs, spec.get("a", ""), "c", kinds)
            other, _ = self._sk_ref(objs, spec.get("b", ""), "c", kinds)
            self._check_angle_orientation(curve, other, spec)
            dim = cast(sym.AngleDimensions.Add(10), "IAngleDimension")
            dim.BaseObject1, dim.BaseObject2 = curve, other
            dim.Radius = float(spec.get("offset", 15.0))
            dim.Update()
        else:
            raise KompasMcpError(Code.VALIDATION, f"unknown dimension type {t!r}",
                                 hint="length | horizontal | vertical | diameter | radius | angle")
        if spec.get("reference"):           # plan 09 П.35 / gap В13: a reference size (справочный), drives nothing
            return dim
        # a redundant size makes KOMPAS show «Размер может быть только информационным» (live, seen by the user
        # during the П3 run): it answers its own box while the server tries, and the refusal is handled below
        with self._answering(self.app(), ksHideMessageYes):
            made = self._new_constraint(dim, ksCFixedDim) and self._new_constraint(dim, ksCDimWithVariable, var=var)
        if not made:
            # plan 09 П.23 / gap В4: the dimension stayed in the sketch as a non-driving one and the refusal looked
            # like a failure. KOMPAS refuses a driving size that the constraints already fix (a radius from
            # tangencies and coincident ends, equal_radius with a dimensioned arc): remove it and say what fixes it.
            held = self._held_by(curve if t in ("diameter", "radius", "angle")
                                 else (seg if t == "length" else None))
            try:
                cast(dim, "IDrawingObject").Delete()
            except Exception:  # noqa: BLE001,S110  (best effort: the error below is raised anyway)
                pass
            raise KompasMcpError(
                Code.VALIDATION if held else Code.KOMPAS_ERROR,
                f"the {t} dimension would be redundant: " + ", ".join(held) + " already fix it" if held else
                f"KOMPAS did not make the {t} dimension driving (redundant or conflicting with another dimension)",
                hint="drop this dimension or one of those constraints; the size then follows from the rest",
                details={"constraints_on_it": held, **({"kompas": self._kerr()} if not held else {})})
        return dim

    _CONSTRAINT_NAMES = {v[0]: k for k, v in CONSTRAINTS.items()}

    def _held_by(self, curve: Any) -> list[str]:
        """Names of the constraints and dimensions on a sketch curve (for the message of a redundant size)."""
        if curve is None:
            return []
        out: list[str] = []
        try:
            for c in as_list(cast(curve, "IDrawingObject1").Constraints):
                ct = cast(c, "IParametriticConstraint").ConstraintType
                if ct in (ksCFixedDim, ksCDimWithVariable):
                    continue
                name = self._CONSTRAINT_NAMES.get(ct, f"constraint {ct}")
                if name not in out:
                    out.append(name)
        except Exception:  # noqa: BLE001
            return out
        return out

    @staticmethod
    def _point_xy(o: Any, idx: int) -> tuple[float, float]:
        for iface, fn in (("ILineSegment", lambda s: (s.X1, s.Y1) if idx == 0 else (s.X2, s.Y2)),
                          ("ICircle", lambda c: (c.Xc, c.Yc)),
                          ("IPoint", lambda p: (p.X, p.Y)),
                          ("IEllipse", lambda e: (e.Xc, e.Yc)), ("IRegularPolygon", lambda g: (g.Xc, g.Yc)),
                          ("IArc", lambda a: ((a.Xc, a.Yc), (a.X1, a.Y1), (a.X2, a.Y2))[idx])):
            try:
                return fn(cast(o, iface))
            except Exception:  # noqa: BLE001,S112  (QueryInterface refused: try the next kind)
                continue
        raise KompasMcpError(Code.VALIDATION, "this sketch object has no such point")

    def _remove_constraints(self, dc: Any, drawn: list[tuple[str, Any]], targets: list[dict[str, Any]]) -> None:
        """One constraint off the sketch (s59: IParametriticConstraint.Delete and API5 ksDestroyObjConstraint
        refuse; IDrawingObject1.DeleteConstraints takes all of an object's, on both sides): the object's other
        constraints are read, all go, and those are made again. A dimension bound to the object loses its
        «driving» there (s59: D1 read under_defined, driving False) — it is made driving again, with its variable."""
        by_obj: dict[int, list[dict[str, Any]]] = {}
        for t in targets:
            by_obj.setdefault(t["on"], []).append(t)
        dims = [d for t in (9, 10, 13, 14) for d in as_list(dc.Objects(t))]
        for me, drop in by_obj.items():
            obj = drawn[me][1]
            ref = cast(obj, "IDrawingObject").Reference

            def dropped(c: Any, p: Any, drop: list[dict[str, Any]] = drop) -> bool:
                return any(c.ConstraintType == t["type"] and c.Index == t["index"] and (
                    (p is None and t["partner"] is None) or (p is not None and t["partner"] is not None and
                                                             cast(p, "IDrawingObject").Reference ==
                                                             cast(t["partner"], "IDrawingObject").Reference))
                    for t in drop)
            keep = []
            for c in as_list(cast(obj, "IDrawingObject1").Constraints):
                c = cast(c, "IParametriticConstraint")
                p = _partner(c)
                if c.ConstraintType in (ksCDimWithVariable, ksCFixedDim):
                    continue                 # the dimension's own, seen from the object: made on the dimension
                if not dropped(c, p):
                    keep.append((c.ConstraintType, c.Index, p, c.PartnerIndex,
                                 c.Axis if c.ConstraintType == 16 else None))
            bound = []                       # dimensions on this object: (dimension, driving?, variable)
            for d in dims:
                cs = [cast(c, "IParametriticConstraint") for c in as_list(cast(d, "IDrawingObject1").Constraints)]
                if any(p is not None and cast(p, "IDrawingObject").Reference == ref
                       for p in (_partner(c) for c in cs)):
                    var = next((clean(c.Variable) for c in cs if c.ConstraintType == ksCDimWithVariable), None)
                    bound.append((d, any(c.ConstraintType == ksCFixedDim for c in cs), var))
            cast(obj, "IDrawingObject1").DeleteConstraints()
            failed = [self._CONSTRAINT_NAMES.get(t, t) for t, idx, p, pidx, ax in keep
                      if not self._new_constraint(obj, t, idx, p, pidx, axis=ax)]
            for d, driving, var in bound:
                have = {cast(c, "IParametriticConstraint").ConstraintType
                        for c in as_list(cast(d, "IDrawingObject1").Constraints)}
                with self._answering(self.app(), ksHideMessageYes):
                    if driving and ksCFixedDim not in have and not self._new_constraint(d, ksCFixedDim):
                        failed.append(f"driving dimension {var or ''}".strip())
                    if var and ksCDimWithVariable not in have and not self._new_constraint(
                            d, ksCDimWithVariable, var=var):
                        failed.append(f"variable {var}")
            if failed:
                raise KompasMcpError(Code.KOMPAS_ERROR, f"the other constraints of x{me} could not be made again: "
                                     f"{failed}", hint="the sketch was restored; remove the object and draw it again")
