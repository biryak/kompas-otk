"""Plan 09 item 3.5: where a part is used in a document set (review.where_used); live on a copy of ASCON's Reducer
in tests/integration/test_p09_asm_checks.py."""
import os

from kompas_mcp import review


def _p(name):
    return os.path.normcase(os.path.join(r"C:\set", name))


FILES = [
    {"path": _p("val.m3d"), "file": "val.m3d", "type": "part", "designation": "АБВГ.715411.001"},
    {"path": _p("node.a3d"), "file": "node.a3d", "type": "assembly", "designation": "АБВГ.301000.001",
     "links": [_p("val.m3d"), _p("bush.m3d")]},
    {"path": _p("product.a3d"), "file": "product.a3d", "type": "assembly", "designation": "АБВГ.300000.000",
     "links": [_p("node.a3d")]},
    {"path": _p("other.a3d"), "file": "other.a3d", "type": "assembly", "links": [_p("bush.m3d")]},
    {"path": _p("val.cdw"), "file": "val.cdw", "type": "drawing", "models": [_p("val.m3d")]},
    {"path": _p("old.cdw"), "file": "old.cdw", "type": "drawing", "designation": "АБВГ.715411.001"},
    {"path": _p("node.cdw"), "file": "node.cdw", "type": "drawing", "designation": "АБВГ.301000.001 СБ"},
    {"path": _p("node.spw"), "file": "node.spw", "type": "specification",
     "rows": [{"designation": "АБВГ.715411.001", "name": "Вал"}]},
]


def test_used_up_the_tree_in_drawings_and_specifications():
    r = review.where_used(FILES, "абвг.715411.001")
    assert r["found"] == ["val.m3d"]
    assert [(a["file"], a["direct"]) for a in r["assemblies"]] == [("node.a3d", True), ("product.a3d", False)]
    # its drawings and the drawing of the assembly holding it (a changed part changes the СБ too)
    assert r["drawings"] == [{"file": "node.cdw", "by": "designation", "of": "node.a3d"},
                             {"file": "old.cdw", "by": "designation", "of": "val.m3d"},
                             {"file": "val.cdw", "by": "model", "of": "val.m3d"}]
    assert sorted(os.path.basename(p) for p in r["drawing_paths"]) == ["node.cdw", "old.cdw", "val.cdw"]
    assert r["specifications"] == ["node.spw"]
    assert review.where_used(FILES, "АБВГ.301000.001")["drawings"] == [
        {"file": "node.cdw", "by": "designation", "of": "node.a3d"}]
    assert review.where_used(FILES, "val")["found"] == ["val.m3d"]           # by file name, without extension
    assert review.where_used(FILES, "нет такой") == {"query": "нет такой", "found": []}


def test_data_table_for_pz_and_tu(tmp_path):
    import zipfile
    files = [dict(FILES[0], name="Вал", material="Сталь 45 ГОСТ 1050-2013", mass_kg=1.234, box_mm=[120, 30, 30]),
             dict(FILES[1], name="Узел"), FILES[4]]
    p = review.set_data_xlsx(files, tmp_path / "d.xlsx")
    with zipfile.ZipFile(p) as z:
        xml = z.read("xl/worksheets/sheet1.xml").decode("utf-8")
    assert "Сталь 45 ГОСТ 1050-2013" in xml and "1.234" in xml and "120 × 30 × 30" in xml
    assert "АБВГ.301000.001" in xml            # the shaft «входит в» the node
    assert "val.cdw" not in xml                # drawings are not rows of the table
