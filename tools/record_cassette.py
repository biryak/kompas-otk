"""Record a replay cassette from a LIVE KOMPAS (needs a running, licensed KOMPAS-3D).

    uv run python tools/record_cassette.py tests/cassettes/plate.jsonl

Builds a NEW unsaved test plate (100x60x10, hole Ø20), drives read-only calls through the real worker
with KOMPAS_MCP_RECORD set, then closes the plate. Re-run after KOMPAS updates."""

import asyncio
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "spikes"))
import _live as L  # noqa: E402

from kompas_mcp.supervisor import Supervisor  # noqa: E402

out = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "tests" / "cassettes" / "plate.jsonl")
out.parent.mkdir(parents=True, exist_ok=True)
out.unlink(missing_ok=True)
os.environ["KOMPAS_MCP_RECORD"] = str(out)

app = L.attach()
doc = L.new_part(app)
part = doc.TopPart
L.extrude(part, L.sketch_rect(part, L.o3d_planeXOY, 0, 0, 100, 60, "Эск_плита"), 10.0, name="Плита")
L.extrude(part, L.sketch_circle(part, L.o3d_planeXOY, 50, 30, 10, "Эск_отв"), 0, cut=True, through=True,
          direction=L.dtReverse, name="Отв_D20")


async def go():
    sup = Supervisor(backend="com")
    try:
        docs = (await sup.call("doc_list"))["documents"]
        h = next(d["doc"] for d in docs if d["active"])
        await sup.call("inspect_model", {"doc": h, "sections": ["tree", "variables", "mass", "bbox", "properties",
                                                                 "errors", "naming", "embodiment"], "page": 0})
        await sup.call("select", {"doc": h, "selector": {"kind": "face", "surface_type": "cylinder",
                                                          "expect_count": 1}})
        try:
            await sup.call("select", {"doc": h, "selector": {"kind": "face", "surface_type": "plane",
                                                              "expect_count": 1}})
        except Exception:  # noqa: BLE001  (SELECTION_MISMATCH is recorded on purpose)
            pass
        await sup.call("view_capture", {"doc": h, "size": 400})
    finally:
        await sup.close()

try:
    asyncio.run(go())
finally:
    doc.Close(0)
print(f"recorded {sum(1 for _ in out.open(encoding='utf-8'))} calls -> {out}")
