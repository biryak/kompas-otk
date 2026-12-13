"""3D parts: fillets and chamfers (the legs measured on the faces, tangent chains) and the shell."""

from __future__ import annotations

import math
from typing import Any

from ..errors import Code, KompasMcpError
from .com_base import (
    as_list,
    cast,
    o3d_edge,
    o3d_face,
    pythoncom,
    try_cast,
)
from .com_part import (
    edge_ends,
    refused_chain_fallback,
)


class PartEdgeOps:
    """Mixin for ComBackend: part_fillet_chamfer, part_shell."""

    CHAMFER_SAMPLES = 8

    @staticmethod
    def _curve_points(edge: Any, n: int) -> list[tuple[float, ...]]:
        """n + 1 points of an edge's curve, evenly by its parameter (global mm)."""
        mc = cast(cast(edge, "IEdge").MathCurve, "IMathCurve3D")
        lo, hi = mc.ParamMin, mc.ParamMax
        return [tuple(float(c) for c in mc.GetPoint(lo + (hi - lo) * i / n)[-3:]) for i in range(n + 1)]

    def _chamfer_before(self, edge: Any) -> dict[str, Any] | None:
        """Protocols 49, 50: what is needed to tell where an unequal chamfer's legs landed, read BEFORE the chamfer —
        points along the edge and, at each, the normals of the two faces that meet there. None when unreadable."""
        try:
            e = cast(edge, "IEdge")
            pts = self._curve_points(e, self.CHAMFER_SAMPLES)
            mc = cast(e.MathCurve, "IMathCurve3D")
            tans = []
            for i in range(len(pts)):          # the tangent at each point: a leg's direction is taken across it
                t = [float(c) for c in mc.GetTangentVector(mc.ParamMin + (mc.ParamMax - mc.ParamMin) * i
                                                          / self.CHAMFER_SAMPLES) if not isinstance(c, bool)][-3:]
                tans.append(tuple(c / (math.sqrt(sum(x * x for x in t)) or 1.0) for c in t))
            faces = []
            for first in (True, False):
                f = e.AdjacentFace(first)
                if f is None:
                    return None
                fc = cast(f, "IFace")
                d = self._describe_face(f)
                if d["surface_type"] == "plane":
                    norms = [tuple(d["normal"])] * len(pts)
                elif d["surface_type"] == "cylinder":
                    norms = []
                    for p in pts:             # NearPointProjection: the turn as a part of 1; GetNormal wants radians
                        _, u, v = fc.NearPointProjection(*p)
                        norms.append(tuple(float(c) for c in fc.GetNormal(u * 2 * math.pi, v)[-3:]))
                else:
                    return None                  # a normal at a point of another surface: no reading proved yet
                words = (f"plane (normal {d['normal']})" if d["surface_type"] == "plane" else
                         f"{d['surface_type']} r={d['radius_mm']:g}" if "radius_mm" in d else d["surface_type"])
                faces.append({"words": words, "normals": norms})
            return {"points": pts, "tangents": tans, "faces": faces}
        except (pythoncom.com_error, AttributeError, TypeError, ValueError, IndexError):
            return None

    def _chamfer_legs(self, chamfer: Any, pre: dict[str, Any]) -> list[dict[str, Any]] | None:
        """The two legs of a made chamfer, measured: the distance from the edge's points to each boundary edge of the
        chamfer face (the legs are the boundary edges away from the old edge), and the one of the two faces that met
        at the edge the leg runs along (the face whose normal is the more perpendicular to the leg). None unless
        exactly two legs on two different faces read."""
        try:
            faces = as_list(cast(chamfer, "IFeature7").ModelObjects(o3d_face))
            if not faces:
                return None
            pts = pre["points"]
            face = cast(min(faces, key=lambda f: float(cast(f, "IFace").GetDistanceToPoint(*pts[0]))), "IFace")
            legs = []
            for ed in as_list(face.LimitingEdges):
                mc = cast(cast(ed, "IEdge").MathCurve, "IMathCurve3D")
                ds = [float(mc.GetDistanceToPoint(*p)) for p in pts]
                mean = sum(ds) / len(ds)
                if mean < 0.05 or max(ds) - min(ds) > 0.03 * mean + 0.05:
                    continue                     # an end edge of the chamfer face: not a constant way off the old edge
                k = len(ds) // 2
                v = min(((q[0] - pts[k][0], q[1] - pts[k][1], q[2] - pts[k][2])
                         for q in self._curve_points(ed, self.CHAMFER_SAMPLES)), key=lambda t: sum(c * c for c in t))
                t = pre["tangents"][k]
                along_edge = sum(a * b for a, b in zip(v, t, strict=True))
                v = tuple(a - along_edge * b for a, b in zip(v, t, strict=True))      # across the edge only
                n = math.sqrt(sum(c * c for c in v)) or 1.0
                along = [abs(sum(a * b for a, b in zip(v, fc["normals"][k], strict=True))) / n for fc in pre["faces"]]
                legs.append({"mm": mean, "face": 0 if along[0] <= along[1] else 1})
            return legs if len(legs) == 2 and legs[0]["face"] != legs[1]["face"] else None
        except (pythoncom.com_error, AttributeError, TypeError, ValueError, IndexError):
            return None

    def _op_fillet_chamfer(self, ctx: dict[str, Any], kind: str, edges: list[str], size: float,
                           angle: float = 45.0, name: str = "", tangent: bool = False,
                           swap: bool = False, size2: float | None = None,
                           probe: dict[str, Any] | None = None, chord: bool = False,
                           chain: dict[str, Any] | None = None) -> Any:
        objs = [self._ref_obj(ctx, h) for h in edges]
        if not objs:
            raise KompasMcpError(Code.VALIDATION, "no edges given", hint="use select(kind='edge', expect_count=…)")
        n_given = len(objs)
        if tangent:
            objs = self._tangent_chain(ctx, objs)
        n_chain = len(objs)
        mc = cast(ctx["part"], "IModelContainer")
        if kind == "fillet":
            f = cast(mc.Fillets.Add(), "IFillet")
            f.BaseObjects = objs
            f.Radius1 = float(size)
            if chord:
                # R3 blocker 13 (lessons 24, 29, 26-В1; s179): BuildingType 3 = «с постоянной хордой», Chord its width
                f.BuildingType, f.Chord = 3, float(size)
            elif size2 is not None:
                # protocol 59 (lesson 20, Кр6, A94 / A95): size2 was taken and ignored — a plain R; «дугой эллипса»
                # is ksFilletEllipseArc (1) with the two radii
                if float(size2) <= 0:
                    raise KompasMcpError(Code.VALIDATION, "size2 (the second radius of the ellipse arc) must be > 0 mm")
                f.BuildingType = 1
                f.Radius2 = float(size2)
        else:
            f = cast(mc.Chamfers.Add(), "IChamfer")
            f.BaseObjects = objs
            if size2 is not None:        # lesson 32 pass: «по двум сторонам» (ksChamferTwoSides) — two legs
                if float(size2) <= 0:
                    raise KompasMcpError(Code.VALIDATION, "size2 (the second leg) must be > 0 mm")
                f.BuildingType = 1
                f.Distance1, f.Distance2 = float(size), float(size2)
            else:
                f.BuildingType = 0  # ksChamferSideAngle
                f.Distance1 = float(size)
                f.Angle = float(angle)
            if swap:                       # lesson 32 pass: which face gets Distance1 follows the face order
                f.Direction = not f.Direction
        if name:
            f.Name = name
        pre = self._chamfer_before(objs[0]) if probe is not None and kind == "chamfer" else None
        # protocol 59 (A86, s208): the rounded edges are gone once the feature builds — IEdge.GetPoint answers False
        # and zeros; their ends are read before
        pre_ends = list(zip(objs, edge_ends(objs), strict=True)) if tangent and chain is not None else []
        built = bool(f.Update())
        if not built and tangent and len(objs) > n_given:
            # s181 (lesson 2 «Вкладыш» К16): KOMPAS refused the whole tangent chain (38) where it builds the given
            # edges and most of the chain — grown one edge at a time, an edge stays if the rounding still builds; the
            # answer says how many went (KOMPAS's own «по касательным» cannot be set through the API, s175b/c)
            # first: the chain without ONE of the edges it added, the farthest first (К16: one «other» edge where the
            # chain leaves the groove's floor; without it 11 of 12 build); then grown one edge at a time
            objs, built = refused_chain_fallback(f, objs, n_given)
        if built and tangent and chain is not None:
            chain["edges"] = n_chain                 # checked after the call: KOMPAS drops edges at the rebuild
            chain["ends"] = [en for o, en in pre_ends if any(o is x for x in objs)]
            # s370 (lesson 2 «Вкладыш», C-mark): the fallback and the rebuild may leave edges out — name them
            chain["dropped"] = [en for o, en in pre_ends if not any(o is x for x in objs)]
        if not built:
            kerr = self._kerr()
            # protocol 52 (lesson 1, R2 of the Вилка): one fillet over the lesson's edges with tangent=true came back
            # as error 38 with no word — two operations (the edges with no tangent continuation, then the rest) built
            # the same faces as the sample
            hint = ("KOMPAS could not round this set at once: split it — the edges with no tangent continuation "
                    "first, then the rest (tangent=true)" if kind == "fillet" and len(objs) > 1 else "")
            raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS rejected the {kind}", hint=hint, details=kerr)
        if pre is not None and probe is not None:
            probe["legs"] = self._chamfer_legs(f, pre)
            probe["faces"] = [x["words"] for x in pre["faces"]]
        return f

    def _tangent_chain(self, ctx: dict[str, Any], objs: list[Any]) -> list[Any]:
        """The given edges plus every edge that continues one of them tangentially (backlog-next ПК2, lessons 1–2:
        «продолжить по касательным рёбрам»). IFillet.Tangent does not take (s129: reads False after being set), so
        the chain is found here: edges of the part's bodies that meet at an end point and whose tangents there are
        parallel (IMathCurve3D.GetTangentVector). A big part costs 2 COM calls an edge (ends) plus the tangents of
        the edges that touch the chain."""
        raw: list[Any] = []
        seen: set[int] = set()
        for o in as_list(cast(ctx["part"], "IFeature7").ModelObjects(o3d_edge)):
            e = try_cast(o, "IEdge")
            if e is None or not self._on_body(o, "edge"):
                continue
            ref = int(e.Reference)
            if ref not in seen:
                seen.add(ref)
                raw.append(o)

        def key(o: Any) -> int:
            return int(cast(o, "IEdge").Reference)

        ends: dict[int, tuple[tuple[float, ...], tuple[float, ...]]] = {}

        def end_points(o: Any) -> tuple[tuple[float, ...], tuple[float, ...]]:
            k = key(o)
            if k not in ends:
                e = cast(o, "IEdge")
                ends[k] = (tuple(round(float(c), 5) for c in e.GetPoint(True)[-3:]),
                           tuple(round(float(c), 5) for c in e.GetPoint(False)[-3:]))
            return ends[k]

        def tangent_at(o: Any, start: bool) -> tuple[float, ...]:
            mc = cast(cast(o, "IEdge").MathCurve, "IMathCurve3D")
            v = mc.GetTangentVector(mc.ParamMin if start else mc.ParamMax)
            t = [float(c) for c in v if not isinstance(c, bool)][-3:]
            n = sum(c * c for c in t) ** 0.5 or 1.0
            return tuple(c / n for c in t)

        convex: dict[int, int] = {}

        def angle_type(o: Any) -> int:
            """+1 convex, -1 concave, 0 smooth (IEdge.AngleType). Protocol 52 (lesson 1 «Вилка», R2; s175d): the
            chain of two concave half-circles ran on into the convex edges of the lugs (25 more edges, error 38);
            KOMPAS's own «по касательным» (ASCON's sample) stops where the edge turns convex."""
            k = key(o)
            if k not in convex:
                try:
                    convex[k] = int(cast(o, "IEdge").AngleType(0.001))
                except (pythoncom.com_error, TypeError, ValueError):
                    convex[k] = 2                     # unknown: matches only itself
            return convex[k]

        faces: dict[int, set[int]] = {}

        def faces_of(o: Any) -> set[int]:
            k = key(o)
            if k not in faces:
                e = cast(o, "IEdge")
                faces[k] = {int(cast(f, "IFace").Reference) for f in (e.AdjacentFace(True), e.AdjacentFace(False))
                            if f is not None}
            return faces[k]

        by_point: dict[tuple[float, ...], list[Any]] = {}
        for o in raw:
            for pt in end_points(o):
                by_point.setdefault(pt, []).append(o)
        chain = {key(o): o for o in objs}
        # s288: an edge goes on from the end the walk did NOT come in by (a given edge from both): at the point where
        # two arcs of a circle meet the incoming edge, the second arc was taken from the first one through it again
        todo: list[tuple[Any, Any]] = [(o, None) for o in objs]
        while todo:
            o, came = todo.pop()
            if key(o) not in ends and o not in raw:      # a given edge unknown to the walk: its own ends
                end_points(o)
            for start, pt in zip((True, False), end_points(o), strict=True):
                if pt == came:
                    continue
                found = []
                for other in by_point.get(pt, []):
                    ko = key(other)
                    if ko in chain or angle_type(other) in (0, 2) or angle_type(other) != angle_type(o):
                        continue
                    o_start = end_points(other)[0] == pt
                    ta, tb = tangent_at(o, start), tangent_at(other, o_start)
                    if abs(sum(a * b for a, b in zip(ta, tb, strict=True))) > 0.9999:
                        found.append(other)
                if len(found) > 1:
                    # s288 (cause 17, lesson 2 «Вкладыш» К17): two arcs of one circle both touch the incoming edge
                    # at a point; KOMPAS's «по касательным» (ASCON's sample) went on along the one that shares a face
                    # with it, and the chain stopped there - the other one made the 17th edge the sample has not
                    own = faces_of(o)
                    common = [x for x in found if faces_of(x) & own]
                    found = common or found
                for other in found:
                    chain[key(other)] = other
                    todo.append((other, pt))
        return list(chain.values())

    def _op_shell(self, ctx: dict[str, Any], faces: list[str], thickness: float, outward: bool = False,
                  name: str = "") -> Any:
        mc = cast(ctx["part"], "IModelContainer")
        s = cast(mc.Shells.Add(), "IShell")
        s.Thickness = float(thickness)
        s.ThinType = not outward  # live test G4: ThinType=True adds the wall INSIDE, False outside
        s.DeletedFaces = [self._ref_obj(ctx, h) for h in faces]
        if name:
            s.Name = name
        if not s.Update():
            raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS rejected the shell", details=self._kerr())
        return s

    def part_fillet_chamfer(self, doc: str, kind: str, edges: list[str], size: float, angle: float = 45.0,
                            name: str = "", tangent: bool = False, swap: bool = False,
                            size2: float | None = None, chord: bool = False) -> dict[str, Any]:
        if chord and kind != "fillet":
            raise KompasMcpError(Code.VALIDATION, "chord is for a fillet («с постоянной хордой»)")
        unequal = kind == "chamfer" and ((size2 is not None and abs(float(size2) - float(size)) > 1e-9)
                                         or (size2 is None and abs(float(angle) - 45.0) > 1e-9))
        # perf c8d2d7d P2: the legs are measured (60-140 COM calls) only for the chamfer the warning below is about
        probe: dict[str, Any] | None = {} if unequal else None
        chain: dict[str, Any] = {}
        res = self._single(doc, f"part_{kind}", self._op_fillet_chamfer, None, kind=kind, edges=edges, size=size,
                           angle=angle, name=name, tangent=tangent, swap=swap, size2=size2, probe=probe,
                           chain=chain, **({"chord": True} if chord else {}))
        if chain.get("edges") and res.get("created"):
            # s181 (lesson 2 «Вкладыш» К16): KOMPAS took a tangent chain of 12 edges, answered ok and kept 5 after
            # the rebuild — read back after the call (inside it all 12 still read)
            d3 = self._top_part(self._resolve(doc)[0])[0]
            kept = as_list(cast(self._find_obj(d3, res["created"][0]), "IFillet" if kind == "fillet"
                                else "IChamfer").BaseObjects)
            took = len(kept)
            # protocol 53 (lesson 2, K16): «6 of 17» told the number, not which — one kept edge was off the chains meant
            # s208: the kept edges no longer read after the rebuild — their ends were read before it; when KOMPAS
            # dropped some, which ones cannot be told: the ends of the whole chain as it was asked
            kept_ends = chain.get("ends") or []
            res["chain"] = {"edges_in_chain": chain["edges"], "edges_rounded": took,
                            ("rounded_edge_ends_mm" if took == len(kept_ends) else
                             "chain_edge_ends_mm"): kept_ends}
            dropped = [en for en in (chain.get("dropped") or ()) if en]
            if dropped:            # s370 (lesson 2 «Вкладыш», C-mark): name WHICH edges KOMPAS left out
                res["chain"]["dropped_edge_ends_mm"] = dropped
            if took >= chain["edges"]:
                # F16 (lesson 3, 23.12): the chain was taken, yet KOMPAS's own «По касательным рёбрам» switch stays
                # False — a sample built WITH it may differ where the corners meet (233 mm³ on lesson 3)
                try:
                    f_obj = cast(self._find_obj(d3, res["created"][0]), "IFillet" if kind == "fillet" else "IChamfer")
                    if kind == "fillet" and not bool(f_obj.Tangent):
                        res.setdefault("warnings", []).append(
                            "the tangent chain was rounded, but KOMPAS's «По касательным рёбрам» switch of this "
                            "fillet reads False — the API cannot set it: a sample made with that switch on may have "
                            "other corner patches (F16 (lesson 3): 233 mm³ of the difference)")
                except (pythoncom.com_error, AttributeError):
                    pass
            if took < chain["edges"]:
                names = "; ".join("[{:.3f}, {:.3f}, {:.3f}]–[{:.3f}, {:.3f}, {:.3f}]".format(*a, *b)
                                  for a, b in (res["chain"].get("dropped_edge_ends_mm") or ()))
                res.setdefault("warnings", []).append(
                    f"KOMPAS did not take the whole tangent chain: {took} of {chain['edges']} edges rounded "
                    f"({chain['edges'] - took} left out" + (f": {names}" if names else "") + ") — the chain is the "
                    "edges KOMPAS's own «по касательным» rounds, but it builds them only with that switch, which the "
                    "API cannot set: ask the user to tick «По касательным ребрам» in this fillet, or round the rest as "
                    "separate fillets and compare the faces (select kind=face)")
        if unequal and probe is not None:
            # protocol 41 / false success: size=20, angle=5.7106 took the 20 on the other face (+333.85 not +1717.40)
            if probe.get("legs"):
                res.setdefault("warnings", []).append(
                    self._unequal_chamfer_words(size, size2, angle, probe["legs"], probe["faces"]))
            else:
                res.setdefault("warnings", []).append(
                    "an unequal chamfer: the first leg (size) lies on the face KOMPAS lists first, not necessarily the "
                    "one you mean — check the removed volume / the cone's area; if it leans the wrong way, "
                    "repeat with swap=true")
        return res

    @staticmethod
    def _unequal_chamfer_words(size: float, size2: float | None, angle: float, legs: list[dict[str, Any]],
                               faces: list[str]) -> str:
        """Protocols 49, 50: the unequal chamfer's warning from the legs measured on the first edge — which face got
        which distance, in numbers (the old text was the same for the right and the wrong side)."""
        first = float(size)
        second = float(size2) if size2 is not None else first * math.tan(math.radians(angle))
        asked = "size2" if size2 is not None else "angle"

        def near(mm: float, want: float) -> bool:
            return abs(mm - want) <= 0.02 * want + 0.05
        got = [lg["mm"] for lg in legs]
        if near(got[0], first) and near(got[1], second):
            one, two = legs[0], legs[1]
        elif near(got[0], second) and near(got[1], first):
            one, two = legs[1], legs[0]
        else:
            run = " and ".join(f"{lg['mm']:.2f} mm along the {faces[lg['face']]}" for lg in legs)
            return (f"an unequal chamfer asked for legs {first:g} and {second:g} mm, the first edge measures {run}: "
                    "one leg is not what was asked (a leg longer than its face?). Check the result; swap=true puts "
                    "the legs the other way round")
        return (f"an unequal chamfer, measured on the first edge: the first leg (size={first:g}) is {one['mm']:.2f} mm "
                f"along the {faces[one['face']]}, the second ({asked}: {second:g}) is {two['mm']:.2f} mm along the "
                f"{faces[two['face']]}. If they belong the other way round, repeat with swap=true")

    def part_shell(self, doc: str, faces: list[str], thickness: float, outward: bool = False,
                   name: str = "") -> dict[str, Any]:
        return self._single(doc, "part_shell", self._op_shell, "volume_down", faces=faces, thickness=thickness,
                            outward=outward, name=name)
