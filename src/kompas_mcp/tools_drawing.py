"""MCP tools for drawings: title block, views, sections, dimensions, position leaders, rebuild, view edits and
technical requirements. PLAN §5 #24."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp_types import CallToolResult
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .app import EDIT, App, DocHandle, fail, given, guarded, ok
from .confirm import ask_user, can_ask
from .errors import Code, KompasMcpError
from .handles import parse_doc
from .stamp_cells import CONFIRM_CELLS, cell_id, guard
from .tools_docs import check_saved_path

Point3 = Annotated[list[float], Field(min_length=3, max_length=3, description="[x, y, z] model mm")]


class PositionSpec(BaseModel):
    """One position leader for drw_add_positions."""
    # the docstring first: after model_config it was a bare string, not the schema's description (protocol 52 /
    # Б2 step 2: the format of a dimension never reached a client)
    model_config = ConfigDict(extra="forbid")     # perf 729d3f8: a misspelt key was dropped silently
    position: str | None = Field(None, min_length=1, max_length=10)
    object: str | None = Field(None, min_length=1, max_length=80)
    component: str | None = Field(None, min_length=1, max_length=160, description=(
        "the component's obj: handle‖ the server finds its VISIBLE point"))
    point: list[float] | None = Field(None, min_length=2, max_length=3)
    shelf: list[float] | None = Field(None, min_length=2, max_length=2, description="[x, y] sheet mm; default auto")


class DimensionSpec(BaseModel):
    """linear: p1, p2; diameter/radius: center, radius (model mm); angle: vertex + p1, p2.
    prefix/suffix: text around the value; a fraction: {{H7|g6}}."""
    model_config = ConfigDict(extra="forbid")
    kind: Literal["linear", "angle", "diameter", "radius", "thread", "roughness", "ordinate"] = "linear"
    of: str | None = Field(None, description="topo: cylinder face / circle edge -> ⌀ (R); side view: ⌀ across")
    between: list[str] | None = Field(None, min_length=2, max_length=2, description=(
        "two topo: faces, straight edges or vertices -> their distance"))
    centres: list[str] | None = Field(None, min_length=3, max_length=24, description=(
        "topo: holes as circles here -> a circle of centres + its ⌀"))
    offset_from: Literal["contour", "points"] | None = Field(None, description=(
        "between: from the view outline (default) or the points"))
    p1: Point3 | None = Field(None, description="linear: point on an edge; angle: a point on the first line")
    vertex: Point3 | None = Field(None, description="angle: where the two lines meet")
    text: str | None = Field(None, max_length=40, description="roughness: 'Ra 1,6' (from the user)")
    tolerance: str | None = Field(None, max_length=8, description=(
        "fit, e.g. 'k6': deviations from KOMPAS's table (25347); from the user"))
    deviations: list[float] | None = Field(None, min_length=2, max_length=2, description="[upper, lower] mm")
    show: Literal["field", "deviations", "both"] | None = Field(None, description=(
        "field 'Ø30k6' | deviations | both"))
    method: Literal["any", "removal", "no_removal"] = Field(
        "removal", description="roughness sign, ГОСТ 2.309")
    arc_radius: float = Field(20.0, gt=0, description="angle: radius of the dimension arc, sheet mm")
    text_on_line: bool | None = Field(None, description="текст НА размерной линии (false: над ней)")
    arrow_pos: Literal["inside", "outside", "auto"] | None = Field(None, description="стрелки внутри/снаружи/авто")
    text_pos: Literal["on_line", "parallel_in_cut", "horizontal_in_cut"] | None = Field(None, description=(
        "текст вдоль линии или в разрезе"))
    text_type: Literal["auto", "manual", "shelf"] | None = Field(None, description="«на полке» = shelf")
    text_base: Literal["center", "p1", "p2", "common_base", "first_common_base"] | None = Field(None, description=(
        "текст вдоль линии (2.307)"))
    p2: Point3 | None = Field(None, description=(
        "linear: the second point; ordinate: the BASE point (the vertical distance p1 − p2)"))
    orientation: Literal["auto", "horizontal", "vertical", "aligned"] = "auto"
    offset: float | None = Field(None, description=(
        "sheet mm to the line, default 10 (of on a side view: 0); + up/right, − down/left"))
    diameter_sign: bool = False
    center: Point3 | None = None
    radius: float | None = Field(None, gt=0)
    angle: float = 45.0
    thread: str | None = Field(None, max_length=20, description=(
        "FROM THE MODEL (inspect_model), e.g. 'M10'; center = the axis point where the hole is a circle; "
        "side view: linear between the thread lines‖ ГОСТ 2.311"))
    thread_tolerance: str | None = Field(None, max_length=8, description="thread: e.g. '6H', '6g' (from the user)")
    prefix: str | None = Field(None, max_length=40)
    suffix: str | None = Field(None, max_length=40, description="after the value; a fraction: {{H7|g6}}")
    text_under: str | None = Field(None, max_length=40, description="text UNDER the dimension line ('4 отв.')")
    value_text: str | None = Field(None, max_length=20, description=(
        "a number over the measured one — only when the user says so"))

    @model_validator(mode="after")
    def _need(self) -> DimensionSpec:
        if (self.of or self.centres) and self.kind == "linear":
            self.kind = "diameter"
        if self.centres and (self.of or self.kind != "diameter"):
            raise ValueError("centres is for diameter, without of")
        if self.of and self.kind not in ("diameter", "radius"):
            raise ValueError("of is for diameter / radius")
        if self.between and self.kind != "linear":
            raise ValueError("between is for linear")
        if self.kind == "linear" and not self.between and (self.p1 is None or self.p2 is None):
            raise ValueError("linear needs p1 and p2 (or between)")
        if self.kind == "roughness" and (self.p1 is None or not self.text):
            raise ValueError("roughness needs p1 (a model point on the surface's edge in this view) and text")
        if self.kind == "angle" and (self.vertex is None or self.p1 is None or self.p2 is None):
            raise ValueError("angle needs vertex, p1 and p2")
        if self.kind in ("diameter", "radius") and not (self.of or self.centres) and (
                self.center is None or self.radius is None):
            raise ValueError(f"{self.kind} needs center and radius (or of)")
        if self.kind == "thread" and (self.center is None or not self.thread):
            raise ValueError("thread needs center and thread (the designation from the model)")
        if self.thread and self.kind not in ("thread", "linear"):
            raise ValueError("thread is for kind thread, or linear between the two lines of a thread seen from the "
                             "side")
        return self


def register_drawing_tools(mcp: MCPServer, app: App) -> None:
    """drw_set_stamp … drw_rebuild (the first block of drawing tools in the tool list)."""
    policy = app.policy

    @mcp.tool(annotations=EDIT, title="Fill title block")
    async def drw_set_stamp(
        doc: DocHandle,
        cells: Annotated[dict[str, str], Field(description=(
            "{cell: text}. cell = KOMPAS cell number ('110') or alias: name, designation, material, mass, scale, "
            "sheet, sheets, organization, developer, checker, tech_control, norm_control, approved, *_date, "
            "*_sign, litera1-3, change_mark/sheet/doc/sign/date; doc_code ('СБ', 'ВО', 'МЭ' — ГОСТ Р 2.102) and "
            "doc_name ('Сборочный чертеж') go after the model's designation and name. Empty {} only reads the "
            "current values."))],
        sheet: Annotated[int, Field(ge=0, description="sheet index")] = 0,
        refresh: Annotated[bool, Field(description="rebuild views so associative cells update")] = True,
        mass_unit: Annotated[Literal["g", "kg"] | None, Field(description=(
            "the unit of the mass cell («25,44 г»); a setting of the drawing, give cells {} with it"))] = None,
        mass_digits: Annotated[int | None, Field(ge=0, le=6, description="decimals of the mass cell")] = None,
        confirmed_by_user: Annotated[bool, Field(description=(
            "true ONLY when the user gave these exact names, dates, литера or change entries in this conversation "
            "(used when the client cannot show the server's own confirmation dialog)"))] = False,
        ctx: Context = None,  # type: ignore[assignment]  # injected by the MCP server
    ) -> CallToolResult:
        """Fill title-block (основная надпись) cells that have no source in the model. In a drawing with
        associative views, name/designation/material/mass come from the model and are refused (mass «См. табл.» of a
        group drawing is taken) — set them with
        part_set_properties / material_pick and call this with refresh=true. Names, dates, литера, change entries
        are confirmed by the user (the client's confirmation dialog when it has one); signatures and the archive
        graphs are never written by the AI. Values are read back."""
        confirmed_by: Any = None
        needs = [k for k in cells if cell_id(k) in CONFIRM_CELLS]
        if needs and can_ask(ctx) and not guard(cells, True, policy.enterprise)[0]:
            # the server asks the user itself; the model's flag does not count then (ESKD set review, item 2)
            shown = "; ".join(f"{k} = «{cells[k]}»" for k in needs)
            try:
                confirmed_by = await ask_user(ctx, f"Вписать в основную надпись: {shown}?")
            except KompasMcpError as e:
                return fail(e)
            if confirmed_by is not None and not isinstance(confirmed_by, str):
                return confirmed_by                    # InputRequiredResult: the client asks and retries
        if confirmed_by is None and needs and confirmed_by_user:
            confirmed_by = "model_flag"                # the client has no dialog: the model's word, logged as such

        async def go():
            if not cells and mass_unit is None and mass_digits is None:
                return ok(await app.call("stamp_get", {"doc": doc, "sheet": sheet}, timeout=60))
            forbidden, confirm = guard(cells, confirmed_by is not None, policy.enterprise,
                                       policy.require_human_confirm and confirmed_by != "elicitation")
            if forbidden:
                raise KompasMcpError(Code.CONFIRMATION_REQUIRED,
                                     f"cells {forbidden} are filled by people (signatures always; Т.контр., Н.контр., "
                                     "Утв., литера under this policy)", hint="ask the user to fill them in KOMPAS")
            if confirm:
                raise KompasMcpError(Code.CONFIRMATION_REQUIRED,
                                     f"cells {confirm} (people, dates, литера, changes) need the user's own words",
                                     hint=("under this policy the user fills them in KOMPAS"
                                           if policy.require_human_confirm else
                                           "ask the user for these exact values, then call again with "
                                           "confirmed_by_user=true"))
            fmt = {k: v for k, v in (("mass_unit", mass_unit), ("mass_digits", mass_digits)) if v is not None}
            res = await app.mutate("drw_set_stamp", doc, {"cells": cells, "sheet": sheet, "refresh": refresh, **fmt},
                                   confirmed_by=confirmed_by)
            if confirmed_by:
                res["confirmed_by"] = confirmed_by
            return ok(res)
        return await guarded(go)

    @mcp.tool(annotations=EDIT, title="Create drawing views")
    async def drw_create_views(
        doc: DocHandle,
        model_path: Annotated[str | None, Field(description="saved .m3d/.a3d inside the allowed roots (not with "
                                                            "blank)")] = None,
        views: Annotated[list[Literal["front", "top", "left", "right", "bottom", "rear", "iso", "dimetric",
                                      "flat"]], Field(
            description=("standard projections; front = the MAIN view (required), the others around it (ЕСКД "
                         "layout: top below, left to the right of it). flat (alone): a sheet part's «Развертка» "
                         "seen from main, bend lines on"))]
        = ["front", "top", "left"],  # noqa: B006
        main: Annotated[Literal["front", "rear", "top", "bottom", "left", "right"], Field(description=(
            "the side of the model on the main view, e.g. 'bottom' + views=['front'] = one view «Снизу»"))] = "front",
        scale: Annotated[float | Literal["auto"], Field(description=(
            "ГОСТ 2.302: 1, 0.5, 0.4, 0.25, 2, 2.5, 4 … or 'auto' (1:1 if the views with room for dimensions fit "
            "the sheet, a small part is enlarged, else the nearest smaller scale; the user decides — recommend, "
            "then confirm)"))] = 1.0,
        x: Annotated[float | None, Field(description=(
            "front view origin on the sheet, mm; leave x and y out to centre the views in the free field"))] = None,
        y: Annotated[float | None, Field(description="front view origin on the sheet, mm")] = None,
        gap: Annotated[float, Field(ge=0, description="distance between views, mm (25: two rows of dimensions)")]
        = 25.0,
        centerlines: bool = True,
        alone: Annotated[bool, Field(description=(
            "each view on its own: no projection link, any side (no front needed), left to right from x, y"))]
        = False,
        blank: Annotated[bool, Field(description=(
            "ONE view without a model («Новый вид», hand drafting) at x, y with `scale`; draw into it with "
            "drw_draw(view=N); no model_path"))] = False,
        tangent_edges: Annotated[bool, Field(description=(
            "«Линии переходов — Показывать» on every view (fillet edges). Set it HERE:‖ KOMPAS does not take it later "
            "on the linked and iso views of the set"))] = False,
        hidden_lines: Annotated[bool, Field(description=(
            "«Невидимые линии — Показывать» on every view; KOMPAS draws them only at creation"))] = False,
    ) -> CallToolResult:
        """Add standard ASSOCIATIVE views of a saved model to a drawing (they follow model changes), with centre
        lines. Check the layout with view_capture.‖ Sections: drw_add_section. Dimensions: drw_add_dimension."""
        async def go():
            if blank:
                if model_path or isinstance(scale, str):
                    raise KompasMcpError(Code.VALIDATION, "blank takes no model_path and a numeric scale")
                return ok(await app.mutate("drw_blank_view", doc, {"x": x, "y": y, "scale": scale}))
            if not model_path:
                raise KompasMcpError(Code.VALIDATION, "model_path is needed (or blank=true for a view without one)")
            real = app.path(model_path, write=False)
            return ok(await app.mutate("drw_create_views", doc, {
                "model_path": str(real), "views": views, "scale": scale, "x": x, "y": y, "gap": gap,
                "centerlines": centerlines, **({"main": main} if main != "front" else {}),
                **({"alone": True} if alone else {}), **({"tangent_edges": True} if tangent_edges else {}),
                **({"hidden_lines": True} if hidden_lines else {})},
                timeout=300))
        return await guarded(go)

    @mcp.tool(annotations=EDIT, title="Add section")
    async def drw_add_section(
        doc: DocHandle,
        base_view: Annotated[int, Field(ge=1, description="number of an associative view (from drw_create_views)")],
        line: Annotated[list[float] | None, Field(min_length=4, max_length=16, description=(
            "cut_view / cross_section: cutting line in the base view, model mm from the model origin: [x1, y1, x2, "
            "y2] (e.g. a flange axis on its front view: [-80, 0, 80, 0]), more points = stepped. half: the axis"))]
        = None,
        letter: Annotated[str, Field(max_length=3, description="designation letter (ГОСТ 2.305: А, Б, В …)")]
        = "А",
        kind: Annotated[Literal["cut_view", "cross_section", "detail", "arrow", "local", "half", "in_place",
                                "section", "cut"], Field(description=(
            "cut_view = разрез; cross_section = сечение (the cut face only); arrow = вид по стрелке (line = the "
            "arrow, tail to tip); detail = выносной элемент (needs "
            "center, radius, scale). In the base view itself, by a plane through `through` (another view must "
            "show the depth; centre lines vanish in the cut — give axes): local = местный разрез (contour, or "
            "center + radius); half = half view + half section (line = symmetry axis, side); in_place = the whole "
            "view. Old: section, cut"))] = "cut_view",
        look: Annotated[Literal["up", "down", "left", "right"] | None, Field(description=(
            "cut_view / cross_section: where the arrows look on the sheet"))] = None,
        hidden_lines: Annotated[bool | None, Field(description=(
            "cut_view/cross_section: section hidden lines‖ only if made with them"))] = None,
        through: Annotated[list[float] | None, Field(min_length=3, max_length=3, description=(
            "local/half/in_place: MODEL point x,y,z (default origin)"))] = None,
        contour: Annotated[list[list[float]] | None, Field(min_length=3, max_length=40, description=(
            "local: closed outline [[x, y], …] in the view, model mm"))] = None,
        contour_model: Annotated[list[list[float]] | None, Field(min_length=3, max_length=40, description=(
            "local: outline as MODEL points [x,y,z]‖ through the view's own projection (its "
            "axes are not obvious: pass 76 hatched the wrong area)"))] = None,
        side: Annotated[Literal["below", "above", "left", "right"] | None, Field(description=(
            "half: cut side (default below / right of the axis)"))] = None,
        axes: Annotated[list[list[float]] | None, Field(max_length=10, description=(
            "local / half / in_place: axis lines [[x1, y1, x2, y2], …] in the view, model mm"))] = None,
        center: Annotated[list[float] | None, Field(min_length=2, max_length=2, description=(
            "detail / local: [x, y] model mm in the base view, the middle of the small element"))] = None,
        radius: Annotated[float | None, Field(gt=0, description="detail / local: circle radius, model mm")] = None,
        scale: Annotated[float | None, Field(gt=0, description=(
            "detail: ГОСТ 2.302 enlargement larger than the base view's (2, 2.5, 4, 5, 10 …)"))] = None,
        x: Annotated[float | None, Field(description=(
            "sheet mm of the new view (detail: its centre; default right of the base view); a section: BOTH x "
            "and y place it freely, else it stays in projection link with its base"))] = None,
        y: Annotated[float | None, Field(description="sheet position of the new view, mm")] = None,
    ) -> CallToolResult:
        """Cutting line A-A (straight or stepped) on an associative view and the section view (разрез) or
        cross-section (сечение) built from it in the base view's scale; a detail view (выносной элемент «А (4:1)»);
        or a section inside the view: local, half view + half section, the whole view. One Ctrl+Z. Check the result
        with view_capture."""
        async def go():
            parse_doc(doc, app.sup.gen)             # a stale handle is reported before argument errors
            if kind == "detail":
                if center is None or radius is None or scale is None:
                    raise KompasMcpError(Code.VALIDATION, "kind=detail needs center, radius and scale")
                return ok(await app.mutate("drw_add_detail", doc, {
                    "base_view": base_view, "center": center, "radius": radius, "scale": scale, "letter": letter,
                    "x": x, "y": y}, timeout=300))
            if kind == "arrow":
                if line is None:
                    raise KompasMcpError(Code.VALIDATION, "kind=arrow needs line = [tail x, y, tip x, y]")
                return ok(await app.mutate("drw_add_arrow_view", doc, {
                    "base_view": base_view, "line": line, "letter": letter, "x": x, "y": y}, timeout=300))
            if kind in ("local", "half", "in_place"):
                return ok(await app.mutate("drw_add_local_cut", doc, {
                    "base_view": base_view, "mode": kind, "through": through, "contour": contour, "center": center,
                    "radius": radius, "line": line, "side": side, "axes": axes,
                    **({"contour_model": contour_model} if contour_model else {})}, timeout=300))
            if line is None:
                raise KompasMcpError(Code.VALIDATION, f"kind={kind} needs line = [x1, y1, x2, y2]")
            internal = "cut" if kind in ("cross_section", "cut") else "section"
            return ok(await app.mutate("drw_add_section", doc, {
                "base_view": base_view, "line": line, "letter": letter, "kind": internal, "x": x, "y": y,
                **({"look": look} if look else {}),
                **({"hidden_lines": hidden_lines} if hidden_lines is not None else {})}, timeout=300))
        return await guarded(go)

    @mcp.tool(annotations=EDIT, title="Add dimensions")
    async def drw_add_dimension(
        doc: DocHandle,
        view: Annotated[int, Field(ge=1, description="number of an associative view (from drw_create_views)")],
        dimensions: Annotated[list[DimensionSpec], Field(max_length=50)] = [],  # noqa: B006 (pydantic copies it)
        from_model: Annotated[bool, Field(description=(
            "also put the model's own sketch and operation dimensions this view shows in true length‖ (each size "
            "once; the rest listed in from_model.skipped)"))] = False,
        variables: Annotated[list[str] | None, Field(max_length=50, description=(
            "from_model: only the dimensions driven by these variables"))] = None,
    ) -> CallToolResult:
        """Dimensions on a view: by model objects (of, between, centres), by MODEL points on real edges/vertices, or
        from_model=true (the model's own). Binds and follows the model (result `associative`). Placement per
        ГОСТ 2.307: text_on_line, arrow_pos, text_pos, text_type, text_base. One Ctrl+Z; check with view_capture."""
        async def go():
            if not dimensions and not from_model:
                raise KompasMcpError(Code.VALIDATION, "give dimensions or from_model=true")
            params: dict = {"view": view, "dimensions": [s.model_dump(exclude_none=True) for s in dimensions]}
            if from_model:
                params.update(from_model=True, **({"variables": variables} if variables else {}))
            return ok(await app.mutate("drw_add_dimension", doc, params, timeout=300))
        return await guarded(go)

    @mcp.tool(annotations=EDIT, title="Draw 2D geometry and text", description=(
        "Lines, rectangles, circles, arcs, polylines, texts on a drawing or fragment, SHEET mm (view 0 = the "
        "sheet, or a view number): line x1,y1,x2,y2 | rect x,y,w,h | circle xc,yc,r | arc xc,yc,r,a1,a2,ccw? | "
        "polyline points | ellipse xc,yc,a,b,angle? | polygon xc,yc,r,count,angle?,outside? | point x,y | "
        "axis x1,y1,x2,y2 (осевая) | centre x,y or of=ref (follows the circle) | xline x,y,angle (infinite "
        "auxiliary) | spline points (poles),degree?,weights? | "
        "dim_linear x1,y1,x2,y2 (measured),x3,y3 (line),orientation? | dim_diameter / dim_radius of (ref),angle? | "
        "dim_angle of [ref, ref] (the order picks the sector),radius? (dims: prefix?,suffix?,text_under?,value_text?,"
        "variable?+value? = a driving size) | "
        "constraint kind (horizontal|vertical|fix|coincident|point_on|parallel|equal_radius|tangent…),of [refs],"
        "index? (point numbers) | insert file (.frw) or ugo or fragment,x,y,angle?,scale?,variables? "
        "{external: value},refdes?,name?,pins? (УГО) | "
        "text x,y,text,height?,angle? | "
        "leader x1,y1 (arrow),x2,y2 (shelf),text,left? | rough x1,y1 (the point),x2,y2 (the sign),text,"
        "method? removal|no_removal|any (on a leader line) | marking x1,y1 (the point),x2,y2 (the sign),text "
        "(«п.3») | base x1,y1 (on the edge),letter,x2,y2?,of? | tolerance "
        "cells [sign,value,datum…],x,y (frame),x1,y1 (arrow) | detail xc,yc,r,letter,x2,y2? (mark only) | "
        "hatch points (closed polygon, sheet only),angle?,step?,"
        "outline? (drawn by default); style main|thin|axis|dashed|thick; layer? (name, any object). In the field "
        "only; the answer has refs.‖ УГО on a scheme: insert with refdes (R1), name (its ПЭ3 line), pins {name: "
        "[x, y]} (pin ends in the fragment's own mm) — kept on the insertion; draw the designator text yourself; "
        "inspect_model of the drawing gives scheme: elements and nets (pins joined by line segments, an end on a "
        "pin or a wire); spec_create(form=pe3, assembly=the drawing) its ПЭ3. ugo «section: name» of the "
        "KOMPAS-Электрик base (select kind=ugo finds it) instead of file: the symbol and its pins from the base; "
        "fragment «ELECTRO.LFR|folder|name» — of a KOMPAS library (select kind=fragment). table x,y (top-left),rows "
        "(cells as strings, a line break inside a cell is its next line),widths (mm, rounded to 1 mm),row_h? (8) — "
        "a drawing table on the SHEET: a таблица исполнений (ГОСТ 2.113), a таблица параметров and the like; the "
        "rows go DOWN from x, y."))
    async def drw_draw(
        doc: DocHandle,
        view: Annotated[int, Field(ge=0, description="0 = the sheet")],
        objects: Annotated[list[dict[str, Any]], Field(min_length=1, max_length=100)],
    ) -> CallToolResult:
        async def go():
            # perf 977ad9a P2: the file of an insert goes through the allowed roots (and un-hides a redacted path)
            objs = [{**o, "file": str(app.path(o["file"], write=False))}
                    if isinstance(o, dict) and o.get("type") == "insert" and isinstance(o.get("file"), str) else o
                    for o in objects]
            return ok(await app.mutate("drw_draw", doc, {"view": view, "objects": objs}, timeout=300))
        return await guarded(go)

    @mcp.tool(annotations=EDIT, title="Draw a datum")
    async def drw_add_base(
        doc: DocHandle,
        view: Annotated[int, Field(ge=0, description="view number; 0 = the sheet")],
        letter: Annotated[str, Field(min_length=1, max_length=2, description="А, Б, В … — от конструктора")],
        at: Annotated[list[float], Field(min_length=2, max_length=2,
                                         description="точка треугольника на ребре, мм листа")],
        letter_at: Annotated[list[float] | None, Field(min_length=2, max_length=2, description=(
            "рамка буквы [x, y]; по умолчанию 8 мм ниже точки"))] = None,
        of: Annotated[int | None, Field(description="ref линии вида, на которой стоит база (из drw_draw)")] = None,
    ) -> CallToolResult:
        """A datum «база А» (ГОСТ 2.308): the blackened triangle at `at` and the letter in its frame; read back — the
        letter KOMPAS keeps and the triangle's point. The letter is the designer's, the server assigns nothing."""
        async def go():
            parse_doc(doc, app.sup.gen)
            params: dict = {"view": view, "letter": letter, "at": at}
            if letter_at is not None:
                params["letter_at"] = letter_at
            if of is not None:
                params["of"] = of
            return ok(await app.mutate("drw_add_base", doc, params, timeout=180))
        return await guarded(go)

    @mcp.tool(annotations=EDIT, title="Draw a tolerance frame")
    async def drw_add_geom_tolerance(
        doc: DocHandle,
        view: Annotated[int, Field(ge=0, description="view number; 0 = the sheet")],
        sign: Annotated[str, Field(min_length=1, max_length=3, description="знак ГОСТ 2.308: ⊥, ∥, ⌭, ⌒, ⇾ …")],
        value: Annotated[str, Field(min_length=1, max_length=12, description="число, мм: «0,1», «0,02/⌀»")],
        at: Annotated[list[float], Field(min_length=2, max_length=2, description="левый верх рамки, мм листа")],
        arrow_at: Annotated[list[float], Field(min_length=2, max_length=2, description="точка стрелки, мм листа")],
        bases: Annotated[list[str] | None, Field(max_length=3, description=(
            "буквы баз, на которые ссылается рамка"))] = None,
    ) -> CallToolResult:
        """A form / position tolerance frame (ГОСТ 2.308): the cells sign, value and the datum letters — the frame
        stands at `at`, its arrow touches `arrow_at`; read back (the cells as KOMPAS keeps them). Values are the
        designer's."""
        async def go():
            parse_doc(doc, app.sup.gen)
            return ok(await app.mutate("drw_add_geom_tolerance", doc, {
                "view": view, "sign": sign, "value": value, "at": at, "arrow_at": arrow_at,
                **({"bases": bases} if bases else {})}, timeout=180))
        return await guarded(go)

    @mcp.tool(annotations=EDIT, title="Add position leaders")
    async def drw_add_positions(
        doc: DocHandle,
        view: Annotated[int, Field(ge=0, description=(
            "number of an associative view of the ASSEMBLY; a drawing with its own specification: a view with no "
            "model or 0 (the sheet)"))],
        items: Annotated[list[PositionSpec] | None, Field(min_length=1, max_length=100, description=(
            "position = number from spec_create rows; point = a model point on a VISIBLE face of that component "
            "(assembly coordinates, mm). A view with no model / the sheet (view 0): object = designation, name or "
            "position of an object of the drawing's own spec, point = [x, y] sheet mm"))] = None,
        side: Annotated[Literal["right", "left", "top", "bottom", "auto"], Field(description=(
            "where the shelves stand; auto: each on the side (left / right) of the view its arrow is nearer to"))]
        = "right",
        gap: Annotated[float, Field(gt=0, description="distance between shelves, sheet mm")] = 10.0,
        offset: Annotated[float, Field(ge=0, description="shelf distance from the view, sheet mm")] = 15.0,
        clear: Annotated[bool, Field(description=(
            "delete placed leaders‖ no items = only clear"))] = False,
        across_views: Annotated[bool, Field(description=(
            "‖ each item on the first view that SHOWS its component (items need component)"))] = False,
        refdes: Annotated[Literal["top", "bottom"] | None, Field(description=(
            "instead of items: designators of a printed board unit (components' «Обозначение») in the centre of "
            "each component on this view, board side top|bottom‖ (layer «Позиционные обозначения», text 2.5)"))]
        = None,
    ) -> CallToolResult:
        """Position leaders (ГОСТ Р 2.109-2023) on an assembly drawing: shelves lined up in one column/row beside
        the view, ordered so the leader lines do not cross; one Ctrl+Z. Check with view_capture."""
        async def go():
            if (items is None) == (refdes is None) and not clear:
                raise KompasMcpError(Code.VALIDATION, "give items or refdes (one of them), or clear=true alone")
            args: dict[str, Any] = {"view": view, "side": side, "gap": gap, "offset": offset}
            if clear:
                args["clear"] = True
            if across_views:
                args["across_views"] = True
            if refdes:
                args["refdes"] = refdes
            elif items:
                args["items"] = [i.model_dump(exclude_none=True) for i in items]
            return ok(await app.mutate("drw_add_positions", doc, args, timeout=300))
        return await guarded(go)

    @mcp.tool(annotations=EDIT, title="Rebuild drawing")
    async def drw_rebuild(
        doc: DocHandle | None = None,
        save: Annotated[bool, Field(description="save unsaved drawing changes first (only after the user agreed)")]
        = False,
        files: Annotated[list[str] | None, Field(max_length=30, description=(
            "instead of doc: saved drawings, rebuilt in one JOB, left OPEN UNSAVED (project_check where_used "
            "drawing_paths)"))] = None,
    ) -> CallToolResult:
        """Update a saved drawing after its model changed: reopens it so the associative views AND dimension
        values follow the saved model. Save the model first. Returns the changed dimensions and
        `unbound_dimensions`: their edge/face was replaced, they keep the OLD value — re-add them or tell the
        user."""
        async def go():
            if files:
                if doc or save:
                    raise KompasMcpError(Code.VALIDATION, "files goes without doc and save (a drawing with unsaved "
                                         "changes is reported, not saved)")
                return ok(await rebuild_many(files))
            if not doc:
                raise KompasMcpError(Code.VALIDATION, "give doc, or files")
            if save:
                await check_saved_path(app, doc)
            return ok(await app.mutate("drw_rebuild", doc, {"save": save}, timeout=300))

        async def rebuild_many(paths: list[str]) -> dict[str, Any]:
            """Plan 09 п. 3.6: every drawing a model change touches, one job, one report row each."""
            items = [{"file": str(app.path(p, write=False))} for p in paths]

            async def run(it: dict[str, Any]) -> dict[str, Any]:
                h = (await app.call("doc_open", {"path": it["file"], "read_only": False}, timeout=120))
                handle = h["document"]["doc"]
                r = await app.mutate("drw_rebuild", handle, {"save": False}, timeout=300)
                keep = {k: r[k] for k in ("changed_dimensions", "unbound_dimensions", "lost_binding", "warnings")
                        if r.get(k)}
                return {"doc": r.get("document", {}).get("doc", handle), **keep, "left_open": True,
                        "unsaved": bool(r.get("unsaved"))}
            async def done(job: Any) -> dict[str, Any]:
                """perf cf895c5: the drawings stay open with their models — say how many, KOMPAS's memory grows."""
                try:
                    n = len((await app.call("doc_list", {}, timeout=30)).get("documents") or [])
                except KompasMcpError:
                    return {}
                return {"open_documents": n, "note": f"{n} document(s) open in KOMPAS: review the rebuilt drawings, "
                        "then save (doc_save, with the user's word) or close them"}
            job = app.jobs.start("drw_rebuild", items, run, on_done=done)
            job = await app.jobs.wait(job.id, 20)
            return job.view()
        return await guarded(go)


def register_drawing_edit_tools(mcp: MCPServer, app: App) -> None:
    """drw_view_edit and drw_tech_requirements: registered later, so they keep their place in the tool list."""
    @mcp.tool(annotations=EDIT, title="Move / scale view")
    async def drw_view_edit(
        doc: DocHandle,
        view: Annotated[int, Field(ge=0, description="view number (inspect_model lists them); 0 = the sheet, for "
                                                     "edit ops")],
        scale: Annotated[float | None, Field(gt=0, description="0.5 = 1:2, 2 = 2:1 (ГОСТ 2.302 scales)")] = None,
        x: Annotated[float | None, Field(description="view origin on the sheet, mm")] = None,
        y: Annotated[float | None, Field(description="view origin on the sheet, mm")] = None,
        angle: Annotated[float | None, Field(description="rotation, degrees counter-clockwise")] = None,
        name: Annotated[str | None, Field(max_length=100)] = None,
        breaks: Annotated[list[Annotated[list[float], Field(min_length=4, max_length=4)]] | None, Field(
            max_length=5, description=(
                "breaks of a long view (ГОСТ 2.305): each [x1, y1, x2, y2] = the REGION removed, model mm in the "
                "view, e.g. [120, 0, 240, 0] on a shaft along X; [] removes all. Given alone (no scale/x/y)"))]
        = None,
        delete: Annotated[list[int] | None, Field(max_length=100, description=(
            "remove these: `ref` of the view's dimensions, positions, cut_lines (inspect_model). Alone"))]
        = None,
        delete_view: Annotated[bool, Field(description=(
            "remove the view (another author's: with the user's agreement)"))] = False,
        hidden_lines: Annotated[bool | None, Field(description="show invisible lines (штриховые) of the model")]
        = None,
        projection_link: Annotated[bool | None, Field(description=(
            "false: out of projection link (then free to move and rotate)"))] = None,
        edit: Annotated[list[dict[str, Any]] | None, Field(max_length=50, description=(
            "change in place, alone: {ref, move: [dx, dy] (view mm: a linear dimension, a cutting line), angle (⌀ / "
            "R dimension line; a hatching), step (hatching), tolerance / deviations / show (as drw_add_dimension), "
            "placement (as drw_add_dimension: text_on_line, arrow_pos, text_pos, text_type, text_base), "
            "letter / look (a cutting line), extend [start, end] mm (an axis line), variables {name: value} (a "
            "fragment insertion), text (a leader / a text)}. Or, alone, on what "
            "drw_draw put on the sheet (view 0): {op: move "
            "refs dx dy | rotate refs x y angle | mirror refs x1 y1 x2 y2 copy? | trim refs(1) x1 y1 x2 y2 (cut out) | "
            "copy refs dx dy angle? scale? | layer name refs? box? kinds? visible? (to a layer; box = a frame "
            "x1 y1 x2 y2: the lines of the view inside it; show / hide) | explode refs "
            "(fragment insertions -> their objects)}, sheet mm"))] = None,
        tangent_edges: Annotated[bool | None, Field(description=(
            "«Линии переходов» of this view, alone; refused if KOMPAS keeps the old value (linked / iso views of "
            "a set: drw_create_views(tangent_edges))"))] = None,
        parametric: Annotated[bool | None, Field(description=(
            "view=0, alone: the sheet's «Параметризация» switch, read back (inspect_model: parametric_mode)"))] = None,
        caption: Annotated[bool | None, Field(description=(
            "alone: the view's heading («А-А (1:2)») shown / hidden; it stays hidden after a move and a rebuild"
        ))] = None,
        rotated_sign: Annotated[bool | None, Field(description=(
            "alone: the «⟲180°» sign of a turned view shown / hidden"))] = None,
        destroy: Annotated[bool, Field(description=(
            "alone: «Разрушить» the view of a model into plain geometry; no link to the model after"))] = False,
    ) -> CallToolResult:
        """Change a drawing view: scale, position, rotation, name, or its breaks — one Ctrl+Z; dimensions keep
        their values. All or nothing: what KOMPAS refuses (x of a view under the front one, rotating a projection
        view) puts the view back and is named. `also_moved` lists the views in projection link that followed.
        Warns when the view then sticks out of the sheet. Check the layout with view_capture. Fix a wrong
        dimension, leader, cutting line or view with edit or delete / delete_view, not by making the sheet again."""
        async def go():
            args = given(scale=scale, x=x, y=y, angle=angle, name=name, breaks=breaks, delete=delete,
                         hidden_lines=hidden_lines, projection_link=projection_link, edit=edit,
                         tangent_edges=tangent_edges, parametric=parametric, caption=caption,
                         rotated_sign=rotated_sign)
            if destroy:
                args["destroy"] = True
            if delete_view:
                args["delete_view"] = True
            return ok(await app.mutate("drw_view_edit", doc, {"view": view, **args}))
        return await guarded(go)

    @mcp.tool(annotations=EDIT, title="Technical requirements")
    async def drw_tech_requirements(
        doc: DocHandle,
        lines: Annotated[list[str] | None, Field(description="numbered lines, e.g. "
                                                             "'1. * Размеры для справок.' (no numbers when "
                                                             "numbered=true); a fraction: {{числитель|знаменатель}}; "
                                                             "[] = remove the TT")]
        = None,
        numbered: Annotated[bool, Field(description="KOMPAS numbers the lines itself: give them without numbers")]
        = False,
        general_roughness: Annotated[dict[str, Any] | None, Field(description=(
            "неуказанная шероховатость in the top right corner: {text: 'Ra 6,3', method: removal|no_removal|any, "
            "add_sign: true = «(√)»} — values from the user"))] = None,
    ) -> CallToolResult:
        """Replace the drawing's technical requirements (технические требования) with these lines and/or set the
        general roughness; read back. Heat treatment, coating, unspecified tolerances come from the user — a 3D
        model does not hold them."""
        async def go():
            args: dict[str, Any] = {}
            if numbered and not lines:
                raise KompasMcpError(Code.VALIDATION, "numbered goes with lines (the lines to number)")
            if lines is not None:          # plan 09 Х.5: [] removes the TT (it was dropped as «nothing given»)
                args["lines"] = lines
                if numbered:
                    args["numbered"] = True
            if general_roughness:
                args["general_roughness"] = general_roughness
            return ok(await app.mutate("drw_tech_requirements", doc, args))
        return await guarded(go)
