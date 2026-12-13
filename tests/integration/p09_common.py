"""Shared by the plan 09 live modules test_p09_part_*, test_p09_drawing_*, test_p09_asm_*, test_p09_protocol42_*:
the backend, the documents a test opened (closed after it, unsaved) and small helpers."""
from pathlib import Path

import pytest

TUT = Path(r"C:\Program Files\ASCON\KOMPAS-3D v25\Tutorials")
HOLDER = TUT / "Азбука_КОМПАС-3D" / "6.Держатель_Спецификация" / "Результат"


@pytest.fixture(scope="module")
def be():
    from kompas_mcp.backends.com import ComBackend
    return ComBackend(gen=111)

@pytest.fixture
def opened(be):
    hs: list[str] = []
    yield hs
    for h in reversed(hs):
        try:
            be._resolve(h)[0].Close(0)
        except Exception:  # noqa: BLE001
            pass

def _plate(be, opened, tmp_path, name="plate"):
    h = be.doc_create("part")["document"]["doc"]
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": -40, "y": -20, "w": 80, "h": 40}], name="Эск",
                          parametric=True, auto_dimensions=True)
    be.part_extrude(h, sk["created"][0], depth=20, name="Плита")
    path = str(tmp_path / f"{name}.m3d")
    h = be.doc_save(h, path)["document"]["doc"]
    opened.append(h)
    return h, path

def _views(be, dh):
    return {v["number"]: v for v in be.drw_read(dh)["views"] if not v.get("system")}

def _volume(be, h):
    d, _ = be._resolve(h)
    d3, part = be._top_part(d)
    return be._fresh_mass(d3, part)["volume_mm3"]
