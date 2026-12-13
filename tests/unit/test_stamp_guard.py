"""Title-block cells for people, signatures, dates, литера and changes need the user's word; under the enterprise
policy signatures, Н.контр., Утв. and the литера are refused outright (engineer lifecycle review, item 1)."""

import asyncio
import json

from mcp.client import Client

from kompas_mcp.policy import Policy
from kompas_mcp.server import build_server
from kompas_mcp.stamp_cells import guard
from kompas_mcp.supervisor import Supervisor


def test_guard_sets():
    assert guard({"organization": "КБ", "scale": "1:1"}, False, False) == ([], [])
    assert guard({"developer": "Иванов", "130": "16.11.26", "litera1": "О"}, False, False) == (
        [], ["developer", "130", "litera1"])
    assert guard({"developer": "Иванов"}, True, False) == ([], [])
    # signatures never, whatever the flags and policy
    assert guard({"developer_sign": "x", "change_sign": "y"}, True, False) == (["developer_sign", "change_sign"], [])
    forbidden, confirm = guard({"norm_control": "Петров", "tech_control": "С", "132": "d", "developer": "Иванов"},
                               True, True)
    assert forbidden == ["norm_control", "tech_control", "132"] and confirm == []
    # require_human_confirm: the model's flag is not enough
    assert guard({"developer": "Иванов"}, True, False, human_confirm=True) == ([], ["developer"])


def test_tool_refuses_before_kompas():
    server = build_server(Policy(roots=(r"C:\fake",)), Supervisor(backend="fake"))
    app = server.kompas_app
    called = []

    async def fake_call(name, args, **kw):
        called.append(name)
        return {"ok": True}
    app.call = fake_call

    async def main():
        async with Client(server) as c:
            doc = f"doc:{app.sup.gen}:0a1b2c3d"
            r = await c.call_tool("drw_set_stamp", {"doc": doc, "cells": {"checker": "Петров"}})
            return json.loads(r.content[0].text)
    res = asyncio.run(main())
    assert res["error"]["code"] == "CONFIRMATION_REQUIRED" and called == []
