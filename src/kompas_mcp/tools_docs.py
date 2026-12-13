"""MCP tools for documents: doc_create / doc_save / doc_close, inspect_check and the document-set check
(project_check). PLAN §5 #4–6."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Annotated, Any, Literal

from mcp.server import MCPServer
from mcp_types import CallToolResult
from pydantic import Field

from . import review as rv
from .app import DESTRUCTIVE, OPEN, READ, App, DocHandle, guarded, ok
from .errors import Code, KompasMcpError
from .findings_ru import TEXTS, annotate
from .handles import parse_doc
from .policy import Policy, check_path


async def docs_by_handle(app: App) -> dict[str, dict[str, Any]]:
    return {d["doc"]: d for d in (await app.call("doc_list", timeout=30))["documents"]}


async def check_saved_path(app: App, doc: str) -> None:
    """Saving in place writes the document's own file: its path must be writable under the policy."""
    cur = (await docs_by_handle(app)).get(doc, {}).get("path")
    if cur:
        check_path(cur, app.policy, write=True)


def confirm_overwrite(policy: Policy, path: str, overwrite: bool) -> None:
    if os.path.exists(path):
        if not overwrite:
            raise KompasMcpError(Code.CONFIRMATION_REQUIRED, f"{Path(path).name} already exists",
                                 hint="ask the user; repeat with overwrite=true only after an explicit «yes»",
                                 details={"path": path})
        if policy.require_human_confirm:
            raise KompasMcpError(Code.CONFIRMATION_REQUIRED,
                                 "overwriting files requires human confirmation under this policy")


# what project_check looks at and what it leaves to people and other tools
SET_COVERAGE = {"checked": ["обозначения моделей, чертежей и спецификаций между собой",
                            "наличие СБ и спецификации у сборок", "чертёж не старше модели",
                            "литеры и графы «Разраб.», «Пров.»"],
                "not_checked": [{"what": "графика листов", "who": "«Проверка документа» в КОМПАС"},
                                {"what": "оформление по правилам предприятия",
                                 "who": "КОМПАС-Эксперт, нормоконтроль"},
                                {"what": "что комплект должен содержать по договору",
                                 "who": "конструктор"}],
                "note": "Это самоконтроль, не нормоконтроль: о соответствии ЕСКД не заявлять."}
SET_NOT_CHECKED = ("graphics of the sheets (run KOMPAS «Проверка документа»), ЕСКД conformity "
                   "(standards control), what the set must contain by contract")


