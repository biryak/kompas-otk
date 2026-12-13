"""v1 MCP tools: assemblies (PLAN §5 v1). Components are placed by mates; faces of a component are picked with
select(created_by=<component obj handle>), which returns them in assembly coordinates."""

from __future__ import annotations

import os
from functools import partial
from typing import Annotated, Any, Literal

from mcp.server import MCPServer
from mcp_types import CallToolResult
from pydantic import Field

from .app import DESTRUCTIVE, EDIT, OPEN, App, guarded, mutating_tool, ok
from .ecad.idf import IDF_BOARD_EXT
from .errors import Code, KompasMcpError
from .findings_ru import TEXTS
from .xlsx_lite import write_xlsx

DocHandle = Annotated[str, Field(description="Assembly document handle")]
RECEIPT = "Returns a receipt."


def register_asm_tools(mcp: MCPServer, app: App) -> None:
    """Assembly tools, then `embodiment` (parts and assemblies)."""
    policy = app.policy
    mut = partial(mutating_tool, app, timeout=180)

    @mcp.tool(annotations=EDIT, title="Add component", description=(
        "Insert a part/assembly file into an assembly at its origin. Then position it with asm_mate (the first "
        "component is usually fixed=true). An IDF board (.emn/.brd) builds the printed board unit: board part, "
        "one component per placement with its designator; the same board again = update to that revision (answer "
        "'update': added, removed, moved was→now).‖ IDF: the assembly must be saved — the board and package "
        "bodies go to a new folder next to it; the IDF library of the same name gives outlines and heights; answer "
        "'board': holes, components, skipped, ПРИНЯТО ИИ. Component list and boxes: "
        "inspect_model(sections=['components']). " + RECEIPT))
    async def asm_add_component(
        doc: DocHandle,
        path: Annotated[str, Field(description="absolute .m3d/.a3d (or IDF .emn/.brd) path inside the allowed roots")],
        fixed: Annotated[bool | None, Field(description="fix it in place (default: the first one, as KOMPAS)")] = None,
        embed: Annotated[bool, Field(description=(
            "false (default): the component is a LINK to the file — edits of the file show in the assembly; "
            "true: a local copy stored inside the assembly‖ (independent of the file)"))] = False,
        layout: Annotated[bool, Field(description=(
            "layout geometry (a skeleton assembly/part): kept out of the assembly volume and mass"))] = False,
        bom: Annotated[str | None, Field(description=(
            "IDF board: BOM file — component names by designator‖ (P-CAD, Protel, Altium, OrCAD, Mentor/Cadence "
            "HTML)"))] = None,
        models_dir: Annotated[str | None, Field(description=(
            "IDF board: folder of component models, matched by part / package name; the rest are bodies from the "
            "IDF library"))] = None,
        refdes: Annotated[str | None, Field(description=(
            "this instance's designator (XS1)‖ — a connector of a harness: its connection points get the addresses "
            "«XS1:<pin>»"))] = None,
        footprint: Annotated[str | None, Field(description=(
            "with refdes‖: its ECAD package (FOOTPRINT) for export IDF; default the file's name"))] = None,
    ) -> CallToolResult:
        async def go():
            real = app.path(path, write=False)
            args: dict = {"path": str(real), "fixed": fixed, "embed": embed, "layout": layout,
                          **({"refdes": refdes} if refdes else {}),
                          **({"footprint": footprint} if footprint else {})}
            if bom:
                args["bom"] = str(app.path(bom, write=False))
            if models_dir:
                args["models_dir"] = str(app.path(models_dir, write=False))
            return ok(await app.mutate("asm_add_component", doc, args,
                                       timeout=600 if os.path.splitext(path)[1].lower() in IDF_BOARD_EXT else 180))
        return await guarded(go)

    @mcp.tool(annotations=EDIT, title="Mate components", description=(
        "Mate constraint between two references of components: faces/edges from select(created_by=<component "
        "obj>) or obj: planes/axes; a component's own plane or axis: 'obj:<component>/ZX', '…/Z', its origin '…/O', "
        "an object of its tree by name '…/Плоскость 1'. "
        "kinds: coincident (faces touch), concentric (axes of cylinders), parallel, perpendicular, tangent, "
        "distance (mm; negative = the other side), angle (deg).‖ The answer lists component boxes after the mate. "
        + RECEIPT))
    async def asm_mate(
        doc: DocHandle,
        kind: Literal["coincident", "concentric", "parallel", "perpendicular", "tangent", "distance", "angle",
                      "symmetric"],
        obj1: Annotated[str, Field(description="topo:/obj: reference on the component that should MOVE")],
        obj2: Annotated[str, Field(description="topo:/obj: reference it is mated to")],
        value: Annotated[float | None, Field(description="mm for distance, degrees for angle")] = None,
        alignment: Annotated[Literal["closest", "same", "opposite"] | None, Field(description=(
            "orientation of the mated faces; omit to let KOMPAS choose (recommended)"))] = None,
        plane: Annotated[str | None, Field(description=(
            "symmetric: plane of symmetry (XY|ZX|ZY | obj: plane | topo: face) — obj1 and obj2 end up mirrored "
            "about it,‖ e.g. a part centred between its two side faces; prefer it to a distance that only "
            "happens to centre"))] = None,
    ) -> CallToolResult:
        args = {"kind": kind, "obj1": obj1, "obj2": obj2, "value": value, "alignment": alignment}
        if plane is not None:
            args["plane"] = plane
        return await mut("asm_mate", doc, args)

    @mcp.tool(annotations=DESTRUCTIVE, title="Edit assembly", description=(
        "Change what is in an assembly (handles: inspect_model(sections=['components'])). move: origin [x,y,z] "
        "and/or x_axis + z_axis; mates and fixed keep what they constrain (held_by_mates). replace: another file "
        "(path) in place of a component (broken_mates: re-create). delete / delete_mate. pattern: copies of the "
        "component by the pattern of another's part (a screw into every hole of a flange). fix / unfix. "
        "embodiment: the `index` one is used. rebuild: the whole assembly (no target). color: one instance's "
        "colour; no_cut / cut: the instance unhatched in sections («Не разрезать»); edit_part: variables of a "
        "component's part in place (all its instances). explode_off / "
        "explode_on: the saved exploded state (разнесение); explode_step: target moved by origin [dx,dy,dz] along "
        "one axis when exploded; insert, delete, replace, collisions need it off. "
        "Ask the user before deleting or replacing what they placed. " + RECEIPT))
    async def asm_edit(
        doc: DocHandle,
        action: Literal["move", "replace", "delete", "delete_mate", "pattern", "fix", "unfix", "embodiment", "no_cut",
                        "cut", "rebuild", "explode_on", "explode_off", "explode_step", "color", "edit_part"],
        target: Annotated[str | None, Field(description="obj: handle of the component (or of the mate for "
                                                        "delete_mate); not for rebuild")] = None,
        origin: Annotated[list[float] | None, Field(min_length=3, max_length=3,
                                                    description="move: new origin of the component, mm")] = None,
        x_axis: Annotated[list[float] | None, Field(min_length=3, max_length=3, description=(
            "move: direction of the component's X axis in assembly coordinates"))] = None,
        z_axis: Annotated[list[float] | None, Field(min_length=3, max_length=3, description=(
            "move: direction of its Z axis (perpendicular to x_axis)"))] = None,
        path: Annotated[str | None, Field(description="replace: .m3d/.a3d file inside the allowed roots")] = None,
        pattern_of: Annotated[str | None, Field(description="pattern: obj: of the component with the pattern")]
        = None,
        pattern_name: Annotated[str | None, Field(description="pattern: its name when there are several")] = None,
        index: Annotated[int | None, Field(ge=0, description="embodiment: its index")] = None,
        color: Annotated[str | None, Field(description="color: '#RRGGBB' of this component, or 'source'")] = None,
        variables: Annotated[dict[str, float] | None, Field(description=(
            "edit_part: {variable: value} of the component's part"))] = None,
    ) -> CallToolResult:
        async def go():
            if action in ("delete", "delete_mate") and policy.require_human_confirm:
                raise KompasMcpError(Code.CONFIRMATION_REQUIRED,
                                     "deleting from an assembly requires human confirmation under this policy",
                                     hint="ask the user to delete it in KOMPAS, or to relax require_human_confirm")
            real = str(app.path(path, write=False)) if path else None
            args = {"action": action, "target": target, "origin": origin, "x_axis": x_axis, "z_axis": z_axis,
                    "path": real}
            if action == "pattern":
                args.update(pattern_of=pattern_of, pattern_name=pattern_name)
            if action == "embodiment":
                args["index"] = index
            if action == "color":
                args["color"] = color
            if action == "edit_part":
                args["variables"] = variables
            return ok(await app.mutate("asm_edit", doc, args, timeout=180))
        return await guarded(go)

    @mcp.tool(annotations=OPEN, title="Check collisions", description=(
        "Interference of an assembly's components (all top-level ones by default): each intersecting pair with "
        "its volume, mm3. No Undo entry, no tree change.‖ A board unit made from IDF is checked by its components "
        "(by designator) against the rest, not inside itself."))
    async def asm_check_collisions(
        doc: DocHandle,
        components: Annotated[list[str] | None, Field(description="obj: handles; default all")] = None,
        min_gap_mm: Annotated[float | None, Field(gt=0, description=(
            "also list pairs closer than this but not touching (as the model stands)"))] = None,
        fasteners: Annotated[dict[str, Any] | None, Field(description=(
            "fastener audit instead: {engage_min_d?, protrusion_min_p?, source}: bolts, screws, studs vs "
            "coaxial holes, nuts; norms: the user"))] = None,
        tolerance_recalc: Annotated[str | dict[str, Literal["upper", "lower", "middle"]] | None, Field(description=(
            "check at tolerance limits (КОМПАС «Пересчёт размеров»; the mode is put back): 'upper' | 'lower' | "
            "'middle', a recalc of the model (inspect_model recalcs), or {component name: limit} = a user recalc "
            "(reused if one has these limits, else ADDED to the model: KOMPAS cannot delete it)"))] = None,
    ) -> CallToolResult:
        async def go():
            if tolerance_recalc is not None and fasteners is not None:
                raise KompasMcpError(Code.VALIDATION, "tolerance_recalc is for the interference check, not fasteners")
            if fasteners is not None:
                bad = sorted(set(fasteners) - {"engage_min_d", "protrusion_min_p", "source"})
                if bad or any(not isinstance(v, (int, float)) or isinstance(v, bool) or v <= 0
                              for k, v in fasteners.items() if k != "source"):
                    raise KompasMcpError(Code.VALIDATION, "fasteners: {engage_min_d, protrusion_min_p} positive "
                                         "numbers and source")
                res = await app.call("asm_fasteners", {"doc": doc, **fasteners}, timeout=180)
                for row in res.get("with_findings") or []:
                    for f in row["findings"]:
                        f["ru"] = TEXTS.get(f["code"], ("", ""))[0]
                return ok(res)
            args = {"doc": doc, "components": components}
            if min_gap_mm is not None:
                args["min_gap_mm"] = min_gap_mm
            if tolerance_recalc is not None:
                args["tolerance_recalc"] = tolerance_recalc
                if isinstance(tolerance_recalc, dict):      # may add a user recalc to the model: a change
                    return ok(await app.mutate("asm_check_collisions", doc,
                                               {k: v for k, v in args.items() if k != "doc"}, timeout=600))
            return ok(await app.call("asm_check_collisions", args, timeout=600))
        return await guarded(go)

    @mcp.tool(annotations=OPEN, title="Bill of materials")
    async def asm_bom(
        doc: DocHandle,
        xlsx_path: Annotated[str | None, Field(description=(
            "also write an .xlsx (inside the allowed roots); existing files are not replaced"))] = None,
        levels: Annotated[Literal["top", "all"], Field(description=(
            "top: the assembly's own components; all: through every sub-assembly‖ — quantity per product, where "
            "each item is used, mass per piece"))] = "top",
        report: Annotated[Literal["bom", "vp", "vs"], Field(description=(
            "bom: the whole list; vp: DRAFT ведомость покупных (ГОСТ Р 2.106-2019): standard products, where "
            "used; vs: DRAFT ведомость спецификаций: every sub-assembly, where used‖ (both: levels='all')"))] = "bom",
        embodiments: Annotated[Literal["current", "all"], Field(description=(
            "current: the current embodiment; all: a quantity column per embodiment of the assembly‖ (read without "
            "switching the document)"))] = "current",
    ) -> CallToolResult:
        """Bill of materials of an assembly grouped by ГОСТ Р 2.106-2019 sections: Сборочные единицы, Детали,
        Стандартные изделия — designation, name, quantity, material; levels='all' adds the sub-assemblies'
        contents, mass and where used (data for the technologist's material and kit lists). Optionally written to
        .xlsx. This is NOT a KOMPAS specification (.spw) or a formal ВП: a check or a draft. «Прочие изделия»
        bought to a supplier's spec cannot be told from the model — the designer adds them."""
        async def go():
            lv = "all" if report in ("vp", "vs") else levels
            res = await app.call("asm_bom", {"doc": doc, "levels": lv, "embodiments": embodiments},
                                 timeout=120 if lv == "top" and embodiments == "current" else 600)
            if report == "vs":
                top_row = {"section": "Сборочные единицы", "designation": res.get("designation") or "",
                           "name": res.get("name") or "", "quantity": 1, "material": "", "used_in": []}
                if "by_embodiment" in (res["items"][0] if res["items"] else {}):
                    top_row["by_embodiment"] = {m: 1 for m in res.get("embodiments") or []}
                    top_row.pop("quantity")
                res["items"] = [top_row] + [r for r in res["items"] if r["section"] == "Сборочные единицы"]
                res["report"] = "vs"
                res["note"] = ("DRAFT of the list of specifications: the product and its sub-assemblies with where "
                               "used; borrowed and purchased assemblies are marked by the designer")
            if report == "vp":
                res["items"] = [r for r in res["items"] if r["section"] == "Стандартные изделия"]
                res["report"] = "vp"
                res["note"] = ("DRAFT of the purchased-items list: the standard products of the whole product, "
                               "quantity per product; supplier, product code and «Прочие изделия» are added by "
                               "the designer / procurement")
            if xlsx_path:
                real = app.path(xlsx_path, write=True)
                if real.suffix.lower() != ".xlsx":
                    raise KompasMcpError(Code.VALIDATION, "xlsx_path must end with .xlsx")
                if os.path.exists(real):
                    raise KompasMcpError(Code.CONFIRMATION_REQUIRED, f"{real.name} already exists",
                                         hint="choose another name or ask the user to remove it")
                head, rows, opts = bom_sheet(app.redactor.unredact(res["items"]), report, lv)
                write_xlsx(real, head, rows, **opts)
                res["xlsx"] = app.redactor.redact(str(real), "xlsx")
            return ok(res)
        return await guarded(go)

    _register_embodiment_tool(mcp, app)


