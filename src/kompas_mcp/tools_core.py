"""Core MCP tools, registered in every profile: status, documents, inspection, selection, view capture and (unless
read-only) the material handbook."""

from __future__ import annotations

import asyncio
import base64
import os
import re
from typing import Annotated, Any, Literal

from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp_types import CallToolResult
from pydantic import Field

from . import __version__, gost
from .app import EDIT, OPEN, READ, App, DocHandle, given, guarded, ok
from .errors import Code, KompasMcpError
from .handles import parse_doc
from .prompts import WORKFLOWS, render
from .tool_help import help_for, tool_names

PICK_TIMEOUT_S = 600  # the user is choosing in a modal KOMPAS dialog
MATERIAL_ROWS = 40    # select(kind=material) rows in one answer: the density table alone has about 100

SECTIONS = Literal["tree", "variables", "mass", "bbox", "properties", "embodiment", "errors", "naming", "review",
                   "components", "mates", "bodies", "sketches", "holes", "edges", "stock", "constraints", "unfold",
                   "info", "display", "recalcs", "electrical", "harness"]


def _reference(kind: str, query: str) -> dict[str, Any]:
    """KOMPAS's own tables (video review, task 3: reference values come with their source or not at all)."""
    if kind == "thread":
        from . import threads
        db = threads.find_db()
        r = threads.resolve(query, None, db)
        return {"kind": "thread", **r, "source": {"database": db.name, "table": r["table"],
                                                  "standard": r["standard"]},
                "note": "values of KOMPAS's thread table; d1 is the drill / minor diameter used for holes"}
    from . import tolerances
    m = re.fullmatch(r"\s*(\d+(?:[.,]\d+)?)\s*([A-Za-z]{1,2}\d{1,2})\s*", query)
    if not m:
        raise KompasMcpError(Code.VALIDATION, "fit query is a size and a field, e.g. '50H7' or '30 h6'")
    db = tolerances.find_db()
    r = tolerances.resolve(m.group(2), float(m.group(1).replace(",", ".")), db)
    return {"kind": "fit", **r, "source": {"database": db.name, "table": r["table"],
                                           "standard": "ГОСТ 25347 (таблица допусков КОМПАС)"},
            "note": "limit deviations from KOMPAS's tolerance table"}


def _ugo_search(query: str) -> dict[str, Any]:
    from .ecad import ugo_ke
    db = ugo_ke.find_db()
    if db is None:
        raise KompasMcpError(Code.NOT_FOUND, "the KOMPAS-Электрик base (bdk_SQLite.db) is not on this machine",
                             hint="set KOMPAS_MCP_ELECTRIC_DB to its path")
    return {**ugo_ke.search(query, db), "source": {"database": db.name},
            "note": "ugo: pass it to drw_draw insert (ugo=…, refdes, name); pins: the pin ends in the symbol's mm, "
                    "named in the base's order; not_drawn: the server cannot draw that symbol"}


def _slim_tree(res: dict[str, Any]) -> dict[str, Any]:
    """TOKENS.md 4: the text of the answer carries a tree row without what is as usual (valid, no error, not excluded);
    `structured_content` keeps the whole rows (perf 6926781 P2: the user left that channel as it was)."""
    rows = [{k: v for k, v in row.items() if (k, v) not in (("valid", True), ("error", 0), ("excluded", False))}
            for row in res["tree"]]
    return {**res, "tree": rows}


