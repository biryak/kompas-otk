"""Plan 09 wave Л: sheet metal (листовое тело) through ISheetMetalContainer — a body from a sketch (closed or open
contour), a bend by an edge or by a sketch line, unfold on / off (spikes s78, s79, s80); a cut-out, a stamping, a
louver, a closed corner (s81); a bend's placement on its edge, a stamping's radii, straighten / rebend and a jog
(подсечка) — lesson 8 «Планка» (Л.9); a body at the mid-plane, a bend by a sketch profile along a chain of
edges with closed corners, a bend's relief and side slopes, a bead (буртик), a louver's radius — ЮЗГУ «Корпус»
(s85, s86). Thickness comes from the user; a body without radius / K takes KOMPAS's own defaults of «Листовое
тело» (r 5, K 0.4 — what a fresh body holds, s173; named in the answer); a bend without them takes the part's sheet
body's (not KOMPAS's own bend default r = 5 mm whatever the body has, s79); an angle left out is 90° (the edge bend's
default, s173) and a jog's measure «outside» (DistanceType 0, ditto)."""

from __future__ import annotations

import os
from types import SimpleNamespace
from typing import Any

from ..errors import Code, KompasMcpError
from .com_base import (
    as_list,
    cast,
    ksHideMessageNo,
    ksLUnMM,
    normal_at,
    o3d_edge,
    o3d_face,
    o3d_vertex,
    off_recent_list,
    try_cast,
)
from .com_base import (
    vdot as _dot,
)
from .com_base import (
    vsub as _sub,
)
from .com_stage import sketch_frame

KINDS = ("body", "shell", "bend", "unfold", "cut", "stamp", "louver", "corner", "straighten", "rebend", "jog", "bead")
# s81: ISheetMetalPressFormings.Add(type): 541 closed (закрытая штамповка), 542 open (открытая)
_STAMP = {False: 541, True: 542}
# lesson 7 «Корпус» (Л.9): ksClosingClosedTypeEnum, ksClosingCorneringEnum
CLOSURE = {"joint": 0, "overlap": 1, "tight": 2}
CORNERING = {"none": 0, "border": 1, "chord": 2, "circle": 3}
# SDK ksConstants3D.h: ksBendDisposalEnum, ksBendOffsetTypeEnum, ksUndercutDistanceTypeEnum
DISPOSAL = {"all": 0, "centre": 1, "left": 2, "right": 3, "two": 4, "left_width": 5, "right_width": 6}
OFFSET = {"in": 0, "out": 1, "outline": 2, "inline": 3, "touch": 4, "centre": 5}
MEASURE = {"outside": 0, "inside": 1, "full": 2}
PLACE_KEYS = ("disposal", "width", "left", "right", "widen_left", "widen_right", "offset", "offset_type",
              "relief", "relief_depth", "relief_width", "slope_left", "slope_right")
# ksBendReleaseTypeEnum (освобождение сгиба)
RELIEF = {"rect": 0, "round": 1}
_WORDS = ("disposal", "offset_type", "relief")
# ISheetMetalBendedStraightens.Add(type): 536 Разогнуть, 537 Согнуть (the sample's tree, lesson 8)
UNFOLD_NODE = 538          # the «Развертка» node of the tree (spike 01.12; not an operation of the user)
_STRAIGHTEN = {"straighten": 536, "rebend": 537}
_TOL = 1e-6


def check_place(place: dict[str, Any] | None) -> None:
    """A bend's placement on its edge (lesson 8): the keys and their words, before KOMPAS is touched."""
    if not place:
        return
    bad = sorted(set(place) - set(PLACE_KEYS))
    if bad:
        raise KompasMcpError(Code.VALIDATION, f"place: unknown {bad}; keys: {', '.join(PLACE_KEYS)}")
    if "disposal" in place and place["disposal"] not in DISPOSAL:
        raise KompasMcpError(Code.VALIDATION, f"place.disposal: {' | '.join(DISPOSAL)}")
    if "offset_type" in place and place["offset_type"] not in OFFSET:
        raise KompasMcpError(Code.VALIDATION, f"place.offset_type: {' | '.join(OFFSET)}")
    if "relief" in place and place["relief"] not in RELIEF:
        raise KompasMcpError(Code.VALIDATION, f"place.relief: {' | '.join(RELIEF)}")
    if ("relief_depth" in place or "relief_width" in place) and "relief" not in place:
        raise KompasMcpError(Code.VALIDATION, "place.relief (its shape) with relief_depth / relief_width")
    for k in ("slope_left", "slope_right"):
        if k in place and isinstance(place[k], int | float) and not 0 <= place[k] < 90:
            raise KompasMcpError(Code.VALIDATION, f"place.{k}: degrees, 0..90")
    for k in PLACE_KEYS:
        if k not in _WORDS and k in place and (
                isinstance(place[k], bool) or not isinstance(place[k], int | float) or place[k] < 0):
            raise KompasMcpError(Code.VALIDATION, f"place.{k}: mm, >= 0")


def apply_place(bd: Any, place: dict[str, Any]) -> None:
    """ISheetMetalBend: Disposal first (it decides which of width / left / right count), then the sizes."""
    if "disposal" in place:
        bd.Disposal = DISPOSAL[place["disposal"]]
    for k, prop in (("width", "Width"), ("left", "DistanceLeftSide"), ("right", "DistanceRightSide")):
        if k in place:
            setattr(bd, prop, float(place[k]))
    if "widen_left" in place:
        bd.LeftSideType = 1                  # ksBendSideByWidening
        bd.WideningLeftSide = float(place["widen_left"])
    if "widen_right" in place:
        bd.RightSideType = 1
        bd.WideningRightSide = float(place["widen_right"])
    if "offset" in place:
        bd.Offset = float(place["offset"])
    if "offset_type" in place:
        bd.OffsetType = OFFSET[place["offset_type"]]
    if "relief" in place:                    # s85: the relief of THIS bend (none by default)
        bd.WithoutBendRelease = False
        bd.BendRelease = RELIEF[place["relief"]]
        if "relief_depth" in place:
            bd.DismissalDepth = float(place["relief_depth"])
        if "relief_width" in place:
            bd.DismissalWidth = float(place["relief_width"])
    # s86: «Уклон» of a side is Deviation*Side (45° takes a triangle 8 × 8 / 2 off an 8 mm flange); *SideAngle is
    # the bend zone's own side angle
    for k, side, prop in (("slope_left", "LeftSideType", "DeviationLeftSide"),
                          ("slope_right", "RightSideType", "DeviationRightSide")):
        if k in place:
            setattr(bd, side, 0)             # ksBendSideByAngle
            setattr(bd, prop, float(place[k]))


def read_place(bd: Any) -> dict[str, Any]:
    r = {"disposal": {v: k for k, v in DISPOSAL.items()}.get(bd.Disposal), "width": float(bd.Width),
         "left": float(bd.DistanceLeftSide), "right": float(bd.DistanceRightSide), "offset": float(bd.Offset),
         "offset_type": {v: k for k, v in OFFSET.items()}.get(bd.OffsetType)}
    if not bd.WithoutBendRelease:
        r.update(relief={v: k for k, v in RELIEF.items()}.get(bd.BendRelease),
                 relief_depth=float(bd.DismissalDepth), relief_width=float(bd.DismissalWidth))
    if bd.DeviationLeftSide or bd.DeviationRightSide:
        r.update(slope_left=float(bd.DeviationLeftSide), slope_right=float(bd.DeviationRightSide))
    return r


