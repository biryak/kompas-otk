"""Harnesses (plan 10-И П8): connection points of a part and of the components of an assembly (s259, s274); a wire
as its own body swept along a spline from point to point (s275)."""

from __future__ import annotations

import math
import os
from typing import Any

from ..ecad.harness import (
    CONN_COLUMNS,
    END_TOL_MM,
    address,
    conn_rows,
    corner_cuts,
    from_assembly,
    nearest,
    polyline_segments,
    route_points,
    to_assembly,
)
from ..ecad.te4 import HEADER_MM, LINE_MM, paginate
from ..errors import Code, KompasMcpError
from .com_base import (
    as_list,
    cast,
    clean,
    ksDocumentAssembly,
    ksDocumentPart,
    o3d_bossEvolution,
    o3d_edge,
    sheet_frame,
    try_cast,
)

POINTS_MAX = 500
ORTHOGONAL = 2          # ksEvolutionShiftSketchTypeEnum: the section stays normal to the path (s259)
FLAT_VIEW = "Развёртка жгута"   # the view of spec_create(form="harness_flat"): doc_review knows the sheet by it
NEW_BODY = 1            # IEvolution.OperationResult: a wire is its own body, two from one pin stay two (s275)


def _r(p: Any) -> list[float]:
    return [round(float(v), 3) for v in p]


SPLINE_RUN_OFF = 0.05     # a wire's spline longer than the straight route by more: a warning (pass 67 F-C12)
FLAT_TT = ["Размеры ветвей — по наибольшей длине проводов ветви, округлены до целых мм в большую сторону.",
           "Длины проводов — по таблице присоединений."]
FLAT_TT_MM = 40.0          # the band over the title block for FLAT_TT (s278: from 15 mm over it, 7.4 mm a line)


