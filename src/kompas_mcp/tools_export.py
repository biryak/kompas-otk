"""MCP tool `export` (a background job, PLAN §5 #25): target file names, the pre-release check and the manifest of
what was handed over."""

from __future__ import annotations

import hashlib
import os
import re
import time
from pathlib import Path
from typing import Annotated, Any, Literal

from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp_types import CallToolResult
from pydantic import Field

from . import review as rv
from .app import EDIT, App, fail, guarded, ok
from .confirm import ask_user
from .errors import Code, KompasMcpError
from .tools_docs import confirm_overwrite, docs_by_handle
from .xlsx_lite import write_xlsx

FORMAT = Literal["step214", "step242", "iges", "stl", "png", "pdf", "svg", "dxf", "dwg", "xlsx", "ods", "idf"]
EXT = {"step214": ".stp", "step242": ".stp", "iges": ".igs", "stl": ".stl", "png": ".png", "pdf": ".pdf",
       "svg": ".svg", "dxf": ".dxf", "dwg": ".dwg", "xlsx": ".xlsx", "ods": ".ods", "idf": ".emn"}
_BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def safe_stem(name: str, has_ext: bool = True) -> str:
    """has_ext=False: the name is not a file name (a designation «АБВГ.711141.001 Плита» has dots that are not an
    extension)."""
    stem = (Path(name).stem if has_ext else name) if name else "document"
    stem = _BAD.sub("_", stem).strip(" .") or "document"
    return stem[:120]


def plan_targets(docs: list[dict[str, Any]], formats: list[str], out_dir: Path,
                 stems: dict[str, str] | None = None) -> list[dict[str, Any]]:
    """One target file per (document, format); distinct names when two documents or both STEP flavours collide.
    stems: file name per document handle (e.g. «АБВГ.711141.001 Плита» when named by designation)."""
    items, used = [], set()
    both_step = "step214" in formats and "step242" in formats
    for d in docs:
        given = (stems or {}).get(d["doc"])
        stem = safe_stem(given, has_ext=False) if given else safe_stem(d.get("name") or "")
        for fmt in formats:
            suffix = {"step214": "_AP214", "step242": "_AP242"}.get(fmt, "") if both_step else ""
            name = f"{stem}{suffix}{EXT[fmt]}"
            first, k = name, 1
            while name.lower() in used:
                k += 1
                name = f"{stem}{suffix}_{k}{EXT[fmt]}"
            used.add(name.lower())
            item = {"doc": d["doc"], "doc_name": d.get("name"), "format": fmt, "out_path": str(out_dir / name)}
            if name != first:      # plan 09 П.30 / gap И6: the second document of the same name got «_2» in silence
                item["renamed_from"] = first
            items.append(item)
    return items


async def identities(app: App, docs: list[dict[str, Any]]) -> dict[str, tuple[str, str, str]]:
    """Designation, name and литера per document for the manifest and file names: models from their
    properties, drawings and specifications from the title block."""
    out = {}
    for d in docs:
        try:
            if d["type"] in ("part", "assembly"):
                p = (await app.call("inspect_model", {"doc": d["doc"], "sections": ["properties"]},
                                    timeout=60))["properties"]
                out[d["doc"]] = (p.get("marking", ""), p.get("name", ""), "")
            else:
                c = (await app.call("stamp_get", {"doc": d["doc"]}, timeout=60))["cells"]
                first = [(c.get(k) or "").split("\n")[0].strip() for k in ("2", "1")]
                out[d["doc"]] = (first[0], first[1], "".join(c.get(k, "") for k in ("40", "41", "42")))
        except KompasMcpError:
            out[d["doc"]] = ("", "", "")
    return out


