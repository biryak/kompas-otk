"""inspect_model(sections=['review']) on a drawing/specification goes to doc_review, not the 3D checklist."""

import asyncio
import json

from mcp.client import Client

from kompas_mcp.policy import Policy
from kompas_mcp.server import build_server
from kompas_mcp.supervisor import Supervisor


def test_review_of_a_drawing_is_the_crosscheck():
    server = build_server(Policy(roots=(r"C:\fake",)), Supervisor(backend="fake"))
    app = server.kompas_app
    calls = []

    async def fake_call(name, args, **kw):
        calls.append(name)
        if name == "inspect_model":
            return {"backend": "com", "doc": args["doc"], "type": "drawing", "views": []}
        if name == "doc_review":
            return {"summary": {"error": 1, "warning": 0, "info": 0},
                    "findings": [{"severity": "error", "code": "DIM_TEXT_OVERRIDDEN", "message": "x"}]}
        raise AssertionError(name)
    app.call = fake_call

    async def main():
        async with Client(server) as c:
            doc = f"doc:{app.sup.gen}:0a1b2c3d"
            r = await c.call_tool("inspect_model", {"doc": doc, "sections": ["review"]})
            return json.loads(r.content[0].text)
    res = asyncio.run(main())
    assert calls == ["inspect_model", "doc_review"]
    assert res["review"]["findings"][0]["code"] == "DIM_TEXT_OVERRIDDEN"
