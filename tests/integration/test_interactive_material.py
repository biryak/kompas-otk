"""Interactive: real `kompas-mcp serve` over stdio; the USER picks a material in KOMPAS's dialog.
Run only with KOMPAS_INTEGRATION=1 KOMPAS_INTERACTIVE=1 while someone is at the KOMPAS window."""

import asyncio
import os
import sys
from pathlib import Path

import pytest

pytestmark = [pytest.mark.kompas,
              pytest.mark.skipif(os.environ.get("KOMPAS_INTERACTIVE") != "1", reason="KOMPAS_INTERACTIVE!=1")]

SPIKES = Path(__file__).resolve().parents[2] / "spikes"


def test_material_pick_via_server(tmp_path):
    sys.path.insert(0, str(SPIKES))
    import _live as L  # noqa: E402
    from mcp.client import Client
    from mcp.client.stdio import StdioServerParameters, stdio_client

    app = L.attach()
    doc = L.new_part(app)
    L.extrude(doc.TopPart, L.sketch_rect(doc.TopPart, L.o3d_planeXOY, 0, 0, 100, 100, "Эск"), 10.0)  # 1e5 mm3
    params = StdioServerParameters(
        command=sys.executable, args=["-m", "kompas_mcp", "serve"],
        env={"KOMPAS_MCP_ROOTS": str(tmp_path), "PYTHONIOENCODING": "utf-8",
             "KOMPAS_MCP_MATERIALS_SEEN": str(tmp_path / "seen.json")})

    async def go():
        async with Client(stdio_client(params), read_timeout_seconds=700) as c:
            lst = (await c.call_tool("doc_list", {})).structured_content["documents"]
            handle = next(d["doc"] for d in lst if d["active"])
            print("\n>>> В КОМПАС открыто окно выбора материала: выберите материал и нажмите ОК <<<", flush=True)
            r = await c.call_tool("material_pick", {"doc": handle})
            sc = r.structured_content
            assert not r.is_error, sc
            assert not sc.get("cancelled"), "dialog was cancelled"
            picked, rc = sc["picked"], sc["applied"]["receipt"]
            assert rc["after"]["material"] == picked["kompas_name"]
            assert rc["after"]["mass_kg"] == pytest.approx(1e5 * picked["density_g_cm3"] * 1e-6, rel=1e-9)
            assert os.path.isfile(rc["backup_path"])
            # revert through the remembered previous material
            back = await c.call_tool("material_set", {"doc": handle,
                                                      "material_id": sc["applied"]["restore_material_id"]})
            assert not back.is_error, back.structured_content
            assert back.structured_content["receipt"]["after"]["material"] == rc["before"]["material"]
            return picked, rc

    try:
        picked, rc = asyncio.run(go())
        print(f"\npicked={picked['kompas_name']} density={picked['density_g_cm3']} mass={rc['after']['mass_kg']}")
    finally:
        doc.Close(0)