async def release_problems(app: App, docs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Pre-release check (engineer lifecycle review, item 3): unsaved, review errors, detached / hand-typed
    dimensions, drawings older than their models."""
    out: list[dict[str, Any]] = []
    for d in docs:
        name = d.get("name")
        if d.get("changed") or not d.get("path"):
            out.append({"doc": name, "problem": "unsaved changes" if d.get("path") else "never saved"})
        if d["type"] in ("part", "assembly"):
            rep = await app.call("inspect_model", {"doc": d["doc"], "sections": rv.REVIEW_NEEDS}, timeout=120)
            fs = [f for f in rv.findings(rep) if f["severity"] == "error"]
        elif d["type"] == "drawing":
            rep = await app.call("inspect_model", {"doc": d["doc"], "sections": ["review"], "sizes": False},
                                 timeout=120)     # MODEL_SIZE_NOT_SHOWN is info: no model copy here (perf 03198e4)
            fs = [f for f in rep["review"]["findings"]
                  if f["severity"] == "error" or f["code"] in ("DIM_NOT_BOUND", "MODEL_UNSAVED")]
            dpath = d.get("path")
            for v in rep.get("views", []):
                m = v.get("model")
                if dpath and m and os.path.isfile(m) and os.path.isfile(dpath) \
                        and os.path.getmtime(m) > os.path.getmtime(dpath):
                    out.append({"doc": name, "problem": f"the drawing is older than its model {Path(m).name}: "
                                                        "drw_rebuild, check, save"})
                    break
        elif d["type"] == "specification":
            fs = [f for f in (await app.call("doc_review", {"doc": d["doc"]}, timeout=120))["findings"]
                  if f["severity"] == "error"]
        else:
            fs = []
        out += [{"doc": name, "problem": f["message"], "code": f["code"]} for f in fs]
    return out


def write_manifest(job: Any, out_dir: Path, idents: dict[str, tuple[str, str, str]]) -> tuple[Path, int]:
    """manifest.xlsx of the files a finished export job wrote: the record of what was handed over."""
    rows = []
    for r in job.results:
        if not r.get("ok") or r.get("format") == "release_check":
            continue
        files = r.get("files") or [{"path": r.get("out_path")}]
        for f in files:
            p = Path(f["path"])
            if not p.is_file():
                continue
            with open(p, "rb") as fh:                # chunks: constant memory (perf 48fb3ec P3)
                h = hashlib.file_digest(fh, "sha256").hexdigest()
            mark, name, litera = idents.get(r["doc"], ("", "", ""))
            rows.append([p.name, r.get("doc_name", ""), mark, name, litera, r["format"],
                         p.stat().st_size, h,
                         time.strftime("%Y-%m-%d %H:%M", time.localtime(p.stat().st_mtime))])
    out = out_dir / "manifest.xlsx"
    write_xlsx(out, ["Файл", "Документ", "Обозначение", "Наименование", "Литера", "Формат",
                     "Размер, байт", "SHA256", "Дата"], rows, sheet_name="Передача")
    return out, len(rows)


def register_export_tool(mcp: MCPServer, app: App) -> None:
    policy = app.policy

    @mcp.tool(annotations=EDIT, title="Export")
    async def export(
        sources: Annotated[list[str], Field(min_length=1, max_length=100, description="document handles")],
        formats: Annotated[list[FORMAT], Field(min_length=1, description=(
            "3D: step214, step242, iges, stl, png; drawings: pdf, dxf (mm, 1:1), dwg (AutoCAD 2018, mm 1:1, "
            "header says inches), svg, png; "
            "specifications: pdf, xlsx, ods; a board unit assembly (made from IDF): idf — the board file .emn back "
            "to ECAD with the outline, holes and places as they are in KOMPAS now"))],
        out_dir: Annotated[str, Field(description="existing folder inside the allowed roots")],
        overwrite: Annotated[bool, Field(description="replace existing files (only after the user agreed)")] = False,
        verify: Annotated[bool, Field(description="re-open exported STEP/IGES and compare the volume (±0.1 %)")]
        = True,
        author: Annotated[str, Field(description="author written into STEP/IGES headers (default: none)")] = "",
        organization: Annotated[str, Field(description="organisation for STEP/IGES headers")] = "",
        wait_s: Annotated[float, Field(ge=0, le=120, description="wait up to this long before returning")] = 20,
        release_check: Annotated[bool, Field(description=(
            "before a RELEASE to other people: refuse with the list of problems when a source is unsaved, its "
            "review has errors, a drawing has dimensions detached from the model or is older than its model"))]
        = False,
        release_override: Annotated[bool, Field(description="export anyway after the user saw the problems")]
        = False,
        manifest: Annotated[bool, Field(description=(
            "write manifest.xlsx next to the files: file, document, designation, name, литера, format, size, "
            "SHA256, date — the record of what was handed over"))] = False,
        name_by: Annotated[Literal["document", "designation"], Field(description=(
            "file names: the document name, or «designation name» from the model / title block (as production "
            "and PDM expect, e.g. «АБВГ.711141.001 Плита.step»)"))] = "document",
        stl: Annotated[dict[str, float] | None, Field(description=(
            "stl only: {angle_deg, edge_mm, deviation_mm} — mesh fineness (default: KOMPAS's own: 7.2°, no edge limit, "
            "0.1 mm)"))] = None,
        file_names: Annotated[dict[str, str] | None, Field(description=(
            "{document handle: file name without extension}: wins over the document name / name_by (a name wrapped "
            "onto the title block's second line is cut at the break: say the whole one here)"))] = None,
        ctx: Context = None,  # type: ignore[assignment]  # injected by the MCP server
    ) -> CallToolResult:
        """Export documents to exchange formats as a background JOB (one checkpoint per file): returns the job
        state after wait_s; poll job_status(job_id) until status is done/partial/failed. Sources are never
        modified. File names: <document name>.<ext> in out_dir. STEP/IGES headers carry no local paths or
        Windows user name. Drawings are exported from their saved file (save first)."""
        async def prepare() -> tuple[Any, dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
            real = app.path(out_dir, write=True)
            if not real.is_dir():
                raise KompasMcpError(Code.VALIDATION, f"{real} is not an existing folder")
            docs = await docs_by_handle(app)
            missing = [s for s in sources if s not in docs]
            if missing:
                raise KompasMcpError(Code.NOT_FOUND, f"not open: {missing}", hint="call doc_list")
            idents = await identities(app, [docs[s] for s in sources]) if (manifest or name_by == "designation") else {}
            stems = ({h: " ".join(x for x in (v[0], v[1]) if x) for h, v in idents.items() if v[0]}
                     if name_by == "designation" else None)
            if file_names:
                unknown = sorted(set(file_names) - set(sources))
                if unknown:
                    raise KompasMcpError(Code.VALIDATION, f"file_names: not among sources: {unknown}")
                stems = {**(stems or {}), **{h: str(n) for h, n in file_names.items() if str(n).strip()}}
            items = plan_targets([docs[s] for s in sources], list(dict.fromkeys(formats)), real, stems)
            for it in items:
                confirm_overwrite(policy, it["out_path"], overwrite)
            if manifest:
                confirm_overwrite(policy, str(real / "manifest.xlsx"), overwrite)
            return real, docs, idents, items

        override_by: Any = None
        prepared: list[Any] = []
        if release_override:
            # plan 09 Х.4: a bad folder, handle or existing file is said BEFORE the user is asked to override
            try:
                prepared.extend(await prepare())
            except KompasMcpError as e:
                return fail(e)
            try:
                override_by = await ask_user(ctx, "Выгрузить документы, несмотря на найденные проверкой перед "
                                                  "выпуском проблемы?")
            except KompasMcpError as e:
                return fail(e)
            if override_by is not None and not isinstance(override_by, str):
                return override_by                     # InputRequiredResult: the client asks and retries
            override_by = override_by or "model_flag"

        async def go():
            real, docs, idents, items = prepared or await prepare()
            if override_by == "model_flag" and policy.require_human_confirm:
                raise KompasMcpError(Code.CONFIRMATION_REQUIRED, "release_override is the user's decision under "
                                     "this policy", hint="the user exports the documents with problems themselves")
            checking = release_check and not release_override
            blocked: dict[str, Any] = {}

            async def manifest_step(job: Any) -> dict[str, Any]:
                out, n = write_manifest(job, real, idents)
                return {"manifest": {"path": app.redactor.redact(str(out), "path"), "files": n}}

            async def run(it: dict[str, Any]) -> dict[str, Any]:
                if it.get("format") == "release_check":
                    # the first job step (perf 48fb3ec P2: tens of seconds blocked the export call itself)
                    problems = await release_problems(app, [docs[s] for s in sources])
                    if problems:
                        blocked["problems"] = problems
                        raise KompasMcpError(Code.CONFIRMATION_REQUIRED, f"{len(problems)} problem(s) before "
                                             "release: nothing exported", hint="show them to the user; fix, or "
                                             "repeat with release_override=true after an explicit «yes»",
                                             details={"problems": problems})
                    return {"problems": []}
                if blocked:
                    raise KompasMcpError(Code.CONFIRMATION_REQUIRED, "skipped: the release check found problems")
                res = await app.call("export_one", {"doc": it["doc"], "fmt": it["format"],
                                                    "out_path": it["out_path"], "verify": verify,
                                                    "author": author, "organization": organization,
                                                    **({"stl": stl} if stl and it["format"] == "stl" else {})},
                                     timeout=300)
                res.pop("backend", None)
                return res
            steps = ([{"doc": None, "doc_name": "", "format": "release_check", "out_path": ""}] if checking else []) \
                + items

            async def on_done(job: Any) -> dict[str, Any] | None:
                return None if blocked or not manifest else await manifest_step(job)
            clash = [f"{it['renamed_from']} -> {Path(it['out_path']).name}" for it in items if it.get("renamed_from")]
            notes = ([f"two documents have the same file name, the later one got a number: {'; '.join(clash)}"
                      + (" — name_by='designation' tells them apart" if name_by == "document" else "")]
                     if clash else [])
            job = app.jobs.start("export", steps, run, on_done=on_done, warnings=notes)
            if override_by:
                app.audit.note(method="export", doc=None, what="release_override", confirmed_by=override_by)
            job = await app.jobs.wait(job.id, wait_s)
            return ok(job.view())
        return await guarded(go)
