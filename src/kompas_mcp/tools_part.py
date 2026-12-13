"""Phase-2 MCP tools: part modelling (PLAN §5, tools 13–22 and 26), the first block - variables, sketches, auxiliary
geometry and the forming operations. The second block: tools_part_edit. Registered unless profile is read-only."""

from __future__ import annotations

from functools import partial
from typing import Annotated, Any, Literal

from mcp.server import MCPServer
from mcp_types import CallToolResult
from pydantic import Field

from .app import EDIT, App, DocHandle, fail, given, mutating_tool
from .errors import Code, KompasMcpError

RECEIPT_NOTE = "Receipt: handles, volume/mass before and after, backup."
Name = Annotated[str, Field(description="Feature name for the tree")]
Ref = Annotated[str, Field(description="obj: handle from inspect_model/receipt, or '$N' inside batch")]


def _batch_op_paths(app: App, op: Any) -> Any:
    """One step of `batch` with the paths it names resolved and checked (app.path: PATH_DENIED outside the roots, also a
    UNC path): `file` (pattern table, insert), `source` (body copy), `fragments[].file` (sketch)."""
    if not isinstance(op, dict):
        return op
    o = dict(op)
    if isinstance(o.get("file"), str):
        o["file"] = str(app.path(o["file"], write=False))
    if o.get("op") == "body" and isinstance(o.get("source"), str):
        o["source"] = str(app.path(o["source"], write=False))
    if isinstance(o.get("fragments"), list):
        o["fragments"] = [{**f, "file": str(app.path(f["file"], write=False))}
                          if isinstance(f, dict) and isinstance(f.get("file"), str) else f for f in o["fragments"]]
    return o