def bom_sheet(items: list[dict[str, Any]], report: str, levels: str) -> tuple:
    """Header, rows and sheet options of the asm_bom .xlsx: plain list, multi-level list, per-embodiment list,
    ВП and ВС drafts (a quantity column per embodiment when the rows carry by_embodiment)."""
    def where(r: dict[str, Any]) -> str:
        return "; ".join(f"{u['in']} ×{u['per_unit']}" for u in r.get("used_in") or [])
    marks = sorted({m for r in items for m in r.get("by_embodiment") or {}})

    def qty(r: dict[str, Any]) -> list[Any]:
        return [r["by_embodiment"].get(m, 0) for m in marks] if marks else [r.get("quantity")]
    qh = [f"Кол. {m}" for m in marks] if marks else ["Кол. на изделие"]
    if report == "vs":
        return (["Обозначение", "Наименование", "Куда входит", *qh, "Примечание"],
                [[r["designation"], r["name"], where(r), *qty(r), ""] for r in items],
                {"sheet_name": "ВС (черновик)", "widths": [28, 40, 40, *[12] * len(qh), 24]})
    if report == "vp":
        return (["Наименование", "Обозначение", "Куда входит", *qh, "Примечание"],
                [[r["name"], r["designation"], where(r), *qty(r), ""] for r in items],
                {"sheet_name": "ВП (черновик)", "widths": [44, 26, 40, *[12] * len(qh), 24]})
    if marks:
        return (["Раздел", "Обозначение", "Наименование", "Материал", *qh, "Куда входит"],
                [[r["section"], r["designation"], r["name"], r["material"], *qty(r), where(r)] for r in items],
                {"sheet_name": "Состав по исполнениям", "widths": [22, 26, 36, 34, *[10] * len(qh), 40]})
    if levels == "all":
        def total(r: dict[str, Any]) -> float | None:
            m = r.get("mass_kg")
            return None if m is None or r["section"] == "Сборочные единицы" else round(m * r["quantity"], 6)
        return (["Раздел", "Обозначение", "Наименование", "Кол. на изделие", "Материал", "Масса 1 шт., кг",
                 "Масса всего, кг", "Куда входит"],
                [[r["section"], r["designation"], r["name"], r["quantity"], r["material"], r.get("mass_kg"),
                  total(r), where(r)] for r in items],
                {"sheet_name": "Состав", "widths": [22, 26, 36, 10, 34, 12, 12, 40]})
    return (["Раздел", "Обозначение", "Наименование", "Кол.", "Материал"],
            [[r["section"], r["designation"], r["name"], r["quantity"], r["material"]] for r in items],
            {"sheet_name": "Состав", "widths": [22, 26, 36, 8, 34]})


