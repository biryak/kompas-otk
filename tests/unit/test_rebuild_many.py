"""Plan 09 item 3.6: drw_rebuild(files=[…]) — every drawing a model change touches in one job, one report row each,
each left open and unsaved. The orchestration is in the tool layer: a stub supervisor stands for KOMPAS."""
import asyncio

from mcp.client import Client

from kompas_mcp.errors import Code, KompasMcpError
from kompas_mcp.policy import Policy
from kompas_mcp.server import build_server


class StubSup:
    gen = 7

    def __init__(self):
        self.calls = []

    async def call(self, method, params=None, **kw):
        self.calls.append((method, dict(params or {})))
        if method == "doc_open":
            n = params["path"][-5]
            return {"document": {"doc": "doc:7:0000000" + n}}
        if method == "doc_list":
            return {"documents": [{"doc": "doc:7:0000000a"}, {"doc": "doc:7:0000000b"}]}
        if method == "doc_original":
            return {"original": False}
        if method == "drw_rebuild":
            if params["doc"].endswith("b"):
                raise KompasMcpError(Code.VALIDATION, "the drawing has no associative views")
            return {"document": {"doc": params["doc"]}, "changed_dimensions": [{"old": 40, "new": 45}],
                    "unbound_dimensions": [], "unsaved": True}
        raise AssertionError(method)

    async def close(self):
        pass


def test_rebuild_many_reports_each_drawing(tmp_path):
    for n in ("a", "b"):
        (tmp_path / f"{n}.cdw").write_bytes(b"x")
    sup = StubSup()
    server = build_server(Policy(roots=(str(tmp_path),)), sup)

    async def go():
        async with Client(server) as c:
            bad = await c.call_tool("drw_rebuild", {"files": [str(tmp_path / "a.cdw")], "save": True})
            r = await c.call_tool("drw_rebuild", {"files": [str(tmp_path / "a.cdw"), str(tmp_path / "b.cdw")]})
            if r.structured_content.get("status") == "running":
                r = await c.call_tool("job_status", {"job_id": r.structured_content["job_id"], "wait_s": 10})
            return bad, r
    bad, r = asyncio.run(go())
    assert bad.is_error and "files goes without doc and save" in bad.structured_content["error"]["message"]
    sc = r.structured_content
    assert (sc["done"], sc["failed"]) == (1, 1), sc["results"]
    ok_row = next(x for x in sc["results"] if x["ok"])
    assert ok_row["changed_dimensions"] == [{"old": 40, "new": 45}] and ok_row["left_open"] and ok_row["unsaved"]
    bad_row = next(x for x in sc["results"] if not x["ok"])
    assert "associative" in bad_row["error"]["message"]
    assert sc["open_documents"] == 2 and "save" in sc["note"]
    assert [m for m, p in sup.calls if m == "doc_open"] == ["doc_open", "doc_open"]
    assert all(p.get("read_only") is False for m, p in sup.calls if m == "doc_open")
