"""Phase-2 MCP tools: part modelling, the second block - bodies, fillets and chamfers, the shell, patterns, holes,
batch, the edit of a feature and the properties of a part. Registered right after tools_part (the order of
tools/list), unless the profile is read-only."""

from __future__ import annotations

from functools import partial
from typing import Annotated, Any, Literal

from mcp.server import MCPServer
from mcp_types import CallToolResult
from pydantic import Field

from . import density_table
from .app import DESTRUCTIVE, EDIT, App, DocHandle, fail, given, guarded, mutating_tool, ok
from .errors import Code, KompasMcpError
from .tools_part import RECEIPT_NOTE, Name, Ref, _batch_op_paths


def register_part_edit_tools(mcp: MCPServer, app: App) -> None:
    mut = partial(mutating_tool, app)

    @mcp.tool(annotations=EDIT, title="Bodies: boolean / cut off / move", description=(
        "Multi-body parts (bodies come from part_extrude/part_revolve with new_body=true; list them with "
        "inspect_model(sections=['bodies'])). kind=boolean: base body + tool bodies, operation union | difference "
        "(base minus tools) | intersect. kind=cut_off: cut the part by a plane and keep the side with keep_point. "
        "kind=move: shift bodies by offset [dx, dy, dz] mm, copy=true keeps the originals. kind=copy: «Копировать "
        "объекты» — the bodies of another saved part (source), or its faces / bodies one by one (bodies), as a feature "
        "that follows the file. Verified by volume/"
        "bodies. " + RECEIPT_NOTE))
    async def part_body(
        doc: DocHandle, kind: Literal["boolean", "cut_off", "move", "copy", "collection"],
        base: Annotated[str | None, Field(description="boolean: obj: of the base body")] = None,
        tools: Annotated[list[str] | None, Field(description="boolean: obj: of the tool bodies")] = None,
        operation: Literal["union", "difference", "intersect"] = "union",
        plane: Annotated[str | None, Field(description="cut_off: XY|ZX|ZY | obj: plane | topo: face")] = None,
        keep_point: Annotated[list[float] | None, Field(min_length=3, max_length=3, description=(
            "cut_off: [x, y, z] mm of the part that must remain"))] = None,
        bodies: Annotated[list[str] | None, Field(description=(
            "move: obj: of the bodies; collection: of its members; copy: topo: of single faces / edges and obj: of "
            "bodies of ANOTHER saved document (doc_open it; select there - in an assembly created_by=<component> - "
            "and inspect_model(sections=['bodies']) there)"))] = None,
        offset: Annotated[list[float] | None, Field(min_length=3, max_length=3, description="move: mm")] = None,
        copy: Annotated[bool, Field(description="move: keep the originals (copy)")] = False,
        source: Annotated[str | None, Field(description=(
            "copy: a saved .m3d / .a3d inside the allowed roots (not needed with picked faces)"))] = None,
        collection: Annotated[str | None, Field(description="copy: a collection of the source, by name")] = None,
        cs: Annotated[str | None, Field(description="copy: a local CS of the source, by name")] = None,
        name: Name = "",
    ) -> CallToolResult:
        args: dict[str, Any] = {"kind": kind, "name": name}
        if source:
            args["source"] = str(app.path(source, write=False))
        args.update(given(base=base, tools=tools, plane=plane, keep_point=keep_point, bodies=bodies,
                          offset=offset, collection=collection, cs=cs))
        if kind == "boolean":
            args["operation"] = operation
        if copy:
            args["copy"] = True
        return await mut("part_body", doc, args)

    @mcp.tool(annotations=EDIT, title="Fillet / chamfer", description=(
        "Fillet or chamfer on edges chosen by geometry (never by index). " + RECEIPT_NOTE))
    async def part_fillet_chamfer(
        doc: DocHandle, kind: Literal["fillet", "chamfer"],
        edges: Annotated[list[str], Field(description=(
            "topo: edges, or a face‖ same as listing its edges"))],
        size: Annotated[float, Field(gt=0, description="fillet radius / chamfer leg, mm")],
        angle: Annotated[float, Field(gt=0, lt=90, description="chamfer angle, degrees")] = 45.0,
        name: Name = "",
        tangent: Annotated[bool, Field(description=(
            "also tangent edges‖ KOMPAS's own switch stays off: a sample made with it may differ where the "
            "corners meet; the answer's chain names the edges KOMPAS left out (dropped_edge_ends_mm)"))] = False,
        swap: Annotated[bool, Field(description=(
            "chamfer: size goes to the other of the edge's two faces (angle ≠ 45°: which face gets `size` depends "
            "on the edge's face order — check the faces' areas after)"))] = False,
        size2: Annotated[float | None, Field(gt=0, description=(
            "chamfer: two legs‖ fillet: an ellipse arc, radii size and size2"))] = None,
        chord: Annotated[bool, Field(description="fillet «с постоянной хордой»: size is the chord")] = False,
    ) -> CallToolResult:
        return await mut("part_fillet_chamfer", doc, {"kind": kind, "edges": edges, "size": size, "angle": angle,
                                                      "name": name, "tangent": tangent, **({"swap": True} if swap
                                                                                           else {}),
                                                      **({"chord": True} if chord else {}),
                                                      **({"size2": size2} if size2 else {})})

    @mcp.tool(annotations=EDIT, title="Shell", description=(
        "Hollow the body leaving walls of the given thickness; listed faces become openings. " + RECEIPT_NOTE))
    async def part_shell(doc: DocHandle,
                         faces: Annotated[list[str], Field(description="topo: faces to remove (openings)")],
                         thickness: Annotated[float, Field(gt=0, description="wall, mm")],
                         outward: bool = False, name: Name = "") -> CallToolResult:
        return await mut("part_shell", doc, {"faces": faces, "thickness": thickness, "outward": outward,
                                             "name": name})

    @mcp.tool(annotations=EDIT, title="Pattern", description=(
        "Circular / linear / mirror pattern of features. Circular without step = copies evenly over the full "
        "circle, and they stay even when the count changes — to drive the count by a variable n, bind only the "
        "pattern's count variable (expr 'n') via variables_set. A given step is the angle (circular) or distance "
        "(linear) between ADJACENT copies.‖ " + RECEIPT_NOTE))
    async def part_pattern(
        doc: DocHandle, kind: Literal["circular", "linear", "mirror", "mirror_body", "points", "table"],
        features: Annotated[list[str], Field(description="obj: features to copy (assembly: components)")],
        axis: Annotated[str, Field(description="circular: rotation axis; linear: direction (X|Y|Z|obj:|topo:)")]
        = "Z",
        count: Annotated[int, Field(ge=1, description="instances incl. the original")] = 2,
        step: Annotated[float | None, Field(description="circular: degrees (default 360/count); linear: mm")]
        = None,
        plane: Annotated[str | None, Field(description=(
            "mirror plane XY|ZX|ZY|obj:|topo:; mirror_body mirrors BODIES (sheet ones with their bends) and a "
            "stitched SURFACE too: features=[] every solid, or the bodies' obj: (inspect_model "
            "sections=['bodies'])‖ — kind=mirror copies operations and can answer ok with an empty result"))] = None,
        points: Annotated[list[list[float]] | None, Field(description=(
            "points: [[x, y, z] mm, …] where the copies go (the table of lesson 14); the original stays"))] = None,
        file: Annotated[str | None, Field(description=(
            "table: a text file, a line 'x y z' mm per copy - where the copy's BASE POINT goes, in ABSOLUTE model "
            "coordinates (not an offset from the source)"))] = None,
        base_point: Annotated[list[float] | None, Field(min_length=3, max_length=3, description=(
            "table: [x, y, z] mm of the source that each line places (KOMPAS's «Базовая точка»); without it KOMPAS "
            "takes the centre of the source sketch's outline by length - not an arc's centre"))] = None,
        grid: Annotated[dict[str, Any] | None, Field(description=(
            "linear: a second direction in the same pattern {axis, count, step mm}"))] = None,
        geometric: Annotated[bool, Field(description="«геометрический массив»: copy the shape, no per-copy rebuild‖ "
                                                      "(fast for many copies; fails where a copy must adapt)")]
        = False,
        name: Name = "",
    ) -> CallToolResult:
        params: dict[str, Any] = {"kind": kind, "features": features, "axis": axis, "count": count, "step": step,
                                  "name": name}
        if geometric:
            params["geometric"] = True
        if plane:
            params["plane"] = plane
        if points:
            params["points"] = points
        if base_point:
            params["base_point"] = base_point
        if file:
            try:
                params["file"] = str(app.path(file, write=False))       # perf 977ad9a P2
            except KompasMcpError as e:
                return fail(e)
        if grid:
            # protocol 57 (lesson 10, B25): an extra key «angle» was answered «grid is for kind=linear» on a linear one
            if kind != "linear":
                return fail(KompasMcpError(Code.VALIDATION, "grid is for kind=linear"))
            bad, miss = sorted(set(grid) - {"axis", "count", "step"}), sorted({"axis", "count", "step"} - set(grid))
            if bad or miss:
                return fail(KompasMcpError(Code.VALIDATION, "grid: {axis, count, step}" + (f"; unknown {bad}" if bad
                                           else "") + (f"; missing {miss}" if miss else "")))
            try:
                params.update({"axis2": str(grid["axis"]), "count2": int(grid["count"]), "step2": float(grid["step"])})
            except (TypeError, ValueError):
                return fail(KompasMcpError(Code.VALIDATION, "grid: axis text, count whole number, step number (mm)"))
            if params["count2"] < 1:
                return fail(KompasMcpError(Code.VALIDATION, "grid.count must be >= 1"))
        return await mut("part_pattern", doc, params)

    @mcp.tool(annotations=EDIT, title="Hole", description=(
        "Hole feature («Отверстие» in the tree) on a planar or round face, optionally with a cosmetic thread from "
        "KOMPAS's thread database (ГОСТ 24705-2004 by default: 'M8' coarse, 'M20x1.5' fine). Position: at, or "
        "dist1/dist2 from ref1/ref2. With a thread and no diameter the hole is the minor diameter D1 (M8 -> "
        "6.647); give diameter for a tap drill (6.8 for M8).‖ receipt.removed_centroid_mm is on the hole axis; "
        "identical holes: part_pattern. " + RECEIPT_NOTE))
    async def part_hole(
        doc: DocHandle,
        face: Annotated[str, Field(description="topo: planar, cylindrical or conical face the hole starts on")],
        at: Annotated[list[float] | None, Field(min_length=2, max_length=3, description=(
            "planar face: [x, y] (global X, Y on faces parallel to XY) or [x, y, z] ON it (any planar face); "
            "cylinder / cone: [x, y, z] ON the face; the hole goes along its normal there"))] = None,
        ref1: Annotated[str | None, Field(description=(
            "topo: side face / straight edge, or XY|ZX|ZY (from ZY to +X, from ZX to -Y)"))] = None,
        dist1: Annotated[float, Field(ge=0, description="mm from ref1 to the hole axis")] = 0.0,
        ref2: Annotated[str | None, Field(description="not parallel to ref1")] = None,
        dist2: Annotated[float, Field(ge=0, description="mm from ref2 to the hole axis")] = 0.0,
        diameter: Annotated[float | None, Field(gt=0, description="mm; optional when thread is given")] = None,
        depth: Annotated[float | None, Field(gt=0, description="mm (blind hole)")] = None,
        through: Annotated[bool, Field(description="through all")] = False,
        until: Annotated[str | None, Field(description="topo: face or vertex the hole runs to («до объекта»)")]
        = None,
        thread: Annotated[str | None, Field(description="e.g. 'M8', 'M20x1.5'")] = None,
        thread_length: Annotated[float | None, Field(gt=0, description="mm; default = whole hole")] = None,
        standard: Annotated[str | None, Field(description="thread.db table")] = None,
        end: Annotated[Literal["cone", "flat"], Field(description="blind hole bottom: 118° drill point or flat")]
        = "cone",
        name: Name = "",
        form: Annotated[Literal["simple", "counterbore", "countersink", "countersink_counterbore", "cone"], Field(
            description=("entry: цековка, зенковка, both, конус (a whole-depth conic hole); a 60° centre-hole entry = "
                         "countersink; sizes from the user or the fastener standard"))]
        = "simple",
        counterbore: Annotated[dict[str, float] | None, Field(description="{diameter, depth} mm")] = None,
        countersink: Annotated[dict[str, float] | None, Field(description="{diameter, angle} mm, deg")] = None,
        cone: Annotated[dict[str, float] | None, Field(description="{diameter, angle} mm, deg")] = None,
    ) -> CallToolResult:
        params: dict[str, Any] = {"face": face, "at": at, "ref1": ref1, "dist1": dist1, "ref2": ref2,
                                  "dist2": dist2, "diameter": diameter, "depth": depth, "through": through,
                                  "thread": thread, "until": until,
                                  "thread_length": thread_length, "standard": standard, "end": end, "name": name}
        if form != "simple":
            params.update({k: v for k, v in (("form", form), ("counterbore", counterbore),
                                             ("countersink", countersink), ("cone", cone)) if v})
        return await mut("part_hole", doc, params)

    @mcp.tool(annotations=EDIT, title="Batch", description=(
        "Several operations as ONE atomic step (one Ctrl+Z): all succeed or the model is restored. "
        + RECEIPT_NOTE))
    async def batch(
        doc: DocHandle,
        ops: Annotated[list[dict[str, Any]], Field(description=(
            "[{op:'sketch'|'extrude'|'revolve'|'fillet_chamfer'|'shell'|'pattern'|'aux_plane'|'hole'|'sweep'|"
            "'loft'|'thread'|'rib'|'draft', "
            "...arguments of the single tools...}]; boss/cut of extrude/revolve/sweep/loft is operation:'cut'. The "
            "result of op N is '$N', e.g. extrude {sketch:'$0'}."))],
        dry_run: Annotated[bool, Field(description="build, verify, then undo; report what would happen")] = False,
    ) -> CallToolResult:
        # security audit c4b9416 (P2): the files named inside the steps go through the allowed roots like those of the
        # single tools: a fragment of a sketch, the table of a pattern, the source of a body copy
        try:
            ops = [_batch_op_paths(app, o) for o in ops]
        except KompasMcpError as e:
            return fail(e)
        return await mut("batch", doc, {"ops": ops, "dry_run": dry_run}, timeout=300)

    @mcp.tool(annotations=DESTRUCTIVE, title="Edit / delete feature", description=(
        "Change an existing feature: params = its parameters as inspect_model(obj=…) lists them under "
        "definition.params / editable (e.g. extrusion {depth, direction, through}, circular_pattern {count, step: "
        "null = even over 360°}, fillet {radius, edges: [topo], tangent}, sketch {<driving dimension variable>: mm or "
        "a part variable name}). One Ctrl+Z; "
        "rolled back if any feature or mate breaks or a cut / hole / pattern no longer touches the material. A "
        "parameter driven by a part variable: variables_set(expr). Also rename, exclude / include, or delete "
        "(refused when it would break other features — delete those first, newest first; ask the user before "
        "deleting what they built). Renaming is not undone by Ctrl+Z in KOMPAS. " + RECEIPT_NOTE))
    async def feature_edit(doc: DocHandle, obj: Ref,
                           params: Annotated[dict[str, Any] | None, Field(description=(
                               "new parameter values, e.g. {'depth': 15, 'direction': 'reverse'}"))] = None,
                           rename: Annotated[str | None, Field(description="new meaningful name")] = None,
                           exclude: Annotated[bool | None, Field(description="true = exclude from calculation")]
                           = None,
                           delete: Annotated[bool, Field(description="delete the feature")] = False,
                           pointer: Annotated[bool, Field(description=(
                               "the tree's pointer after obj: the features below roll back (answer: back_to_end)"
                           ))] = False,
                           ) -> CallToolResult:
        if pointer:
            if params or rename is not None or exclude is not None or delete:
                return fail(KompasMcpError(Code.VALIDATION, "pointer=true goes alone"))
            return await mut("feature_pointer", doc, {"obj": obj})
        if params:
            if rename is not None or exclude is not None or delete:
                return fail(KompasMcpError(
                    Code.VALIDATION, "params cannot be combined with rename/exclude/delete in one call"))
            return await mut("feature_set", doc, {"obj": obj, "params": params})
        if delete:
            if rename is not None or exclude is not None:
                return fail(KompasMcpError(
                    Code.VALIDATION, "delete=true cannot be combined with rename/exclude"))
            if app.policy.require_human_confirm:
                return fail(KompasMcpError(
                    Code.CONFIRMATION_REQUIRED, "deleting features requires human confirmation under this policy",
                    hint="ask the user to delete the feature in KOMPAS, or to relax require_human_confirm"))
            return await mut("feature_delete", doc, {"obj": obj})
        return await mut("feature_edit", doc, {"obj": obj, "rename": rename, "exclude": exclude})

    @mcp.tool(annotations=EDIT, title="Part properties", description=(
        "Set the part's designation (обозначение, ГОСТ Р 2.201) and name (наименование) in the MODEL, so the "
        "title block and the BOM follow them associatively. Never invent a designation: take it from the user.‖ "
        + RECEIPT_NOTE))
    async def part_set_properties(
        doc: DocHandle,
        marking: Annotated[str | None, Field(description=(
            "обозначение from the user (ГОСТ Р 2.201; the enterprise or the customer assigns it). The server's "
            "examples АБВГ.… are examples, not a pattern: never use them"))] = None,
        name: Annotated[str | None, Field(description="наименование, e.g. 'Фланец'")] = None,
        material_id: Annotated[str | None, Field(description=(
            "id from select(kind='material'): KOMPAS's density table, a handbook pick (material_pick) or an "
            "opened model's; no free text. Not undoable by Ctrl+Z:‖ the receipt has restore_material_id"))] = None,
        spec_section: Annotated[Literal["detail", "standard", "other"] | None, Field(description=(
            "specification section of a PART file: standard = «Стандартные изделия» (a ready fastener file; its "
            "full name with the standard goes into `name`, designation empty). Not undoable by Ctrl+Z"))] = None,
        info: Annotated[dict[str, Any] | None, Field(description=(
            "document properties, only what the user said: author, organization, comment, developer, checker, "
            "approver, tech_control, norm_control, litera (text); cut_in_sections (bool: «рассекать на разрезах», "
            "false = «не рассекать»).‖ Read back with inspect_model(sections=['info'])"))] = None,
        display: Annotated[dict[str, Any] | None, Field(description=(
            "how the model is SHOWN (no geometry change, no Undo; read back with "
            "inspect_model(sections=['display'])):‖ "
            "draw_mode wireframe|hidden_removed|hidden_thin|shaded, shaded_wireframe bool, scheme user|z_axonometric|"
            "y_axonometric|x_axonometric|z90_iso|y90_iso|x90_iso (it decides which axis is vertical: drawings of the "
            "model follow — keep y_axonometric for them), hide_all {planes|sketches|axes|threads|surfaces|"
            "curves|auxiliary|control_points|designations|dimensions: bool}, hide / show [obj:], color '#RRGGBB', "
            "orientation front|back|top|bottom|left|right|iso|dimetric|<saved name> (the view turns and stays), "
            "save_orientation '<name>' (stores the current view), section {plane XY|ZX|ZY|obj:, offset (along "
            "its normal: ZY −X), reverse} the model shown cut (false: off), recalc upper|lower|middle|<name>|off "
            "(assembly «Пересчёт размеров» left on), recalc_current <the same> (mode as is)"))]
        = None,
    ) -> CallToolResult:
        async def go():
            out: dict[str, Any] = {}
            if display:
                out["display"] = await app.mutate("doc_display", doc, dict(display))
            if info:
                out["info"] = await app.mutate("part_set_info", doc, {"info": info})
            if marking is not None or name is not None:
                out = await app.mutate("part_set_properties", doc, {"marking": marking, "name": name})
            if material_id is not None:
                item = app.seen.get(material_id)
                if item is None:
                    raise KompasMcpError(Code.NOT_FOUND, f"unknown material_id {material_id!r}",
                                         hint="take the id from select(kind='material', query=…): KOMPAS's density "
                                              "table and the materials of opened models are there; for another "
                                              "one call material_pick (the user selects it in the handbook)")
                out["material"] = await app.apply_material(doc, item["kompas_name"], item["density_g_cm3"],
                                                           item.get("polynom_location", ""))
                out["material"]["source"] = (density_table.SOURCE_RU if item.get("source") == density_table.SOURCE
                                             else "материал открытой модели (кэш сервера)"
                                             if item.get("source") == "model" else "справочник КОМПАС (выбор человека)")
            if spec_section is not None:
                out["spec"] = await app.mutate("part_spec_section", doc, {"section": spec_section})
            if not out:
                raise KompasMcpError(Code.VALIDATION, "nothing to set",
                                     hint="marking, name, material_id, spec_section, info and/or display")
            return ok(out)
        return await guarded(go)