def _chain_closed(edges: list[Any], tol: float = 1e-6) -> bool:
    """A chain of edges whose last edge meets the first: a closed loop (its corners are as many as its edges)."""
    def ends(e: Any) -> list[tuple[float, ...]]:
        ed = try_cast(e, "IEdge")
        pts = [ed.GetPoint(k) for k in (True, False)] if ed is not None else []
        return [tuple(float(c) for c in p[1:]) for p in pts if p[0]]
    a, b = ends(edges[0]), ends(edges[-1])
    return any(max(abs(x - y) for x, y in zip(p, q, strict=True)) <= tol for p in a for q in b)


def _box(part: Any) -> list[float] | None:
    """Overall box of the bodies only, mm (s78: GetGabarit(True, …) takes sketches in too)."""
    ok, x1, y1, z1, x2, y2, z2 = part.GetGabarit(False, True)
    return [round(x2 - x1, 3), round(y2 - y1, 3), round(z2 - z1, 3)] if ok else None


def _extent(part: Any) -> list[float] | None:
    """The bodies' box as [x1, y1, z1, x2, y2, z2], mm."""
    ok, x1, y1, z1, x2, y2, z2 = part.GetGabarit(False, True)
    return [float(x1), float(y1), float(z1), float(x2), float(y2), float(z2)] if ok else None


def _size(ext: list[float] | None) -> list[float] | None:
    """The box sizes from an extent — one GetGabarit for both (perf 3c88f40 P3)."""
    return [round(ext[3] - ext[0], 3), round(ext[4] - ext[1], 3), round(ext[5] - ext[2], 3)] if ext else None


def grew_along(ext0: list[float] | None, ext1: list[float] | None, n: Any, tol: float = 1e-3,
               min_cos: float = 0.999) -> str | None:
    """Where the box grew along the axis of the direction n (n within acos(min_cos) of an axis): '+Z' / '-Y' …, None
    if it did not grow along it or n is not near an axis."""
    if not ext0 or not ext1:
        return None
    i = max(range(3), key=lambda k: abs(n[k]))
    if abs(n[i]) < min_cos:
        return None
    if ext1[i] < ext0[i] - tol:
        return "-" + "XYZ"[i]
    if ext1[i + 3] > ext0[i + 3] + tol:
        return "+" + "XYZ"[i]
    return None


def went_outside(ext0: list[float] | None, ext1: list[float] | None, n: Any, thickness: float) -> str | None:
    """Protocol 52 (lessons 13, 14, ЮЗГУ): a flange that left the part's box across the sheet face it grows from —
    on a part that already stands up along that axis (a box's wall, not a flat sheet, where either side is a new
    height). The words for the answer, or None."""
    # protocol 56 (lesson 14 step 8.24, s203): the face of a tail bent 10° off the axis (n = −0.17, 0, 0.98) was
    # «not along an axis» — the tail went 1.4 mm under the base without a word; within ~25° counts
    side = grew_along(ext0, ext1, n, min_cos=0.9)
    if side is None or ext0 is None or ext1 is None:
        return None
    i = "XYZ".index(side[1])
    if ext0[i + 3] - ext0[i] <= 2 * thickness + 1e-3:
        return None
    return (f"{side}: {ext0[i]:.3f}…{ext0[i + 3]:.3f} → {ext1[i]:.3f}…{ext1[i + 3]:.3f} mm")


def corner_face(obj: Any) -> Any:
    """Lesson 13 step 7.18 (protocols 52, 56: «указать ребро замыкаемого угла» — the server took only the end face of
    the bend zone): a face is taken as it is; an EDGE gives the planar face beside it that is bounded by an arc —
    the end face of the bend zone (a quarter ring, s81). None when neither."""
    f = try_cast(obj, "IFace")
    if f is not None:
        return f
    eg = try_cast(obj, "IEdge")
    if eg is None:
        return None
    for side in (True, False):
        af = eg.AdjacentFace(side)                   # perf 984e6de: read once
        fc = try_cast(af, "IFace") if af is not None else None
        if fc is None or not fc.IsPlanar:
            continue
        for e2 in as_list(fc.LimitingEdges):
            c = try_cast(e2, "IEdge")
            if c is not None and (c.IsArc or c.IsCircle):
                return fc
    return None


def flange_normal(edge: Any) -> tuple[float, float, float] | None:
    """The normal of the bigger planar face at a straight edge (a wall's side, not its thin end face): a flange on
    the edge grows across it."""
    eg = try_cast(edge, "IEdge")
    if eg is None:
        return None
    best: tuple[float, Any] | None = None
    for f in (eg.AdjacentFace(True), eg.AdjacentFace(False)):
        fc = try_cast(f, "IFace") if f is not None else None
        if fc is not None and fc.IsPlanar:
            a = float(fc.GetArea(ksLUnMM))
            if best is None or a > best[0]:
                best = (a, fc)
    return tuple(normal_at(best[1], 0.5, 0.5)) if best else None


def blank_size(points: list[tuple[float, float, float]], normal: tuple[float, float, float]) -> list[float]:
    """The two sizes of the smallest rectangle that holds `points` seen along `normal` (the unfolded blank's vertices
    and its big face's normal), longest first, mm. Lesson 30 pass: the box on the MODEL axes gave 230,15 for a blank
    of 243,469 that lay at 20° (a bracket whose biggest face is a slope) — the number would go into a process sheet."""
    import math
    nx, ny, nz = normal
    ln = math.sqrt(nx * nx + ny * ny + nz * nz) or 1.0
    n = (nx / ln, ny / ln, nz / ln)
    a = (1.0, 0.0, 0.0) if abs(n[0]) < 0.9 else (0.0, 1.0, 0.0)
    e1 = (n[1] * a[2] - n[2] * a[1], n[2] * a[0] - n[0] * a[2], n[0] * a[1] - n[1] * a[0])
    l1 = math.sqrt(sum(c * c for c in e1)) or 1.0
    e1 = (e1[0] / l1, e1[1] / l1, e1[2] / l1)
    e2 = (n[1] * e1[2] - n[2] * e1[1], n[2] * e1[0] - n[0] * e1[2], n[0] * e1[1] - n[1] * e1[0])
    xy = [(sum(p[k] * e1[k] for k in range(3)), sum(p[k] * e2[k] for k in range(3))) for p in points]
    best: tuple[float, float, float] | None = None
    for k in range(0, 900):                              # 0.1° steps over a quarter turn
        t = math.radians(k / 10.0)
        c, s_ = math.cos(t), math.sin(t)
        us = [x * c + y * s_ for x, y in xy]
        vs = [-x * s_ + y * c for x, y in xy]
        w, h = max(us) - min(us), max(vs) - min(vs)
        if best is None or w * h < best[0] - 1e-9:
            best = (w * h, w, h)
    if best is None:
        return []
    return sorted([round(best[1], 2), round(best[2], 2)], reverse=True)


