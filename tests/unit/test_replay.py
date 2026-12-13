"""Full server stack against answers recorded from a live KOMPAS 25 (tests/cassettes, tools/record_cassette.py)."""

import asyncio
from pathlib import Path

import pytest
from mcp.client import Client

from kompas_mcp.policy import Policy
from kompas_mcp.server import build_server
from kompas_mcp.supervisor import Supervisor

CASSETTE = Path(__file__).resolve().parents[1] / "cassettes" / "plate.jsonl"


@pytest.fixture(autouse=True)
def cassette(monkeypatch):
    monkeypatch.setenv("KOMPAS_MCP_CASSETTE", str(CASSETTE))


def test_replay_real_kompas_answers():
    async def go():
        server = build_server(Policy(roots=(r"C:\fake",)), Supervisor(backend="replay"))
        try:
            async with Client(server) as c:
                docs = (await c.call_tool("doc_list", {})).structured_content["documents"]
                h = next(d["doc"] for d in docs if d["active"])
                assert h.startswith(f"doc:{server.kompas_app.sup.gen}:")  # generation re-localised
                r = (await c.call_tool("inspect_model", {"doc": h, "sections": [
                    "tree", "variables", "mass", "bbox", "properties", "errors", "naming", "embodiment"]})
                     ).structured_content
                assert abs(r["mass"]["volume_mm3"] - 56858.4073) < 0.01
                assert r["bbox_mm"]["size"] == pytest.approx([100, 60, 10])
                assert [t["name"] for t in r["tree"]][-1] == "Отв_D20"
                cyl = await c.call_tool("select", {"doc": h, "kind": "face", "surface_type": "cylinder",
                                                   "expect_count": 1})
                assert cyl.structured_content["candidates"][0]["radius_mm"] == pytest.approx(10)
                bad = await c.call_tool("select", {"doc": h, "kind": "face", "surface_type": "plane",
                                                   "expect_count": 1})
                assert bad.is_error and len(bad.structured_content["error"]["details"]["candidates"]) == 6
                img = await c.call_tool("view_capture", {"doc": h, "size": 400})
                assert any(getattr(x, "type", "") == "image" for x in img.content)
                miss = await c.call_tool("selection_get", {"doc": h})
                assert miss.is_error and miss.structured_content["error"]["code"] == "CAPABILITY_MISSING"
        finally:
            await server.kompas_app.sup.close()
    asyncio.run(go())


def test_cassette_scrubs_user_profile(tmp_path):
    import json
    import os

    from kompas_mcp.backends.replay import record
    home = os.path.expanduser("~")
    f = tmp_path / "c.jsonl"
    record(str(f), "doc_list", {}, result={"path": home + r"\Desktop\a.m3d", "gen": "doc:5:0a1b2c3d"})
    text = f.read_text(encoding="utf-8")
    assert home.lower() not in text.lower() and os.path.basename(home).lower() not in text.lower()
    assert json.loads(text)["result"]["gen"] == "doc:{GEN}:0a1b2c3d"
    assert all("pytest-of" not in line for line in CASSETTE.read_text(encoding="utf-8").splitlines()
               if "<user>" not in line)