def register_doc_tools(mcp: MCPServer, app: App) -> None:
    policy = app.policy

    @mcp.tool(annotations=OPEN, title="Create document")
    async def doc_create(
        kind: Literal["part", "assembly", "drawing", "fragment", "specification"],
        sheet_format: Annotated[Literal["A0", "A1", "A2", "A3", "A4"] | None, Field(description=(
            "drawing: sheet format (ГОСТ 2.301); default — KOMPAS's template (A4 portrait)"))] = None,
        orientation: Annotated[Literal["portrait", "landscape"] | None, Field(description=(
            "drawing: A4 is portrait only unless multiplicity ≥ 3; others default to landscape"))] = None,
        multiplicity: Annotated[int, Field(ge=1, le=9, description="drawing: A4x3 etc.")] = 1,
    ) -> CallToolResult:
        """Create a new, unsaved KOMPAS document (default template) and make it active. Save it with
        doc_save(path=…) — ask the user where. A drawing's format: what the user asked for, or recommend one‖
        (drw_create_views with scale='auto' then reports how full the sheet is)."""
        async def go():
            if (sheet_format or "A4") == "A4" and multiplicity < 3 and orientation == "landscape":
                raise KompasMcpError(Code.VALIDATION, "an A4 sheet is portrait only (ГОСТ Р 2.104: the title block "
                                     "along the short side); A4x3 and longer may be landscape")
            args: dict[str, Any] = {"kind": kind}
            if kind == "drawing" and (sheet_format or orientation or multiplicity > 1):
                args["sheet"] = {"format": sheet_format or "A4", "orientation": orientation,
                                 "multiplicity": multiplicity}
            return ok(await app.call("doc_create", args, timeout=60))
        return await guarded(go)

    @mcp.tool(annotations=DESTRUCTIVE, title="Save document")
    async def doc_save(
        doc: DocHandle,
        path: Annotated[str | None, Field(description=(
            "Save As target (absolute, inside the allowed roots). Omit to save in place."))] = None,
        overwrite: Annotated[bool, Field(description="Allow replacing an existing file (only after the user "
                                                     "explicitly agreed)")] = False,
    ) -> CallToolResult:
        """Save a document in place, or Save As to a new path (the handle changes: use the returned one). An
        existing file is never replaced without overwrite=true.‖ PDM folders and read-only files are refused.
        The file on disk is verified after saving."""
        async def go():
            parse_doc(doc, app.sup.gen)       # plan 09 Х.2: a handle of an old worker is STALE_REF, not NOT_FOUND
            docs = await docs_by_handle(app)
            if doc not in docs:
                raise KompasMcpError(Code.NOT_FOUND, f"{doc} is not open", hint="call doc_list")
            if path is None:
                cur = docs[doc].get("path")
                if not cur:
                    raise KompasMcpError(Code.VALIDATION, "the document has never been saved", hint="pass path=")
                check_path(cur, policy, write=True)
                target = None
            else:
                real = app.path(path, write=True)
                if real.suffix.lower() not in (".m3d", ".a3d", ".cdw", ".frw", ".spw", ".kdw"):
                    raise KompasMcpError(Code.VALIDATION, "doc_save writes KOMPAS files only",
                                         hint="for STEP/PDF/... use export")
                same = (docs[doc].get("path") or "").lower() == str(real).lower()
                if not same:
                    confirm_overwrite(policy, str(real), overwrite)
                target = str(real)
            return ok(await app.mutate("doc_save", doc, {"path": target}, timeout=180))
        return await guarded(go)

    @mcp.tool(annotations=DESTRUCTIVE, title="Close document")
    async def doc_close(
        doc: DocHandle,
        save: Annotated[bool, Field(description="Save in place before closing")] = False,
        discard_changes: Annotated[bool, Field(description="Close WITHOUT saving unsaved changes (only after "
                                                           "the user explicitly agreed to lose them)")] = False,
    ) -> CallToolResult:
        """Close a document. A document with unsaved changes is closed only with save=true or
        discard_changes=true; otherwise CONFIRMATION_REQUIRED tells you to ask the user."""
        async def go():
            if save:
                await check_saved_path(app, doc)
            params = {"save": save, "discard_changes": discard_changes}
            if discard_changes:               # plan 09 Х.3: lost changes are a change: into the change log
                return ok(await app.mutate("doc_close", doc, params, timeout=120))
            return ok(await app.call("doc_close", {"doc": doc, **params}, timeout=120))
        return await guarded(go)

    @mcp.tool(annotations=OPEN, title="Check geometry / measure")
    async def inspect_check(
        doc: DocHandle,
        checks: Annotated[list[Literal["boundary_edges", "face_self_intersection", "faces_intersection",
                                       "tiny_objects", "spikes_and_cuts", "parallel", "coplanar_overlap"]] | None,
                          Field(description="default: all")] = None,
        linear_tolerance_mm: Annotated[float, Field(gt=0, le=1)] = 0.01,
        measure: Annotated[list[str] | None, Field(min_length=2, max_length=2, description=(
            "[obj1, obj2] to measure: topo: faces/edges, obj: features, planes, axes, components, XY|ZX|ZY; on a "
            "drawing 'view:ref' of drawn objects"))]
        = None,
        tech: Annotated[dict[str, Any] | None, Field(description=(
            "technology check (part) instead: {wall_min_mm, inner_radius_min_mm, slot_depth_ratio_max, source}; "
            "thresholds from the user / shop standard; each runs only with its threshold"))] = None,
        chain: Annotated[list[dict[str, Any]] | None, Field(min_length=2, description=(
            "dimension chain (max-min) of links the user names: [{var, obj?, doc?, dir: '+'|'-'} | {name, "
            "nominal, upper, lower, dir}]"))]
        = None,
    ) -> CallToolResult:
        """KOMPAS geometry check of a part (open edges, self-intersections, tiny objects, spikes...); or instead
        measure two objects (min/max distance, closest points, angle, relation such as axes_coaxial), a technology
        check, a dimension chain.‖ No Undo entry, no tree change, «changed» kept. Collisions: asm_check_collisions."""
        async def go():
            if chain is not None:
                return ok(await dim_chain(chain))
            if tech is not None:
                bad = sorted(set(tech) - {"wall_min_mm", "inner_radius_min_mm", "slot_depth_ratio_max", "source"})
                if bad:
                    raise KompasMcpError(Code.VALIDATION, f"tech: unknown {bad}")
                if any(not isinstance(v, (int, float)) or isinstance(v, bool) or v <= 0
                       for k, v in tech.items() if k != "source"):
                    raise KompasMcpError(Code.VALIDATION, "tech: thresholds are positive numbers")
                res = await app.call("tech_check", {"doc": doc, **tech}, timeout=180)
                for f in res.get("findings") or []:
                    f["ru"] = TEXTS.get(f["code"], ("", ""))[0]
                return ok(res)
            if measure:
                return ok(await app.call("measure", {"doc": doc, "obj1": measure[0], "obj2": measure[1]},
                                         timeout=120))
            return ok(await app.call("inspect_check", {"doc": doc, "checks": checks,
                                                       "linear_tolerance_mm": linear_tolerance_mm},
                                     timeout=300))
        async def dim_chain(items: list[dict[str, Any]]) -> dict[str, Any]:
            """Plan 09 п. 4.1: the links' nominal and deviations from the model's variables (the server assigns
            no tolerance: a variable without one counts as exact and is flagged)."""
            from .dimchain import closing_link
            cache: dict[str, dict[str, Any]] = {}
            links = []
            for i, it in enumerate(items):
                if it.get("dir") not in ("+", "-"):
                    raise KompasMcpError(Code.VALIDATION, f"chain[{i}]: dir is '+' (increasing) or '-' (decreasing)")
                sign = 1 if it["dir"] == "+" else -1
                if "var" in it:
                    d, obj = it.get("doc") or doc, it.get("obj")       # obj: a sketch / feature (its dimension)
                    key = f"{d}|{obj or ''}"
                    if key not in cache:
                        rep = await app.call("variables_list", {"doc": d, "obj": obj}, timeout=60)
                        cache[key] = {v["name"]: v for v in rep.get("variables") or []}
                    v = cache[key].get(it["var"])
                    if v is None:
                        raise KompasMcpError(Code.NOT_FOUND, f"chain[{i}]: no variable {it['var']!r} in "
                                             f"{obj or d}", details={"variables": sorted(cache[key])[:50]})
                    tol = v.get("tolerance") or {}
                    if not tol.get("field") and not tol.get("upper_mm") and not tol.get("lower_mm"):
                        tol = {}                       # s70: a sketch variable reads +0/+0 by default: no tolerance
                    links.append({"name": it["var"], "nominal": v["value"], "upper": tol.get("upper_mm") or 0.0,
                                  "lower": tol.get("lower_mm") or 0.0, "dir": sign, "no_tolerance": not tol})
                else:
                    try:
                        links.append({"name": it.get("name") or f"link {i + 1}", "nominal": float(it["nominal"]),
                                      "upper": float(it.get("upper") or 0.0), "lower": float(it.get("lower") or 0.0),
                                      "dir": sign})
                    except (KeyError, TypeError, ValueError) as e:
                        raise KompasMcpError(Code.VALIDATION, f"chain[{i}]: give var, or nominal (+ upper, lower)",
                                             details={"error": str(e)}) from None
            try:
                res = closing_link(links)
            except ValueError as e:
                raise KompasMcpError(Code.VALIDATION, str(e)) from None
            exact = [ln["name"] for ln in links if ln.get("no_tolerance")]
            if exact:
                res["no_tolerance"] = exact
                res["note"] = ("these links have no tolerance in the model and count as exact; give their "
                               "tolerances (variables_set tolerance) or tell the user")
            return res
        return await guarded(go)


