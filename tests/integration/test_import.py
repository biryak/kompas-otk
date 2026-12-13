"""Live G15: STEP (mm and inch) and IGES import through doc_open. Source files are never modified and no .m3d
appears next to them; the inch STEP comes back 25.4x larger in mm."""

import hashlib
import os
import re
import sys
from pathlib import Path

import pytest

pytestmark = [pytest.mark.kompas,
              pytest.mark.skipif(os.environ.get("KOMPAS_INTEGRATION") != "1", reason="KOMPAS_INTEGRATION!=1")]
SPIKES = Path(__file__).resolve().parents[2] / "spikes"


@pytest.fixture(scope="module")
def be():
    from kompas_mcp.backends.com import ComBackend
    return ComBackend(gen=23)


@pytest.fixture(scope="module")
def sources(be, tmp_path_factory):
    """Box 100x60x20 exported by KOMPAS to STEP AP214 + IGES; an inch copy made by rewriting the length unit."""
    sys.path.insert(0, str(SPIKES))
    import _live as L  # noqa: E402
    d = tmp_path_factory.mktemp("cad_src")
    doc = L.new_part(be.app())
    try:
        h = next(x["doc"] for x in be.doc_list()["documents"] if x["active"])
        sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 100, "h": 60}], name="Эск")
        be.part_extrude(h, sk["created"][0], depth=20, name="Брусок")
        out = {}
        for name, fmt in (("box.stp", 214), ("box.igs", 4)):
            p = L.cast(L.cast(doc, "IKompasDocument1").GetInterface(10131), "IAdditionConvertParameters")
            p.Format = fmt
            assert L.cast(doc, "IKompasDocument3D1").ConvertToAdditionFormat(str(d / name), p)
            out[name] = d / name
    finally:
        doc.Close(0)
    txt = out["box.stp"].read_text(encoding="latin-1")
    m = re.search(r"(#\d+)\s*=\s*\(\s*LENGTH_UNIT"
                  r"\(\)\s*NAMED_UNIT\(\*\)\s*SI_UNIT\(\.MILLI\.,\.METRE\.\)\s*\)\s*;", txt)
    n = max(int(x) for x in re.findall(r"#(\d+)\s*=", txt)) + 1
    inch = (f"#{n}=(LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT(.MILLI.,.METRE.));\n#{n + 1}=DIMENSIONAL_EXPONENTS(1.,0.,0.,"
            f"0.,0.,0.,0.);\n#{n + 2}=LENGTH_MEASURE_WITH_UNIT(LENGTH_MEASURE(25.4),#{n});\n"
            f"{m.group(1)}=(CONVERSION_BASED_UNIT('INCH',#{n + 2})LENGTH_UNIT()NAMED_UNIT(#{n + 1}));")
    out["box_inch.stp"] = d / "box_inch.stp"
    out["box_inch.stp"].write_text(txt[:m.start()] + inch + txt[m.end():],  # kompas-closed: a new file
                                   encoding="latin-1")
    return out


@pytest.mark.parametrize("name,unit,size", [("box.stp", "mm", [100, 60, 20]),
                                            ("box_inch.stp", "inch", [2540, 1524, 508]),
                                            ("box.igs", "mm", [100, 60, 20])])
def test_import(be, sources, name, unit, size, monkeypatch, tmp_path):
    monkeypatch.setenv("KOMPAS_MCP_IMPORT_DIR", str(tmp_path / "staging"))
    src = sources[name]
    digest = hashlib.sha256(src.read_bytes()).hexdigest()
    before = sorted(p.name for p in src.parent.iterdir())
    r = be.doc_open(str(src))
    try:
        imp = r["import"]
        assert [u["unit"] for u in imp["source_units"]] == [unit]
        assert imp["bbox_mm"]["size"] == pytest.approx(size, rel=1e-6)
        assert imp["volume_mm3"] == pytest.approx(size[0] * size[1] * size[2], rel=1e-6)
        assert imp["bodies"], "no imported body in the tree"
        assert Path(imp["kompas_copy"]).parent.parent == tmp_path / "staging"
        assert hashlib.sha256(src.read_bytes()).hexdigest() == digest
        assert sorted(p.name for p in src.parent.iterdir()) == before          # nothing written beside the source
    finally:
        be._resolve(r["document"]["doc"])[0].Close(0)


def test_exporter_name_is_not_a_designation(be, sources, monkeypatch, tmp_path):
    """A STEP from FreeCAD names its product «Open CASCADE STEP translator 7.8 1» and KOMPAS reads it as the
    designation: the import clears it (a designation is never invented)."""
    monkeypatch.setenv("KOMPAS_MCP_IMPORT_DIR", str(tmp_path / "staging"))
    txt = sources["box.stp"].read_text(encoding="latin-1")
    occ = re.sub(r"PRODUCT\('([^']*)','([^']*)'", "PRODUCT('Open CASCADE STEP translator 7.8 1',"
                 "'Open CASCADE STEP translator 7.8 1'", txt, count=1)
    assert occ != txt
    src = tmp_path / "occ.stp"
    src.write_text(occ, encoding="latin-1")          # kompas-closed: a new file, opened below
    r = be.doc_open(str(src))
    try:
        assert r["import"].get("cleared_marking", "").startswith("Open CASCADE"), r["import"]
        rep = be.inspect_model(r["document"]["doc"], ["properties"])
        assert rep["properties"]["marking"] == ""
    finally:
        be._resolve(r["document"]["doc"])[0].Close(0)