def _points(feature: Any) -> list[tuple[float, float, float]]:
    return [tuple(float(c) for c in cast(v, "IVertex").GetPoint()[1:])
            for v in as_list(cast(feature, "IFeature7").ModelObjects(o3d_vertex))]


def _body_points(feature: Any) -> list[tuple[float, float, float]]:
    """The body's vertices only (protocol 63, lesson 28, A46 / A48: a cut's sketch past the sheet's edge put its
    corners into the blank's size — 243,47 × 122 for 243,469 × 120)."""
    out = []
    for v in as_list(cast(feature, "IFeature7").ModelObjects(o3d_vertex)):
        vx = cast(v, "IVertex")
        if not vx.IsSketchVertex:              # perf 9373ac2: one read a vertex
            out.append(tuple(float(c) for c in vx.GetPoint()[1:]))
    return out


def _solid_points(feature: Any, near: list[Any], tol: float = 1e-4) -> list[tuple[float, float, float]]:
    """The body vertices at the points `near` (a face's vertices before a bend): a sketch's corner or the origin on
    a plate's corner would stand for a vertex that moved (live test of the line bend). Only the vertices at those
    points are asked whether they are a body's (perf 91f8657 P3: two more COM calls a vertex on a big part)."""
    out = []
    for v in as_list(cast(feature, "IFeature7").ModelObjects(o3d_vertex)):
        vx = cast(v, "IVertex")
        p = tuple(float(c) for c in vx.GetPoint()[1:])
        at = any(abs(p[0] - q[0]) < tol and abs(p[1] - q[1]) < tol and abs(p[2] - q[2]) < tol for q in near)
        if at and vx.IsTopologyVertex and not vx.IsSketchVertex:
            out.append(p)
    return out


def face_points(face: Any) -> list[tuple[float, float, float]]:
    """The ends of a face's limiting edges, mm."""
    pts = []
    for e in as_list(cast(face, "IFace").LimitingEdges):
        ed = cast(e, "IEdge")
        pts += [tuple(float(c) for c in ed.GetPoint(end)[1:]) for end in (True, False)]
    return pts


def _span_along(feature: Any, n: tuple[float, float, float]) -> float | None:
    """Extent of a feature's vertices along the direction n, mm: a closed contour's plate spans the thickness
    along its sketch normal, an open contour's sheet spans its depth."""
    ds = [sum(a * b for a, b in zip(p, n, strict=True)) for p in _points(feature)]
    return max(ds) - min(ds) if ds else None


def _cross(a: Any, b: Any) -> tuple[float, float, float]:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def line_side(a: Any, d: Any, n: Any, p: Any) -> int:
    """Side of the point p from the line a + t·d in the plane with the normal n: +1, -1, or 0 on the line."""
    s = _dot(_cross(d, _sub(p, a)), n)
    return 0 if abs(s) < 1e-6 else (1 if s > 0 else -1)


def kept_side(before: list[Any], after: list[Any], a: Any, d: Any, n: Any) -> int | None:
    """Which side of the bend line stayed put: the side whose vertices are all where they were (s80: the fixed
    half keeps its vertices, the bent one moves). None — nothing moved or both sides moved."""
    still: dict[int, list[bool]] = {1: [], -1: []}
    for p in before:
        s = line_side(a, d, n, p)
        if s:
            # by distance, not by rounding: 296.99999 and 297.00004 round apart (a flaky jog, ЮЗГУ «Корпус»)
            still[s].append(any(abs(p[0] - q[0]) < 1e-4 and abs(p[1] - q[1]) < 1e-4 and abs(p[2] - q[2]) < 1e-4
                                for q in after))
    fixed = [s for s, xs in still.items() if xs and all(xs)]
    moved = [s for s, xs in still.items() if xs and not any(xs)]
    return fixed[0] if len(fixed) == 1 and len(moved) == 1 else None


def moved(before: list[Any], after: list[Any]) -> bool:
    """Whether any vertex of the part is not where it was (to 1e-4 mm)."""
    key = lambda ps: sorted(tuple(round(c, 4) for c in p) for p in ps)  # noqa: E731
    return key(before) != key(after)


def _largest_planar(part: Any) -> tuple[Any, float] | None:
    best = None
    for fo in as_list(cast(part, "IFeature7").ModelObjects(o3d_face)):
        f = cast(fo, "IFace")
        if f.IsPlanar:
            a = float(f.GetArea(ksLUnMM))                # 0 is not mm: it gave 60 for 8 440 mm2
            if best is None or a > best[1]:
                best = (fo, a)
    return best


def _side_area(part: Any, face: Any) -> float:
    """The area of one side of a flat blank: the unfolded side is split into faces (the plate, the bend zones, the
    flanges) — all planar faces in the plane of `face` with its normal (s82: the largest alone gave 6 000 of
    8 440 mm2)."""
    f0 = cast(face, "IFace")
    n0 = normal_at(f0, 0.5, 0.5)
    p0 = f0.GetPoint(0.5, 0.5)[1:]
    total = 0.0
    for fo in as_list(cast(part, "IFeature7").ModelObjects(o3d_face)):
        f = cast(fo, "IFace")
        if not f.IsPlanar:
            continue
        n = normal_at(f, 0.5, 0.5)
        if _dot(n, n0) > 1 - 1e-6 and abs(_dot(_sub(f.GetPoint(0.5, 0.5)[1:], p0), n0)) < 1e-4:
            total += float(f.GetArea(ksLUnMM))
    return total


