"""Clients with tools only (DeepSeek Harness has no MCP prompts; text-only models see no images): the workflow
scripts through kompas_status, and view_capture(save_to) writing the PNG for the user."""
import asyncio

from mcp.client import Client

from kompas_mcp.policy import Policy
from kompas_mcp.prompts import PRECHECK, WORKFLOWS
from kompas_mcp.server import build_server
from kompas_mcp.supervisor import Supervisor


def _run(tmp_path, coro):
    server = build_server(Policy(roots=(str(tmp_path),)), Supervisor(backend="fake"))

    async def main():
        async with Client(server) as c:
            return await coro(c)
    return asyncio.run(main())


def test_every_prompt_is_a_workflow(tmp_path):
    async def names(c):
        return {p.name for p in (await c.list_prompts()).prompts}
    assert _run(tmp_path, names) == set(WORKFLOWS)


def test_workflow_through_kompas_status(tmp_path):
    async def go(c):
        ok = await c.call_tool("kompas_status", {"workflow": "precheck",
                                                 "workflow_args": {"folder": "D:/Изделие", "tz": "масса ≤ 5 кг"}})
        bad = await c.call_tool("kompas_status", {"workflow": "modify_parameter", "workflow_args": {"doc": "d"}})
        return ok, bad
    ok, bad = _run(tmp_path, go)
    sc = ok.structured_content
    assert not ok.is_error and sc["title"].startswith("Самопроверка")
    assert "D:/Изделие" in sc["script"] and "масса ≤ 5 кг" in sc["script"] and PRECHECK[:30] in sc["script"]
    assert bad.is_error and "change" in bad.structured_content["error"]["message"]


def test_view_capture_save_to(tmp_path):
    async def go(c):
        doc = (await c.call_tool("doc_create", {"kind": "part"})).structured_content["document"]["doc"]
        first = await c.call_tool("view_capture", {"doc": doc, "save_to": str(tmp_path / "shot.png")})
        again = await c.call_tool("view_capture", {"doc": doc, "save_to": str(tmp_path / "shot.png")})
        outside = await c.call_tool("view_capture", {"doc": doc, "save_to": str(tmp_path.parent / "x.png")})
        return first, again, outside
    first, again, outside = _run(tmp_path, go)
    assert not first.is_error and (tmp_path / "shot.png").read_bytes().startswith(b"\x89PNG")
    assert first.structured_content["saved_to"].endswith("shot.png")
    assert not any(getattr(x, "type", "") == "image" for x in first.content)     # file only, no inline image
    assert again.is_error and again.structured_content["error"]["code"] == "CONFIRMATION_REQUIRED"
    assert outside.is_error and outside.structured_content["error"]["code"] == "PATH_DENIED"


def test_read_only_profile_writes_no_files(tmp_path):
    server = build_server(Policy(roots=(str(tmp_path),), profile="read-only"), Supervisor(backend="fake"))

    async def main():
        async with Client(server) as c:
            docs = (await c.call_tool("doc_list", {})).structured_content
            doc = (docs.get("documents") or [{}])[0].get("doc", "doc:0:x")
            shot = await c.call_tool("view_capture", {"doc": doc, "save_to": str(tmp_path / "s.png")})
            log = await c.call_tool("kompas_status", {"changes_export": str(tmp_path / "log.xlsx")})
            return shot, log
    shot, log = asyncio.run(main())
    assert shot.is_error and shot.structured_content["error"]["code"] == "POLICY_DENIED"
    assert log.is_error and log.structured_content["error"]["code"] == "POLICY_DENIED"
    assert not (tmp_path / "s.png").exists() and not (tmp_path / "log.xlsx").exists()


def test_every_workflow_can_be_asked_through_kompas_status(tmp_path):
    """ad70dda added design_inputs / calc_inputs to the prompts but not to kompas_status(workflow=…): a client
    without prompts could not reach them."""
    async def schema(c):
        t = next(t for t in (await c.list_tools()).tools if t.name == "kompas_status")
        return t.input_schema["properties"]["workflow"]
    w = _run(tmp_path, schema)
    enum = next(x["enum"] for x in w.get("anyOf", [w]) if "enum" in x)
    assert set(enum) == set(WORKFLOWS)
