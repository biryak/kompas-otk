"""MCP tools of the INSTRUMENT-MAKING (electric) set — plan 10-И §10 / owner decision Р20 of 13.12.

The set is enabled by `KOMPAS_MCP_TOOLSETS=electric` (see policy.py) and is registered AFTER the mechanics tools, so the
mechanics `tools/list` stays byte-for-byte what it was and keeps its own budget (100 000 / 90 000 B). These tools have
their own budget, `ELECTRIC_TOOLS_BUDGET_B`, measured by `scripts/tools_size.py --set electric`.

They are thin wrappers over what the server already does: the ECAD exchange lives in `kompas_mcp.ecad` (pure Python, no
KOMPAS), the board unit is `asm_add_component`'s IDF path, the УГО search reads the KOMPAS-Электрик base. Nothing here
changes the mechanics operations or their arguments.
"""

from __future__ import annotations

from typing import Annotated, Any

from mcp.server import MCPServer
from mcp_types import CallToolResult
from pydantic import Field

from .app import DESTRUCTIVE, EDIT, READ, App, DocHandle, guarded, ok
from .errors import Code, KompasMcpError
from .tools_docs import confirm_overwrite


def _ecad_read(app: App, path: str, bom: str | None) -> dict[str, Any]:
    """IDF board and (optionally) its BOM, parsed in this process — no KOMPAS, so a bad dialect is a plain answer."""
    from .ecad.bom import BomError, parse_bom
    from .ecad.idf import IdfError, parse_board

    def fail(kind: str, e: Exception) -> KompasMcpError:
        return KompasMcpError(Code.VALIDATION, f"this is not a readable {kind}: {e}",
                              hint="IDF 3.0 board: .emn (или .brd); BOM: CSV/TSV/HTML из P-CAD, Protel, Altium, "
                                   "OrCAD, Mentor/Cadence")

    try:
        board = parse_board(path)
    except (IdfError, OSError, ValueError) as e:
        raise fail("IDF board", e) from None
    out: dict[str, Any] = {
        "board": {"path": path, "name": board.name, "units": board.units,
                  "thickness_mm": board.thickness_mm, "outline_points": len(board.outline),
                  "outline_owner": board.outline_owner,
                  "holes": len(board.holes),
                  "placements": len(board.placements),
                  "skipped_sections": board.skipped[:40],
                  "components": [{"refdes": p.refdes, "package": p.package, "part": p.part,
                                  "x_mm": p.x_mm, "y_mm": p.y_mm, "rotation_deg": p.rot_deg,
                                  "side": p.side}
                                 for p in board.placements[:400]]},
        "note": "a board unit is built by board_build(path, bom=…): it creates an assembly and adds the IDF board"}
    if bom:
        try:
            rows = parse_bom(bom)
        except (BomError, OSError, ValueError) as e:
            raise fail("BOM", e) from None
        from .backends.com_ecad import bom_vs_idf
        out["bom"] = {"path": bom, "dialect": rows.dialect, "rows": len(rows.rows),
                      "declared_count": rows.declared_count, "stated_total": rows.stated_total,
                      "skipped_columns": rows.skipped_columns[:20],
                      "without_refdes": len(rows.without_refdes),
                      "refdes": [r.refdes for r in rows.rows][:400],
                      "mismatches": bom_vs_idf(rows, board)[:200]}
    return out


