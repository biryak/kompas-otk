"""MCP tools for specifications (.spw): spec_create and spec_edit."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from mcp.server import MCPServer
from mcp_types import CallToolResult
from pydantic import Field

from .app import DESTRUCTIVE, App, DocHandle, guarded, ok
from .errors import Code, KompasMcpError
from .tools_docs import confirm_overwrite


def register_spec_tools(mcp: MCPServer, app: App) -> None:
    policy = app.policy

    @mcp.tool(annotations=DESTRUCTIVE, title="Create specification")
    async def spec_create(
        path: Annotated[str, Field(description="new .spw file (.cdw for form=pe3; absolute, inside the allowed "
                                               "roots)")],
        assembly: DocHandle | None = None,
        overwrite: Annotated[bool, Field(description="replace an existing file (only after the user agreed)")]
        = False,
        form: Annotated[Literal["pe3", "vp", "te4", "harness", "harness_flat"] | None, Field(description=(
            "pe3: перечень элементов (ГОСТ 2.701-2008, form 1), tables on A4 sheets of a .cdw; te4: таблица "
            "соединений of a scheme drawing (assembly) by its nets; harness: таблица присоединений of the wires "
            "of a harness assembly (ГОСТ 2.414), harness_flat: its развёртка on an A3 .cdw; vp: ведомость "
            "покупных изделий (ГОСТ Р 2.106-2019, form 5), tables on A3 sheets of a .cdw; from bom or from the "
            "board assembly's designators‖ (pe3 also from a scheme drawing given as assembly: its УГО inserted with "
            "refdes; the KOMPAS ПЭ3 / ВП styles lose the quantities of a free row)"))] = None,
        bom: Annotated[str | None, Field(description="form=pe3|vp: BOM file instead of assembly")] = None,
        where: Annotated[str | None, Field(description="form=vp: «Куда входит» — the designation of the unit, "
                                                       "on the user's words")] = None,
        wire_data: Annotated[str | None, Field(description="form=te4: «Данные провода» (марка, сечение) of every "
                                                           "wire, on the user's words")] = None,
    ) -> CallToolResult:
        """Specification (спецификация, ГОСТ Р 2.106-2019) of a SAVED assembly: a new .spw with the assembly
        attached; KOMPAS fills the sections, positions, designations, names and quantities from the components and
        the title block from the assembly. Returns the rows (check them against asm_bom). Saved to `path`.
        «Документация» (the assembly drawing «… СБ» first): spec_edit(attach=[.cdw]) makes its row from the
        drawing's title block; other rows on the user's words. An open .spw does not follow model edits: replace it
        (overwrite=true; its spec_edit rows are put back)."""
        async def go():
            real = app.path(path, write=True)
            if where is not None and form != "vp":
                raise KompasMcpError(Code.VALIDATION, "where («Куда входит») is for form=vp")
            if wire_data is not None and form != "te4":
                raise KompasMcpError(Code.VALIDATION, "wire_data is for form=te4")
            if form in ("harness", "harness_flat"):
                if real.suffix.lower() != ".cdw" or assembly is None or bom or where is not None:
                    raise KompasMcpError(Code.VALIDATION, f"form={form}: path .cdw and assembly = the harness "
                                         "assembly with its wires")
                confirm_overwrite(policy, str(real), overwrite)
                fn = "harness_table_create" if form == "harness" else "harness_flat_create"
                return ok(await app.call(fn, {"path": str(real), "assembly": assembly}, timeout=300, mutating=True))
            if form == "te4":
                if real.suffix.lower() != ".cdw" or assembly is None or bom:
                    raise KompasMcpError(Code.VALIDATION, "form=te4: path .cdw and assembly = the scheme drawing")
                confirm_overwrite(policy, str(real), overwrite)
                return ok(await app.call("te4_create", {"path": str(real), "assembly": assembly,
                                                        "wire_data": wire_data or ""}, timeout=300, mutating=True))
            if form in ("pe3", "vp"):
                if real.suffix.lower() != ".cdw":
                    raise KompasMcpError(Code.VALIDATION, f"form={form}: path must end with .cdw")
                confirm_overwrite(policy, str(real), overwrite)
                args: dict[str, Any] = {"path": str(real), "assembly": assembly,
                                        "bom": str(app.path(bom, write=False)) if bom else None}
                if form == "vp":
                    args["where"] = where
                return ok(await app.call(f"{form}_create", args, timeout=300, mutating=True))
            if bom or assembly is None:
                raise KompasMcpError(Code.VALIDATION, "a specification needs assembly; bom is for form=pe3|vp")
            if real.suffix.lower() != ".spw":
                raise KompasMcpError(Code.VALIDATION, "path must end with .spw")
            confirm_overwrite(policy, str(real), overwrite)
            return ok(await app.call("spec_create", {"assembly": assembly, "path": str(real)}, timeout=300,
                                     mutating=True))
        return await guarded(go)

    @mcp.tool(annotations=DESTRUCTIVE, title="Specification rows")
    async def spec_edit(
        doc: DocHandle,
        add: Annotated[list[dict[str, Any]] | None, Field(description=(
            "new rows {section: 'Документация'|'Прочие изделия'|'Материалы'|'Комплекты' (a spec with no attached "
            "model also 'Сборочные единицы'|'Детали'|'Стандартные изделия'), name, designation?, "
            "quantity?, note?, format?} — e.g. «Сборочный чертеж» with its designation, a bought motor, a sealant "
            "(quantity and unit in note)‖ a line break in a text («Пластина\\nвертикальная») = two lines of the "
            "cell, as «Автоперенос строки»"))] = None,
        edit: Annotated[list[dict[str, Any]] | None, Field(description="{id, field: new text…} for free rows")]
        = None,
        delete: Annotated[list[str] | None, Field(description="ids of free rows to delete")] = None,
        attach: Annotated[list[str] | None, Field(description=(
            "files (.a3d, .m3d, .cdw) to attach: its rows follow them; .cdw → its Документация row; "
            "on a drawing .m3d → Детали"))] = None,
        reserve: Annotated[dict[str, int] | None, Field(description=(
            "blank reserve rows after a section {'Детали': 0}; KOMPAS default 2, inspect_model shows them"))] = None,
        link: Annotated[list[dict[str, Any]] | None, Field(description=(
            "a DRAWING's spec: [{object: designation|position|name, refs: [drawn refs], clear?}] — include the "
            "drawn objects into the object (its composition is in rows[].composition)"))] = None,
        on_sheet: Annotated[bool | None, Field(description=(
            "a DRAWING's spec: show / hide the table on the sheet («Спецификация на листе»); positions are counted "
            "then"))] = None,
    ) -> CallToolResult:
        """Rows of a specification (.spw) that do not come from the model: Документация, Прочие изделия,
        Материалы, Комплекты (ГОСТ Р 2.106-2019). inspect_model on the .spw lists them with ids (free_rows). Positions
        are filled by KOMPAS by its own settings. NOTE: KOMPAS keeps no Undo for specification rows — the result
        has `before`; delete rows only with the user's consent."""
        async def go():
            if delete and policy.require_human_confirm:
                raise KompasMcpError(Code.CONFIRMATION_REQUIRED, "deleting specification rows requires human "
                                     "confirmation under this policy")
            args = {k: v for k, v in (("add", add), ("edit", edit), ("delete", delete), ("reserve", reserve),
                                      ("link", link)) if v}
            if on_sheet is not None:
                args["on_sheet"] = on_sheet
            if attach:
                args["attach"] = [str(app.path(x, write=False)) for x in attach]
            return ok(await app.mutate("spec_edit", doc, args))
        return await guarded(go)