def register_core_tools(mcp: MCPServer, app: App) -> None:
    policy = app.policy

    # ------------------------------------------------------------------------------------ 1
    @mcp.tool(annotations=READ, title="KOMPAS status")
    async def kompas_status(
        changes: Annotated[bool, Field(description=(
            "also return this session's log of changes made through the server (what, where, before/after, "
            "Ctrl+Z or not)"))] = False,
        changes_doc: Annotated[str | None, Field(description="only the changes of this document")] = None,
        changes_limit: Annotated[int, Field(ge=0, le=500, description="last N changes (0 = all)")] = 30,
        changes_full: Annotated[bool, Field(description="with arguments and before/after")] = False,
        remark: Annotated[str | None, Field(description=(
            "the remark (norm control / technologist) the next changes answer, 'НК-3: …'; '' ends it"))] = None,
        changes_export: Annotated[str | None, Field(description=(
            "write this session's AI change log to this .xlsx (allowed roots), with a change notice draft and the "
            "remarks table beside it"))] = None,
        workflow: Annotated[Literal["review_model", "design_inputs", "calc_inputs", "tech_control", "change_notice",
                                    "remarks_work", "from_prototype",
                                    "create_part_from_spec", "modify_parameter", "fill_title_block",
                                    "batch_export", "make_drawing", "assembly_bom", "review_documents",
                                    "precheck"] | None, Field(description=(
            "the script of a typical task instead of the status (the prompts' texts, for clients "
            "without prompts)"))] = None,
        workflow_args: Annotated[dict[str, str] | None, Field(description=(
            "doc (review_model, fill_title_block, assembly_bom, tech_control, change_notice?; +change: "
            "modify_parameter; +what: calc_inputs), "
            "model = path (make_drawing), spec (create_part_from_spec, design_inputs), remarks (remarks_work), "
            "prototype + task (from_prototype), "
            "docs (review_documents; "
            "+formats, out_dir: batch_export), folder (precheck)"))] = None,
        help: Annotated[str | None, Field(description=(  # noqa: A002  (the word the model looks for)
            "a tool's name: its full description and every parameter's"))] = None,
        ctx: Context = None,  # type: ignore[assignment]  # injected by the MCP server
    ) -> CallToolResult:
        """Connection and environment status: KOMPAS version/build/PID, licence variant, open modal dialog,
        worker state (generation, restarts, documents flagged needs_review) and the effective security
        policy (managed/unmanaged/untrusted, profile, roots). Call this first and after any error."""
        async def go():
            if help:                        # backlog-next Б2: the second tier of the descriptions (tool_help.py)
                try:
                    return ok(help_for(help.strip()))
                except KeyError:
                    raise KompasMcpError(Code.VALIDATION, f"no tool {help!r}",
                                         hint=f"tools: {', '.join(tool_names())}") from None
            if workflow:                    # prompts for prompt-less clients (DeepSeek Harness etc.), no new tool
                try:
                    text = render(workflow, workflow_args or {})
                except KeyError as e:
                    raise KompasMcpError(Code.VALIDATION, f"{workflow} needs: {e.args[0]}",
                                         hint=f"workflow_args keys: {', '.join(WORKFLOWS[workflow][2])}") from None
                return ok({"workflow": workflow, "title": WORKFLOWS[workflow][0], "script": text})
            if "client" not in app.audit.attribution:            # who drives this server (ESKD set review, item 3)
                try:
                    info = ctx.session.client_params.client_info
                    app.audit.attribution["client"] = f"{info.name} {info.version}"
                except (AttributeError, ValueError):
                    pass
            if remark is not None:                     # plan 09 п. 3.8: the changes that follow answer it
                app.audit.remark = remark.strip() or None
                if not changes_export:
                    return ok({"remark": app.audit.remark})
            if changes_export:
                if policy.profile == "read-only":       # read-only writes no files (sec bab12a3)
                    raise KompasMcpError(Code.POLICY_DENIED, "the read-only profile writes no files",
                                         hint="show the log with changes=true instead")
                real = app.path(changes_export, write=True)
                if real.suffix.lower() != ".xlsx":
                    raise KompasMcpError(Code.VALIDATION, "changes_export must end with .xlsx")
                draft = real.with_name(real.stem + "_извещение_черновик.xlsx")      # plan 09 п. 3.7
                remarks = real.with_name(real.stem + "_замечания.xlsx")             # plan 09 п. 3.8
                for f in (real, draft, remarks):
                    if f.exists():               # plan 09 Х.1: like view_capture and asm_bom, no silent overwrite
                        raise KompasMcpError(Code.CONFIRMATION_REQUIRED, f"{f.name} already exists",
                                             hint="choose another name or ask the user to remove it")
                rows = app.audit.read_changes(session=app.audit.session_id)
                app.audit.changes_xlsx(rows, real)
                try:                             # the documents' names for the draft (open ones; else the handle)
                    names = {d["doc"]: (d.get("name") or os.path.basename(d.get("path") or "") or d["doc"])
                             for d in (await app.call("doc_list", timeout=30)).get("documents") or []}
                except KompasMcpError:
                    names = {}
                app.audit.notice_xlsx(rows, draft, names)
                out = {"exported": app.redactor.redact(str(real), "path"), "changes": len(rows),
                       "notice_draft": app.redactor.redact(str(draft), "path")}
                if app.audit.remarks_xlsx(rows, remarks, names):
                    out["remarks"] = app.redactor.redact(str(remarks), "path")
                return ok(out)
            if changes:                     # the log keeps real values; the model sees them redacted (sec d055091)
                return ok(app.redactor.redact(app.audit.session_log(changes_doc, changes_limit, changes_full)))
            try:
                kompas = await app.call("status", timeout=20)
            except KompasMcpError as e:
                kompas = {"connected": False, "error": e.to_dict()}
            out = {"server": {"version": __version__, "profile": policy.profile},
                   "kompas": kompas, "worker": app.sup.info(), "policy": policy.summary()}
            if app.audit.remark:                       # perf 602834d: a remark lives until remark=''
                out["remark"] = app.audit.remark
            return ok(out)
        return await guarded(go)

    # ------------------------------------------------------------------------------------ 2
    @mcp.tool(annotations=READ, title="List open documents")
    async def doc_list() -> CallToolResult:
        """Documents open in KOMPAS with their handles, type, path, active/changed/read-only flags.
        Handles change when the server reconnects; always take fresh ones from here."""
        return await guarded(lambda: _ok_call("doc_list"))

    async def _ok_call(method: str, params: dict[str, Any] | None = None, **kw: Any) -> CallToolResult:
        return ok(await app.call(method, params, **kw))

    # ------------------------------------------------------------------------------------ 3
    @mcp.tool(annotations=OPEN, title="Open document")
    async def doc_open(path: Annotated[str, Field(description="Absolute path inside the allowed roots")],
                       read_only: Annotated[bool, Field(description=(
                           "Open read-only (default); false to change it:‖ mates, asm_edit, rebuild and operations "
                           "are refused on a read-only document"))] = True,
                       ) -> CallToolResult:
        """Open a KOMPAS document (.m3d/.a3d/.cdw/.frw/.spw) from an allowed root. Opens read-only by default.
        Returns the document handle. If the file is already open, returns its existing handle.
        STEP/IGES (.stp/.step/.igs/.iges) are IMPORTED: a new model in mm is created from a temporary copy (the
        source is never modified);‖ the answer has `import.source_units` read from the file header (e.g. inch),
        the bounding box in mm and the imported bodies. Imported bodies have no feature history."""
        async def go():
            real = app.path(path, write=False)
            return ok(await app.call("doc_open", {"path": str(real), "read_only": read_only}, timeout=120))
        return await guarded(go)

    # ------------------------------------------------------------------------------------ 7
    @mcp.tool(annotations=READ, title="Job status")
    async def job_status(job_id: Annotated[str, Field(description="Job id returned by a long operation")],
                         wait_s: Annotated[float, Field(ge=0, le=120, description="wait up to this long for "
                                                        "the job to finish")] = 0,
                         ) -> CallToolResult:
        """Status of a long-running job (export returns a job id): done/failed/pending counts and the result of
        every finished item (each is a checkpoint). Job ids live as long as the server process."""
        async def go():
            return ok((await app.jobs.wait(job_id, wait_s)).view())
        return await guarded(go)

    # ------------------------------------------------------------------------------------ 8
    @mcp.tool(annotations=READ, title="Inspect model")
    async def inspect_model(
        doc: DocHandle,
        sections: Annotated[list[SECTIONS], Field(description="Which parts of the report to build")] = [  # noqa: B006
            "tree", "variables", "mass", "bbox", "properties", "errors"],
        page: Annotated[int, Field(ge=0, description="Tree page (200 features per page)")] = 0,
        obj: Annotated[str | None, Field(description=(
            "feature obj: -> that feature only: its variables‖ (an extrusion's depth, a hole's "
            "diameter — bind them via variables_set) and its definition (kind, params, editable — change via "
            "feature_edit(params=…)), relations: parents / children"))] = None,
    ) -> CallToolResult:
        """Read-only report: feature tree (obj handles; valid/error/excluded only when set), variables (with
        tolerances), mass in mm/kg (fresh), bbox, properties, embodiment, errors, default names.‖
        'review' adds a deterministic checklist (broken features, default names, missing designation/name/
        material, manual mass, variables without notes) — the basis of the review_model prompt. 'mates' (an assembly)
        lists its mates without the components walk: obj handle (for asm_edit delete_mate), kind, value, the two
        components, valid / excluded — the mate obj: handles come from here.
        On a FRAGMENT (.frw) — a 2D document like a drawing: its views' geometry and the fragment block (line,
        circle and arc counts). On a DRAWING (.cdw) the report is the drawing itself: sheets, views (number, scale,
        position, angle, source model, section), their dimensions (kind, value, tolerance, associative) and technical
        requirements;
        with 'review' it is cross-checked against its model (hand-typed dimension values, unbound dimensions, title
        block vs model properties/mass, scale, views off the sheet). On a SPECIFICATION 'review' compares its rows
        with the attached assembly's components and quantities (the assembly must be open).
        'electrical' (alone, on a board unit or a device assembly): designators against the ПЭ3 and the
        specification open in KOMPAS (found by the unit's designation in their title blocks) and the source IDF —
        duplicates, missing, names, quantities; connectors with no mating part in a device assembly.
        'harness': connection points — of a part, or of every component of an assembly in its frame with the address
        «designator:point» (the scheme's «X1:1»).
        Leaves no Undo entry and does not mark the document as changed. Also clears NEEDS_REVIEW."""
        async def go():
            from . import review
            from .findings_ru import present
            ref = parse_doc(doc, app.sup.gen)
            if obj:
                # a sketch's constraints c0 … only when asked (perf 4126a9d: up to seconds on a large sketch)
                args = {"doc": doc, "obj": obj, **({"constraints": True} if "constraints" in sections else {})}
                return ok(await app.call("variables_list", args, timeout=60))
            if "constraints" in sections:
                raise KompasMcpError(Code.VALIDATION, "constraints are a sketch's: give obj (the sketch)",
                                     hint="inspect_model(doc, obj='obj:…', sections=['constraints'])")
            if "electrical" in sections:
                # plan 10-И П6: designators of a board unit against its open ПЭ3 and specification, the source IDF
                if [s for s in sections if s != "electrical"]:
                    raise KompasMcpError(Code.VALIDATION, "ask 'electrical' alone: it is a cross-check of its own")
                el = await app.call("electrical_review", {"doc": doc}, timeout=120)
                fs = el.pop("findings")
                return ok({"doc": doc, "electrical": present({"summary": review.summary(fs), "findings": fs},
                                                             "electrical"), **el})
            want = [s for s in sections if s != "components"]
            if "review" in want:
                want = list(dict.fromkeys([s for s in want if s != "review"] + review.REVIEW_NEEDS))
            res = await app.call("inspect_model", {"doc": doc, "sections": want + (["review"] if "review" in sections
                                                                                   else []), "page": page},
                                 timeout=120)
            if res.get("type") in ("drawing", "specification"):
                # 2D documents: the review is a cross-check against the model / assembly (doc_review; a drawing's
                # comes back with its report, from the same walk)
                if "review" in sections and "review" not in res:
                    res["review"] = await app.call("doc_review", {"doc": doc}, timeout=120)
                if "review" in sections:
                    res["review"] = present(res["review"], res["review"].get("kind") or res["type"])
                if app.sup.clear_review(ref.key):
                    res["needs_review_cleared"] = True
                return ok(res)
            await app.remember_model_material(res)
            review_only: dict[str, Any] = {}
            if "components" in sections:
                comps = await app.call("asm_components", {"doc": doc}, timeout=60)
                res["components"], res["mates"] = comps["components"], comps["mates"]
                if comps.get("exploded"):          # lesson 33 re-pass: saved exploded: exploded numbers
                    res["exploded"], res["exploded_note"] = True, comps.get("note")
            elif "review" in sections and res.get("type") == "assembly":
                # the review needs only fixed/mated/mate kinds: the light list, kept out of the answer
                # (perf 0072933 P3)
                comps = await app.call("asm_components", {"doc": doc, "light": True}, timeout=60)
                review_only = {"components": comps["components"], "mates": comps["mates"]}
            if "review" in sections and res.get("type") == "part":
                try:      # lesson 30 passes: flaps overlapping each other — ok everywhere, the volume the same
                    chk = await app.call("inspect_check", {"doc": doc, "checks": ["coplanar_overlap"]}, timeout=60)
                    review_only["coplanar"] = chk.get("issues") or []
                except KompasMcpError:
                    pass                                    # the review is best effort here
            if "review" in sections:
                fs = review.findings({**res, **review_only}, app.seen.verified_names())
                res["review"] = present({"summary": review.summary(fs), "findings": fs}, res.get("type") or "part")
                for extra in ("sketches", "holes"):        # pulled in for the review only (perf 5efe55e P3)
                    if extra not in sections:
                        res.pop(extra, None)
            if app.sup.clear_review(ref.key):
                res["needs_review_cleared"] = True
            return ok(res, slim_text=_slim_tree(res) if res.get("tree") else None)
        return await guarded(go)

    # ------------------------------------------------------------------------------------ 10
    @mcp.tool(annotations=READ, title="Select geometry / reference data")
    async def select(
        doc: Annotated[str | None, Field(description="Document handle (only for face/edge)")] = None,
        kind: Annotated[Literal["face", "edge", "vertex", "material", "thread", "fit", "normal_size", "groove",
                                "center_hole", "keyway", "undercut", "ugo", "fragment"], Field(description=(
            "face/edge/vertex: of the solid; material, thread ('M20x1.5'), fit ('50H7'): KOMPAS's handbooks. "
            "The server's ГОСТ tables: normal_size 6636 ('47.3', '47 Ra20'), groove 8820 ('40 outer', '25 inner', "
            "'flat'), "
            "center_hole 14034 ('A 2.5', 'F M10'), keyway 23360 (shaft ⌀ '32'), undercut 10549 ('M20x1.5 external', "
            "'P1.5 internal'); ugo: symbols of the KOMPAS-Электрик base ('резистор постоянный'), fragment: of "
            "KOMPAS's .lfr libraries ('контакты') — for drw_draw insert"))] = "face",
        surface_type: Literal["plane", "cylinder", "cone", "sphere", "torus", "other"] | None = None,
        curve_type: Literal["line", "circle", "arc", "other"] | None = None,
        radius_mm: float | None = None,
        normal: Annotated[list[float] | None, Field(min_length=3, max_length=3,
                                                    description="Unit outward normal, e.g. [0,0,1]")] = None,
        extreme: Literal["max_x", "min_x", "max_y", "min_y", "max_z", "min_z"] | None = None,
        at: Annotated[list[float] | None, Field(min_length=3, max_length=3, description=(
            "[x, y, z] mm: only those through this point"))] = None,
        direction: Annotated[list[float] | None, Field(min_length=3, max_length=3, description=(
            "edges: straight, along [dx, dy, dz]"))] = None,
        length_mm: Annotated[float | None, Field(gt=0, description="edges: of this length")] = None,
        adjacent_to: Annotated[str | None, Field(description=(
            "topo: face — its neighbour faces / its edges"))] = None,
        created_by: Annotated[str | None, Field(description=(
            "obj handle of the feature that made it (component: assembly axes)"))] = None,
        body_only: Annotated[bool, Field(description=(
            "edge only: edges of a solid body‖ (a trajectory / spatial curve the part keeps is left out)"))] = False,
        expect_count: Annotated[int | None, Field(ge=0, description="Fail with candidates if the match "
                                                  "count differs (strongly recommended)")] = None,
        query: Annotated[str | None, Field(description="material search text / thread / size+field")] = None,
    ) -> CallToolResult:
        """Find faces/edges by geometric properties (never by index), materials (KOMPAS's density table,
        handbook picks, opened models'), or REFERENCE DATA with its source (thread, fit, and the ГОСТ tables) —
        quote such values from here, never from memory.
        Face/edge results are 'topo:' handles valid only for the returned model revision. With expect_count,
        a mismatch returns SELECTION_MISMATCH listing all candidates with their attributes."""
        async def go():
            if kind in ("thread", "fit"):
                return ok(await asyncio.to_thread(_reference, kind, query or ""))
            if kind == "fragment":                        # plan 10-И П7, Э16 (s273): KOMPAS's .lfr libraries
                from . import lfr
                return ok({**await asyncio.to_thread(lfr.search, query or ""),
                           "note": "pass one to drw_draw insert fragment=…"})
            if kind == "ugo":                             # plan 10-И П7 (s272): the Electric base, read only
                return ok(await asyncio.to_thread(_ugo_search, query or ""))
            if kind in gost.KINDS:                        # plan 09 п. 2.4: own ГОСТ tables, with their source
                return ok(gost.lookup(kind, query or ""))
            if kind == "material":
                hits = app.seen.search(query or "")
                shown = [{k: v for k, v in m.items() if k != "source_ru"} for m in hits[:MATERIAL_ROWS]]
                res = {"kind": "material", "count": len(hits), "candidates": shown,
                       "note": "source=density_table: KOMPAS's own density table (Sys/GRAPHIC.DNS, «Плотность "
                               "материалов»); handbook / model: picked by a person, or read off a model that was "
                               "opened. Assign with part_set_properties(material_id). If the needed one is absent "
                               "(the ПОЛИНОМ handbook has more), call material_pick: the user selects it in "
                               "KOMPAS's own dialog."}
                if len(hits) > len(shown):
                    res["truncated"] = f"first {len(shown)} of {len(hits)}: narrow `query` (name, ГОСТ or grade)"
                tab = await asyncio.to_thread(app.seen.table)
                if tab.reason:
                    res["density_table"] = tab.reason
                return ok(res)
            if not doc:
                raise KompasMcpError(Code.VALIDATION, "doc is required for faces/edges")
            sel = given(kind=kind, surface_type=surface_type, curve_type=curve_type, radius_mm=radius_mm,
                        normal=normal, extreme=extreme, at=at, direction=direction, length_mm=length_mm,
                        adjacent_to=adjacent_to, created_by=created_by, expect_count=expect_count)
            if body_only:
                sel["body_only"] = True
            return ok(await app.call("select", {"doc": doc, "selector": sel}, timeout=60))
        return await guarded(go)

    # ------------------------------------------------------------------------------------ 11
    @mcp.tool(annotations=READ, title="Get user selection")
    async def selection_get(doc: DocHandle) -> CallToolResult:
        """What the user has currently selected in KOMPAS (faces/edges as topo handles, features as obj
        handles). Use this when a selector is ambiguous: ask the user to click the object, then call this."""
        return await guarded(lambda: _ok_call("selection_get", {"doc": doc}, timeout=30))

    # ------------------------------------------------------------------------------------ 12
    if policy.allow_screenshot:
        @mcp.tool(annotations=READ, title="Capture view")
        async def view_capture(doc: DocHandle,
                               size: Annotated[int, Field(ge=200, le=1600, description="longer side, px")] = 800,
                               view: Annotated[Literal["current", "front", "back", "top", "bottom", "left",
                                                       "right", "iso", "dimetric"], Field(description=(
                                   "3D models: standard orientation for this snapshot"))] = "current",
                               fit: Annotated[bool, Field(description=(
                                   "zoom to the model; a 3D model with a body: planes and axes hidden for the shot"
                               ))] = False,
                               save_to: Annotated[str | None, Field(description=(
                                   "also write the PNG to this .png path (inside the allowed roots; an existing "
                                   "file is not replaced) — for models that cannot see images: give the user "
                                   "the file; the image is then NOT returned inline"))] = None,
                               mark_findings: Annotated[bool, Field(description=(
                                   "a drawing: box and number the review's findings on the sheet (list in "
                                   "`marks`); look at it before reporting a drawing as done"))] = False,
                               sheet: Annotated[int | None, Field(ge=1, description=(
                                   "a drawing / specification of several sheets: which one (default 1; the "
                                   "answer says `sheets`)"))] = None,
                               ) -> CallToolResult:
            """PNG image of the document as KOMPAS renders it. By default the user's current view; view/fit
            turn the view for this snapshot only — the user's orientation and zoom are restored right after
            (they may see a short flicker). Front = XY plane (ГОСТ 2.305 главный вид), top = ZX."""
            async def go():
                real = None
                if save_to and policy.profile == "read-only":   # read-only writes no files (sec bab12a3)
                    raise KompasMcpError(Code.POLICY_DENIED, "the read-only profile writes no files",
                                         hint="call view_capture without save_to")
                if save_to:
                    real = app.path(save_to, write=True)
                    if real.suffix.lower() != ".png":
                        raise KompasMcpError(Code.VALIDATION, "save_to must end with .png")
                    if real.exists():
                        raise KompasMcpError(Code.CONFIRMATION_REQUIRED, f"{real.name} already exists",
                                             hint="choose another name or ask the user to remove it")
                params: dict[str, Any] = {"doc": doc, "size": size}
                if view != "current" or fit:
                    params.update(view=view, fit=fit)
                if mark_findings:
                    params["mark_findings"] = True
                if sheet:
                    params["sheet"] = sheet
                res = await app.call("view_capture", params, timeout=120 if mark_findings else 60)
                if res.get("marks"):                # the user's words for each mark (plan 08, item 1.3)
                    from .findings_ru import TEXTS
                    for m in res["marks"]:
                        if m.get("code") in TEXTS:
                            m["ru"] = TEXTS[m["code"]][0]
                img = res.pop("png_base64", None)
                if real is not None and img:
                    try:                            # "xb": no overwrite even if the file appeared meanwhile
                        with open(real, "xb") as fh:
                            fh.write(base64.b64decode(img))
                    except FileExistsError:
                        raise KompasMcpError(Code.CONFIRMATION_REQUIRED, "the .png file already exists",
                                             hint="choose another name or ask the user to remove it") from None
                    res["saved_to"] = app.redactor.redact(str(real), "saved_to")
                    return ok(res)                  # no inline image: a text-only model pays for it in tokens
                return ok(res, image_b64=img)       # (perf 9f2f9ae P2)
            return await guarded(go)

    # ------------------------------------------------------------------------------------ materials (edit)
    if policy.profile != "read-only":
        @mcp.tool(annotations=EDIT, title="Pick material in KOMPAS")
        async def material_pick(
            doc: Annotated[str | None, Field(description="If given, assign the picked material to this part")] = None,
        ) -> CallToolResult:
            """Open the ПОЛИНОМ «Материалы и сортаменты» handbook in front of KOMPAS so the USER chooses the
            material (the handbook is the source of truth for name and density; it opens at the part's current
            material). Tell the user the window is open (over KOMPAS: if they do not see it, switch to KOMPAS)
            and wait. If `doc` is given, the material is assigned to the part with its handbook link, a backup
            and a mass check (receipt). NOTE: KOMPAS does not record material changes in Undo (Ctrl+Z will not
            revert it); to revert call part_set_properties(material_id=restore_material_id). The choice is
            remembered: later part_set_properties(material_id=…) assigns it without the window."""
            async def go():
                if doc:
                    parse_doc(doc, app.sup.gen)  # fail fast on stale/malformed handles before opening the dialog
                start = await asyncio.to_thread(app.seen.last_location)
                picked = await app.call("material_pick", {"doc": doc, "start": start,
                                                          "timeout_s": PICK_TIMEOUT_S - 30}, timeout=PICK_TIMEOUT_S)
                fallback = picked.get("source") == "density_table"
                if picked.get("cancelled"):
                    res: dict[str, Any] = {"cancelled": True, "note": "the user closed the window without choosing"}
                    if picked.get("timed_out"):
                        res["note"] = "nobody chose within the time limit; the handbook window was closed"
                    if fallback:
                        res["note"] += (" (the ПОЛИНОМ handbook could not be opened, KOMPAS's plain density "
                                        "table was shown instead: " + (picked.get("polynom_unavailable") or "?") + ")")
                    return ok(res)
                item = await asyncio.to_thread(app.seen.add, picked["material"], picked["density_g_cm3"],
                                               "kompas_handbook", picked.get("location") or "")
                out: dict[str, Any] = {"picked": item, "source": picked.get("source")}
                if fallback:
                    out["note"] = ("taken from KOMPAS's density table, not the ПОЛИНОМ handbook (it could not be "
                                   "opened: " + (picked.get("polynom_unavailable") or "?") + ")")
                if doc:
                    out["applied"] = await app.apply_material(doc, item["kompas_name"], item["density_g_cm3"],
                                                              item.get("polynom_location", ""))
                return ok(out)
            return await guarded(go)
