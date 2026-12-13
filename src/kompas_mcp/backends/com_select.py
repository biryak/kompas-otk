"""Picking geometry of a model without indexes: faces, edges and vertices described and matched by position,
direction, size and neighbours; the user's selection; the topology of one revision."""

from __future__ import annotations

import time
from typing import Any

from ..errors import Code, KompasMcpError
from ..handles import ObjRef, TopoRef, parse_obj, parse_topo
from .com_base import (
    as_list,
    cast,
    clean,
    ksLUnMM,
    o3d_edge,
    o3d_face,
    o3d_vertex,
    pythoncom,
    try_cast,
)
from .com_dof import to_assembly, to_local

# pass 72 (lesson 20 П1-П2, s299): an edge copied from another document («Копия ребра») is a curve of the part -
# o3d_Curve3DWithoutHistory (560), no face beside it; select dropped it with the plane outlines. The owners of a
# part's 3D curves (KOMPAS's o3d_ constants): copies, spatial curves, splines, spirals, projections, intersections
CURVE_OWNERS = frozenset({37, 53, 54, 55, 56, 98, 126, 501, 502, 506, 510, 512, 519, 530, 560, 561, 562, 563, 564,
                          565, 567, 568, 639, 640, 641, 642, 645})


class SelectOps:
    """Mixin for ComBackend: select, selection_get, resolve_topo."""

    # ----------------------------------------------------------------- select
    def _describe_face(self, f: Any) -> dict[str, Any]:
        face = cast(f, "IFace")
        u = (face.ParamUMin + face.ParamUMax) / 2
        v = (face.ParamVMin + face.ParamVMax) / 2
        _, px, py, pz = face.GetPoint(u, v)
        planar = bool(face.IsPlanar)
        if planar and float(face.GetDistanceToPoint(px, py, pz)) > 1e-6:
            # protocol 52 (lesson 13, 7.18): the middle of the parameters of a quarter ring (a bend zone's end face)
            # or of a plate round a hole is OFF the face — `point` led select(at=point) to 0 faces. The grid point
            # nearest the middle that is on the face stands for it.
            # perf 3c88f40 P2: a thin ring (⌀100 / ⌀96) slips through any grid — at most 8 probes nearest the
            # middle, then a point 0.1 mm off the middle of the face's first edge, across it in the plane
            u0, u1, v0, v1 = face.ParamUMin, face.ParamUMax, face.ParamVMin, face.ParamVMax
            found = False
            for a, b in sorted(((a, b) for a in range(1, 8) for b in range(1, 8)),
                               key=lambda t: abs(t[0] - 4) + abs(t[1] - 4))[:8]:
                uu, vv = u0 + (u1 - u0) * a / 8, v0 + (v1 - v0) * b / 8
                _, qx, qy, qz = face.GetPoint(uu, vv)
                if float(face.GetDistanceToPoint(qx, qy, qz)) <= 1e-6:
                    u, v, px, py, pz, found = uu, vv, qx, qy, qz, True
                    break
            if not found:
                q = self._point_by_edge(face)
                if q is not None:
                    px, py, pz = q
        _, nx, ny, nz = face.GetNormal(u, v)
        kind = ("plane" if planar else "cylinder" if face.IsCylinder else "cone" if face.IsCone
                else "sphere" if face.IsSphere else "torus" if face.IsTorus else "other")
        d = {"kind": "face", "surface_type": kind, "normal": [round(nx, 6), round(ny, 6), round(nz, 6)],
             "point": [px, py, pz], "area_mm2": face.GetArea(ksLUnMM)}
        # protocol 53 (lesson 2, K36): a cone's Radius is where its parameterisation starts (6.578 for one face,
        # 50.996 for the same face of the sample) — not a size of the face; not reported
        if kind in ("cylinder", "sphere", "torus"):
            try:
                d["radius_mm"] = face.Radius
            except pythoncom.com_error:
                pass
        return d

    @staticmethod
    def _point_by_edge(face: Any) -> tuple[float, float, float] | None:
        """A point ON a planar face: 0.1 mm off the middle of its first limiting edge, across the edge in the face's
        plane (the side that lies on the face). None when neither side does."""
        try:
            e = cast(as_list(face.LimitingEdges)[0], "IEdge")
            mc = cast(e.MathCurve, "IMathCurve3D")
            t = (mc.ParamMin + mc.ParamMax) / 2
            m = [float(c) for c in mc.GetPoint(t) if not isinstance(c, bool)][-3:]
            tv = [float(c) for c in mc.GetTangentVector(t) if not isinstance(c, bool)][-3:]
            _, nx, ny, nz = face.GetNormal((face.ParamUMin + face.ParamUMax) / 2, (face.ParamVMin + face.ParamVMax) / 2)
            c = (ny * tv[2] - nz * tv[1], nz * tv[0] - nx * tv[2], nx * tv[1] - ny * tv[0])
            ln = (c[0] ** 2 + c[1] ** 2 + c[2] ** 2) ** 0.5 or 1.0
            for sgn in (1.0, -1.0):
                q = tuple(m[k] + sgn * 0.1 * c[k] / ln for k in range(3))
                if float(face.GetDistanceToPoint(*q)) <= 1e-6:
                    return q  # type: ignore[return-value]
        except (pythoncom.com_error, IndexError, TypeError, ValueError):
            return None
        return None

    def _describe_edge(self, e: Any) -> dict[str, Any]:
        edge = cast(e, "IEdge")
        _, x1, y1, z1 = edge.GetPoint(True)
        _, x2, y2, z2 = edge.GetPoint(False)
        kind = ("line" if edge.IsStraight else "circle" if edge.IsCircle else "arc" if edge.IsArc else "other")
        d: dict[str, Any] = {"kind": "edge", "curve_type": kind, "length_mm": edge.GetLength(ksLUnMM),
                             "start": [x1, y1, z1], "end": [x2, y2, z2]}
        if kind in ("circle", "arc"):
            try:
                mc = edge.MathCurve
                d["radius_mm"] = mc.Radius
            except (pythoncom.com_error, AttributeError):
                pass
        return d

    @staticmethod
    def _describe_vertex(v: Any) -> dict[str, Any]:
        _, x, y, z = cast(v, "IVertex").GetPoint()
        return {"kind": "vertex", "point": [x, y, z]}

    @staticmethod
    def _component_matrix(obj: Any) -> Any:
        """Protocol 52 (lesson 17, D13): the placement of a component given as created_by (its objects read in the
        part's own coordinates — a Крышка moved by a mate answered (0, 0, 9) for (2, 2, 90)); None for the top part
        or an identity placement."""
        p7 = try_cast(obj, "IPart7")
        if p7 is None:
            return None
        try:
            m = cast(p7.Placement, "IPlacement3D").GetMatrix3D()
        except (pythoncom.com_error, AttributeError):
            return None
        eye = (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1)
        return None if all(abs(a - b) < 1e-12 for a, b in zip(m, eye, strict=False)) else m

    @staticmethod
    def _on_body(o: Any, kind: str, flaky: list[str] | None = None) -> bool:
        """An edge or vertex of a body or a curve of the part, not of a sketch, a plane outline or a point (gap Г8).
        A refused COM call reads False — and is noted in `flaky`, so the caller can read again instead of counting the
        edge out."""
        try:
            if kind == "edge":
                e = cast(o, "IEdge")
                # the outlines of the default planes read Body non-empty, zero length (live): a solid's edge
                # bounds a face; a faceless one counts when it is a curve of the part (a copied edge, s299)
                if e.IsSketchEdge:
                    return False
                if e.AdjacentFace(True) is not None or e.AdjacentFace(False) is not None:
                    return True
                ow = e.Owner
                return ow is not None and cast(ow, "IModelObject").ModelObjectType in CURVE_OWNERS
            v = cast(o, "IVertex")
            if v.IsSketchVertex:
                return False
            if v.IsTopologyVertex:
                return True
            # pass 73 F1 (s302): a 3D spline's own point («Вершина ( 13 )», type 572) is no topology vertex — it
            # counts when its owner is a curve of the part, the way a faceless copied edge does (s299)
            ow = v.Owner
            return ow is not None and cast(ow, "IModelObject").ModelObjectType in CURVE_OWNERS
        except pythoncom.com_error as e:
            if flaky is not None:
                flaky.append(f"{e.args[0] & 0xFFFFFFFF:#x}" if e.args else "com_error")
            return False

    @staticmethod
    def _bounds_face(o: Any, flaky: list[str] | None = None) -> bool:
        """A solid's edge has a face on (at least) one side; a trajectory, a spatial curve or a plane outline has
        none. A refused read goes to `flaky` and counts False — the caller reads the model once more."""
        try:
            e = cast(o, "IEdge")
            return e.AdjacentFace(True) is not None or e.AdjacentFace(False) is not None
        except pythoncom.com_error as e:
            if flaky is not None:
                flaky.append(f"{e.args[0] & 0xFFFFFFFF:#x}" if e.args else "com_error")
            return False

    @staticmethod
    def _distance_to(o: Any, kind: str, desc: dict[str, Any], p: list[float], tol: float = 0.0) -> float:
        try:
            if kind == "face":
                return float(cast(o, "IFace").GetDistanceToPoint(*p))
            if kind == "edge":
                # MathCurve costs ~3 ms an edge (3.8 s over a sheet part's 1 207 edges); its distance is to the
                # SEGMENT, which the ends give in Python for a straight edge, and a curve lies within its length
                # of its start
                e = cast(o, "IEdge")
                a = e.GetPoint(True)[1:]
                if e.IsStraight:
                    b = e.GetPoint(False)[1:]
                    d = [y - x for x, y in zip(a, b, strict=True)]
                    w = [y - x for x, y in zip(a, p, strict=True)]
                    dd = sum(x * x for x in d)
                    t = 0.0 if dd < 1e-18 else min(1.0, max(0.0, sum(x * y for x, y in zip(d, w, strict=True)) / dd))
                    return sum((x + t * y - z) ** 2 for x, y, z in zip(a, d, p, strict=True)) ** 0.5
                if sum((x - y) ** 2 for x, y in zip(a, p, strict=True)) ** 0.5 > e.GetLength(ksLUnMM) + max(0.5, tol):
                    return float("inf")
                return float(cast(e.MathCurve, "IMathCurve3D").GetDistanceToPoint(*p))
            return sum((a - b) ** 2 for a, b in zip(desc["point"], p, strict=True)) ** 0.5
        except (pythoncom.com_error, TypeError, ValueError):
            return float("inf")

    @staticmethod
    def _around_face(face: Any, kind: str) -> list[Any]:
        """The edges of a face (IFace.LimitingEdges), or the faces across them — the same set _adjacent keeps out of
        all the part's objects (an edge whose AdjacentFace is this face; a face IsConnectedWith it: they share an
        edge), read without walking the whole part (perf 36ce582 P2)."""
        f = try_cast(face, "IFace")
        if f is None:
            raise KompasMcpError(Code.VALIDATION, "adjacent_to must be a face (topo: from select kind=face)")
        edges = as_list(f.LimitingEdges)
        if kind == "edge":
            return edges
        ref = f.Reference
        out: list[Any] = []
        seen: set[Any] = {ref}
        for e in edges:
            for g in (cast(e, "IEdge").AdjacentFace(True), cast(e, "IEdge").AdjacentFace(False)):
                if g is None:
                    continue
                r = cast(g, "IFace").Reference
                if r not in seen:
                    seen.add(r)
                    out.append(g)
        return out

    @staticmethod
    def _may_match(o: Any, kind: str, sel: dict[str, Any]) -> bool:
        """One COM read that rules an object out before its full description (6–12 calls): a direction or
        curve_type 'line' needs a straight edge, an arc / circle a curved one, surface_type 'plane' a planar face.
        A refused read keeps the object — the full description decides (perf 36ce582 P2)."""
        try:
            if kind == "edge":
                ct = sel.get("curve_type")
                if "direction" in sel or ct == "line":
                    return bool(cast(o, "IEdge").IsStraight)
                if ct in ("circle", "arc"):
                    return not cast(o, "IEdge").IsStraight
            elif kind == "face" and sel.get("surface_type") is not None:
                return bool(cast(o, "IFace").IsPlanar) == (sel["surface_type"] == "plane")
        except pythoncom.com_error:
            return True
        return True

    @staticmethod
    def _adjacent(o: Any, kind: str, face: Any) -> bool:
        f = try_cast(face, "IFace")
        if f is None:
            raise KompasMcpError(Code.VALIDATION, "adjacent_to must be a face (topo: from select kind=face)")
        try:
            if kind == "face":
                return bool(cast(o, "IFace").IsConnectedWith(f))
            if kind == "edge":
                e = cast(o, "IEdge")
                ref = f.Reference
                return any(g is not None and cast(g, "IFace").Reference == ref
                           for g in (e.AdjacentFace(True), e.AdjacentFace(False)))
        except pythoncom.com_error:
            return False
        return False

    @staticmethod
    def _match(desc: dict[str, Any], sel: dict[str, Any]) -> bool:
        tol = float(sel.get("tolerance_mm", 1e-3))
        if "surface_type" in sel and desc.get("surface_type") != sel["surface_type"]:
            return False
        if "curve_type" in sel and desc.get("curve_type") != sel["curve_type"]:
            return False
        # plan 09 П.24 / gap Г8: a face without a radius compared as NaN, so radius_mm alone matched planes
        if "radius_mm" in sel and ("radius_mm" not in desc or abs(desc["radius_mm"] - float(sel["radius_mm"])) > tol):
            return False
        if "length_mm" in sel and ("length_mm" not in desc or abs(desc["length_mm"] - float(sel["length_mm"])) > tol):
            return False
        if "direction" in sel:                         # a straight edge along this direction, either sense
            if desc.get("curve_type") != "line":
                return False
            a, b = desc["start"], desc["end"]
            v = [q - p for p, q in zip(a, b, strict=True)]
            w = [float(x) for x in sel["direction"]]
            nv, nw = sum(x * x for x in v) ** 0.5, sum(x * x for x in w) ** 0.5
            if nv < 1e-9 or nw < 1e-9 or abs(sum(p * q for p, q in zip(v, w, strict=True))) / (nv * nw) < 0.9999:
                return False
        if "normal" in sel:
            n = desc.get("normal")
            want = [float(x) for x in sel["normal"]]
            norm = sum(x * x for x in want) ** 0.5 or 1.0
            if not n or sum(a * b / norm for a, b in zip(n, want, strict=True)) < 0.9999:
                return False
        return True

    def select(self, doc: str, selector: dict[str, Any]) -> dict[str, Any]:
        d, ref = self._resolve(doc)
        d3, part = self._top_part(d)
        kind = selector.get("kind", "face")
        if kind not in ("face", "edge", "vertex"):
            raise KompasMcpError(Code.VALIDATION, "selector.kind must be 'face', 'edge' or 'vertex'")
        if selector.get("body_only") and kind != "edge":
            raise KompasMcpError(Code.VALIDATION, "selector.body_only is for kind='edge' only")
        source = cast(part, "IFeature7")
        mtx: Any = None       # a component's placement: its objects read in ITS coordinates, answered in the assembly's
        if selector.get("created_by"):
            oref = parse_obj(selector["created_by"], self.gen)
            obj = cast(d3, "IKompasDocument1").FindObjectById(oref.kompas_id, None)
            if obj is None:
                raise KompasMcpError(Code.NOT_FOUND, "created_by object not found", hint="re-read the tree")
            source = cast(obj, "IFeature7")
            mtx = self._component_matrix(obj)
        # backlog-next A1 (perf 691975f P2; spikes s123/s125: 240 reads of the 12 blade edges under full CPU load and
        # RebuildDocument all agreed): a read that came out different from what the caller expects, or in which
        # KOMPAS refused a call (the edge was dropped, not counted), is read ONCE more — a count that holds twice is
        # the model's, one that does not is raised
        for attempt in (0, 1):
            flaky: list[str] = []
            rev = self._rev(part, ref.key)
            # perf 36ce582 P2: adjacent_to described EVERY edge of the part (6–12 COM calls each) and only then kept the
            # neighbours — 6.3–7.0 s a call on a sheet metal part. The face's own edges (and the faces across them)
            # are the whole answer: only those are read. created_by keeps the old filter (its objects only).
            around = (self.resolve_topo(doc, selector["adjacent_to"], rev=rev)
                      if selector.get("adjacent_to") and kind != "vertex" and not selector.get("created_by") else None)
            if around is not None:
                raw = self._around_face(around, kind)
            else:
                raw = as_list(source.ModelObjects({"face": o3d_face, "edge": o3d_edge, "vertex": o3d_vertex}[kind]))
            describe = {"face": self._describe_face, "edge": self._describe_edge, "vertex": self._describe_vertex}[kind]
            at = [float(c) for c in selector["at"]] if selector.get("at") is not None else None
            tol_at = float(selector.get("tolerance_mm", 0.01))
            pre = range(len(raw))
            if at is not None and kind != "vertex":
                # «through this point» first: 1–2 COM calls an object instead of the full description (6–12) — a sheet
                # metal part has thousands of edges, select took 1.6 s a call (ЮЗГУ «Корпус»); the dedupe below sees
                # the same geometric twins either way
                at_own = to_local(mtx, at) if mtx is not None else at
                pre = [i for i in pre if self._distance_to(raw[i], kind, {}, at_own, tol_at) <= tol_at]
            # perf 36ce582 P2: a straight-edge / plane filter is one COM read; the full description only for what passes
            pre = [i for i in pre if self._may_match(raw[i], kind, selector)]
            descs = {i: describe(raw[i]) for i in pre}
            if mtx is not None:
                descs = {i: to_assembly(mtx, ds) for i, ds in descs.items()}
            idx = [i for i in pre if self._match(descs[i], selector)]
            if kind != "face":
                # plan 09 П.24 / gap Г8: sketch lines, the outlines of planes and points came as «edges»: only what
                # lies on a body is geometry of the part (checked on the matches only: 2–3 calls each) — BEFORE the
                # dedupe, or a sketch line on a body edge could stand in for it
                idx = [i for i in idx if self._on_body(raw[i], kind, flaky)]
            # ModelObjects at part level may return the same edge twice (once per adjacent face): dedupe by geometry.
            seen_sig: set[tuple] = set()
            uniq: list[int] = []
            for i in idx:
                ds = descs[i]
                sig = tuple(round(x, 6) for key in ("start", "end", "point", "normal") for x in ds.get(key, []))
                sig += (ds.get("kind"), round(ds.get("length_mm", ds.get("area_mm2", 0.0)), 6))
                if sig in seen_sig:
                    continue
                seen_sig.add(sig)
                uniq.append(i)
            idx = uniq
            if kind == "edge" and selector.get("body_only"):
                # pass 21 F3 (lesson 3 step 17): a trajectory / spatial curve the part keeps is an o3d_edge too and
                # was counted among the 12 body edges; an edge of a solid bounds a face, the curve does not. After the
                # dedupe (perf 7c1c4dc): a duplicate would read AdjacentFace again for nothing.
                idx = [i for i in idx if self._bounds_face(raw[i], flaky)]
            if at is not None and kind == "vertex" and idx:     # П.24 / gap Г3: «the vertex at this point»
                idx = [i for i in idx if self._distance_to(raw[i], kind, descs[i], at) <= tol_at]
            if selector.get("adjacent_to") and idx and around is None:     # faces next to / edges of this face
                other = self.resolve_topo(doc, selector["adjacent_to"], rev=rev)    # one tree walk (perf b904a7c)
                idx = [i for i in idx if self._adjacent(raw[i], kind, other)]
            if "extreme" in selector and idx:
                axis, sign = {"max_x": (0, 1), "min_x": (0, -1), "max_y": (1, 1), "min_y": (1, -1),
                              "max_z": (2, 1), "min_z": (2, -1)}[selector["extreme"]]
                key = "start" if kind == "edge" else "point"
                best = max(sign * descs[i][key][axis] for i in idx)
                idx = [i for i in idx if abs(sign * descs[i][key][axis] - best) <= 1e-6]
            if attempt == 0 and flaky:
                time.sleep(0.3)  # perf-ok: KOMPAS may still be settling after the previous call: one more read
                continue        # (perf e4b6d05 P2: only when a read failed; a count differing from expect_count is the
            break               # caller's mistake, no race was found — it fails at once)
        # APPEND to this revision's store: handles from earlier selects of the same revision must stay valid
        # (overwriting made a second select silently retarget the first one's handles — found by v1 mates)
        for k in [k for k in self._topo if k[0] == ref.key and k[1] != rev]:
            del self._topo[k]
        store = self._topo.setdefault((ref.key, rev), [])
        base = len(store)
        store.extend(raw)
        cands = [{"topo": str(TopoRef(ref, rev, base + i)), **descs[i]} for i in idx]
        sub_note = None
        if not cands and selector.get("created_by"):
            # protocol 63 (lesson 30): created_by=<a sub-assembly> — count 0 and no word: its faces are its parts'
            p7 = try_cast(source, "IPart7")
            if p7 is not None and not bool(p7.Detail):
                sub_note = ("created_by is a sub-assembly: its faces and edges belong to its own components — give "
                            "created_by=<a component of it> (inspect_model sections=['components'] of the "
                            "sub-assembly, or asm_bom levels='all')")
        elif not cands and not selector.get("created_by") and not bool(cast(part, "IPart7").Detail):
            # pass 70 (B62 / B63): in an assembly 0 faces and «refine the selector» - the faces are its components'
            sub_note = ("in an assembly the faces and edges are its components': give created_by=<the component's "
                        "obj:> (inspect_model sections=['components'])")
        expect = selector.get("expect_count")
        if expect is not None and len(cands) != int(expect):
            raise KompasMcpError(Code.SELECTION_MISMATCH, f"selector matched {len(cands)} {kind}s, expected "
                                 f"{expect}", hint=sub_note or "refine the selector or ask the user to select",
                                 details={"candidates": cands[:50]})
        out = {"backend": "com", "revision": rev, "count": len(cands), "candidates": cands[:200]}
        if sub_note:
            out["note"] = sub_note
        return out

    def selection_get(self, doc: str) -> dict[str, Any]:
        d, ref = self._resolve(doc)
        d3, part = self._top_part(d)
        objs = d3.SelectionManager.SelectedObjects
        if objs is None:
            return {"backend": "com", "selected": []}
        if not isinstance(objs, (list, tuple)):
            objs = [objs]
        rev = self._rev(part, ref.key)
        store = self._topo.setdefault((ref.key, rev), [])
        out = []
        for o in objs:
            mo = try_cast(o, "IModelObject")
            t = mo.ModelObjectType if mo is not None else None
            if t == o3d_face:
                store.append(o)
                out.append({"topo": str(TopoRef(ref, rev, len(store) - 1)), **self._describe_face(o)})
            elif t == o3d_edge:
                store.append(o)
                out.append({"topo": str(TopoRef(ref, rev, len(store) - 1)), **self._describe_edge(o)})
            else:
                kid = cast(d3, "IKompasDocument1").GetObjectId(o, None)
                out.append({"obj": str(ObjRef(ref, kid)) if kid else None,
                            "name": clean(mo.Name) if mo is not None else None, "model_object_type": t})
        return {"backend": "com", "revision": rev, "selected": out}

    def resolve_topo(self, doc: str, topo: str, rev: int | None = None) -> Any:
        """`rev`: the revision the caller has just read for this document — saves the tree walk of _rev."""
        d, ref = self._resolve(doc)
        if rev is None:
            _, part = self._top_part(d)
            rev = self._rev(part, ref.key)
        t = parse_topo(topo, self.gen, rev)
        lst = self._topo.get((ref.key, t.rev))
        if not lst or t.n >= len(lst):
            raise KompasMcpError(Code.STALE_REF, f"{topo} is unknown to this worker", hint="re-run select")
        return lst[t.n]