class SheetOps:
    """Mixin for ComBackend: sheet metal parts."""

    def _unfold_section(self, d: Any, part: Any) -> dict[str, Any] | None:
        """Plan 09 Л.6: the flat blank of a sheet part for inspect_model — KOMPAS's properties carry no unfold size
        (s82), and unfolding the user's model would change it: a COPY of the saved file is opened invisibly,
        unfolded about its largest planar face, measured (the blank's overall size, the area of one side, holes
        out) and closed unsaved. Kept per saved file (path, time, size). None: not a sheet part."""
        if not self._sheet_bodies(part):
            return None
        src = d.PathName or ""
        if not src or not os.path.isfile(src):
            return {"note": "the part is not saved: save it (doc_save) to read the blank, or part_sheet_metal "
                            "kind=unfold"}
        st = os.stat(src)
        key = (os.path.normcase(os.path.abspath(src)), st.st_mtime_ns, st.st_size)
        cache = self.__dict__.setdefault("_unfold_cache", {})
        if key not in cache:
            app = self.app()
            with off_recent_list(app):                         # the copy is deleted right after (crash A)
                cache[key] = self._unfold_copy(app, src)
            while len(cache) > 8:
                cache.pop(next(iter(cache)))
        out = dict(cache[key])
        if d.Changed:
            out["note"] = "read from the saved file: the model has unsaved changes"
        return out

    def _unfold_copy(self, app: Any, src: str) -> dict[str, Any]:
        import shutil
        import tempfile
        tmp = tempfile.mkdtemp(prefix="kompas-mcp-unfold-")
        try:
            copy = os.path.join(tmp, "sheet.m3d")
            shutil.copyfile(src, copy)                         # the user's file and its time stay as they are
            with self._answering(app, ksHideMessageNo):
                d = app.Documents.Open(copy, False, False)     # changed in memory only, closed unsaved
            if d is None:
                raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS could not open a copy of the part")
            try:
                part = cast(cast(d, "IKompasDocument3D").TopPart, "IPart7")
                up = cast(part, "ISheetMetalContainer").SheetMetalBendUnfoldParameters
                bent = _box(part)
                if not up.Unfold:
                    fx = _largest_planar(part)
                    if fx is None:
                        raise KompasMcpError(Code.KOMPAS_ERROR, "no planar face to unfold about")
                    up.FixedFaces = [fx[0]]
                    up.Unfold = True
                    up.UpdateParam()
                if not up.Unfold:
                    raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS did not unfold the copy", details=self._kerr())
                flat = _box(part) or []
                big = _largest_planar(part)
                area = _side_area(part, big[0]) if big else None
                t = float(self._sheet_bodies(part)[0].Thickness)
                plane = sorted(flat)[1:] if flat else []       # the blank's two sizes, the thickness left out
                if big is not None:                            # along the big face's normal, not the model's axes
                    own = blank_size(_body_points(part), normal_at(cast(big[0], "IFace"), 0.5, 0.5))
                    plane = own or plane
                return {"blank_mm": [round(v, 2) for v in sorted(plane, reverse=True)],
                        "blank_area_mm2": round(area, 1) if area else None, "thickness_mm": t,
                        "bent_box_mm": bent, "source": "a copy of the saved file, unfolded by KOMPAS"}
            finally:
                d.Close(0)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    @staticmethod
    def _sheet_bodies(part: Any) -> list[Any]:
        smc = cast(part, "ISheetMetalContainer")
        col = smc.SheetMetalBodies
        out = [col.SheetMetalBody(i) for i in range(col.Count)]
        # lesson 30 pass: an «Обечайка» (ruled shell) is a sheet body of its own collection — bends, an unfold and the
        # checks looked only at «Листовое тело» and answered «no sheet body»
        shells = smc.SheetMetalRuledShells
        return out + [shells.SheetMetalBody(i) for i in range(shells.Count)]

    def part_sheet_metal(self, doc: str, kind: str, sketch: str | None = None, thickness: float | None = None,
                         radius: float | None = None, k_factor: float | None = None, depth: float | None = None,
                         reverse: bool = False, edges: list[str] | None = None, length: float | None = None,
                         angle: float | None = None, keep_point: list[float] | None = None,
                         face: str | list[str] | None = None, unfold: bool = True, inside: bool = True,
                         open_: bool = False,
                         height: float | None = None, width: float | None = None, gap: float | None = None,
                         closure: str = "joint", cornering: str = "none", extend: bool = False,
                         place: dict[str, Any] | None = None, radii: list[float] | None = None,
                         measure: str | None = None, add_material: bool = False, mid_plane: bool = False,
                         fixed_face: bool | None = None, wall_inside: bool | None = None,
                         name: str = "") -> dict[str, Any]:
        if kind not in KINDS:
            raise KompasMcpError(Code.VALIDATION, f"kind: {' | '.join(KINDS)}")
        if isinstance(face, list) and kind != "corner":
            raise KompasMcpError(Code.VALIDATION, "face: ONE face (a list of faces is for kind=corner)")
        check_place(place)
        if radii is not None and (len(radii) != (1 if kind == "bead" else 3) or any(r < 0 for r in radii)):
            raise KompasMcpError(Code.VALIDATION, "radii: stamp [edges, base, bottom], bead [base]; mm, 0 = "
                                                  "not rounded")
        if k_factor is not None and not 0 < k_factor <= 1:
            raise KompasMcpError(Code.VALIDATION, "k_factor (коэффициент нейтрального слоя) is in (0, 1]")
        info: dict[str, Any] = {}
        # the call's arguments, as the operations below read them (they were closures of this function)
        arg = SimpleNamespace(kind=kind, sketch=sketch, thickness=thickness, radius=radius, k_factor=k_factor,
                              depth=depth, reverse=reverse, edges=edges, length=length, angle=angle,
                              keep_point=keep_point, face=face, unfold=unfold, inside=inside, open_=open_,
                              height=height, width=width, gap=gap, closure=closure, cornering=cornering, extend=extend,
                              place=place, radii=radii, measure=measure, add_material=add_material, mid_plane=mid_plane,
                              fixed_face=fixed_face, wall_inside=wall_inside, name=name)

        def body(ctx: dict[str, Any]) -> dict[str, Any]:
            ctx["doc"] = doc
            if kind in ("cut", "stamp", "louver", "corner", "bead"):
                return {"created": [self._sm_feature(ctx, arg, info)]}
            if kind == "unfold":
                self._sm_unfold(ctx, arg, info)
                return {"created": []}
            if kind in _STRAIGHTEN:
                return {"created": [self._sm_straighten(ctx, arg, info)]}
            return {"created": [self._sm_sheet_body(ctx, arg, info) if kind in ("body", "shell")
                                else self._sm_bend(ctx, arg, info)]}

        # a line bend adds a little volume (the bend zone: +37.7 mm3 at 90° on 60 × 2, s80) — the vertices verify it
        # s81: a cut takes material, a louver and a closed corner add it, a closed stamping adds and an open
        # one takes (the bottom goes) — each is checked by the volume
        expect = {"body": "volume_up", "shell": "volume_up", "cut": "volume_down", "louver": "volume_up",
                  "corner": "volume_up", "bead": "volume_up",
                  "stamp": "volume_down" if open_ else "volume_up"}.get(kind)
        if kind == "bend" and (sketch is None or edges):      # an edge bend or a profile along edges
            # lesson 8: a bend shifted inward (place.offset) shortens the plate more than its flange adds
            expect = "volume_changed" if place and place.get("offset") else "volume_up"
        edge_bend = kind == "bend" and (sketch is None or bool(edges))
        n_over = len(self._coplanar_overlaps(self._top_part(self._resolve(doc)[0])[1])) if edge_bend else 0
        had_body = kind == "body" and bool(self._sheet_bodies(self._top_part(self._resolve(doc)[0])[1]))
        res = self._stage(doc, f"part_sheet_{kind}", body, expect)
        if kind == "unfold":
            # protocol 59 (lesson 23, B): read right after UpdateParam, box_mm was the box BEFORE the call — the
            # model is rebuilt by the stage
            info["box_mm"] = _box(self._top_part(self._resolve(doc)[0])[1])
        res["sheet"] = info
        if info.get("warning"):
            res.setdefault("warnings", []).append(info.pop("warning"))
        if had_body:
            # protocol 48 (lesson 20): a second body over a sheet was taken for «Пластина» — it is a solid of its
            # own: the overlap is counted twice (500 mm3 for 450), it does not unfold, and the answer was ok
            res.setdefault("warnings", []).append(
                "the part already had a sheet body: this one is a separate solid, not a plate added to the sheet — "
                "where they overlap the volume is counted twice and the part may not unfold; check inspect_model"
                "(sections=['bodies','mass'])")
        if edge_bend:
            over = self._coplanar_overlaps(self._top_part(self._resolve(doc)[0])[1])
            if len(over) > n_over:
                # protocol 41 / false success: a second flange on the same end lay on the first one, volume the same
                res.setdefault("warnings", []).append(
                    f"the bend's flange lies on another flap of the sheet ({len(over) - n_over} coplanar overlap(s), "
                    f"e.g. at {over[-1]['at_mm']} mm): two bends on one end overlap — give place.offset / the other "
                    "edge, or delete this bend (feature_edit delete)")
        return res

    def _sm_sheet_body(self, ctx: dict[str, Any], arg: SimpleNamespace, info: dict[str, Any]) -> Any:
        part = ctx["part"]
        if not arg.sketch or not arg.thickness:
            raise KompasMcpError(Code.VALIDATION, "body needs sketch and thickness",
                                 hint="the thickness is the user's (radius, k_factor left out: KOMPAS's own)")
        smc = cast(part, "ISheetMetalContainer")
        b = (smc.SheetMetalRuledShells if arg.kind == "shell" else smc.SheetMetalBodies).Add()
        # protocol 52 (lessons 13, 14: «остальное без изменений»): a fresh body holds KOMPAS's dialog defaults
        # (r 5, K 0.4, s173) — taken when left out, and named, never silently
        r_ = float(arg.radius) if arg.radius is not None else float(b.Radius)
        k_ = float(arg.k_factor) if arg.k_factor is not None else round(float(b.BendCoefficient), 6)
        taken = [f"{w} {v:g}" for w, v, g in (("radius", r_, arg.radius), ("k_factor", k_, arg.k_factor)) if g is None]
        if taken:
            info["defaults"] = ("KOMPAS's defaults of «Листовое тело»: " + ", ".join(taken)
                                + " — not given; confirm with the user")
        skobj = self._ref_obj(ctx, arg.sketch)
        b.Sketch = skobj
        b.Thickness, b.Radius, b.BendCoefficient = float(arg.thickness), r_, k_
        if arg.reverse:
            b.ThicknessDirection = False
            if not arg.depth and not arg.mid_plane:
                b.Direction = 1       # protocol 48: a closed contour — ThicknessDirection alone changed nothing
        if arg.mid_plane and not arg.depth:
            raise KompasMcpError(Code.VALIDATION, "mid_plane needs depth (the full width, mm)")
        if arg.depth:
            if arg.mid_plane:
                b.Direction = 3                                    # s85: dtMiddlePlane, depth = full
            b.SetSideParameters(True, 0, float(arg.depth), None)       # s79: an open contour, blind
        if arg.name:
            b.Name = arg.name
        if not b.Update() or not b.Valid:
            raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS rejected the sheet body", details=self._kerr())
        fr = sketch_frame(cast(skobj, "ISketch"))
        span = _span_along(b, fr["_n"]) if fr else None
        if not arg.depth and span is not None and span > float(arg.thickness) + _TOL:
            # an open contour without depth: KOMPAS extrudes it by its own 10 mm (s79) — not the user's
            raise KompasMcpError(Code.VALIDATION, "the sketch is an open contour: give depth (mm)")
        if arg.depth and span is not None and abs(span - float(arg.thickness)) < _TOL:
            info["note"] = "the contour is closed: depth is not used"
        info.update(box_mm=_box(part), thickness_mm=float(arg.thickness), radius_mm=r_, k_factor=k_)
        if arg.mid_plane:
            info["mid_plane"] = int(b.Direction) == 3
        return b

    def _sm_sketch_bend(self, ctx: dict[str, Any], arg: SimpleNamespace, info: dict[str, Any], r: float,
                        k: float) -> Any:
        """s85: Сгиб по эскизу — the sketch's profile (drawn on a face across the first edge, from its end)
        along a CHAIN of edges, each next touching the last (out of order KOMPAS takes some, leaves the rest
        and says ok); gap given → adjacent corners closed."""
        sb = cast(ctx["part"], "ISheetMetalContainer").SheetMetalSketchBends.Add()
        sb.Sketch = self._ref_obj(ctx, arg.sketch or "")
        objs = [self._ref_obj(ctx, e) for e in arg.edges or ()]
        sb.Edges = objs
        sb.Radius, sb.BendCoefficient = r, k
        if arg.reverse:
            sb.Direction = not sb.Direction
        if arg.gap is not None:
            sb.SetClosingEnable(0, True)
            sb.SetClosingClosedType(0, CLOSURE[arg.closure])
            sb.SetClosingCorneringType(0, CORNERING[arg.cornering])
            sb.SetClosingGapValue(0, float(arg.gap))
        if arg.name:
            sb.Name = arg.name
        # protocol 60 (lesson 15, B14 [6]): a closed chain of 4 edges has 4 corners, not 3 — read before the
        # bend takes the edges (s208: they no longer read after it)
        closed = arg.gap is None and len(objs) > 2 and _chain_closed(objs)
        if not sb.Update() or not sb.Valid:
            raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS rejected the bend by sketch",
                                 hint="the profile sketch on a face across the first edge, from its end",
                                 details=self._kerr())
        got = len(as_list(sb.Edges))
        if got != len(objs):
            raise KompasMcpError(Code.VERIFY_FAILED, f"KOMPAS took {got} of {len(objs)} edges",
                                 hint="edges as a chain: each next touching the one before")
        info.update(edges=got, corners_closed=arg.gap is not None)
        if arg.gap is not None:
            info["gap_mm"] = float(sb.ClosingGapValue(0))
        elif got > 1:
            # protocol 52 (ЮЗГУ, Y03): a bend along a chain without gap left its corners open, ok and no word —
            # only the flag corners_closed: false told it
            info["warning"] = (f"the {got if closed else got - 1} corner(s) between the {got} edges are left "
                               "open: give gap (mm) "
                               "to close them (closure / cornering as the lesson says)")
        return sb

    def _sm_bend(self, ctx: dict[str, Any], arg: SimpleNamespace, info: dict[str, Any]) -> Any:
        part = ctx["part"]
        jog = arg.kind == "jog"
        by_sketch = arg.kind == "bend" and bool(arg.sketch) and bool(arg.edges)     # a profile along edges (s85)
        by_line = jog or (arg.sketch is not None and not by_sketch)  # a bend by the sketch's line; a jog is one too
        if jog and (not arg.sketch or not arg.face or not arg.length
                    or (arg.measure is not None and arg.measure not in MEASURE)):
            raise KompasMcpError(Code.VALIDATION, "jog needs sketch (a line) + face and length (the jog size, "
                                                  f"mm); measure: {' | '.join(MEASURE)}")
        if by_sketch and (arg.place or arg.face):
            raise KompasMcpError(Code.VALIDATION, "a bend by sketch takes sketch + edges (+ gap), not place "
                                                  "or face")
        if not by_sketch and ((by_line and not arg.face) or (not by_line and (not arg.edges or not arg.length))):
            raise KompasMcpError(Code.VALIDATION, "bend needs edges + length, or sketch (a line) + face")
        # protocol 52 (lessons 13, 14, ЮЗГУ: «угол по умолчанию», «прямое направление»): what the KOMPAS dialog
        # shows untouched — 90° (a fresh edge bend's Angle, s173) and «outside» (a fresh jog's DistanceType 0)
        taken = [w for w, g in (("angle 90°", arg.angle if not by_sketch else 1),
                                ("measure outside", arg.measure if jog else 1)) if g is None]
        ang = float(arg.angle) if arg.angle else 90.0
        meas = arg.measure or "outside"
        if taken:
            info["defaults"] = "KOMPAS's defaults: " + ", ".join(taken) + " — not given"
        if arg.place and by_line:
            raise KompasMcpError(Code.VALIDATION, "place is for a bend on edges")
        sb = self._sheet_bodies(part)
        if not sb:
            raise KompasMcpError(Code.VALIDATION, "the part has no sheet body: kind=body first")
        src = {"radius": "the sheet body" if arg.radius is None else "given",
               "k_factor": "the sheet body" if arg.k_factor is None else "given"}
        r = float(arg.radius) if arg.radius is not None else float(sb[0].Radius)
        k = float(arg.k_factor) if arg.k_factor is not None else float(sb[0].BendCoefficient)
        ext0 = _extent(part)
        box0 = _size(ext0)
        smc = cast(part, "ISheetMetalContainer")
        if by_sketch:
            sbd = self._sm_sketch_bend(ctx, arg, info, r, k)
            info.update(box_before_mm=box0, box_mm=_box(part), radius_mm=r, k_factor=k, source=src)
            return sbd
        edge_objs = [self._ref_obj(ctx, e) for e in arg.edges or ()] if not by_line else []   # resolved once
        ends: dict[str, list[float]] = {}
        sloped = bool(arg.place) and ("slope_left" in arg.place or "slope_right" in arg.place)
        if not by_line and sloped and arg.edges and len(arg.edges) == 1:
            # protocols 49, 50 (lessons 23, 28): the sides follow the EDGE's direction, not the view — the same
            # parameters on the opposite end put the slope at the wrong end (spike: slope_left lands at the end
            # of the edge, slope_right at its start, in four orientations). The ends are named in the answer.
            eg = try_cast(edge_objs[0], "IEdge")
            if eg is not None and eg.IsStraight:
                p_start, p_end = eg.GetPoint(True)[1:], eg.GetPoint(False)[1:]
                if "slope_left" in arg.place:
                    ends["slope_left"] = [round(c, 3) for c in p_end]
                if "slope_right" in arg.place:
                    ends["slope_right"] = [round(c, 3) for c in p_start]
        across = None                   # the normal of the sheet face the flange grows across (edge bends)
        if not by_line and edge_objs:
            across = flange_normal(edge_objs[0])
        if not by_line:
            bd = smc.SheetMetalBends.Add()
            bd.BendObjects = edge_objs
            bd.Length = float(arg.length or 0)
            if arg.place:
                apply_place(bd, arg.place)
        else:
            # s80: Line takes the sketch's own EDGE (the sketch itself: ok and nothing bent, s78), and the
            # line must lie in the plane of the face in Faces (otherwise Update fails)
            es = as_list(cast(self._ref_obj(ctx, arg.sketch or ""), "IFeature7").ModelObjects(o3d_edge))
            if len(es) != 1:
                raise KompasMcpError(Code.VALIDATION, f"sketch: ONE line segment for a bend ({len(es)} found)")
            f = try_cast(self._ref_obj(ctx, arg.face or ""), "IFace")
            if f is None or not f.IsPlanar:
                raise KompasMcpError(Code.VALIDATION, "face: the planar face of the sheet the line lies on")
            e = cast(es[0], "IEdge")
            a, b = e.GetPoint(True)[1:], e.GetPoint(False)[1:]
            n = normal_at(f, 0.5, 0.5)
            fp = f.GetPoint(0.5, 0.5)[1:]
            if abs(_dot(_sub(a, fp), n)) > 1e-4 or abs(_dot(_sub(b, fp), n)) > 1e-4:
                raise KompasMcpError(Code.VALIDATION, "the line is not in the plane of face",
                                     hint="draw the line on that face (sketch_create plane=topo: face) or "
                                          "pick the face it lies on")
            d = _sub(b, a)
            want = line_side(a, d, n, arg.keep_point) if arg.keep_point else 0
            if arg.keep_point and not want:
                raise KompasMcpError(Code.VALIDATION, "keep_point lies on the line: take one on the side that "
                                                      "stays")
            # only the face's own vertices: across a small tab the line splits the whole part too, and the
            # side that moves keeps the rest of the part where it was (ЮЗГУ «Корпус», the jog on a tab)
            before = face_points(f)
            if jog:
                uc = smc.SheetMetalUndercuts.Add()
                u = cast(uc, "ISheetMetalUndercut")
                u.Distance, u.DistanceType = float(arg.length or 0), MEASURE[meas]
                u.WithAddMaterial = bool(arg.add_material)
                bd = cast(uc, "ISheetMetalLineBend")
            else:
                bd = smc.SheetMetalLineBends.Add()
            bd.Line = es[0]
            bd.Faces = [f]
        bd.Angle, bd.Radius, bd.BendCoefficient = ang, r, k
        if arg.reverse:
            bd.Direction = not bd.Direction
        if arg.name:
            bd.Name = arg.name
        if not bd.Update() or not bd.Valid:
            # pass 70 F70-A1: a jog by a line on the seam of two bodies was told about edges it was not given
            hint = ("the line must lie inside ONE planar face of the sheet, not on its edge or on a seam where "
                    "another body joins it" if by_line else "edges: straight edges of the sheet's faces "
                    "(select kind=edge)")
            raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS rejected the {arg.kind}", hint=hint,
                                 details=self._kerr())
        if by_line:
            kept = kept_side(before, _solid_points(part, before), a, d, n)
            if kept is not None and want and kept != want:
                bd.BendLeftSideFixed = not bd.BendLeftSideFixed
                if not bd.Update() or not bd.Valid:
                    raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS rejected the bend with the other side "
                                                            "fixed", details=self._kerr())
                kept = kept_side(before, _solid_points(part, before), a, d, n)
            if kept is None or (want and kept != want):
                # s78: a line bend can answer ok and bend nothing — the vertices tell
                raise KompasMcpError(Code.VERIFY_FAILED, f"the {arg.kind} did not move one side of the sheet",
                                     details={"kept_side": kept, "wanted": want})
            info["kept_side_of_line"] = "keep_point" if want else "KOMPAS's default (give keep_point)"
        # the volume check of _stage catches an edge bend that did nothing; the box is only reported — a
        # flange inside the box already taken leaves it as it was (perf d70299e P3)
        ext1 = _extent(part)
        info.update(box_before_mm=box0, box_mm=_size(ext1), radius_mm=r, k_factor=k, source=src)
        if across is not None:
            out = went_outside(ext0, ext1, across, float(sb[0].Thickness))
            if out:
                # protocol 52 (lessons 13, 14, ЮЗГУ 8.1): the flange went OUT of the box (KOMPAS's side for
                # this edge), ok and no word — only box_mm told it
                info["warning"] = (f"the flange went outside the part's box ({out}): " + (
                    "reverse=true put it there; the other side is "
                    "reverse=false" if arg.reverse else "KOMPAS's default side for this edge; inward is reverse=true"))
        if arg.place:
            info["place"] = read_place(bd)
        if ends:
            info["slope_at_mm"] = ends
        if jog:
            u = cast(bd, "ISheetMetalUndercut")
            info.update(jog_mm=float(u.Distance), add_material=bool(u.WithAddMaterial),
                        measure={v: k for k, v in MEASURE.items()}.get(u.DistanceType))
            if not u.WithAddMaterial:       # lesson 8 re-pass: ok, but the volume is 0.5 off the lesson's
                # protocol 52 (ЮЗГУ): «the lesson's …» read as if every lesson asked for it — a plain fact now
                info["note"] = ("add_material=false (KOMPAS's default): the offset adds no material; "
                                "«Добавить материал» ticked is add_material=true")
        return bd

    def _sm_straighten(self, ctx: dict[str, Any], arg: SimpleNamespace, info: dict[str, Any]) -> Any:
        """Разогнуть / Согнуть (lesson 8): bend zones by their faces, about a fixed planar face. The volume
        stays (within the K-factor's rounding): the box is the quick sign that something moved, the vertices
        the sure one — a tab inside the part's box leaves the box as it was (perf 71ab599 P3)."""
        part = ctx["part"]
        zones = [self._ref_obj(ctx, e) for e in arg.edges or ()]
        f = try_cast(self._ref_obj(ctx, arg.face), "IFace") if arg.face else None
        if not zones or f is None or not f.IsPlanar:
            raise KompasMcpError(Code.VALIDATION, f"{arg.kind} needs edges (topo: the bend zones' faces) and face "
                                                  "(topo: a planar face that stays put)")
        if not self._sheet_bodies(part):
            raise KompasMcpError(Code.VALIDATION, "the part has no sheet body: kind=body first")
        box0 = _box(part)
        pts0 = _points(part)
        o = cast(part, "ISheetMetalContainer").SheetMetalBendedStraightens.Add(_STRAIGHTEN[arg.kind])
        o.BendObjects = zones
        o.FixedFace = f
        if arg.name:
            o.Name = arg.name
        if not o.Update() or not o.Valid:
            # protocol 52 (lesson 14, S-43): both cylinders of one zone (inner and outer) gave error 54
            raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS rejected the {arg.kind}",
                                 hint="edges: ONE face per bend zone (inner or outer cylinder, not both), "
                                      "select kind=face", details=self._kerr())
        box1 = _box(part)
        if box1 == box0 and not moved(pts0, _points(part)):
            raise KompasMcpError(Code.VERIFY_FAILED, f"the {arg.kind} moved nothing (no vertex moved)",
                                 details={"box_mm": box1})
        info.update(box_before_mm=box0, box_mm=box1, zones=len(zones))
        return o

    def _sm_unfold(self, ctx: dict[str, Any], arg: SimpleNamespace, info: dict[str, Any]) -> None:
        # s78: UpdateParam returns False although it works — Unfold read back tells
        up = cast(ctx["part"], "ISheetMetalContainer").SheetMetalBendUnfoldParameters
        box0 = _box(ctx["part"])
        # protocol 52 (lessons 14, ЮЗГУ): unfold=false removes the «Развертка» node itself (ModelObjectType 538,
        # spike 01.12) — counted, it read «1 operation(s) … gone» with nothing lost
        def n_work() -> int:
            return sum(1 for f in self._features(ctx["part"])
                       if cast(f, "IModelObject").ModelObjectType != UNFOLD_NODE)
        n_feats = n_work()
        if arg.unfold and arg.face:
            f = try_cast(self._ref_obj(ctx, arg.face), "IFace")
            if f is None:
                raise KompasMcpError(Code.VALIDATION, "unfold: face must be a planar face (the one that stays put)")
            up.FixedFaces = [f]
        elif arg.unfold:
            # s-p56: after unfold=false KOMPAS reads FixedFaces empty — the face is not kept, it is given each time
            raise KompasMcpError(Code.VALIDATION, "unfold needs face: the planar face that stays put",
                                 changed="no")
        up.Unfold = bool(arg.unfold)
        up.UpdateParam()
        if bool(up.Unfold) != bool(arg.unfold):
            raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS did not switch the unfold", details=self._kerr())
        info.update(unfolded=bool(arg.unfold), box_before_mm=box0)      # box_mm: read after the stage
        lost = n_feats - n_work()
        if lost > 0:
            # protocol 49 (lesson 23): «bend back» (unfold=false) deleted the cuts made after the unfold, ok
            # spike 01.12: they are not deleted — they live in the unfolded state only (back with unfold=true)
            info["warning"] = (f"{lost} operation(s) made on the unfolded part are not in the bent one: they live "
                               "in the unfolded state only (back with unfold=true). To cut on the flat blank and "
                               "keep the cut bent, use kind=straighten, the cuts, then kind=rebend")

    def _sm_on_face(self, ctx: dict[str, Any], arg: SimpleNamespace, what: str) -> Any:
        """s81 (as s80 for the line bend): a cut, a stamping or a louver is built only from a sketch whose
        support IS a face of the sheet — on XY through the bottom face KOMPAS rejects the cut or answers ok
        and changes nothing."""
        if not arg.sketch:
            raise KompasMcpError(Code.VALIDATION, f"{what} needs sketch (drawn on a face of the sheet)")
        sk = self._ref_obj(ctx, arg.sketch)
        if try_cast(cast(sk, "ISketch").Plane, "IFace") is None:
            raise KompasMcpError(Code.VALIDATION, f"{what}: the sketch must lie on a face of the sheet",
                                 hint="sketch_create(plane=topo: face of the sheet); a plane through the face "
                                      "does not do")
        return sk

    def _sm_feature(self, ctx: dict[str, Any], arg: SimpleNamespace, info: dict[str, Any]) -> Any:
        part = ctx["part"]
        smc = cast(part, "ISheetMetalContainer")
        if not self._sheet_bodies(part):
            raise KompasMcpError(Code.VALIDATION, "the part has no sheet body: kind=body first")
        bulge_n, ext_s = None, None
        if arg.kind == "cut":
            o = smc.SheetMetalCuts.Add()
            o.Sketch = self._sm_on_face(ctx, arg, "cut")
            o.Cut = bool(arg.inside)                 # s81: True removes the contour's inside, False its outside
        elif arg.kind == "stamp":
            if not arg.height:
                raise KompasMcpError(Code.VALIDATION, "stamp needs height (mm)")
            sk = self._sm_on_face(ctx, arg, "stamp")
            bulge_n, ext_s = normal_at(cast(cast(sk, "ISketch").Plane, "IFace"), 0.5, 0.5), _extent(part)
            o = smc.SheetMetalPressFormings.Add(_STAMP[bool(arg.open_)])
            o.Sketch = sk
            o.Height = float(arg.height)
            if arg.angle is not None:
                o.Angle = float(arg.angle)
            if arg.radii is not None:                 # SDK: Radius1 edges, Radius2 base, Radius3 bottom
                for i, (flag, r) in enumerate(zip(("RoundEdges", "Round", "RoundBottom"), arg.radii, strict=True)):
                    setattr(o, flag, r > 0)
                    if r > 0:
                        setattr(o, f"Radius{i + 1}", float(r))
            if arg.reverse:
                o.Direction = not o.Direction
            # lesson 30 pass (recipe 2): an open stamping has a fixed face (Side) and a wall side
            # (ThicknessDirection); without them the second stamping on a flange was refused (code 54)
            for val, prop in ((arg.fixed_face, "Side"), (arg.wall_inside, "ThicknessDirection")):
                if val is not None:
                    setattr(o, prop, bool(val))
        elif arg.kind == "louver":
            if not arg.width or not arg.height:
                raise KompasMcpError(Code.VALIDATION, "louver needs width and height (mm)")
            sk = self._sm_on_face(ctx, arg, "louver")
            o = smc.SheetMetalJalousies.Add()
            o.Sketch = sk
            o.Width, o.Height = float(arg.width), float(arg.height)
            if arg.radius is not None:
                # s86: the type library swaps the names — Radius is the flag, Round the value; left alone,
                # KOMPAS rounds the base by its own 5 mm (the receipt says which)
                o.Radius = arg.radius > 0
                if arg.radius > 0:
                    o.Round = float(arg.radius)
            if arg.reverse:
                o.Direction = not o.Direction
        elif arg.kind == "bead":
            if not arg.height or not arg.radius:
                raise KompasMcpError(Code.VALIDATION, "bead needs height and radius (the bead's, mm)")
            sk = self._sm_on_face(ctx, arg, "bead")
            o = smc.SheetMetalShoulders.Add()        # s86: Буртик (circular by height and radius)
            o.Sketch = sk
            o.Height, o.Radius2 = float(arg.height), float(arg.radius)
            if arg.radii is not None:
                o.Round = arg.radii[0] > 0
                if arg.radii[0] > 0:
                    o.Radius1 = float(arg.radii[0])
            if arg.reverse:
                o.Direction = not o.Direction
        else:
            # R3 blocker 46 (lessons 7, 8): ONE operation closes every corner given — the sample's tree has one row
            # «Замыкание углов» for the four, not four (ISheetMetalClosedCorner.AddCornerObject, s171)
            refs = [arg.face] if isinstance(arg.face, str) else list(arg.face or [])
            if not refs or len(set(refs)) != len(refs):
                raise KompasMcpError(Code.VALIDATION, "corner needs face: the end face of a BEND ZONE at the "
                                                      "corner (a quarter ring, not the flange's end), "
                                                      "or a list of them (each once)")
            if arg.gap is None:
                raise KompasMcpError(Code.VALIDATION, "corner needs gap (mm, 0 = closed tight)",
                                     hint="the gap is the designer's: ask the user")
            if arg.closure not in CLOSURE or arg.cornering not in CORNERING:
                raise KompasMcpError(Code.VALIDATION, f"closure: {'|'.join(CLOSURE)}; cornering: "
                                                      f"{'|'.join(CORNERING)}")
            faces_ = [corner_face(self._ref_obj(ctx, r)) for r in refs]
            if any(f is None for f in faces_):
                raise KompasMcpError(Code.VALIDATION, "corner: give the end face of a bend zone at the corner, or "
                                     "an edge of it", hint="select kind=face (a quarter ring) or kind=edge")
            o = smc.SheetMetalClosedCorners.Add()
            for k, f in enumerate(faces_):
                if not o.AddCornerObject(f):
                    raise KompasMcpError(Code.VALIDATION, f"KOMPAS takes no corner at face {k}",
                                         hint="the end face of a bend zone at the corner (a quarter ring)")
            # lesson 7: the sample's corners are «встык», «стык по кромке», gap 1, continued onto the flanges —
            # KOMPAS's own defaults (gap 0, not continued) gave 1 520 mm3 a corner instead of 639
            for k in range(len(faces_)):
                o.SetClosingClosedType(k, CLOSURE[arg.closure])
                o.SetClosingCorneringType(k, CORNERING[arg.cornering])
                o.SetClosingGapValue(k, float(arg.gap))
                o.SetClosingContinue(k, bool(arg.extend))
        if arg.name:
            o.Name = arg.name
        if not o.Update() or not o.Valid:
            hint = ""
            if arg.kind == "corner" and arg.closure == "joint" and arg.cornering == "none":
                # protocol 52 (lesson 13, S-14): closure=joint alone → error 54 with no word; the lesson's
                # «Стык по кромке» is cornering='border'
                hint = "closure='joint' needs a cornering: «Стык по кромке» is cornering='border'"
            raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS rejected the {arg.kind}", hint=hint,
                                 details=self._kerr())
        if arg.kind == "stamp":
            info.update(height_mm=float(o.Height), angle_deg=float(o.Angle), open=bool(arg.open_),
                        radii_mm=[float(o.Radius1) if o.RoundEdges else 0.0, float(o.Radius2) if o.Round else 0.0,
                                  float(o.Radius3) if o.RoundBottom else 0.0])
            info.update(fixed_face=bool(o.Side))
            if arg.open_:
                info.update(wall_inside=bool(o.ThicknessDirection))
            ext_after = _extent(part)
            info["_box"] = _size(ext_after)
            side = grew_along(ext_s, ext_after, bulge_n) if bulge_n is not None else None
            if side:
                # protocol 52 (lesson 14, 8.28): the bulge went down, ok and no word — z min alone told it
                i = "XYZ".index(side[1])
                own = (side[0] == "+") == (bulge_n[i] > 0)
                info["bulge"] = (f"{side} — the sketch face's side (its normal)" if own else
                                 f"{side} — through to the other side of the sheet") + "; reverse=true flips it"
                if not o.Side:
                    # pass 71 (lesson 20 A44 / A65, s292): with fixed_face=false the outline stays and the REST of
                    # the sheet moves by the height - the box grows the other way than the bulge stands on the sheet
                    other = ("-" if side[0] == "+" else "+") + side[1]
                    info["bulge"] = (f"{other} of the sheet: fixed_face=false kept the outline in place and moved "
                                     f"the rest of the sheet {side} by the height (the part's faces moved; "
                                     "fixed_face=true keeps the sheet)")
            elif bulge_n is not None:     # protocol 56 (B34, B38): with reverse the answer had no bulge at all
                info["bulge"] = ("inside the part's box (it did not grow): read the side with inspect_model(bbox) "
                                 "or view_capture")
        if arg.kind == "louver":
            info.update(width_mm=float(o.Width), height_mm=float(o.Height),
                        radius_mm=float(o.Round) if o.Radius else 0.0)
        if arg.kind == "bead":
            info.update(height_mm=float(o.Height), radius_mm=float(o.Radius2), width_mm=float(o.Width1),
                        radii_mm=[float(o.Radius1) if o.Round else 0.0])
        if arg.kind == "corner":
            n = int(o.CornersCount)
            rows = [(float(o.ClosingGapValue(k)), bool(o.ClosingContinue(k)), o.ClosingClosedType(k),
                     o.ClosingCorneringType(k)) for k in range(n)]
            info.update(corners=n, gap_mm=rows[0][0], extend=rows[0][1],
                        closure={v: k for k, v in CLOSURE.items()}.get(rows[0][2]),
                        cornering={v: k for k, v in CORNERING.items()}.get(rows[0][3]))
            want_row = (float(arg.gap), bool(arg.extend), CLOSURE[arg.closure], CORNERING[arg.cornering])
            if n != len(faces_) or any(r[0] != want_row[0] or r[1:] != want_row[1:] for r in rows):
                raise KompasMcpError(Code.VERIFY_FAILED, "the corners did not read back as written",
                                     details={"corners": n, "asked": len(faces_), "read": rows,
                                              "wanted": want_row})
        info["box_mm"] = info.pop("_box", None) or _box(part)
        return o
