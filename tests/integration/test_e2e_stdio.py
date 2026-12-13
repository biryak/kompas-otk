"""End-to-end: real `kompas-mcp serve` over stdio against a running, licensed KOMPAS-3D.
Builds a test part in a temp root, then drives it ONLY through MCP tools."""

import asyncio
import base64
import os
import sys
from pathlib import Path

import pytest

pytestmark = [pytest.mark.kompas,
              pytest.mark.skipif(os.environ.get("KOMPAS_INTEGRATION") != "1", reason="KOMPAS_INTEGRATION!=1")]

SPIKES = Path(__file__).resolve().parents[2] / "spikes"


@pytest.fixture(scope="module")
def part_file(tmp_path_factory):
    sys.path.insert(0, str(SPIKES))
    import _live as L  # noqa: E402
    root = tmp_path_factory.mktemp("kompas_root")
    path = root / "Плита_e2e.m3d"
    app = L.attach()
    doc = L.new_part(app)
    part = doc.TopPart
    L.extrude(part, L.sketch_rect(part, L.o3d_planeXOY, 0, 0, 100, 60, "Эск_плита"), 10.0, name="Плита")
    L.extrude(part, L.sketch_circle(part, L.o3d_planeXOY, 50, 30, 10, "Эск_отв"), 0, cut=True, through=True,
              direction=L.dtReverse, name="Отв_D20")
    doc.SaveAs(str(path))
    doc.Close(0)
    yield root, path
    for i in reversed(range(app.Documents.Count)):  # close what the server opened (read-only)
        d = L.cast(app.Documents.Item(i), "IKompasDocument")
        if d.PathName and Path(d.PathName) == path:
            d.Close(0)


def test_stdio_session(part_file):
    from mcp.client import Client
    from mcp.client.stdio import StdioServerParameters, stdio_client

    root, path = part_file
    params = StdioServerParameters(command=sys.executable, args=["-m", "kompas_mcp", "serve"],
                                   env={"KOMPAS_MCP_ROOTS": str(root), "PYTHONIOENCODING": "utf-8"})

    async def go():
        async with Client(stdio_client(params), read_timeout_seconds=180) as c:
            names = [t.name for t in (await c.list_tools()).tools]
            assert names[:3] == ["kompas_status", "doc_list", "doc_open"]

            st = await c.call_tool("kompas_status", {})
            assert not st.is_error and st.structured_content["kompas"]["connected"]

            op = await c.call_tool("doc_open", {"path": str(path)})
            assert not op.is_error, op.structured_content
            doc = op.structured_content["document"]["doc"]
            assert op.structured_content["document"]["read_only"]

            insp = await c.call_tool("inspect_model", {"doc": doc})
            sc = insp.structured_content
            assert not insp.is_error, sc
            assert abs(sc["mass"]["volume_mm3"] - 56858.4073) < 0.01
            assert [t["name"] for t in sc["tree"]][-2:] == ["Эск_отв", "Отв_D20"]

            sel = await c.call_tool("select", {"doc": doc, "kind": "face", "surface_type": "cylinder",
                                               "expect_count": 1})
            assert not sel.is_error and sel.structured_content["candidates"][0]["radius_mm"] == pytest.approx(10)

            cap = await c.call_tool("view_capture", {"doc": doc, "size": 400})
            assert any(getattr(x, "type", "") == "image" for x in cap.content)
            png = (await c.read_resource(f"kompas://doc/{doc}/preview.png")).contents[0]
            assert png.mime_type == "image/png" and base64.b64decode(png.blob).startswith(b"\x89PNG")

            out = root / "release"
            out.mkdir()
            ex = await c.call_tool("export", {"sources": [doc], "formats": ["step214"], "out_dir": str(out),
                                              "release_check": True, "manifest": True, "wait_s": 120})
            assert not ex.is_error, ex.structured_content
            job = ex.structured_content
            assert job["status"] == "done" and job["manifest"]["files"] == 1
            assert (out / "manifest.xlsx").is_file()
            pc = await c.call_tool("project_check", {"root": str(root), "wait_s": 60})
            assert not pc.is_error, pc.structured_content
            rep = pc.structured_content["report"]
            assert pc.structured_content["status"] == "done" and rep["files"] >= 1 and "not_checked" in rep
            log = await c.call_tool("kompas_status", {"changes": True})
            assert not log.is_error and "changes" in log.structured_content

            bad = await c.call_tool("doc_open", {"path": str(root.parent / "outside.m3d")})
            assert bad.is_error and bad.structured_content["error"]["code"] == "PATH_DENIED"

    asyncio.run(go())
