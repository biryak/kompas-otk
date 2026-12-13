"""Confirmation by a person (ESKD set review, item 2): with elicitation the server asks the user itself and the
model's flag does not count; without it the flag is recorded as model_flag; archived originals are read-only."""

import asyncio
import json

import mcp_types as types
from mcp.client import Client

from kompas_mcp.policy import Policy
from kompas_mcp.server import build_server
from kompas_mcp.supervisor import Supervisor


def _server(policy=None, original=False):
    server = build_server(policy or Policy(roots=(r"C:\fake",)), Supervisor(backend="fake"))
    app = server.kompas_app
    calls = []

    async def fake_call(name, args=None, **kw):
        calls.append((name, kw.get("confirmed_by")))
        return {"ok": True}
    app.call_backend = fake_call

    async def sup_call(name, args=None, **kw):
        if name == "doc_original":
            return {"original": original, "inventory": "1234" if original else None}
        calls.append((name, None))
        return {"ok": True}
    app.sup.call = sup_call
    return server, app, calls


async def _stamp(server, app, answer=None, **kw):
    async def on_elicit(context, params):
        return types.ElicitResult(action=answer[0], content=answer[1])
    client = Client(server, elicitation_callback=on_elicit) if answer else Client(server)
    async with client as c:
        doc = f"doc:{app.sup.gen}:0a1b2c3d"
        r = await c.call_tool("drw_set_stamp", {"doc": doc, "cells": {"developer": "Иванов"}, **kw})
        return json.loads(r.content[0].text)


def test_tool_schema_has_no_ctx():
    server, _, _ = _server()

    async def main():
        async with Client(server) as c:
            return {t.name: t for t in (await c.list_tools()).tools}
    tools = asyncio.run(main())
    assert "ctx" not in tools["drw_set_stamp"].input_schema["properties"]
    assert "ctx" not in tools["export"].input_schema["properties"]


def test_dialog_over_stdio_confirms_and_decline_stops():
    """A real stdio session (the in-memory transport has no back-channel for elicitation)."""
    import os
    import sys

    from mcp.client.stdio import StdioServerParameters, stdio_client
    asked = []

    def params():
        return StdioServerParameters(command=sys.executable, args=["-m", "kompas_mcp", "serve"],
                                     env={**os.environ, "KOMPAS_MCP_BACKEND": "fake", "KOMPAS_MCP_ROOTS": "C:\fake",
                                          "PYTHONIOENCODING": "utf-8"})

    # both answers in ONE stdio session, taken in turn (docs/perf/TESTS.md, item 4: one server start, not two)
    answers = [("decline", None), ("accept", {"confirm": True})]

    async def run():
        async def on_elicit(context, p):
            asked.append(p.message)
            action, content = answers[len(asked) - 1]
            return types.ElicitResult(action=action, content=content)
        out = []
        async with Client(stdio_client(params()), elicitation_callback=on_elicit, read_timeout_seconds=60) as c:
            st = await c.call_tool("kompas_status", {})
            gen = st.structured_content["worker"]["gen"]
            for _ in answers:
                r = await c.call_tool("drw_set_stamp", {"doc": f"doc:{gen}:0a1b2c3d",
                                                        "cells": {"developer": "Иванов"}, "confirmed_by_user": True})
                out.append(r.structured_content or json.loads(r.content[0].text))
        return out
    declined, accepted = asyncio.run(run())
    assert len(asked) == 2 and "Иванов" in asked[0]
    assert declined["error"]["code"] == "CONFIRMATION_REQUIRED" and "did not confirm" in declined["error"]["message"]
    # the fake backend has no drawing: past the confirmation the call fails on the document, not on the guard
    assert accepted.get("error", {}).get("code") != "CONFIRMATION_REQUIRED"


def test_without_dialog_the_flag_is_logged_as_model_flag():
    server, app, calls = _server()
    res = asyncio.run(_stamp(server, app, confirmed_by_user=True))
    assert res.get("confirmed_by") == "model_flag"
    assert app.audit.session_log()["changes"][-1]["confirmed_by"] == "model_flag"
    server, app, _ = _server(Policy(roots=(r"C:\fake",), require_human_confirm=True))
    res = asyncio.run(_stamp(server, app, confirmed_by_user=True))
    assert res["error"]["code"] == "CONFIRMATION_REQUIRED"


def test_archived_original_is_read_only():
    server, app, calls = _server(original=True)
    res = asyncio.run(_stamp(server, app, confirmed_by_user=True))
    assert res["error"]["code"] == "CONFIRMATION_REQUIRED" and "original" in res["error"]["message"]
    assert not [c for c in calls if c[0] == "drw_set_stamp"]
