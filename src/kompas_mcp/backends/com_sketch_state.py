"""Sketches: their state - variables, sketches tied to each other, the re-solve after a change and whether a sketch
is fully defined."""

from __future__ import annotations

from typing import Any

from ..errors import Code, KompasMcpError
from .com_base import as_list, cast, clean
from .com_sketch import (
    _NAMEISH,
    STATES,
    bind_dimension_vars,
    constraint_rows,
    drawn_objects,
    ksCDimWithVariable,
    ksCFixedDim,
    sketch_open_ends,
)


class SketchStateOps:
    """Mixin for ComBackend: the definition state of sketches."""

    @staticmethod
    def _set_sketch_vars(sk: Any, frag: Any, values: dict[str, Any]) -> None:
        """Inside BeginEdit: set driving variables and re-solve the fragment (s29c)."""
        found = set()
        for v in as_list(cast(sk, "IFeature7").Variables(False, True)):
            v = cast(v, "IVariable7")
            n = clean(v.Name)
            if n in values:
                val = values[n]
                v.Expression = repr(float(val)) if isinstance(val, (int, float)) and not isinstance(val, bool) \
                    else str(val)
                found.add(n)
        missing = set(values) - found
        if missing:
            raise KompasMcpError(Code.NOT_FOUND, f"the sketch has no variables {sorted(missing)}")
        cast(frag, "IKompasDocument2D1").RebuildDocument()
        bind_dimension_vars(frag)                      # keeps a fully defined sketch fully defined (П.14)

    @staticmethod
    def _tied_sketches(part: Any) -> list[tuple[Any, dict[str, float]]]:
        """Sketches whose variables are expressions (tied to part variables), with their current values. From
        IModelContainer.Sketchs, not the whole tree (perf 83c4d86 P2)."""
        col = cast(part, "IModelContainer").Sketchs
        out = []
        for i in range(col.Count):
            sk = col.Sketch(i)
            vals = {}
            for v in as_list(cast(sk, "IFeature7").Variables(False, False)):
                v7 = cast(v, "IVariable7")
                if _NAMEISH.search(clean(v7.Expression) or ""):
                    vals[clean(v7.Name)] = v7.Value
            if vals:
                out.append((sk, vals))
        return out

    def _resolve_sketches(self, part: Any, tied: list[tuple[Any, dict[str, float]]]) -> int:
        """KOMPAS updates a tied sketch variable on RebuildModel but moves the geometry only when the sketch is
        re-solved (s29c). Re-solve only the sketches whose values changed; one more rebuild only if any did."""
        n = 0
        for sk, vals in tied:
            now = {}
            for v in as_list(cast(sk, "IFeature7").Variables(False, False)):
                v7 = cast(v, "IVariable7")
                name = clean(v7.Name)
                if name in vals:
                    now[name] = v7.Value
            if all(abs(now.get(k, val) - val) <= 1e-9 for k, val in vals.items()):
                continue
            sk = cast(sk, "ISketch")
            frag = sk.BeginEdit()
            try:
                cast(frag, "IKompasDocument2D1").RebuildDocument()
                bind_dimension_vars(frag)              # or the sketch is saved under_defined (П.14)
            finally:
                sk.EndEdit()
            n += 1
        if n:
            part.RebuildModel(True)
        return n

    # ---------------------------------------------------------------- design intent (video review, task 2)
    def _sketch_states(self, part: Any, rev: tuple[str, Any] | None = None) -> list[dict[str, Any]]:
        """Every sketch of the part with its constraint state; for the sketches of CUT extrusions also whether
        they hold only circles (a hole made as a sketch cut). Read-only. Cuts come from IModelContainer.Extrusions
        and their sketch is checked in place — no second walk over the tree (perf 5efe55e P3)."""
        cut_info: dict[str, int] = {}                      # sketch name -> circles, for circle-only cut sketches
        exs = cast(part, "IModelContainer").Extrusions
        for i in range(exs.Count):
            ex = exs.Extrusion(i)
            if cast(ex, "IModelObject").ModelObjectType != 26:   # o3d_cutExtrusion
                continue
            raw = cast(ex, "IExtrusion").Sketch
            if raw is None:                                # extruded along a contour: no sketch (plan 09 pass 42)
                continue
            sk = cast(raw, "ISketch")
            fr = sk.BeginEditEx(True)
            try:
                dc = cast(cast(fr, "IKompasDocument2D").ViewsAndLayersManager.Views.ActiveView, "IDrawingContainer")
                n_circ = len(as_list(dc.Objects(2)))
                # an axis or construction line (styles 3, 6) does not cut: with one the circles were not counted as
                # holes (plan 09 П.9 / gap Ж7, HOLES_AS_SKETCH_CUTS hung on an axis segment)
                n_other = len(as_list(dc.Objects(3))) + sum(
                    1 for o in as_list(dc.Objects(1)) if cast(o, "ILineSegment").Style not in (3, 6)) \
                    if n_circ else 1
                bind_dimension_vars(fr)                # this walk made cut sketches under_defined (П.14 / В1)
            finally:
                sk.EndEdit()
            if n_circ and not n_other:
                cut_info[clean(sk.Name)] = n_circ
        col = cast(part, "IModelContainer").Sketchs
        out = []
        for i in range(col.Count):
            sk = cast(col.Sketch(i), "ISketch")
            name = clean(sk.Name)
            if not name:
                # plan 09 П.14 / gap В9: a pattern adds unnamed sketches of its own («unknown», s-p14); they are
                # not the user's and not in the tree
                continue
            state = STATES.get(sk.ConstraintsState, sk.ConstraintsState)
            # perf a69d15c P2: only a sketch with dimension variables can read stale (one call, outside the edit);
            # the re-solve is remembered per model revision, so a really under-defined sketch is opened once
            key = (rev[0], name) if rev else None
            f7 = cast(sk, "IFeature7")
            if state != "fully_defined" and as_list(f7.Variables(False, True)):
                # the sketch's own stamp too: a hand edit in KOMPAS may leave our revision as it was (perf 22727bf)
                stamp = (rev[1], f7.UpdateStamp) if rev else None
                cached = self._resolved_states.get(key) if key else None
                if cached is not None and cached[0] == stamp:
                    state = cached[1]
                else:
                    fr = sk.BeginEditEx(True)
                    try:
                        bind_dimension_vars(fr)
                        state = STATES.get(sk.ConstraintsState, sk.ConstraintsState)
                    finally:
                        sk.EndEdit()
                    if key:
                        self._resolved_states[key] = ((rev[1], f7.UpdateStamp), state)
            row: dict[str, Any] = {"name": name, "constraints_state": state}
            if name in cut_info:
                row["cut_circles_only"] = True
                row["circles"] = cut_info[name]
            out.append(row)
        return out

    # ---------------------------------------------------------------- read back
    def _sketch_definition(self, d3: Any, ref: Any, sk: Any, constraints: bool = False) -> dict[str, Any]:
        sk = cast(sk, "ISketch")
        variables = self._sketch_vars(sk)
        frag = sk.BeginEditEx(True)  # read-only edit: lists geometry and dimensions
        ents: list[dict[str, Any]] = []
        dims: list[dict[str, Any]] = []
        try:
            view = cast(frag, "IKompasDocument2D").ViewsAndLayersManager.Views.ActiveView
            dc = cast(view, "IDrawingContainer")
            # only the first SKETCH_ENTITIES are read; the total comes from the list lengths (perf 1560ad5 P3)
            lines, circles, arcs = as_list(dc.Objects(1)), as_list(dc.Objects(2)), as_list(dc.Objects(3))
            ellipses, polygons = as_list(dc.Objects(32)), as_list(dc.Objects(36))   # ksDrEllipse, -RegularPolygon
            # curves the server does not read (Bezier 8, polyline 31, NURBS 33, ellipse arc 34): a contour closed
            # through one has «free ends» that are not (perf 26b2c31 P3)
            unread = sum(len(as_list(dc.Objects(t))) for t in (8, 31, 33, 34))
            full = [len(lines), len(circles), len(arcs), len(ellipses), len(polygons)]
            n_ents = sum(full)
            room = self.SKETCH_ENTITIES
            lines = lines[:room]
            circles = circles[:max(0, room - len(lines))]
            arcs = arcs[:max(0, room - len(lines) - len(circles))]
            left = max(0, room - len(lines) - len(circles) - len(arcs))
            ellipses = ellipses[:left]
            polygons = polygons[:max(0, left - len(ellipses))]
            for o in lines:   # ksDrLineSeg
                s = cast(o, "ILineSegment")
                ents.append({"type": "line", "x1": round(s.X1, 6), "y1": round(s.Y1, 6), "x2": round(s.X2, 6),
                             "y2": round(s.Y2, 6), **({"axis": True} if s.Style == 3 else {})})
            for o in circles:   # ksDrCircle
                c = cast(o, "ICircle")
                ents.append({"type": "circle", "xc": round(c.Xc, 6), "yc": round(c.Yc, 6), "r": round(c.Radius, 6),
                             **({"axis": True} if c.Style == 3 else {})})
            for o in arcs:   # ksDrArc
                a = cast(o, "IArc")
                ents.append({"type": "arc", "xc": round(a.Xc, 6), "yc": round(a.Yc, 6), "r": round(a.Radius, 6),
                             "a1": round(a.Angle1, 6), "a2": round(a.Angle2, 6), "ccw": not a.Direction,
                             **({"axis": True} if a.Style == 3 else {})})
            for o in ellipses:   # plan 09 П.22 (s58)
                e = cast(o, "IEllipse")
                ents.append({"type": "ellipse", "xc": round(e.Xc, 6), "yc": round(e.Yc, 6), "a": round(e.SemiAxisA, 6),
                             "b": round(e.SemiAxisB, 6), "angle": round(e.Angle, 6)})
            for o in polygons:
                p = cast(o, "IRegularPolygon")
                ents.append({"type": "polygon", "xc": round(p.Xc, 6), "yc": round(p.Yc, 6), "r": round(p.Radius, 6),
                             "count": p.Count, **({"outside": True} if p.Describe else {})})
            # the reference `into` takes for each drawn object (В8): its place in the full list, kind by kind
            start = dict(zip(("line", "circle", "arc", "ellipse", "polygon"),
                             (sum(full[:k]) for k in range(5)), strict=True))
            seen: dict[str, int] = {}
            for e in ents:
                e["ref"] = f"x{start[e['type']] + seen.get(e['type'], 0)}"
                seen[e["type"]] = seen.get(e["type"], 0) + 1
            # the constraints between drawn objects (В8): c0 … for `remove`; only for a sketch shown whole
            cons = []
            if constraints and n_ents <= self.SKETCH_ENTITIES:
                for i, row in enumerate(constraint_rows(drawn_objects(dc))):
                    cons.append({"ref": f"c{i}", "type": self._CONSTRAINT_NAMES.get(row["type"],
                                                                                   f"constraint {row['type']}"),
                                 "a": f"x{row['on']}", **({"b": f"x{row['pk']}"} if row["pk"] is not None else {})})
            for kind, dtype in (("linear", 9), ("diameter", 13), ("radius", 14), ("angle", 10)):  # ksDrLDimension…
                for dim in as_list(dc.Objects(dtype)):
                    var, driving = None, False
                    for c in as_list(cast(dim, "IDrawingObject1").Constraints):
                        c = cast(c, "IParametriticConstraint")
                        if c.ConstraintType == ksCDimWithVariable:
                            var = clean(c.Variable)
                        elif c.ConstraintType == ksCFixedDim:
                            driving = True
                    row: dict[str, Any] = {"type": kind, "value": cast(dim, "IDimensionText").NominalValue,
                                           "driving": driving}
                    if var:
                        row["var"] = var
                        if variables.get(var, (None, ""))[1]:
                            row["expr"] = variables[var][1]
                    dims.append(row)
            state = STATES.get(sk.ConstraintsState, sk.ConstraintsState)
        finally:
            sk.EndEdit()
        params = {d["var"]: variables[d["var"]][0] for d in dims if d.get("var") in variables and d["driving"]}
        body: dict[str, Any] = {"plane": self._handle_of(d3, ref, sk.Plane), "entities": ents,
                                "entity_count": n_ents, "dimensions": dims, "constraints_state": state}
        from .com_stage import sketch_frame
        fr = sketch_frame(sk)
        if fr:
            # protocol 53 (lesson 1, V29 / V65): the same 2D numbers on ZX gave a mirrored part against the sample —
            # the reading showed the same coordinates and not where the sketch's axes point in the model
            body["sketch_axes"] = {k: fr[k] for k in ("origin_mm", "x", "y", "normal")}
        if cons:
            body["constraints"] = cons
        if n_ents > len(ents):
            body["truncated"] = True
        elif unread:
            body["unread_curves"] = unread           # splines, Bezier, NURBS: not listed, so no open_ends either
        else:
            open_ends = sketch_open_ends(ents)       # plan 09 П.35 / gap В15: where a contour is not closed
            if open_ends:
                body["open_ends"] = open_ends
        return {"kind": "sketch", "params": params, "editable": sorted(params), "sketch": body}

    @staticmethod
    def _sketch_vars(sk: Any) -> dict[str, tuple[float, str]]:
        out = {}
        for v in as_list(cast(sk, "IFeature7").Variables(False, False)):
            v7 = cast(v, "IVariable7")
            out[clean(v7.Name)] = (v7.Value, clean(v7.Expression))
        return out