def register_electric_tools(mcp: MCPServer, app: App) -> None:
    """The electric set: ECAD exchange, the board unit and the KOMPAS-Электрик symbol base."""

    @mcp.tool(annotations=READ, title="ECAD: read a board and its BOM")
    async def ecad_read(
        path: Annotated[str, Field(description="IDF 3.0 board: .emn / .brd inside the allowed roots")],
        bom: Annotated[str | None, Field(description=(
            "the BOM of the same board (CSV/TSV/HTML: P-CAD, Protel, Altium, OrCAD, Mentor/Cadence) — then the "
            "answer also compares the BOM footprint/value with the IDF package/part"))] = None,
    ) -> CallToolResult:
        """Read an ECAD board without KOMPAS: outline, thickness, holes, placements (refdes, package, part, x, y,
        rotation, side) and, with `bom`, the rows and the mismatches between BOM and IDF."""
        async def go():
            real = str(app.path(path, write=False))
            return ok(_ecad_read(app, real, str(app.path(bom, write=False)) if bom else None))
        return await guarded(go)

    @mcp.tool(annotations=EDIT, title="ECAD: build a printed board unit")
    async def board_build(
        path: Annotated[str, Field(description="IDF 3.0 board: .emn / .brd inside the allowed roots")],
        out_path: Annotated[str, Field(description=(
            "where the new assembly is SAVED (.a3d inside the allowed roots): the board part and the component "
            "bodies go to a folder next to it — KOMPAS needs the assembly saved before they can be written"))],
        bom: Annotated[str | None, Field(description="its BOM: component names by designator")] = None,
        models_dir: Annotated[str | None, Field(description=(
            "folder of component models matched by part / package name; the rest become bodies from the IDF library"))]
        = None,
        name: Annotated[str, Field(description="the board unit's name (empty: KOMPAS's own)", max_length=120)] = "",
        overwrite: Annotated[bool, Field(description="replace an existing .a3d (only after the user agreed)")] = False,
    ) -> CallToolResult:
        """Make a printed board unit from ECAD: a new assembly is saved to `out_path` and gets the IDF board (outline,
        holes, places and the package bodies) and, with `bom`, component names. The answer is the saved document handle
        and the receipt of the component (components, bodies, skipped parts)."""
        async def go():
            real = app.path(path, write=False)
            target = app.path(out_path, write=True)
            if target.suffix.lower() != ".a3d":
                raise KompasMcpError(Code.VALIDATION, "out_path must end with .a3d (an assembly)")
            confirm_overwrite(app.policy, str(target), overwrite)
            created = await app.call("doc_create", {"kind": "assembly"}, timeout=60)
            doc = created["document"]["doc"]
            saved = await app.mutate("doc_save", doc, {"path": str(target)}, timeout=180)
            doc = saved["document"]["doc"]
            args: dict[str, Any] = {"path": str(real)}
            if bom:
                args["bom"] = str(app.path(bom, write=False))
            if models_dir:
                args["models_dir"] = str(app.path(models_dir, write=False))
            res = await app.mutate("asm_add_component", doc, args, timeout=600)
            if name:
                await app.mutate("part_set_properties", doc, {"name": name}, timeout=60)
            res.pop("backend", None)
            return ok({"document": doc, **res,
                       "note": "the board unit is saved; its components stay links to the files in the folder next "
                               "to it"})
        return await guarded(go)

    @mcp.tool(annotations=READ, title="KOMPAS-Электрик: find a УГО symbol")
    async def ugo_find(
        query: Annotated[str, Field(min_length=1, max_length=80, description=(
            "what to find in the KOMPAS-Электрик base: a name or a part of it («резистор», «КМОП», «ГОСТ 2.728»)"))],
    ) -> CallToolResult:
        """Search the local KOMPAS-Электрик symbol base (bdk_SQLite.db, read-only) for a УГО: name, group and whether
        the server can draw it — the handle goes to drw_draw insert (ugo=…). Nothing is inserted by this call."""
        async def go():
            from .tools_core import _ugo_search
            return ok(_ugo_search(query))
        return await guarded(go)

    @mcp.tool(annotations=EDIT, title="ECAD: export the board back to IDF")
    async def ecad_export_idf(
        doc: DocHandle,
        out_path: Annotated[str, Field(description="the .emn file to write (inside the allowed roots); the IDF "
                                                  "library .emp is written next to it")],
        overwrite: Annotated[bool, Field(description="replace an existing file (only after the user agreed)")] = False,
    ) -> CallToolResult:
        """Write a printed board unit back to ECAD: outline, holes and places as they are in KOMPAS now, plus the
        package library next to it. The document is not changed."""
        async def go():
            real = app.path(out_path, write=True)
            if real.suffix.lower() != ".emn":
                raise KompasMcpError(Code.VALIDATION, "out_path must end with .emn (IDF 3.0 board file)")
            confirm_overwrite(app.policy, str(real), overwrite)
            res = await app.call("export_one", {"doc": doc, "fmt": "idf", "out_path": str(real),
                                                "verify": True, "author": "", "organization": ""}, timeout=300)
            res.pop("backend", None)
            return ok(res)
        return await guarded(go)

    @mcp.tool(annotations=DESTRUCTIVE, title="Перечень элементов (ПЭ3)")
    async def pe3_create(
        path: Annotated[str, Field(description="new .cdw for the ПЭ3 tables (inside the allowed roots)")],
        assembly: Annotated[DocHandle | None, Field(description=(
            "the board unit (or a scheme drawing: its УГО with refdes) the designators come from"))] = None,
        bom: Annotated[str | None, Field(description="a BOM file instead of assembly")] = None,
        overwrite: Annotated[bool, Field(description="replace an existing file (only after the user agreed)")] = False,
    ) -> CallToolResult:
        """Перечень элементов по ГОСТ 2.701-2008, форма 1: tables on A4 sheets of a new .cdw from the assembly's
        designators (or a BOM). The rows are shown in the answer — check them against asm_bom."""
        async def go():
            real = app.path(path, write=True)
            if real.suffix.lower() != ".cdw":
                raise KompasMcpError(Code.VALIDATION, "path must end with .cdw")
            confirm_overwrite(app.policy, str(real), overwrite)
            args: dict[str, Any] = {"path": str(real), "assembly": assembly,
                                    "bom": str(app.path(bom, write=False)) if bom else None}
            return ok(await app.call("pe3_create", args, timeout=300, mutating=True))
        return await guarded(go)

    @mcp.tool(annotations=DESTRUCTIVE, title="Ведомость покупных изделий (ВП)")
    async def vp_create(
        path: Annotated[str, Field(description="new .cdw for the ВП tables (inside the allowed roots)")],
        assembly: Annotated[DocHandle | None, Field(description="the board unit the designators come from")] = None,
        bom: Annotated[str | None, Field(description="a BOM file instead of assembly")] = None,
        where: Annotated[str | None, Field(description="«Куда входит» — the designation of the unit, on the user's "
                                                       "words")] = None,
        overwrite: Annotated[bool, Field(description="replace an existing file (only after the user agreed)")] = False,
    ) -> CallToolResult:
        """Ведомость покупных изделий по ГОСТ Р 2.106-2019, форма 5: tables on A3 sheets of a new .cdw."""
        async def go():
            real = app.path(path, write=True)
            if real.suffix.lower() != ".cdw":
                raise KompasMcpError(Code.VALIDATION, "path must end with .cdw")
            confirm_overwrite(app.policy, str(real), overwrite)
            args: dict[str, Any] = {"path": str(real), "assembly": assembly,
                                    "bom": str(app.path(bom, write=False)) if bom else None, "where": where}
            return ok(await app.call("vp_create", args, timeout=300, mutating=True))
        return await guarded(go)

    @mcp.tool(annotations=DESTRUCTIVE, title="Таблица соединений (ТЭ4)")
    async def te4_create(
        path: Annotated[str, Field(description="new .cdw for the ТЭ4 tables (inside the allowed roots)")],
        assembly: DocHandle,
        wire_data: Annotated[str, Field(description="«Данные провода» (марка, сечение) of every wire, on the user's "
                                                    "words", max_length=200)] = "",
        overwrite: Annotated[bool, Field(description="replace an existing file (only after the user agreed)")] = False,
    ) -> CallToolResult:
        """Таблица соединений ГОСТ 2.702-2011 п. 5.4.24 of a scheme drawing: the wires come from the drawing's nets."""
        async def go():
            real = app.path(path, write=True)
            if real.suffix.lower() != ".cdw":
                raise KompasMcpError(Code.VALIDATION, "path must end with .cdw")
            confirm_overwrite(app.policy, str(real), overwrite)
            return ok(await app.call("te4_create", {"path": str(real), "assembly": assembly,
                                                    "wire_data": wire_data}, timeout=300, mutating=True))
        return await guarded(go)

    @mcp.tool(annotations=READ, title="Harness: check the wires")
    async def harness_check(
        assembly: DocHandle,
    ) -> CallToolResult:
        """The wires of a harness assembly and their connection points: designator, both ends, length (by the route),
        plus what the server could not pair. Reads the model, changes nothing."""
        async def go():
            rep = await app.call("inspect_model", {"doc": assembly, "sections": ["harness"]}, timeout=120)
            return ok({"assembly": assembly, "harness": rep.get("harness"), "warnings": rep.get("warnings") or []})
        return await guarded(go)

    @mcp.tool(annotations=DESTRUCTIVE, title="Harness: таблица присоединений")
    async def harness_table(
        path: Annotated[str, Field(description="new .cdw for the table (inside the allowed roots)")],
        assembly: DocHandle,
        overwrite: Annotated[bool, Field(description="replace an existing file (only after the user agreed)")] = False,
    ) -> CallToolResult:
        """Таблица присоединений ГОСТ 2.414-75 п. 16 of a harness assembly's wires: Проводник | Поз. | Присоединения |
        Длина | Примечание on A4 sheets."""
        async def go():
            real = app.path(path, write=True)
            if real.suffix.lower() != ".cdw":
                raise KompasMcpError(Code.VALIDATION, "path must end with .cdw")
            confirm_overwrite(app.policy, str(real), overwrite)
            return ok(await app.call("harness_table_create", {"path": str(real), "assembly": assembly},
                                     timeout=300, mutating=True))
        return await guarded(go)

    @mcp.tool(annotations=DESTRUCTIVE, title="Harness: развёртка")
    async def harness_flat(
        path: Annotated[str, Field(description="new .cdw for the развёртка (inside the allowed roots)")],
        assembly: DocHandle,
        overwrite: Annotated[bool, Field(description="replace an existing file (only after the user agreed)")] = False,
    ) -> CallToolResult:
        """Развёртка of a harness: nodes are the connectors, branches are the runs between them, each branch gets its
        aligned dimension (ГОСТ 2.302 scale, sizes whole mm without allowances)."""
        async def go():
            real = app.path(path, write=True)
            if real.suffix.lower() != ".cdw":
                raise KompasMcpError(Code.VALIDATION, "path must end with .cdw")
            confirm_overwrite(app.policy, str(real), overwrite)
            return ok(await app.call("harness_flat_create", {"path": str(real), "assembly": assembly},
                                     timeout=300, mutating=True))
        return await guarded(go)