def register_set_check(mcp: MCPServer, app: App) -> None:
    policy = app.policy

    @mcp.tool(annotations=READ, title="Document set readiness")
    async def project_check(
        root: Annotated[str, Field(description="folder of the product's documents (inside the allowed roots)")],
        max_files: Annotated[int, Field(ge=1, le=300, description="read at most this many files")] = 80,
        wait_s: Annotated[float, Field(ge=0, le=120, description="wait up to this long before returning")] = 20,
        data_xlsx: Annotated[str | None, Field(description=(
            "also a .xlsx for ПЗ / ТУ: designation, name, material, mass, box, where used"))] = None,
        where_used: Annotated[str | None, Field(description=(
            "also: where this designation / file is used (assemblies up the tree, drawings, specs)"))]
        = None,
    ) -> CallToolResult:
        """Readiness of a document SET in a folder as a background JOB (poll job_status): designation -> model /
        drawing / specification and findings — duplicate designations, assemblies without СБ or specification,
        drawings older than their model, spec rows without a model, mixed литеры, empty Разраб./Пров. Files are
        opened invisibly read-only (≈1 s each). A self-check, not standards control."""
        async def go():
            real = app.path(root, write=False)
            if not Path(real).is_dir():
                raise KompasMcpError(Code.VALIDATION, f"{real} is not a folder")
            found = sorted(str(p) for ext in ("*.m3d", "*.a3d", "*.cdw", "*.spw") for p in Path(real).rglob(ext)
                           if "~" not in p.name)

            def inside() -> tuple[list[str], int, int]:
                """rglob follows NTFS junctions: each file is checked (sec d055091) — only until max_files are
                taken, off the event loop (perf c68d5ab P3); the rest is counted, not checked."""
                got, out_n = [], 0
                for i, p in enumerate(found):
                    if len(got) >= max_files:
                        return got, out_n, len(found) - i
                    try:
                        got.append(str(check_path(p, policy, write=False)))
                    except KompasMcpError:
                        out_n += 1
                return got, out_n, 0
            data_real = None
            if data_xlsx:                                 # plan 09 п. 4.3 (research 07, D11, D17)
                data_real = app.path(data_xlsx, write=True)
                if data_real.suffix.lower() != ".xlsx" or data_real.exists():
                    raise KompasMcpError(Code.VALIDATION if data_real.suffix.lower() != ".xlsx"
                                         else Code.CONFIRMATION_REQUIRED, f"data_xlsx: a new .xlsx ({data_real.name})")
            paths, outside, skipped = await asyncio.to_thread(inside)
            # a job, not one blocking call (perf 86c4473 P2: 80 files ≈ 80 s without progress)
            chunks = [{"doc": None, "doc_name": "", "format": "read", "files": paths[i:i + 10]}
                      for i in range(0, len(paths), 10)] or [{"doc": None, "doc_name": "", "format": "read",
                                                               "files": []}]
            files_read: list[dict[str, Any]] = []

            async def run(it: dict[str, Any]) -> dict[str, Any]:
                if not it["files"]:
                    return {"read": 0}
                inv = await app.call("set_inventory", {"paths": it["files"], "data": bool(data_xlsx)},
                                     timeout=max(120, (30 if data_xlsx else 15) * len(it["files"])))
                files_read.extend(inv["files"])
                return {"read": len(inv["files"])}

            async def on_done(job: Any) -> dict[str, Any]:
                matrix, findings = rv.set_findings(files_read)
                standards: dict[str, str] = {}
                findings = [annotate(f, standards) for f in findings]
                res = {"root": app.redactor.redact(str(real), "root"), "files": len(files_read), "matrix": matrix,
                       "summary": rv.summary(findings),
                       "findings": findings,
                       "not_checked": SET_NOT_CHECKED, "coverage": SET_COVERAGE,
                       "standards": standards}
                if where_used:
                    res["where_used"] = app.redactor.redact(rv.where_used(files_read, where_used))
                if data_real:
                    rv.set_data_xlsx(files_read, data_real)
                    res["data_xlsx"] = app.redactor.redact(str(data_real), "path")
                if skipped:
                    res["skipped_files"] = skipped
                if outside:
                    res["outside_roots_skipped"] = outside
                return {"report": res}
            job = app.jobs.start("project_check", chunks, run, on_done=on_done)
            job = await app.jobs.wait(job.id, wait_s)
            return ok(job.view())
        return await guarded(go)