def register_part_tools(mcp: MCPServer, app: App) -> None:
    mut = partial(mutating_tool, app)

    @mcp.tool(annotations=EDIT, title="Set variables", description=(
        "Create/change part variables and bind feature parameters to them (parametric model). " + RECEIPT_NOTE))
    async def variables_set(
        doc: DocHandle,
        items: Annotated[list[dict[str, Any]] | None, Field(description=(
            "[{name, value? | expr?, note?, obj?, tolerance?, external?}]. Without obj: "
            "part variable (created if missing; latin name, Russian note). With obj: an existing feature variable "
            "gets expr, e.g. 'H', 'D/2'. "
            "tolerance (variables with can_have_tolerance, e.g. a hole's diameter): a field 'H7'/'h6' "
            "(deviations from KOMPAS's table) or {upper, lower, field?, show? field|deviations|both} mm; null "
            "removes it."))] = None,
        table: Annotated[dict[str, Any] | None, Field(description=(
            "«Таблица переменных», replaced: {columns: [names; a part's: external], rows: [[numbers]], comments?, "
            "apply?: row index}"))] = None,
    ) -> CallToolResult:
        if not items and not table:
            return fail(KompasMcpError(Code.VALIDATION, "give items and / or table"))
        async def go() -> CallToolResult:
            res = None
            if items:
                res = await mut("variables_set", doc, {"items": items})
                if res.is_error or not table:
                    return res
            return await mut("variables_table", doc, {"table": table})
        return await go()

    @mcp.tool(annotations=EDIT, title="Create sketch", description=(
        "A whole sketch in ONE call, optionally parametric: constraints and DRIVING dimensions whose variables "
        "change it later (feature_edit params, or expr to part variables). into=obj:sketch adds to an existing "
        "sketch; inspect_model(obj=sketch) reads it. " + RECEIPT_NOTE))
    async def sketch_create(
        doc: DocHandle,
        plane: Annotated[str, Field(description="XY (front) | ZX (top) | ZY (left) | obj: plane | topo: planar "
                                                "face (ignored with into)")] = "XY",
        entities: Annotated[list[dict[str, Any]] | None, Field(description=(
            "Geometry in the sketch's own 2D coordinates, mm/deg, each with an optional id (default e0, e1… by "
            "position): {type:'line',x1,y1,x2,y2,axis?} | {type:'rect',x,y,w,h} (sides .0 bottom .1 right .2 top "
            ".3 left) | {type:'circle',xc,yc,r} | {type:'arc',xc,yc,r,a1,a2,ccw?} | {type:'ellipse',xc,yc,a,b,"
            "angle?} | {type:'polygon',xc,yc,r,count,angle?,outside?} | {type:'polyline',points:[[x,y],...],"
            "closed? (default true: the last side joins the first)} (side .k from point k) | "
            "{type:'point',x,y} (auxiliary) | {type:'projection', of:topo} "
            "(a model edge/vertex projected in, follows the model; auxiliary unless contour:true); axis:true = "
            "axial; fillet (rect, "
            "polyline) = r of rounded corners, their arcs id.<n> … after the n sides. Contours for "
            "extrusion/revolve "
            "must be closed; draw a stepped profile as ONE closed polyline (adjacent regions sharing a segment are "
            "rejected by KOMPAS). For revolve the profile lies on one side of the axis."))] = None,
        name: Name = "",
        constraints: Annotated[list[dict[str, Any]] | None, Field(description=(
            "{type, a, b?}: horizontal|vertical (a line) | parallel|perpendicular|equal_length|collinear (two "
            "lines) | equal_radius|concentric|tangent (two curves) | coincident (two points; b='origin' = the "
            "sketch origin; 'origin' also in h_align/v_align and in horizontal/vertical dimensions) | "
            "h_align|v_align (two points) | symmetric (two points + axis: a line) | "
            "midpoint (a point, a line) | fix (a "
            "point) | point_on (a point, a curve). References: 'id', 'id.k' (side k), points 'id:start'|'id.k:end'|"
            "'circle:center'. Joins of rect/polyline sides and horizontal/vertical of axis-parallel lines are "
            "added automatically in a parametric sketch."))] = None,
        dimensions: Annotated[list[dict[str, Any]] | None, Field(description=(
            "Driving dimensions, value = as drawn: {type:'length', of:'line'} | {type:'horizontal'|'vertical', "
            "a:'point', b:'point'} | {type:'diameter'|'radius', of:'circle/arc'} | {type:'angle', a:line, "
            "b:line}; optional var (name of the "
            "sketch variable, free in the whole part; default the first free L1, X1, Y1, D1, R1…), value (mm: the "
            "geometry is solved to it), expr (e.g. a "
            "part variable name made by "
            "variables_set), offset (mm from the geometry), reference:true (a справочный размер: shown, holds "
            "nothing)."))] = None,
        parametric: Annotated[bool, Field(description=(
            "joins, horizontal/vertical and, for rectangles / circles / arcs nobody dimensioned, driving "
            "dimensions (L1, D1, R1…) and a fixed anchor: fully defined, sizes editable. false = bare geometry"))]
        = True,
        into: Annotated[Ref | None, Field(description=(
            "obj: of an existing sketch to add to; what is drawn there is x0, x1 … in the order of its definition "
            "(variables_list obj) for constraints and dimensions"))] = None,
        remove: Annotated[list[str] | None, Field(description=(
            "with into: drawn objects or constraints to delete, e.g. ['x2', 'c1'] (the rest renumber; c… from "
            "inspect_model obj, sections ['constraints'])"))]
        = None,
        edit: Annotated[list[dict[str, Any]] | None, Field(description=(
            "with into: drawn objects changed in place, their constraints kept: [{ref:'x3', r:12}] — the keys "
            "of its type (x1..y2, xc, yc, r, a1, a2, a, b, angle); a value held by a driving dimension or a "
            "constraint stays (answer: edited set/got)"))] = None,
        fragments: Annotated[list[dict[str, Any]] | None, Field(description=(
            "fragments (.frw) inserted into the sketch: [{file, x, y, angle?, scale?, variables? {external: "
            "value}, explode?}]; explode = «Разрушить»: its geometry, dimensions and variables (vN_name) become "
            "the sketch's"))] = None,
        model_points: Annotated[bool, Field(description=(
            "entities in MODEL mm, the server turns them into the sketch's axes: line x1,y1,z1,x2,y2,z2; circle "
            "xc,yc,zc,r; arc x1,y1,z1 start, xm,ym,zm a point on it, x2,y2,z2 end; "
            "polyline points [[x,y,z],...]; point x,y,z; projection as without it; 'origin' = the sketch's"))] = False,
    ) -> CallToolResult:
        args: dict[str, Any] = {"plane": plane, "entities": entities or [], "name": name}
        if model_points:
            args["model_points"] = True
        for k, v in (("constraints", constraints), ("dimensions", dimensions), ("into", into), ("remove", remove),
                     ("edit", edit), ("fragments", fragments)):
            if v:
                args[k] = v
        if fragments:          # perf 977ad9a P2: a path the model names goes through the allowed roots
            try:
                args["fragments"] = [{**f, "file": str(app.path(f["file"], write=False))}
                                     if isinstance(f, dict) and isinstance(f.get("file"), str) else f
                                     for f in fragments]
            except KompasMcpError as e:
                return fail(e)
        if parametric:
            args["parametric"] = True
            args["auto_dimensions"] = True
        return await mut("sketch_create", doc, args)

    @mcp.tool(annotations=EDIT, title="Auxiliary plane / axis / point", description=(
        "Auxiliary geometry for sketches, holes and patterns at any angle. kind=offset: plane parallel to base "
        "at offset mm; angle: plane through line (axis/edge) at angle° to base; three_points: plane through "
        "points; perpendicular: normal to a curve/edge `line` at point `at`; axis: by two_points | edge | "
        "two_planes | face (axis of a cylinder/cone face); point: at "
        "[x, y, z]; cs: a local coordinate system with its origin at [x, y, z]; connection: a harness connection "
        "point at [x, y, z] named by name. Points are [x, y, z] mm (an "
        "auxiliary point is made for each) or handles of vertices/points. "
        "The first created handle is the plane/axis/point.‖ connection (plan П8): name = the pin («1»; in an "
        "assembly the address is «<component designator>:1») or the address «X1:1»; read them back with "
        "inspect_model(sections=['harness']). " + RECEIPT_NOTE))
    async def aux_plane(
        doc: DocHandle,
        kind: Literal["offset", "angle", "three_points", "perpendicular", "axis", "point", "polyline", "spline",
                      "cs", "connection"]
        = "offset",
        base: Annotated[str, Field(description="offset/angle: XY|ZX|ZY | obj: | topo: face")] = "XY",
        offset: Annotated[float, Field(description="offset: mm along the base normal (XY +Z, ZX +Y, ZY -X); "
                                            "a negative offset is the other side")] = 0.0,
        reverse: Annotated[bool, Field(description="offset/angle: the other side of the base normal")] = False,
        angle: Annotated[float | None, Field(gt=-360, lt=360, description="angle: degrees")] = None,
        line: Annotated[str | None, Field(description=(
            "angle: X|Y|Z | obj: axis | topo: straight edge; perpendicular: the curve"))] = None,
        points: Annotated[list[Any] | None, Field(description="three_points (3) / axis two_points (2) / "
                                                              "polyline, spline (2+): [x, y, z] mm or handles")]
        = None,
        by: Annotated[Literal["two_points", "edge", "two_planes", "face"] | None, Field(
            description="axis: how it is defined")] = None,
        refs: Annotated[list[str] | None, Field(description="axis edge/face: [topo:]; two_planes: two of "
                                                            "XY|ZX|ZY|obj:|topo:")] = None,
        at: Annotated[list[float] | None, Field(min_length=3, max_length=3, description=(
            "point / perpendicular / connection: [x, y, z] mm"))] = None,
        name: Name = "",
    ) -> CallToolResult:
        args: dict[str, Any] = {"base": base, "offset": offset, "reverse": reverse, "name": name}
        if kind != "offset":
            args["kind"] = kind
            args.update(given(angle=angle, line=line, points=points, by=by, refs=refs, at=at))
        return await mut("aux_plane", doc, args)

    @mcp.tool(annotations=EDIT, title="Extrude", description=(
        "Boss or cut extrusion of a sketch (op=intersect keeps only what overlaps the existing body).‖ Verified: boss "
        "must add volume, cut must remove it; a cut that goes away from the material is rejected (then try "
        "direction='reverse'). " + RECEIPT_NOTE))
    async def part_extrude(
        doc: DocHandle, sketch: Annotated[Ref, Field(description="the sketch, or topo: a planar face to extrude")],
        depth: Annotated[float, Field(description=(
            "mm (ignored with through=true); with until: the offset from it, + short of it, − past it"))] = 0.0,
        op: Literal["boss", "cut", "intersect"] = "boss",
        direction: Literal["normal", "reverse", "both", "middle"] = "normal",
        through: Annotated[bool, Field(description="through all (cut)")] = False,
        depth2: Annotated[float | None, Field(description=(
            "second side depth for direction='both' (with until2: its offset)"))] = None,
        name: Name = "",
        new_body: Annotated[bool, Field(description="boss as a SEPARATE body (multi-body part, then part_body)")]
        = False,
        until: Annotated[Ref | None, Field(description=(
            "up to this face / plane / vertex (topo:, obj:); follows its edits"))] = None,
        until2: Annotated[Ref | None, Field(description="direction='both': the second side's object")] = None,
        along: Annotated[Ref | None, Field(description="topo: straight edge to extrude along, not the normal")] = None,
        regions: Annotated[list[list[float]] | None, Field(description=(
            "only these regions of the sketch: a model point [x,y,z] inside each"))] = None,
        contour: Annotated[list[list[float]] | None, Field(description=(
            "only these segments of the sketch («Контур»): a point on each"))] = None,
        until_nearest: Annotated[bool, Field(description="«до ближайшей поверхности» in the direction")] = False,
        thin: Annotated[float | None, Field(gt=0, description=(
            "thin wall thickness, mm"))] = None,
        thin_side: Annotated[Literal["normal", "reverse", "both"], Field(description=(
            "side of the contour the wall grows"))] = "normal",
        draft: Annotated[float | None, Field(description=(
            "taper, degrees −45…45: positive narrows along the extrusion, negative widens"))] = None,
        bodies: Annotated[list[Ref] | None, Field(description=(
            "«Область применения»: only these bodies (obj:) are joined / cut‖ others stay apart, e.g. copied ones"))]
        = None,
    ) -> CallToolResult:
        args = {"sketch": sketch, "depth": depth, "op": op, "direction": direction, "through": through,
                "depth2": depth2, "name": name}
        if draft:
            args["draft"] = draft
        if new_body:
            args["new_body"] = True
        args.update({k: v for k, v in (("until", until), ("until2", until2), ("along", along), ("regions", regions),
                                       ("contour", contour), ("bodies", bodies),
                                       ("until_nearest", until_nearest),
                                       ("thin", thin)) if v})
        if thin:
            args["thin_side"] = thin_side
        return await mut("part_extrude", doc, args)

    @mcp.tool(annotations=EDIT, title="Revolve", description=(
        "Boss or cut by revolution of a sketch about an axis (shafts: axis X, sketch on XY). " + RECEIPT_NOTE))
    async def part_revolve(doc: DocHandle, sketch: Ref,
                           axis: Annotated[str | None, Field(description=(
                               "X|Y|Z | obj: axis | topo: straight edge; omitted: the sketch's own axial line "
                               "(axis: true), else X"))] = None,
                           angle: Annotated[float, Field(gt=0, le=360, description="degrees")] = 360.0,
                           op: Literal["boss", "cut", "intersect"] = "boss", name: Name = "",
                           new_body: Annotated[bool, Field(description="boss as a SEPARATE body")] = False,
                           direction: Annotated[Literal["normal", "reverse", "both", "middle"], Field(
                               description="both: angle + angle2; middle: angle in total, symmetric")] = "normal",
                           angle2: Annotated[float | None, Field(gt=0, le=360, description="direction=both")]
                           = None,
                           thin: Annotated[float | None, Field(gt=0, description="thin wall, mm")] = None,
                           thin_side: Literal["normal", "reverse", "both"] = "normal",
                           until: Annotated[Ref | None, Field(description="up to this plane / face, not angle")]
                           = None,
                           ) -> CallToolResult:
        args: dict[str, Any] = {"sketch": sketch, "angle": angle, "op": op, "name": name}
        if until:
            args["until"] = until
        if axis:
            args["axis"] = axis
        if new_body:
            args["new_body"] = True
        args.update(given(angle2=angle2, thin=thin))
        if direction != "normal":
            args["direction"] = direction
        if thin:
            args["thin_side"] = thin_side
        return await mut("part_revolve", doc, args)

    @mcp.tool(annotations=EDIT, title="Sweep / loft", description=(
        "kind=sweep (кинематическая операция): a closed profile sketch moved along a path — a path sketch and/or "
        "edges that START on the profile's plane (pipes, springs, bent rods). kind=loft (по сечениям): a body "
        "through 2+ closed section sketches in order, each on its own plane (aux_plane), e.g. a round-to-square "
        "transition. kind=helix: a cylindric spiral curve (no volume) — then a sweep along it (path=[its obj]) "
        "makes a spring. kind=wire: a harness wire from connection point to connection point.‖ Verified like "
        "extrusions: boss must add volume, cut must remove it. wire (plan П8): doc = the harness part, a component "
        "of the assembly with the connectors; the route goes through the given points in the assembly's frame, the "
        "wire is its own body, name = its designation; the answer gives its length along the route (no stripping "
        "allowance). " + RECEIPT_NOTE))
    async def part_sweep_loft(
        doc: DocHandle, kind: Literal["sweep", "loft", "helix", "surface", "wire"],
        op: Literal["boss", "cut"] = "boss",
        profile: Annotated[str | None, Field(description="sweep: obj: / $N of the profile sketch")] = None,
        path: Annotated[list[str] | None, Field(description=(
            "sweep: path sketch (obj:/$N) and/or topo: edges, in order"))] = None,
        sections: Annotated[list[str] | None, Field(description="loft: section sketches in order (obj:/$N)")]
        = None,
        shift: Annotated[Literal["keep_angle", "parallel", "orthogonal"], Field(description=(
            "sweep: how the profile follows the path; keep_angle (default) keeps its angle to the path"))]
        = "keep_angle",
        closed: Annotated[bool, Field(description="loft: close the loft back to the first section")] = False,
        helix: Annotated[dict[str, Any] | None, Field(description=(
            "helix: {diameter, plus two of pitch/height/turns, plane XY|ZX|ZY (default XY; axis = its normal, "
            "first turn starts at u=R), anchor [u, v] (the plane point the axis passes through), left, down, "
            "angle (start angle, deg)}"))] = None,
        guides: Annotated[list[str] | None, Field(description="loft: guide curves (sketches touching every "
                                                              "section)")] = None,
        center_line: Annotated[str | None, Field(description="loft: centre-line sketch")] = None,
        surface: Annotated[dict[str, Any] | None, Field(description=(
            "surface:‖ {op: points, rows: [[[x,y,z]…]…], closed_u?, closed_v?, degree? | curves, u_curves, "
            "v_curves: [obj: of aux_plane polyline/spline] | patch, edges | ruled, curves1, curves2, "
            "split_edges? (разбивать на грани) | "
            "extrude, sketch, depth, reverse? | revolve, sketch, axis (X|Y|Z|obj:|topo:), angle? | "
            "trim, surface, cutter (a plane / surface obj:), reverse? | remove_faces, faces [topo:], keep_body? | "
            "thicken, "
            "surfaces: [obj:], thickness mm, reverse? (a surface becomes a solid) | stitch, surfaces: [obj:], "
            "solid?}"))] = None,
        wire: Annotated[dict[str, Any] | None, Field(description=(
            "wire: {route: ['XS1:1', [x, y, z], …, 'XS2:3'], diameter mm, assembly: doc}‖ — ends are connection "
            "points (inspect_model sections=['harness']), between them points of the assembly; a spline through "
            "them, or bend_radius mm (the wire's least, from its standard): straight runs, corners rounded"))] = None,
        name: Name = "",
    ) -> CallToolResult:
        return await mut("part_sweep_loft", doc, {"kind": kind, "op": op, "profile": profile, "path": path,
                                                  "sections": sections, "shift": shift, "closed": closed,
                                                  "helix": helix, "name": name, **given(
                                                      guides=guides, center_line=center_line, surface=surface,
                                                      wire=wire)})

    @mcp.tool(annotations=EDIT, title="Thread / rib / draft / ГОСТ groove, undercut, keyway", description=(
        "thread: cosmetic thread (ГОСТ 2.311) on a cylindrical face — shaft (face Ø = d) or bore (face Ø = "
        "d1); 'M20' / 'M20x1.5' from KOMPAS's thread table. rib: from a sketch with an open line between two "
        "walls, symmetric thickness. draft: faces about a neutral plane/face, inward unless outward=true. "
        "groove (ГОСТ 8820, outer, исп. 1|2) | undercut (ГОСТ 10549, outer thread, type 1|1_narrow|2; face Ø = d) "
        "| keyway (ГОСТ 23360, closed, depth t1, +Y side) on a shaft face about X: sizes from the server's ГОСТ "
        "tables; the receipt gives sizes and source. " + RECEIPT_NOTE))
    async def part_thread_rib_draft(
        doc: DocHandle, kind: Literal["thread", "rib", "draft", "groove", "undercut", "keyway"],
        face: Annotated[str | None, Field(description="thread, groove, undercut, keyway: topo: cylindrical face")]
        = None,
        thread: Annotated[str | None, Field(description="thread, undercut: designation, e.g. 'M20', 'M20x1.5'")]
        = None,
        standard: Annotated[str | None, Field(description="thread: table name for non-metric threads")] = None,
        length: Annotated[float | None, Field(gt=0, description="thread: mm from the face start "
                                                                "(default: whole face); keyway: key length")]
        = None,
        left: Annotated[bool, Field(description="thread: left-hand")] = False,
        start: Annotated[str | None, Field(description="thread: topo: planar end face it starts from "
                                                       "(default: the cylinder's own start)")] = None,
        sketch: Annotated[str | None, Field(description="rib: obj:/$N sketch with one open line")] = None,
        thickness: Annotated[float | None, Field(gt=0, description="rib: full thickness, mm")] = None,
        side: Annotated[Literal["auto", "a", "b"], Field(description="rib: side the rib grows to; auto tries "
                                                                       "both")] = "auto",
        faces: Annotated[list[str] | None, Field(description="draft: topo: faces to tilt")] = None,
        base: Annotated[str | None, Field(description="draft: neutral plane/face (XY|ZX|ZY|obj:|topo:)")] = None,
        angle: Annotated[float | None, Field(gt=0, lt=90, description="draft: degrees")] = None,
        outward: Annotated[bool, Field(description="draft: add material instead of removing it")] = False,
        end: Annotated[Literal["left", "right"], Field(description=(
            "groove, undercut: the face end (smaller / larger X) they adjoin; keyway: offset counts from it"))]
        = "left",
        variant: Annotated[str | None, Field(description="groove: '1'|'2'; undercut: '1'|'1_narrow'|'2'")] = None,
        width: Annotated[float | None, Field(description="groove: b when the table gives several")] = None,
        offset: Annotated[float, Field(ge=0, description="keyway: mm from the end")] = 0.0,
        rotation: Annotated[float, Field(gt=-360, lt=360, description=(
            "keyway: degrees about the shaft axis from +Y toward +Z (0 = on +Y)"))] = 0.0,
        name: Name = "",
    ) -> CallToolResult:
        if kind in ("groove", "undercut", "keyway"):
            if not face or (kind == "undercut" and not thread) or (kind == "keyway" and not length):
                return fail(KompasMcpError(Code.VALIDATION, f"{kind} needs face" + (
                    " and thread" if kind == "undercut" else " and length" if kind == "keyway" else "")))
            g: dict[str, Any] = {"kind": kind, "face": face, "end": end, "name": name}
            g.update(given(thread=thread if kind == "undercut" else None, width=width,
                           length=length if kind == "keyway" else None, offset=offset or None,
                           rotation=rotation or None))
            if variant:
                ok_v = {"groove": ("1", "2"), "undercut": ("1", "1_narrow", "2")}.get(kind, ())
                if variant not in ok_v:
                    return fail(KompasMcpError(Code.VALIDATION, f"{kind}: variant is one of {list(ok_v)}"))
                g["version" if kind == "groove" else "undercut_type"] = int(variant) if kind == "groove" else variant
            return await mut("part_gost_element", doc, g)
        need = {"thread": {"face": face, "thread": thread}, "rib": {"sketch": sketch, "thickness": thickness},
                "draft": {"faces": faces, "base": base, "angle": angle}}[kind]
        missing = [k for k, v in need.items() if not v]
        if missing:
            return fail(KompasMcpError(Code.VALIDATION, f"{kind} needs {missing}"))
        args: dict[str, Any] = {"kind": kind, **need, "name": name}
        if kind == "thread":
            args.update(given(standard=standard, length=length, start=start))
            if left:
                args["left"] = True
        elif kind == "rib":
            args["side"] = side
        else:
            args["outward"] = outward
        return await mut("part_thread_rib_draft", doc, args)

    @mcp.tool(annotations=EDIT, title="Sheet metal", description=(
        "Листовое тело. body: from a sketch (open: give depth, mid_plane: both ways); thickness from the user, "
        "radius, k_factor left out = KOMPAS's defaults (named in the answer); shell = «Обечайка», same arguments, "
        "bends work on it. bend: flange on edges (place: where on the edge), by a line sketch on face "
        "(keep_point: on the side kept), or a profile sketch + a chain of edges (gap: corners closed); radius, "
        "k_factor default: the sheet body's, angle 90. jog: as a line bend + length, measure (outside). "
        "unfold: true flattens about face, false bends back; box_mm: blank size. straighten / rebend: edges = "
        "bend zone faces, face fixed. cut, stamp (height, angle, radii; open), louver (width, height, radius), "
        "bead (height, radius, radii=[base]): sketch "
        "ON a sheet face. corner: face = a bend zone's end face (or its edge), gap from the user. " + RECEIPT_NOTE))
    async def part_sheet_metal(
        doc: DocHandle, kind: Literal["body", "shell", "bend", "unfold", "cut", "stamp", "louver", "corner",
                                      "straighten", "rebend", "jog", "bead"],
        sketch: str | None = None,
        thickness: Annotated[float | None, Field(gt=0)] = None,
        radius: Annotated[float | None, Field(ge=0, description="inner, mm")] = None,
        k_factor: Annotated[float | None, Field(gt=0, le=1)] = None,
        depth: Annotated[float | None, Field(gt=0)] = None,
        reverse: Annotated[bool, Field(description="other side")] = False,
        edges: Annotated[list[str] | None, Field(description="topo: edges")] = None,
        length: Annotated[float | None, Field(gt=0, description="flange, mm")] = None,
        angle: Annotated[float | None, Field(gt=0, le=180)] = None,
        keep_point: Annotated[list[float] | None, Field(min_length=3, max_length=3)] = None,
        face: Annotated[str | list[str] | None, Field(description=(
            "topo: planar face; corner: a list = ONE operation for all"))] = None,
        unfold: bool = True,
        height: Annotated[float | None, Field(gt=0)] = None,
        width: Annotated[float | None, Field(gt=0)] = None,
        open: bool = False,  # noqa: A002 (the user's word for an open stamping)
        gap: Annotated[float | None, Field(ge=0)] = None,
        closure: Literal["joint", "overlap", "tight"] = "joint",
        cornering: Literal["none", "border", "chord", "circle"] = "none",
        extend: Annotated[bool, Field(description="corner: onto the flanges too")] = False,
        place: Annotated[dict[str, Any] | None, Field(description=(
            "disposal all|centre|left|right|two|left_width|right_width, width, left, right, widen_left, "
            "widen_right, offset, offset_type in|out|outline|inline|touch|centre, relief rect|round, "
            "relief_depth, relief_width, slope_left, slope_right (deg; the side follows the edge direction and the "
            "end face: check the corner faces' vertices — a mirrored end swaps them)"))] = None,
        radii: Annotated[list[float] | None, Field(min_length=1, max_length=3, description=(
            "stamp: edges, base, bottom; 0 none"))] = None,
        measure: Literal["outside", "inside", "full"] | None = None,
        add_material: bool = False,
        mid_plane: bool = False,
        fixed_face: Annotated[bool | None, Field(description="stamp: «Неподвижная грань» (Side)")] = None,
        wall_inside: Annotated[bool | None, Field(description="stamp: wall side (ThicknessDirection)")] = None,
        name: Name = "",
    ) -> CallToolResult:
        args: dict[str, Any] = {"kind": kind, "name": name}
        if fixed_face is not None:
            args["fixed_face"] = fixed_face
        if wall_inside is not None:
            args["wall_inside"] = wall_inside
        if mid_plane:
            args["mid_plane"] = True
        args.update(given(sketch=sketch, thickness=thickness, radius=radius, k_factor=k_factor, depth=depth,
                          edges=edges, length=length, angle=angle, keep_point=keep_point, face=face,
                          height=height, width=width, gap=gap, place=place, radii=radii, measure=measure))
        if add_material:
            args["add_material"] = True
        if kind == "corner" or (kind == "bend" and sketch and edges and gap is not None):
            args.update(closure=closure, cornering=cornering)
            if kind == "corner":
                args["extend"] = extend
        if reverse:                                  # a cut's other side: the contour's outside goes
            args.update({"inside": False} if kind == "cut" else {"reverse": True})
        if open:
            args["open_"] = True
        if kind == "unfold":
            args["unfold"] = unfold
        return await mut("part_sheet_metal", doc, args)
