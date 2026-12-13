"""MCP resources: read-only views of what the tools return (status, documents, document sections, the session
log, the KOMPAS API reference)."""

from __future__ import annotations

import asyncio
import base64
import json
from typing import Any

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ResourceError

from .app import App
from .errors import Code, KompasMcpError
from .handles import parse_doc

DOC_SECTIONS = {"tree", "variables", "mass", "bbox", "properties", "embodiment", "errors", "naming",
                "bodies", "sketches", "holes", "stock", "unfold"}


def register_resources(mcp: MCPServer, app: App) -> None:
    policy = app.policy

    @mcp.resource("kompas://status", mime_type="application/json", description="Same as kompas_status")
    async def r_status() -> str:
        return json.dumps({"worker": app.sup.info(), "policy": policy.summary()}, ensure_ascii=False)

    async def _res(coro: Any) -> str:
        """Resources answer JSON like the tools, errors included (a resource has no isError flag)."""
        try:
            return json.dumps(await coro, ensure_ascii=False)
        except KompasMcpError as e:
            return json.dumps({"error": e.to_dict()}, ensure_ascii=False)

    @mcp.resource("kompas://docs", mime_type="application/json", description="Same as doc_list")
    async def r_docs() -> str:
        return await _res(app.call("doc_list"))       # plan 09 Х.6: the error in the same wrapper

    @mcp.resource("kompas://materials", mime_type="application/json",
                  description="Materials already taken from KOMPAS's handbook")
    async def r_materials() -> str:
        return json.dumps(app.seen.search(""), ensure_ascii=False)

    if policy.allow_screenshot:
        # registered before kompas://doc/{doc}/{section}: templates match in registration order
        @mcp.resource("kompas://doc/{doc}/preview.png", mime_type="image/png",
                      description="PNG of the document as KOMPAS renders it, like view_capture (800 px)")
        async def r_preview(doc: str) -> bytes:
            try:
                parse_doc(doc, app.sup.gen)
                res = await app.call("view_capture", {"doc": doc, "size": 800}, timeout=60)
            except KompasMcpError as e:
                # plan 09 Х.6: a PNG resource cannot answer JSON; ResourceError carries the same {"error": …} text
                # (anything else reaches the client as a bare «Error reading resource»)
                raise ResourceError(json.dumps({"error": e.to_dict()}, ensure_ascii=False)) from e
            return base64.b64decode(res["png_base64"])

    @mcp.resource("kompas://doc/{doc}/{section}", mime_type="application/json",
                  description="Read-only part of a document report, like inspect_model: section = tree, variables, "
                              "mass, bbox, properties, errors, embodiment, naming; 'stamp' = title block (drawings, "
                              "specifications). doc = handle from doc_list")
    async def r_doc(doc: str, section: str) -> str:
        async def go() -> dict[str, Any]:
            parse_doc(doc, app.sup.gen)
            if section == "stamp":
                return await app.call("stamp_get", {"doc": doc, "sheet": 0}, timeout=60)
            if section not in DOC_SECTIONS:
                raise KompasMcpError(Code.VALIDATION, f"unknown section {section!r}",
                                     details={"allowed": sorted(DOC_SECTIONS | {"stamp"})})
            return await app.call("inspect_model", {"doc": doc, "sections": [section], "page": 0}, timeout=120)
        return await _res(go())

    @mcp.resource("kompas://session/log", mime_type="application/json",
                  description="Changes made through this server in this session: what, where, before/after, whether "
                              "Ctrl+Z reverts it")
    async def r_session_log() -> str:
        return json.dumps(app.redactor.redact(app.audit.session_log(limit=0, full=True)), ensure_ascii=False,
                          indent=1, default=str)

    @mcp.resource("kompas://api/{name}", mime_type="application/json",
                  description="KOMPAS API reference for one interface or enum (e.g. IPart7, ksObj3dTypeEnum) from "
                              "the type libraries of the installed KOMPAS: one line per member, Name(params) [get/put]")
    async def r_api(name: str) -> str:
        return await _api(name, None)

    @mcp.resource("kompas://api/{name}/{member}", mime_type="application/json",
                  description="One member of a KOMPAS API interface: signature, property kinds, help string")
    async def r_api_member(name: str, member: str) -> str:
        return await _api(name, member)

    async def _api(name: str, member: str | None) -> str:
        async def go() -> dict[str, Any]:
            try:
                from .com.apidoc import describe
                return await asyncio.to_thread(describe, name, member)
            except Exception as e:  # noqa: BLE001  # no KOMPAS installed, no pywin32, unreadable TLB
                raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS type libraries are not available: {e}") from e
        return await _res(go())
