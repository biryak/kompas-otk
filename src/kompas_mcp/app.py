"""What every tool module shares: the App (policy, supervisor, redaction, audit, jobs — the one way to the backend),
the result builders, the uniform error handling and the tool annotations."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Annotated, Any

from mcp_types import CallToolResult, ImageContent, TextContent, ToolAnnotations
from pydantic import Field

from . import __version__
from .audit import Audit
from .errors import Code, KompasMcpError
from .handles import parse_doc
from .jobs import Jobs
from .materials_seen import SeenMaterials
from .policy import Policy, check_path
from .redact import Redactor
from .supervisor import Supervisor

log = logging.getLogger("kompas_mcp.server")

READ = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)
OPEN = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=False)
EDIT = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=False)
DESTRUCTIVE = ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=False,
                              open_world_hint=False)
DocHandle = Annotated[str, Field(description="Document handle (doc_list)")]


def _text(obj: Any) -> TextContent:
    # compact: every answer stays in the model's context and is read again each turn (TOKENS.md 2: −10…25 % on
    # a list answer); the user decided on 26.11.2026 that this safe cut is done, the descriptors and the second
    # channel (structured_content) are not touched
    return TextContent(type="text", text=json.dumps(obj, ensure_ascii=False, separators=(",", ":"), default=str))


def ok(result: dict[str, Any], image_b64: str | None = None, slim_text: dict[str, Any] | None = None
       ) -> CallToolResult:
    content: list[Any] = [_text(slim_text if slim_text is not None else result)]
    if image_b64:
        content.append(ImageContent(type="image", data=image_b64, mime_type="image/png"))
    return CallToolResult(content=content, structured_content=result)


def fail(err: KompasMcpError) -> CallToolResult:
    d = {"error": err.to_dict()}
    return CallToolResult(content=[_text(d)], structured_content=d, is_error=True)


async def guarded(fn: Callable[[], Awaitable[Any]]) -> Any:
    """Uniform error handling for every tool: a KompasMcpError becomes an error result, anything else INTERNAL."""
    try:
        return await fn()
    except KompasMcpError as e:
        return fail(e)
    except Exception as e:  # noqa: BLE001
        log.exception("tool failed")
        return fail(KompasMcpError(Code.INTERNAL, f"{type(e).__name__}: {e}"))


def given(**kw: Any) -> dict[str, Any]:
    """The arguments the caller actually passed (not None), in the order written."""
    return {k: v for k, v in kw.items() if v is not None}


class App:
    def __init__(self, policy: Policy, supervisor: Supervisor):
        self.policy = policy
        self.sup = supervisor
        self.redactor = Redactor(enabled=policy.redact)
        self.seen = SeenMaterials()
        self.audit = Audit()
        self._not_2d: set[str] = set()
        self.audit.attribution.update({"server": __version__, "profile": policy.profile})
        self.jobs = Jobs()

    # mutations allowed on an archived original: none that change it; saving/closing leave it as it is
    ORIGINAL_OK = {"doc_save", "doc_close", "doc_original"}

    async def call(self, method: str, params: dict[str, Any] | None = None, **kw: Any) -> dict[str, Any]:
        confirmed_by = kw.pop("confirmed_by", None)
        shown = params or {}
        params = self.redactor.unredact(shown)
        if kw.get("mutating") and method not in self.ORIGINAL_OK and isinstance(params.get("doc"), str):
            await self._guard_original(params["doc"])
        t0 = time.monotonic()
        gen = self.sup.gen
        try:
            res = await self.sup.call(method, params, **kw)
        except KompasMcpError as e:
            self.audit.write(method=method, params=shown, mutating=kw.get("mutating", False), gen=gen,
                             duration_s=time.monotonic() - t0, outcome="error", error=e.to_dict(),
                             confirmed_by=confirmed_by)
            raise
        self.audit.write(method=method, params=shown, mutating=kw.get("mutating", False), gen=gen,
                         duration_s=time.monotonic() - t0, outcome="ok", result=res, confirmed_by=confirmed_by)
        return self.redactor.redact(res)

    async def mutate(self, method: str, doc: str, params: dict[str, Any] | None = None, *, timeout: float = 120,
                     **kw: Any) -> dict[str, Any]:
        """A call that changes ONE document: the handle is checked against the worker generation (STALE_REF) and the
        document is flagged needs_review if the outcome stays unknown."""
        ref = parse_doc(doc, self.sup.gen)
        return await self.call(method, {"doc": doc, **(params or {})}, timeout=timeout, mutating=True,
                               doc_key=ref.key, **kw)

    def path(self, text: str, *, write: bool) -> Path:
        """A path the model named -> the real path, checked against the allowed roots (PATH_DENIED)."""
        return check_path(self.redactor.unredact_str(text), self.policy, write=write)

    async def _guard_original(self, doc: str) -> None:
        """An archived original (графа 19 filled) is read-only for the AI (ESKD set review: changes only by a change
        notice). Checked by the server before any mutation of a drawing / specification; a handle once seen as a
        part or assembly is not asked again (perf d9d755f P3: the type of a document does not change)."""
        if doc in self._not_2d:
            return
        try:
            info = await self.sup.call("doc_original", {"doc": doc}, timeout=30)
        except KompasMcpError:
            return                                  # not open / not ours to judge: the mutation itself will say
        if info.get("not_2d"):
            self._not_2d.add(doc)
            return
        if info.get("original"):
            raise KompasMcpError(Code.CONFIRMATION_REQUIRED, f"{doc} is an archived original (инв. № подл. "
                                 f"{info.get('inventory')}): the AI does not change it",
                                 hint="changes to an original go through a change notice (извещение, ГОСТ 2.503) "
                                      "and are made by people; work on a copy if the user asks")

    async def remember_model_material(self, res: dict[str, Any]) -> None:
        """Owner decision Р7: the material of a model that was read (a lesson's sample) is remembered with
        source=model, so part_set_properties(material_id) can give it to another part. Not the material KOMPAS gives
        every new part (nobody chose it), not an empty one, not an assembly's. Adds `material_id` to the answer."""
        if res.get("type") != "part":
            return
        holder = res.get("properties") or res.get("mass") or {}
        name, dens = (holder.get("material") or "").strip(), holder.get("density_g_cm3")
        if not name or not isinstance(dens, (int, float)) or not 0 < dens <= 30 or holder.get("material_from_template"):
            return
        from . import template_material
        if "properties" not in res and template_material.is_template(holder["material"], dens):
            return                                   # a mass-only read does not carry the template flag
        item = self.seen.knows(holder["material"], float(dens))
        if item is None:                             # a new one: the write takes a cross-process lock (a thread)
            item = await asyncio.to_thread(self.seen.add, holder["material"], float(dens), "model")
        holder["material_id"] = item["material_id"]

    async def apply_material(self, doc: str, name: str, density: float, location: str = "") -> dict[str, Any]:
        """material_apply + remember the previous material so the change can be reverted (it is not in Undo).
        `location` keeps the part linked to its ПОЛИНОМ handbook entry."""
        res = await self.mutate("material_apply", doc, {"material": name, "density_g_cm3": density,
                                                        "location": location})
        prev = res.get("receipt", {}).get("before") or {}
        dens = prev.get("density_g_cm3")
        if prev.get("material") and not (isinstance(dens, (int, float)) and dens > 0):
            # plan 09 Х.7: a previous material without a density ended the call in INTERNAL after the change
            res["restore_note"] = (f"the previous material «{prev['material']}» had no density: it cannot be put "
                                   "back by restore_material_id — the user picks it again")
        elif prev.get("material"):                    # linked to the handbook -> a handbook entry, else 'model'
            loc = prev.get("material_location") or ""
            item = await asyncio.to_thread(self.seen.add, prev["material"], prev["density_g_cm3"],
                                           "kompas_handbook" if loc else "model", loc)
            res["restore_material_id"] = item["material_id"]   # in a thread: the lock may wait (perf b88bd8a)
        return res


async def mutating_tool(app: App, method: str, doc: str, params: dict[str, Any],
                        timeout: float = 120) -> CallToolResult:
    """The whole body of a tool that only forwards its arguments to one mutating backend method."""
    async def go() -> CallToolResult:
        return ok(await app.mutate(method, doc, params, timeout=timeout))
    return await guarded(go)
