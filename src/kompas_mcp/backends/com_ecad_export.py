"""IDF back to ECAD (plan 10-И П4, lesson Э6): a board unit made by asm_add_component(IDF) — after the board contour
was edited in KOMPAS and components were moved or placed — written as an IDF 3.0 board file (.emn). s269: the board
part's sketch is read through ISketch.BeginEdit / EndEdit on a hidden read-only open, the part and its file stay
unchanged; s257: the placement matrix read back gives the IDF place. The library (.emp): the source library's
entries of the placed packages."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

from ..ecad.idf import Board, Hole, Placement, parse_board
from ..ecad.idf_back import Edge, LoopError, arc_edge, local, outline_points, placement, tilted
from ..ecad.idf_lib import parse_library, write_library_subset
from ..ecad.idf_write import write_board
from ..ecad.outline import loops
from ..errors import Code, KompasMcpError
from .com_base import cast, clean, dtBoth, dtReverse

ksCSAxial, ksCSConstruction = 3, 6       # sketch line styles that are not the contour
HOLE_TOL_MM = 1e-3


class EcadExportOps:
    """Mixin for ComBackend: export(formats=["idf"]) of a board unit."""

    def _idf_board_part(self, top: Any) -> tuple[Any, list[Any]]:
        """The board part — a part with no designator from a «<board>_ecad[_k]» folder — and the other instances."""
        parts = top.Parts
        board, rest = None, []
        for i in range(int(parts.Count)):
            p7 = cast(parts.Item(i), "IPart7")
            f = clean(p7.FileName)
            if board is None and not clean(p7.Marking) and re.search(r"_ecad(_\d+)?$", os.path.basename(
                    os.path.dirname(f)), re.I) and self._ecad_source(p7) is not None:
                board = p7
            else:
                rest.append(p7)
        if board is None:
            raise KompasMcpError(Code.NOT_FOUND, "no board part of a board unit in this assembly",
                                 hint="IDF is written from a board unit made by asm_add_component(an IDF board file)")
        return board, rest

    def _idf_board_shape(self, path: str) -> tuple[list[Edge], list[tuple[float, float, float]], float, list[str]]:
        """Edges, circles and thickness of the board part's first extrusion sketch; notes of what is not read."""
        m = self._open_by_path(path)
        opened = None
        if m is None:
            opened = self.app().Documents.Open(path, False, True)
            if opened is None:
                raise KompasMcpError(Code.NOT_FOUND, f"could not open the board part {os.path.basename(path)}")
            m = opened
        notes: list[str] = []
        try:
            if opened is None:          # the user's own window: never step into a sketch they are editing
                self._guard_user_busy(m)
            if opened is None and bool(cast(m, "IKompasDocument").Changed):
                notes.append("the board part is open with unsaved changes: the IDF has them, its saved file has "
                             "not — save it")
            mc = cast(cast(m, "IKompasDocument3D").TopPart, "IModelContainer")
            exs = mc.Extrusions
            if int(exs.Count) == 0:
                raise KompasMcpError(Code.NOT_FOUND, "the board part has no extrusion: no outline to read")
            if int(exs.Count) > 1 or int(mc.Sketchs.Count) > 1:
                notes.append(f"the board part has {int(exs.Count)} extrusions and {int(mc.Sketchs.Count)} sketches: "
                             "only the first extrusion's sketch is the board (cut-outs and holes made otherwise are "
                             "not in the file — draw them in that sketch)")
            ex = cast(exs.Extrusion(0), "IExtrusion")
            side = ex.GetSideParameters(ex.Direction != dtReverse)
            thick = float(side[2]) + (float(ex.GetSideParameters(False)[2]) if ex.Direction == dtBoth else 0.0)
            sk = cast(ex.Sketch, "ISketch")
            edges: list[Edge] = []
            circles: list[tuple[float, float, float]] = []
            frag = sk.BeginEdit()
            try:
                dc = cast(cast(frag, "IKompasDocument2D").ViewsAndLayersManager.Views.ViewByNumber(0),
                          "IDrawingContainer")
                ls, ac, cc = dc.LineSegments, dc.Arcs, dc.Circles
                for i in range(int(ls.Count)):
                    o = cast(ls.LineSegment(i), "ILineSegment")
                    if int(o.Style) not in (ksCSAxial, ksCSConstruction):
                        edges.append(Edge(o.X1, o.Y1, o.X2, o.Y2))
                for i in range(int(ac.Count)):
                    o = cast(ac.Arc(i), "IArc")
                    if int(o.Style) not in (ksCSAxial, ksCSConstruction):
                        edges.append(arc_edge(o.Xc, o.Yc, o.Radius, o.Angle1, o.Angle2, bool(o.Direction)))
                for i in range(int(cc.Count)):
                    o = cast(cc.Circle(i), "ICircle")
                    if int(o.Style) not in (ksCSAxial, ksCSConstruction):
                        circles.append((float(o.Xc), float(o.Yc), float(o.Radius)))
            finally:
                sk.EndEdit()
            return edges, circles, thick, notes
        finally:
            if opened is not None:
                opened.Close(0)

    def _idf_export(self, d: Any, out: Path) -> dict[str, Any]:
        top = cast(d, "IKompasDocument3D").TopPart
        b7, rest = self._idf_board_part(top)
        src_path = self._ecad_source(b7)
        src: Board | None = parse_board(src_path) if src_path else None
        from .com_ecad import find_library
        lib_path = find_library(src_path) if src_path else None
        try:
            lib = parse_library(lib_path) if lib_path else {}
        except (OSError, ValueError):
            lib = {}
        lib_parts: dict[str, set[str]] = {}            # perf 4e4d751 P3: package -> its part numbers, once
        for pk, pt in lib:
            lib_parts.setdefault(pk, set()).add(pt)
        edges, circles, thick, notes = self._idf_board_shape(clean(b7.FileName))
        # a circle is a drilled hole unless the source IDF had it as a cut-out loop of the outline
        src_cut = [lp[0][1:3] for k, lp in loops(src.outline).items()
                   if k and len(lp) == 2 and abs(abs(lp[1][3]) - 360) < 1e-9] if src else []
        cut_circles, hole_circles = [], []
        for c in circles:
            near = any(abs(c[0] - x) < HOLE_TOL_MM and abs(c[1] - y) < HOLE_TOL_MM for x, y in src_cut)
            (cut_circles if near else hole_circles).append(c)
        try:
            outline = outline_points(edges, cut_circles)
        except LoopError as e:
            raise KompasMcpError(Code.VALIDATION, f"{e}", hint="close the contour in the board part's sketch") from e
        src_holes = list(src.holes) if src else []
        holes, plating_assumed = [], 0
        for xc, yc, r in hole_circles:
            h = next((h for h in src_holes if abs(h.x_mm - xc) < HOLE_TOL_MM and abs(h.y_mm - yc) < HOLE_TOL_MM
                      and abs(h.dia_mm - 2 * r) < HOLE_TOL_MM), None)
            if h is None:
                plating_assumed += 1
            # pass 67 F67-A1: a source hole keeps its owner part and kind (K7 PIN ECAD, BOARD MTG): written as
            # BOARD OTHER UNOWNED, ECAD took the pins for loose board holes
            holes.append(Hole(2 * r, xc, yc, h.plating, h.assoc, h.kind, h.owner) if h
                         else Hole(2 * r, xc, yc, "NPTH"))
        bm = list(cast(b7.Placement, "IPlacement3D").GetMatrix3D())
        src_parts = {p.refdes: p for p in (src.placements if src else [])}
        fp = self._footprint(cast(self.app(), "IPropertyMng"), cast(d, "IKompasDocument"), create=False)
        places: list[Placement] = []
        no_footprint, others, tilt, part_assumed, moved = [], 0, [], [], []
        for p7 in rest:
            ref = clean(p7.Marking)
            pkg = str(cast(p7, "IPropertyKeeper").GetPropertyValue(fp, None, True, True)[1] or "") if fp else ""
            if not ref:
                others += 1
                continue
            if not pkg:
                no_footprint.append(ref)
                continue
            m = local(list(cast(p7.Placement, "IPlacement3D").GetMatrix3D()), bm)
            if tilted(m):
                tilt.append(ref)
                continue
            x, y, z, rot, side = placement(m, thick)
            sp = src_parts.get(ref)
            if sp is not None and sp.package == pkg:
                part = sp.part
                if (abs(sp.x_mm - x) > HOLE_TOL_MM or abs(sp.y_mm - y) > HOLE_TOL_MM or sp.side != side
                        or abs((sp.rot_deg - rot + 180) % 360 - 180) > 1e-3):
                    moved.append(ref)
            else:
                # pass 69 F69-A3: the part number of a package the source library holds once (EDR101A0500 TRR1A)
                parts = sorted(lib_parts.get(pkg, ()))
                part = parts[0] if len(parts) == 1 else pkg
                if len(parts) != 1:
                    part_assumed.append(ref)
            places.append(Placement(pkg, part, ref, round(x, 6), round(y, 6), round(z, 6), round(rot, 6), side))
        units = src.units if src else "MM"
        name = (src.name if src else "") or clean(b7.Name) or "board"
        write_board(Board(name, units, thick, outline, holes, places, [], src.outline_owner if src else "UNOWNED"),
                    out, units=units)
        lib_written: list[tuple[str, str]] = []
        if lib_path:            # pass 69: the packages of the board next to it, for ECAD and for reading it back
            try:
                lib_written = write_library_subset(lib_path, {(p.package, p.part) for p in places},
                                                   out.with_suffix(".emp"))
            except (OSError, ValueError):
                lib_written = []
        res: dict[str, Any] = {
            "idf": {"board": name, "units": units, "thickness_mm": round(thick, 6),
                    "outline_loops": len({q[0] for q in outline}), "holes": len(holes), "components": len(places),
                    "moved_since_source": sorted(moved),
                    "library": str(out.with_suffix(".emp")) if lib_written else None,
                    "library_note": (f"{len(lib_written)} package(s) of the source library copied as they are"
                                     if lib_written else "no IDF library written: the source library is not next "
                                     "to the source board, ECAD keeps its own packages")}}
        r = res["idf"]
        if src is None:
            r["source_note"] = "the source IDF is not in the board's folder: plating NPTH, part = package"
        if plating_assumed:
            r["assumed"] = [f"ПРИНЯТО ИИ: {plating_assumed} отверстий не из исходного IDF — NPTH, подтвердить"]
        if part_assumed:
            r.setdefault("assumed", []).append(
                "ПРИНЯТО ИИ: номер детали = корпус (FOOTPRINT) у компонентов не из исходного IDF — "
                f"{', '.join(sorted(part_assumed))}, подтвердить")
        if no_footprint:
            r["without_footprint"] = sorted(no_footprint)
            r["without_footprint_note"] = "a designator but no FOOTPRINT: not written; set FOOTPRINT on them"
        if tilt:
            r["tilted"] = sorted(tilt)
            r["tilted_note"] = "the Z axis is not across the board: IDF cannot say such a place, not written"
        if others:
            r["other_instances"] = others
        if notes:
            r["notes"] = notes
        if fp is None and rest:
            r["footprint_note"] = "the assembly has no FOOTPRINT property: no component written"
        return res