def _register_embodiment_tool(mcp: MCPServer, app: App) -> None:
    @mcp.tool(annotations=EDIT, title="Embodiments", description=(
        "Embodiments (исполнения, ГОСТ 2.113) of a part/assembly. action=list: all with marking, number, mass. "
        "create: new embodiment with number like '01' (marking = base marking + '-01'); it becomes CURRENT. "
        "activate: make embodiment `index` current. delete (not 0) / renumber: `index` (+ number). Variable "
        "values, names, exclusions and properties set afterwards belong to the CURRENT embodiment only; a NEW "
        "variable made in an embodiment exists in that one only — create the part variables BEFORE the first "
        "embodiment. Creating is one Ctrl+Z; switching is not undoable (as in KOMPAS)."))
    async def embodiment(
        doc: Annotated[str, Field(description="Document handle")],
        action: Literal["list", "create", "activate", "delete", "renumber"] = "list",
        number: Annotated[str | None, Field(description="create / renumber: '01', '02'…")] = None,
        index: Annotated[int | None, Field(ge=0, description="activate / delete / renumber: index from list")] = None,
    ) -> CallToolResult:
        async def go():
            params = {"doc": doc, "action": action, "number": number, "index": index}
            if action == "list":
                return ok(await app.call("embodiment", params, timeout=60))
            return ok(await app.mutate("embodiment", doc, params, timeout=120))
        return await guarded(go)