class HarnessOps:
    """Mixin for ComBackend: the «harness» section of inspect_model, part_sweep_loft(kind=wire)."""

    @staticmethod
    def _conj_points(obj: Any) -> list[tuple[str, tuple[float, float, float]]]:
        cc = cast(obj, "IAuxiliaryGeomContainer").ConjunctivePoints
        out = []
        for i in range(int(cc.Count)):
            c = cast(cc.Item(i), "IConjunctivePoint")
            out.append((clean(c.Name), (float(c.X), float(c.Y), float(c.Z))))
        return out

    def _scan(self, top: Any, wires: bool = False, file: str | None = None, route: bool = False) -> dict[str, Any]:
        """ONE walk of the assembly (perf fc7fd8b / 70a7636 P3): the connection points with their addresses, the
        components without a designator, the wires' raw ends (wires=True) and the placements of the component whose
        file is `file`. A part's points and wires are in its own frame (s274), so they are read once per FILE and only
        an instance of a file that has some (or a subassembly) reads its placement (perf 959492b P3: G18, 205
        components, no points: 8.5 s when every instance was read)."""
        rows: list[dict[str, Any]] = []
        no_designator: list[str] = []
        raw: list[dict[str, Any]] = []
        chains: list[list[Any]] = []
        per_file: dict[str, tuple[list[Any], list[dict[str, Any]]]] = {}
        stack: list[tuple[Any, list[Any]]] = [(top, [])]
        while stack:
            parent, chain = stack.pop()
            parts = parent.Parts
            for i in range(int(parts.Count)):
                p7 = parts.Part(i)          # IPart7 already, as asm_components (Item + cast cost a QueryInterface)
                fn = clean(p7.FileName)
                detail = bool(p7.Detail)
                local = fn.startswith(">")         # a local copy is its own file; a wire is built only in a saved
                if fn not in per_file or local:    # harness part (harness_wire), so a local copy has none
                    per_file[fn] = (self._conj_points(p7), self._wire_ends(p7, route) if wires and detail
                                    and not local else [])
                pts, wr = per_file[fn]
                target = file is not None and os.path.normcase(os.path.abspath(fn or "!")) == file
                if not (pts or wr or target or not detail):
                    continue
                ch = [list(cast(p7.Placement, "IPlacement3D").GetMatrix3D()), *chain]
                if pts:
                    mark = clean(p7.Marking)
                    for n, p in pts:
                        a = address(mark, n)
                        if a is None:
                            no_designator.append(clean(p7.Name) or fn)
                        rows.append({"address": a or f"?:{n}", "component": clean(p7.Name),
                                     "xyz": _r(to_assembly(p, ch))})
                for w in wr:
                    raw.append({**w, "a": to_assembly(w["a"], ch), "b": to_assembly(w["b"], ch),
                                "harness": clean(p7.Name),
                                **({"points": [to_assembly(q, ch) for q in w["points"]]} if "points" in w else {})})
                if target:
                    chains.append(ch)
                if not detail:
                    stack.append((p7, ch))
        return {"rows": rows, "no_designator": no_designator, "raw": raw, "chains": chains}

    @staticmethod
    def _wire_ends(p7: Any, route: bool = False) -> list[dict[str, Any]]:
        """The wires of one part (part_sweep_loft kind=wire: a new body swept along one 3D spline): designation,
        the route's ends in the part's frame, the length along it (s275); route=True also every vertex and the
        length along the spline between each two (s276: the spline's edge, IMathCurve3D.GetMetricLength between the
        vertices' NearPointProjection params)."""
        out: list[dict[str, Any]] = []
        evs = cast(p7, "IModelContainer").Evolutions
        for k in range(int(evs.Count)):
            ev = cast(evs.Item(k), "IEvolution")
            if int(ev.OperationResult) != NEW_BODY:
                continue
            edges = as_list(ev.Edges)
            sp = try_cast(edges[0], "ISpline3D") if len(edges) == 1 else None
            pl = try_cast(edges[0], "IPolyLine") if len(edges) == 1 and sp is None else None
            if sp is None and pl is None:
                continue
            ok, xyz, radii = (sp or pl).GetVertexCoordinatesArray()
            if not ok or len(xyz) < 6:
                continue
            row = {"name": clean(ev.Name), "a": tuple(xyz[:3]), "b": tuple(xyz[-3:]),
                   "length_mm": round(float(ev.GetPathLength(1)), 2)}
            if route and pl is not None:      # s277: a route with rounded corners — lines and arcs, computed
                pts = [tuple(float(v) for v in xyz[i:i + 3]) for i in range(0, len(xyz) - 2, 3)]
                try:
                    row["points"], row["segments"] = pts, polyline_segments(pts, [float(r) for r in radii or ()])
                except (ValueError, IndexError):
                    row["points"], row["segments"] = pts, []
            elif route:
                row["points"], row["segments"] = HarnessOps._route_of(sp, xyz)
            out.append(row)
        return out

    @staticmethod
    def _route_of(sp: Any, xyz: Any) -> tuple[list[tuple[float, ...]], list[float]]:
        pts = [tuple(float(v) for v in xyz[i:i + 3]) for i in range(0, len(xyz) - 2, 3)]
        edges = as_list(cast(sp, "IFeature7").ModelObjects(o3d_edge))
        if len(edges) != 1:
            return pts, []
        mc = cast(cast(edges[0], "IEdge").MathCurve, "IMathCurve3D")
        ts = []
        for p in pts:
            ok, t = mc.NearPointProjection(p[0], p[1], p[2], 0.0, False)[:2]
            q = mc.GetPoint(float(t))
            if not ok or math.dist(p, [float(v) for v in q[1:4]]) > END_TOL_MM:
                return pts, []                      # the curve is not in the part's frame here: not read
            ts.append(float(t))
        return pts, [float(mc.GetMetricLength(ts[i], ts[i + 1])) for i in range(len(ts) - 1)]

    @staticmethod
    def _wires_of(scan: dict[str, Any]) -> list[dict[str, Any]]:
        where = {r["address"]: tuple(r["xyz"]) for r in scan["rows"]}
        return [{"name": w["name"], "from": nearest(w["a"], where), "to": nearest(w["b"], where),
                 "length_mm": w["length_mm"], "harness": w["harness"]} for w in scan["raw"]]

    def harness_read(self, d3: Any, part: Any) -> dict[str, Any]:
        """A part: its connection points. An assembly: the points of every component down the tree, in the
        assembly's frame, each with its address «designator:point»."""
        if cast(d3, "IKompasDocument").DocumentType != ksDocumentAssembly:
            pts = self._conj_points(part)
            return {"points": [{"name": n, "xyz": _r(p)} for n, p in pts[:POINTS_MAX]], "count": len(pts),
                    "note": "connection points of this part (aux_plane kind=connection); in an assembly the address "
                            "is «<component designator>:<name>»"}
        scan = self._scan(part, wires=True)
        rows, no_designator = scan["rows"], scan["no_designator"]
        seen: dict[str, int] = {}
        for r in rows:
            seen[r["address"]] = seen.get(r["address"], 0) + 1
        out: dict[str, Any] = {"points": rows[:POINTS_MAX], "count": len(rows),
                               "note": "connection points of the components in this assembly's frame; address = the "
                                       "component's designator (Обозначение) and the point's name"}
        if len(rows) > POINTS_MAX:
            out["truncated"] = f"first {POINTS_MAX} of {len(rows)}"
        dup = sorted(a for a, k in seen.items() if k > 1)
        if dup:
            out["duplicate_addresses"] = dup
        if no_designator:
            out["no_designator"] = sorted(set(no_designator))
        wires = self._wires_of(scan)
        if wires:
            out["wires"] = wires
        return out

    def harness_table_create(self, path: str, assembly: str) -> dict[str, Any]:
        """Таблица присоединений (ГОСТ 2.414-75 п. 16) of the wires of an assembly as drawing tables on A4 sheets —
        the following sheets of the harness drawing (п. 14), the way of the ПЭ3 and ТЭ4."""
        self._guard_modal()
        self._refuse_open_target(path)           # before the sheets are built, not at their save
        a, _ = self._resolve(assembly)
        if cast(a, "IKompasDocument").DocumentType != ksDocumentAssembly:
            raise KompasMcpError(Code.VALIDATION, "the table of a harness is made from its assembly (.a3d) with the "
                                 "connectors and the wires")
        top = cast(a, "IKompasDocument3D").TopPart
        scan = self._scan(top, wires=True)
        rows = scan["rows"]
        wires = self._wires_of(scan)
        if not wires:
            raise KompasMcpError(Code.NOT_FOUND, "the assembly has no wire", hint="part_sweep_loft(kind='wire') in "
                                 "the harness part")
        lines = conn_rows(wires)
        h = self.doc_create("drawing", {"format": "A4"})["document"]["doc"]
        d, _ = self._resolve(h)
        kd = cast(d, "IKompasDocument")
        try:
            pages, sheet_objs = self._a4_sheets(kd, lambda first, nxt: paginate(lines, first, nxt), HEADER_MM,
                                                LINE_MM)
            tabs = cast(self._views(d).ViewByNumber(0), "ISymbols2DContainer").DrawingTables
            for k, (page, sh) in enumerate(zip(pages, sheet_objs, strict=True)):
                sx, sy, _ = sheet_frame(sh)
                self._pe3_table(tabs, [tuple(t for t, _ in CONN_COLUMNS)], HEADER_MM, sx, sy,
                                f"header of sheet {k + 1}", columns=CONN_COLUMNS)
                self._pe3_table(tabs, list(page), LINE_MM, sx, sy - HEADER_MM, f"table of sheet {k + 1}",
                                left=(2, 4), columns=CONN_COLUMNS)
            stamp = self._harness_stamp(h, a, len(pages))
            h = self.doc_save(h, path)["document"]["doc"]
        except BaseException:
            try:
                kd.Close(0)
            except Exception:  # noqa: BLE001  (the error above is what matters)
                pass
            raise
        res: dict[str, Any] = {
            "backend": "com", "doc": h, "path": path,
            "form": "таблица присоединений, ГОСТ 2.414-75 п. 16 (размеры граф стандарт не устанавливает — ширины "
                    "сервера), на листах A4 — последующие листы чертежа жгута (п. 14)",
            "sheets": len(pages), "wires": len(lines), "stamp": stamp,
            "source": os.path.basename(clean(cast(a, "IKompasDocument").PathName)),
            "note": "Длина — по трассе от вывода до вывода, мм, без припуска на разделку (его даёт пользователь); "
                    "«Поз.» — позиция материала провода по спецификации жгута: со слов пользователя (spec_edit "
                    "после спецификации)"}
        off = [w["name"] for w in wires if not w["from"] or not w["to"]]
        if off:
            res["ends_off_points"] = off
        seen: dict[str, int] = {}
        for r in rows:
            seen[r["address"]] = seen.get(r["address"], 0) + 1
        dup = sorted(a for a, k in seen.items() if k > 1 or a.startswith("?:"))
        if dup:
            res["ambiguous_addresses"] = dup
        return res

    def _harness_stamp(self, h: str, a: Any, sheets: int) -> dict[str, str]:
        """Pass 67 F-C1 / F-C4: the harness's designation and name (the assembly's) in the title block of each sheet
        of its table / развёртка — the sheets of the harness drawing; the document code is the user's."""
        top = cast(cast(a, "IKompasDocument3D").TopPart, "IPart7")
        cells = {k: v for k, v in (("designation", clean(top.Marking).strip()), ("name", clean(top.Name).strip()))
                 if v}
        if not cells:
            return {}
        for k in range(sheets if "designation" in cells else 1):
            try:
                self.drw_set_stamp(h, cells if k == 0 else {"designation": cells.get("designation", "")}, sheet=k)
            except KompasMcpError:
                if k == 0:
                    raise
        return cells

    def harness_flat_create(self, path: str, assembly: str, fmt: str = "A3") -> dict[str, Any]:
        """Развёртка жгута (Э12, s276) on a drawing sheet: the branches between the connectors and the wires' shared
        route points laid flat at their lengths along the routes, in a view of the ГОСТ 2.302 scale that fits the
        field above the title block; each branch dimensioned (aligned), each connector named at its end."""
        from ..ecad.harness_flat import label, layout, topology
        self._guard_modal()
        self._refuse_open_target(path)           # before the sheets are built, not at their save
        a, _ = self._resolve(assembly)
        if cast(a, "IKompasDocument").DocumentType != ksDocumentAssembly:
            raise KompasMcpError(Code.VALIDATION, "the развёртка of a harness is made from its assembly (.a3d) with "
                                 "the connectors and the wires")
        scan = self._scan(cast(a, "IKompasDocument3D").TopPart, wires=True, route=True)
        where = {r["address"]: tuple(r["xyz"]) for r in scan["rows"]}
        ws = [{"name": w["name"], "points": w["points"], "segments": w["segments"], "length_mm": w["length_mm"],
               "ends": (nearest(w["a"], where), nearest(w["b"], where))} for w in scan["raw"]]
        if not ws:
            raise KompasMcpError(Code.NOT_FOUND, "the assembly has no wire", hint="part_sweep_loft(kind='wire') in "
                                 "the harness part")
        unread = [w["name"] for w in ws if not w["segments"]]
        if unread:
            raise KompasMcpError(Code.KOMPAS_ERROR, f"the routes of wires {unread} could not be read from their "
                                 "splines")
        try:
            topo = topology(ws)
        except ValueError as e:
            raise KompasMcpError(Code.VALIDATION, str(e)) from None
        flat = layout(topo)
        xs = [p[0] for p in flat.xy.values()]
        ys = [p[1] for p in flat.xy.values()]
        h = self.doc_create("drawing", {"format": fmt})["document"]["doc"]
        d, _ = self._resolve(h)
        kd = cast(d, "IKompasDocument")
        try:
            ls = kd.LayoutSheets.Item(0)
            pl = ls.GetPlaceInsideFrames()
            x0, ytop, x1, ybot = (float(v) for v in pl[1:5])
            ybot += 55.0 + 5.0 + FLAT_TT_MM       # above the title block (form 1, 185 × 55) and its TT
            margin = 20.0                         # dimensions and the connectors' names
            room_w, room_h = x1 - x0 - 2 * margin, ytop - ybot - 2 * margin
            span_w, span_h = max(xs) - min(xs), max(ys) - min(ys)
            fits = [s for s in sorted((s for s in self.STD_SCALES if s <= 1), reverse=True)
                    if span_w * s <= room_w and span_h * s <= room_h]
            if not fits:
                raise KompasMcpError(Code.VALIDATION, f"the развёртка ({span_w:.0f} × {span_h:.0f} mm) does not fit "
                                     f"{fmt} at 1:1000", hint="fmt: a larger sheet")
            s = fits[0]
            cx, cy = (x0 + x1) / 2, (ytop + ybot) / 2
            vx, vy = cx - (min(xs) + max(xs)) / 2 * s, cy - (min(ys) + max(ys)) / 2 * s
            view = self.drw_blank_view(h, x=vx, y=vy, scale=s, name=FLAT_VIEW)["view"]

            def at(k: int) -> tuple[float, float]:
                return vx + flat.xy[k][0] * s, vy + flat.xy[k][1] * s
            objs: list[dict[str, Any]] = []
            for br in topo.branches:
                (ax, ay), (bx, by) = at(br.a), at(br.b)
                objs.append({"type": "line", "x1": ax, "y1": ay, "x2": bx, "y2": by})
                ln = math.hypot(bx - ax, by - ay) or 1.0
                nx, ny = -(by - ay) / ln, (bx - ax) / ln
                if ny < 0 or (ny == 0 and nx < 0):
                    nx, ny = -nx, -ny             # the dimension above / left of its branch
                objs.append({"type": "dim_linear", "x1": ax, "y1": ay, "x2": bx, "y2": by,
                             "x3": (ax + bx) / 2 + 8 * nx, "y3": (ay + by) / 2 + 8 * ny})
            adj: dict[int, list[int]] = {}
            for br in topo.branches:
                adj.setdefault(br.a, []).append(br.b)
                adj.setdefault(br.b, []).append(br.a)
            for k, name in enumerate(topo.nodes):
                if not name or k not in adj:
                    continue
                (px, py), (qx, qy) = at(k), at(adj[k][0])
                ln = math.hypot(px - qx, py - qy) or 1.0
                ux, uy = (px - qx) / ln, (py - qy) / ln       # outwards along the end's branch
                wide = 2.5 * len(name)                         # 3.5 mm letters, about 0.7 h each
                tx = px + 3 * ux + (0.0 if ux > 0.3 else -wide if ux < -0.3 else -wide / 2)
                ty = py + 3 * uy + (0.5 if uy > 0.3 else -4.0 if uy < -0.3 else -1.75)
                objs.append({"type": "text", "x": tx, "y": ty, "text": name, "height": 3.5})
            self.drw_draw(h, view, objs)
            self.drw_tech_requirements(h, FLAT_TT, numbered=True)    # pass 68 F68-C4: the rule on the sheet
            stamp = self._harness_stamp(h, a, 1)
            h = self.doc_save(h, path)["document"]["doc"]
        except BaseException:
            try:
                kd.Close(0)
            except Exception:  # noqa: BLE001  (the error above is what matters)
                pass
            raise
        res: dict[str, Any] = {
            "backend": "com", "doc": h, "path": path, "view": view,
            "scale": f"1:{round(1 / s, 2):g}" if s < 1 else "1:1",
            "branches": [{"between": label(topo, b), "length_mm": b.drawn, "wires": sorted(b.wires)}
                         for b in topo.branches],
            "wires": [{"name": w["name"], "length_mm": math.ceil(float(w["length_mm"]) - 1e-6),
                       "along_flat_mm": topo.wire_mm(w["name"])} for w in ws],
            "stamp": stamp,
            "source": os.path.basename(clean(cast(a, "IKompasDocument").PathName)),
            "note": "развёртка: ветви между разъёмами и общими точками трасс проводов, длина ветви — по трассе "
                    "(наибольшая из её проводов), целые мм с округлением вверх, без припусков; ствол — самый "
                    "длинный путь, ветви под 45° / 90°; wires: length_mm — как в таблице присоединений (по трассе "
                    "провода), along_flat_mm — сумма его ветвей на развёртке (ветвь — по самому длинному проводу, "
                    "вверх до мм), поэтому не меньше"}
        if flat.overlaps:
            res["overlaps"] = [f"{x} × {y}" for x, y in flat.overlaps]
        free = [w["name"] for w in ws if not all(w["ends"])]
        if free:
            res["ends_off_points"] = free
        return res

    def harness_wire(self, doc: str, wire: dict[str, Any], name: str = "") -> dict[str, Any]:
        """A wire in the harness part `doc` (a component of wire['assembly']): a 3D spline through the route —
        connection points «XS1:1» and [x, y, z] of the assembly — and a circle of wire['diameter'] swept along it
        normal to it as a new body. The length is the path's (IEvolution.GetPathLength, s275)."""
        bad = sorted(set(wire) - {"route", "diameter", "assembly", "bend_radius"})
        if bad:
            raise KompasMcpError(Code.VALIDATION, f"wire: unknown {bad}; route, diameter, assembly, bend_radius")
        try:
            dia = float(wire.get("diameter") or 0)
        except (TypeError, ValueError):
            dia = 0.0
        if not 0.05 <= dia <= 100:
            raise KompasMcpError(Code.VALIDATION, "wire.diameter: the outer diameter of the wire, mm (from its "
                                 "standard or the user)")
        if not (name or "").strip():
            raise KompasMcpError(Code.VALIDATION, "name: the wire's designation («1», «12») — the Проводник graph")
        d, _ = self._resolve(doc)
        if cast(d, "IKompasDocument").DocumentType != ksDocumentPart:
            raise KompasMcpError(Code.VALIDATION, "a wire is built in the harness PART (.m3d), a component of the "
                                 "assembly with the connectors")
        here = os.path.normcase(os.path.abspath(clean(cast(d, "IKompasDocument").PathName) or "?"))
        ad, _ = self._resolve(str(wire.get("assembly") or ""))
        if cast(ad, "IKompasDocument").DocumentType != ksDocumentAssembly:
            raise KompasMcpError(Code.VALIDATION, "wire.assembly: the assembly (.a3d) with the connectors and this "
                                 "part")
        top = cast(ad, "IKompasDocument3D").TopPart
        scan = self._scan(top, file=here)
        chains, rows = scan["chains"], scan["rows"]
        if len(chains) != 1:
            raise KompasMcpError(Code.VALIDATION, f"this part is {len(chains)} times a component of the assembly: "
                                 "a harness part is in it once", hint="save the part, asm_add_component(assembly, "
                                 "<its path>) — the route is in the assembly's frame")
        where = {r["address"]: tuple(r["xyz"]) for r in rows}
        seen: dict[str, int] = {}
        for rr in rows:
            seen[rr["address"]] = seen.get(rr["address"], 0) + 1
        mc0 = cast(cast(d, "IKompasDocument3D").TopPart, "IModelContainer").Evolutions
        if any(clean(cast(mc0.Item(i), "IModelObject").Name) == name.strip() for i in range(int(mc0.Count))):
            raise KompasMcpError(Code.VALIDATION, f"the harness has a wire {name.strip()!r} already")
        try:
            pts = route_points(list(wire.get("route") or []), where, [a for a, k in seen.items() if k > 1])
        except ValueError as e:
            raise KompasMcpError(Code.VALIDATION, str(e)) from None
        local = [list(from_assembly(p, chains[0])) for p in pts]
        r = dia / 2
        bend = wire.get("bend_radius")
        if bend is not None:          # s277 (pass 67 F-C12): straight runs with rounded corners, not a spline
            try:
                bend = float(bend)
            except (TypeError, ValueError):
                bend = 0.0
            if not r < bend <= 1000:
                raise KompasMcpError(Code.VALIDATION, f"wire.bend_radius: the least bend radius of the wire, mm, "
                                     f"over its radius {r:g} (from its standard or the user)")
            try:
                cuts = corner_cuts(local, bend)
            except ValueError as e:
                raise KompasMcpError(Code.VALIDATION, f"wire.route: {e}") from None
        nm = name.strip()

        def body(ctx: dict[str, Any]) -> dict[str, Any]:
            ctx["doc"] = doc
            res = ctx["results"]
            if bend is None:
                spl = self._op_aux(ctx, kind="spline", points=local, name=f"{nm}: трасса")
            else:
                ag = cast(ctx["part"], "IAuxiliaryGeomContainer")
                spl = cast(ag.PolyLines.Add(), "IPolyLine")
                for k, q in enumerate(local):
                    # pass 68 F68-C1: KOMPAS refuses a round on a vertex where the route goes straight on (error
                    # 44) — a shared point on a straight trunk: no corner there, no round
                    rk = bend if 0 < k < len(local) - 1 and cuts[k][0] > 1e-3 else 0.0
                    cast(spl.AddVertex(k), "ICurveVertexParam").SetParamVertex(*(float(c) for c in q), rk)
                cast(spl, "IModelObject").Name = f"{nm}: трасса"
                if not spl.Update():
                    raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS rejected the wire's route", details=self._kerr())
            res.append(spl)
            pl = self._op_aux(ctx, kind="perpendicular", line=f"${len(res) - 1}", at=local[0], name=f"{nm}: начало")
            res.append(pl)
            x, y, z = local[0]
            sk = self._op_sketch_model(ctx, f"${len(res) - 1}", [{"type": "circle", "xc": x, "yc": y, "zc": z,
                                                                   "r": r}], f"{nm}: сечение", None, None, False,
                                       None, False)
            res.append(sk)
            mc = cast(ctx["part"], "IModelContainer")
            ev = cast(mc.Evolutions.Add(o3d_bossEvolution), "IEvolution")
            ev.Sketch = sk
            ev.Edges = [spl]
            ev.SketchShiftType = ORTHOGONAL
            ev.OperationResult = NEW_BODY
            ev.Name = nm
            if not ev.Update():
                raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS rejected the wire's sweep (a bend tighter than the "
                                     "wire's radius? add route points to smooth it)", details=self._kerr())
            res.append(ev)
            length = float(ev.GetPathLength(1))
            chord = sum(math.dist(local[k - 1], local[k]) for k in range(1, len(local)))
            warn: list[str] = []
            if bend is None and length > chord * (1 + SPLINE_RUN_OFF):  # pass 67 F-C12: a spline bulges
                warn.append(
                    f"wire {nm}: the spline through the route is {length:.1f} mm, the straight route through the same "
                    f"points {chord:.1f} mm (+{100 * (length / chord - 1):.0f} %) — between points far apart it "
                    "bulges off the route and may pass through other parts; add route points where it bends "
                    "(e.g. near each corner) or give wire.bend_radius — straight runs with rounded corners")
            return {"created": [ev], "extra": {**({"warnings": warn} if warn else {}), "wire": {
                "name": nm, "from": str(wire["route"][0]).strip(), "to": str(wire["route"][-1]).strip(),
                "diameter_mm": dia, "length_mm": round(length, 2),
                "note": "length along the route, pin to pin; an allowance for stripping is not in it — the user's. "
                        "The route is not tied to the connectors: after one moves, build the wire again"}}}
        return self._stage(doc, "harness_wire", body, "volume_up")
