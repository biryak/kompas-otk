"""Live (plan 10-И П1, spikes s253 / s254 / s257): a printed board unit from IDF. asm_add_component with an IDF board
file builds the board part (outline loops, arcs, cut-outs, holes, thickness) and one component per placement in ONE
stage (raw insertion, s253), the designator in «Обозначение» of each instance, the BOM name in «Наименование», the
package in the user property FOOTPRINT; with models_dir the component models of the sample replace the boxes where
their names match. Everything is read back from KOMPAS. Samples of the installation, nothing copied."""

import math
import os
from pathlib import Path

import pytest

pytestmark = [pytest.mark.kompas, pytest.mark.electro,
              pytest.mark.skipif(os.environ.get("KOMPAS_INTEGRATION") != "1", reason="KOMPAS_INTEGRATION!=1")]

RELE = Path(r"C:\Program Files\ASCON\KOMPAS-3D v25\Samples\ECAD_KOMPAS\3D\Rele_board")
MARK = "ТСТ.468332.001"            # the unit's designation in the test (stamp of its ПЭ3 and specification)
need_rele = pytest.mark.skipif(not (RELE / "PL_RELE.brd").is_file(), reason="KOMPAS ECAD samples not installed")


@pytest.fixture(scope="module")
def be():
    from kompas_mcp.backends.com import ComBackend
    return ComBackend(gen=1001)


def _asm(be, tmp_path, name):
    a = be.doc_create("assembly")["document"]["doc"]
    return be.doc_save(a, str(tmp_path / f"{name}.a3d"))["document"]["doc"]


def _read_components(be, a):
    from kompas_mcp.backends.com import cast, clean
    d = be._resolve(a)[0]
    kd = cast(d, "IKompasDocument")
    pm = cast(be.app(), "IPropertyMng")
    fp = next(pm.GetProperty(kd, i) for i in range(int(pm.PropertyCount(kd)))
              if str(pm.GetProperty(kd, i).Name) == "FOOTPRINT")
    parts = cast(d, "IKompasDocument3D").TopPart.Parts
    out = []
    for i in range(int(parts.Count)):
        p7 = cast(parts.Item(i), "IPart7")
        m = list(cast(p7.Placement, "IPlacement3D").GetMatrix3D())
        out.append({"marking": clean(p7.Marking), "name": clean(p7.Name), "file": clean(p7.FileName),
                    "fp": str(cast(p7, "IPropertyKeeper").GetPropertyValue(fp, None, True, True)[1]),
                    "xyz": m[12:15], "z_axis": m[8:11], "fixed": bool(p7.Fixed)})
    return out


@need_rele
def test_rele_board_from_idf_with_bom(be, tmp_path):
    from kompas_mcp.ecad.bom import parse_bom
    from kompas_mcp.ecad.idf import parse_board
    from kompas_mcp.ecad.outline import board_area
    src = parse_board(RELE / "PL_RELE.brd")
    bom = {r.refdes: r.name for r in parse_bom(RELE / "PL_RELE.bom").rows}
    a = _asm(be, tmp_path, "rele")
    h = p3 = None
    try:
        r = be.asm_add_component(a, str(RELE / "PL_RELE.brd"), bom=str(RELE / "PL_RELE.bom"))
        board = r["board"]
        assert board["holes"] == 63 and board["components"] == 26 and board["thickness_mm"] == pytest.approx(1.6256)
        assert board["size_mm"] == pytest.approx([74.0, 44.0], abs=1e-3)
        assert any("0.1" in s for s in board["assumed"])          # Rele packages have height 0 -> assumed, said
        assert board["bom"]["unmatched_rows"] == [] and board["bom"]["without_bom_row"] == []
        comps = _read_components(be, a)
        assert len(comps) == 27 and comps[0]["fixed"]             # the board first, fixed
        by_ref = {c["marking"]: c for c in comps[1:]}
        assert set(by_ref) == {p.refdes for p in src.placements}
        assert all(c["fixed"] for c in comps)                    # on their IDF places (pass 66 F-A7)
        got = be.asm_components(a)
        fps = {c["marking"]: c.get("footprint") for c in got["components"] if c.get("marking")}
        assert fps == {p.refdes: p.package for p in src.placements}   # readable by a tool (pass 66 F-A8)
        for p in src.placements:
            c = by_ref[p.refdes]
            assert c["name"] == bom[p.refdes] and c["fp"] == p.package
            top = p.side == "TOP"
            assert c["xyz"][0] == pytest.approx(p.x_mm, abs=1e-6) and c["xyz"][1] == pytest.approx(p.y_mm, abs=1e-6)
            assert c["xyz"][2] == pytest.approx(src.thickness_mm + p.z_mm if top else -p.z_mm, abs=1e-6)
            assert (c["z_axis"][2] > 0) == top
        # the board part: volume = area x thickness (loops and holes, s253)
        from kompas_mcp.backends.com import cast
        d = be.app().Documents.Open(comps[0]["file"], False, True)
        try:
            mc = cast(cast(d, "IKompasDocument3D").TopPart, "IMassInertiaParam7")
            mc.Calculate()
            area = board_area(src.outline) - sum(math.pi * (h.dia_mm / 2) ** 2 for h in src.holes)
            assert float(mc.Volume) * 1000 == pytest.approx(area * src.thickness_mm, rel=1e-6)   # cm³ -> mm³
        finally:
            d.Close(0)
        assert Path(comps[0]["file"]).parent.parent == tmp_path   # written next to the assembly, own folder
        # pass 66 F-A6 / F-B8 (s265): spec_create put every ЭРИ instance in «Детали» with its designator as the
        # designation; now «Детали» holds the board, «Прочие изделия» one row per name, designators in the note
        be.part_set_properties(a, marking=MARK)
        a = be.doc_save(a, str(tmp_path / "rele.a3d"))["document"]["doc"]
        r = be.spec_create(a, str(tmp_path / "rele.spw"))
        h = r["document"]["doc"]
        rows = r["rows"]
        assert [x["section"] for x in rows if x["section"] == "Детали"] == ["Детали"]       # the board only
        other = {x["name"]: x for x in rows if x["section"] == "Прочие изделия"}
        want: dict[str, list[str]] = {}
        for ref, name in bom.items():
            want.setdefault(name, []).append(ref)
        assert {n: int(x["quantity"]) for n, x in other.items()} == {n: len(v) for n, v in want.items()}
        assert r["board_items"]["components"] == len(bom)
        vd = next(x for n, x in other.items() if "VD1" in want[n])
        assert vd["note"].replace(" ", "") == "VD1…VD13"
        # П6: the unit against its ПЭ3 and specification (open, found by designation) and the source IDF — the
        # clean set gives no finding; a designator spoiled in the assembly and a «Кол.» in the ПЭ3 give theirs
        p3 = be.pe3_create(str(tmp_path / "rele_pe3.cdw"), assembly=a)["doc"]
        be.drw_set_stamp(p3, {"designation": MARK, "doc_code": "ПЭ3"})
        el = be.electrical_review(a)
        assert set(el["checked_with"]) == {"pe3", "specification", "idf"}
        assert [f["code"] for f in el["findings"]] == ["CONNECTORS_NOT_CHECKED"], el["findings"]
        _spoil(be, a, p3)
        el = be.electrical_review(a)
        by = {(f["code"], f.get("where")): f.get("designators") or f.get("rows") for f in el["findings"]}
        assert by[("ERI_DUPLICATE", None)] == ["VD1"]
        assert by[("ERI_NOT_IN_ASSEMBLY", "ПЭ3")] == ["VD2"] and by[("ERI_NOT_IN_ASSEMBLY", "specification")] == ["VD2"]
        assert by[("ERI_NOT_PLACED", None)] == ["VD2"]
        assert by[("ERI_QTY_DIFFERS", "ПЭ3")] == ["K1…K8: 7 ≠ 8"]
    finally:
        if p3 is not None:
            be._resolve(p3)[0].Close(0)
        if h is not None:
            be._resolve(h)[0].Close(0)
        be._resolve(a)[0].Close(0)


def _spoil(be, a, p3):
    """VD2 renamed VD1 in the assembly; «Кол.» of K1…K8 typed 7 in the ПЭ3."""
    from kompas_mcp.backends.com import cast, clean
    parts = cast(be._resolve(a)[0], "IKompasDocument3D").TopPart.Parts
    vd2 = next(cast(parts.Item(i), "IPart7") for i in range(int(parts.Count))
               if clean(cast(parts.Item(i), "IPart7").Marking) == "VD2")
    vd2.Marking = "VD1"
    vd2.Update()
    tabs = cast(be._views(be._resolve(p3)[0]).ViewByNumber(0), "ISymbols2DContainer").DrawingTables
    for i in range(int(tabs.Count)):
        tb = cast(tabs.Item(i), "ITable")
        for r in range(int(tb.RowsCount)):
            if clean(cast(cast(tb.Cell(r, 0), "ITableCell").Text, "IText").Str) == "K1…K8":
                cast(cast(tb.Cell(r, 2), "ITableCell").Text, "IText").Str = "7"
                cast(tabs.Item(i), "IDrawingTable").Update()
                return
    raise AssertionError("no K1…K8 line in the ПЭ3")


@need_rele
def test_rele_models_dir_replaces_matching_boxes(be, tmp_path):
    a = _asm(be, tmp_path, "rele_models")
    try:
        r = be.asm_add_component(a, str(RELE / "PL_RELE.brd"), models_dir=str(RELE))
        models = r["board"]["models"]
        # Diode_BAS216_SOD110, Conn_PW10_*_M, Rele_EDR101A0500 match; the capacitor model is named for another part
        assert set(models["used"]) >= {"SOD110", "CWF-2", "CWF-5", "CWF-10", "EDR101A0500"}
        assert "ECAP6" in models["boxes"]
        comps = _read_components(be, a)
        files = {os.path.basename(c["file"]) for c in comps[1:]}
        assert "Diode_BAS216_SOD110.m3d" in files
        assert not math.isnan(comps[1]["xyz"][0])
    finally:
        be._resolve(a)[0].Close(0)


def test_idf_needs_a_saved_assembly(be):
    from kompas_mcp.errors import KompasMcpError
    if not (RELE / "PL_RELE.brd").is_file():
        pytest.skip("KOMPAS ECAD samples not installed")
    a = be.doc_create("assembly")["document"]["doc"]
    try:
        with pytest.raises(KompasMcpError, match="save the assembly"):
            be.asm_add_component(a, str(RELE / "PL_RELE.brd"))
    finally:
        be._resolve(a)[0].Close(0)


@need_rele
def test_rele_designators_on_the_assembly_drawing(be, tmp_path):
    """П3: the designators of the TOP components in the centre of their boxes on the front view (the board face),
    layer «Позиционные обозначения», all inside the frame; the BOTTOM ones are counted, not drawn."""
    from kompas_mcp.backends.com import cast, clean
    from kompas_mcp.ecad.idf import parse_board
    src = parse_board(RELE / "PL_RELE.brd")
    top = {p.refdes for p in src.placements if p.side == "TOP"}
    a = _asm(be, tmp_path, "rele_sb")
    dh = h = None
    try:
        be.asm_add_component(a, str(RELE / "PL_RELE.brd"))
        a = be.doc_save(a, str(tmp_path / "rele_sb.a3d"))["document"]["doc"]
        dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
        vs = be.drw_create_views(dh, str(tmp_path / "rele_sb.a3d"), ["front"], scale=2.0)["views"]
        vn = int(vs[0]["number"])
        r = be.drw_add_positions(dh, vn, refdes="top")
        assert r["refdes"] == len(top) and r["other_side"] == len(src.placements) - len(top)
        d = be._resolve(dh)[0]
        v = be._views(d).ViewByNumber(vn)
        dt = cast(v, "IDrawingContainer").DrawingTexts
        got = {clean(cast(dt.DrawingText(k), "IText").Str) for k in range(int(dt.Count))}
        assert top <= got
        lay = {x["ref"] for x in r["drawn"]}
        for k in range(int(dt.Count)):
            t = cast(dt.DrawingText(k), "IDrawingText")
            if int(cast(t, "IDrawingObject").Reference) in lay:
                assert int(t.Allocation) == 1
                # pass 66 C-6: the letters were 5 mm whatever height said, and hid the small bodies
                it = cast(cast(cast(t, "IText").TextLines[0], "ITextLine").TextItems[0], "ITextItem")
                assert abs(float(cast(it, "ITextFont").Height) - 2.5) < 1e-6
                assert float(t.Height) < 4.5
        assert set(r.get("above_body", [])) <= top
        codes = {f["code"] for f in be.inspect_model(dh, ["review"])["review"]["findings"]}
        assert "NO_POSITIONS" not in codes and "POSITIONS_BY_DESIGNATORS" in codes    # pass 66 C-8
        # П5 (s270): the unit as a subassembly of a housing under a lid — its components are checked against the
        # lid one by one, by designator (the unit as a whole touches its standoffs and hides them); pairs inside
        # the unit are not checked
        cast(be._resolve(dh)[0], "IKompasDocument").Close(0)
        dh = None
        lp = be.doc_create("part")["document"]["doc"]
        sk = be.sketch_create(lp, "XY", [{"type": "rect", "x": 60, "y": 0, "w": 150, "h": 120}])["created"][0]
        be.part_extrude(lp, sk, depth=2.0)
        lp = be.doc_save(lp, str(tmp_path / "lid.m3d"))["document"]["doc"]
        cast(be._resolve(lp)[0], "IKompasDocument").Close(0)
        h = _asm(be, tmp_path, "housing")
        be.asm_add_component(h, str(tmp_path / "rele_sb.a3d"))
        be.asm_add_component(h, str(tmp_path / "lid.m3d"))
        top = cast(be._resolve(h)[0], "IKompasDocument3D").TopPart
        lid = next(cast(top.Parts.Item(i), "IPart7") for i in range(int(top.Parts.Count))
                   if clean(cast(top.Parts.Item(i), "IPart7").FileName).lower().endswith("lid.m3d"))
        pl = cast(lid.Placement, "IPlacement3D")
        m = list(pl.GetMatrix3D())
        m[14] = 1.6256 + 0.1 + 0.4                   # 0.4 mm over the tallest bodies of the sample
        pl.InitByMatrix3D(m)
        lid.Fixed = False
        lid.UpdatePlacement(True)
        lid.Update()
        top.RebuildModel(True)
        r = be.asm_check_collisions(h, min_gap_mm=0.5)
        assert r["board_units"] and r["board_units"][0]["parts"] == 27 and r["collision_count"] == 0
        refs = {g["a"]["marking"] or g["b"]["marking"] for g in r["gaps"]}
        assert len(refs) >= 10 and all(g["gap_mm"] == pytest.approx(0.4, abs=1e-3) for g in r["gaps"])
        assert all(("board_unit" in g["a"]) != ("board_unit" in g["b"]) for g in r["gaps"])   # never inside one unit
        # П6 in the device assembly: the connectors of the nested unit, nothing touches them (the lid is 0.4 mm off)
        xs = sorted(p.refdes for p in src.placements if p.refdes.startswith("X"))
        el = be.electrical_review(h)
        assert el["board_units"] and el["connectors"] == len(xs) > 0
        assert {f["code"] for f in el["findings"]} == {"CONNECTOR_NO_MATE", "ERI_NO_UNIT_DESIGNATION"}, el["findings"]
        assert next(f for f in el["findings"] if f["code"] == "CONNECTOR_NO_MATE")["designators"] == xs
        m[14] = 1.6256 + 0.05                        # into the bodies: collisions named by designator
        pl.InitByMatrix3D(m)
        lid.UpdatePlacement(True)
        lid.Update()
        top.RebuildModel(True)
        r2 = be.asm_check_collisions(h)
        hit = {c["a"]["marking"] or c["b"]["marking"] for c in r2["collisions"]}
        assert r2["collision_count"] >= 10 and "" not in hit
    finally:
        if dh is not None:
            be._resolve(dh)[0].Close(0)
        if h is not None:
            be._resolve(h)[0].Close(0)
        be._resolve(a)[0].Close(0)


@need_rele
def test_pe3_from_the_rele_bom_as_tables_on_a4(be, tmp_path):
    """П2 (Р18): ПЭ3 of the Rele BOM — a .cdw of A4 sheets in the text-document style (s262: 3, then 4), a form-1
    table on each, lines in ГОСТ 2.701 order read back after reopen equal the layout of ecad.pe3."""
    from kompas_mcp.backends.com import cast, clean
    from kompas_mcp.ecad.bom import parse_bom
    from kompas_mcp.ecad.pe3 import pe3_lines
    rows = parse_bom(RELE / "PL_RELE.bom").rows
    want = pe3_lines([(r.refdes, r.name, "") for r in rows])
    p = tmp_path / "rele_pe3.cdw"
    r = be.pe3_create(str(p), bom=str(RELE / "PL_RELE.bom"))
    assert r["elements"] == len(rows) and r["sheets"] == 1 and p.is_file()
    rv = be.doc_review(r["doc"])                     # pass 66 F-B5: the tables are read, our own ПЭ3 is clean
    assert rv["kind"] == "text_document" and [f["code"] for f in rv["findings"] if f["code"].startswith("PE3_")] == [
        "PE3_CHECKED"], rv
    assert next(f for f in rv["findings"] if f["code"] == "PE3_CHECKED")["count"] == len(want.lines) - sum(
        1 for x in want.lines if not x.ref and not x.qty)
    be._resolve(r["doc"])[0].Close(0)
    d = be.app().Documents.Open(str(p), False, True)
    try:
        kd = cast(d, "IKompasDocument")
        ls = cast(kd.LayoutSheets.Item(0), "ILayoutSheet")
        assert int(ls.LayoutStyleNumber) == 3
        tabs = cast(be._views(d).ViewByNumber(0), "ISymbols2DContainer").DrawingTables
        assert int(tabs.Count) == 2                     # header (row 15) + lines (rows 8): one row height a table
        tt = sorted((cast(tabs.Item(i), "ITable") for i in range(2)), key=lambda t: int(t.RowsCount))
        head, tb = tt
        assert int(head.ColumnsCount) == 4 and int(tb.ColumnsCount) == 4   # 5 mm grid combined into 20/110/10/45
        hd = [clean(cast(cast(head.Cell(0, c), "ITableCell").Text, "IText").Str) for c in range(4)]
        assert hd[1:] == ["Наименование", "Кол.", "Примечание"] and hd[0].startswith("Поз. обозна")
        xy = [(round(float(cast(t, "IDrawingTable").X), 1), round(float(cast(t, "IDrawingTable").Y), 1)) for t in tt]
        assert xy[0][0] == xy[1][0] and xy[0][1] - xy[1][1] == 15.0      # the lines right under the header
        got = [[clean(cast(cast(tb.Cell(i, c), "ITableCell").Text, "IText").Str) for c in range(4)]
               for i in range(int(tb.RowsCount))]
        assert got == [[x.ref, x.name, x.qty, x.note] for x in want.lines]
        assert "K1…K8" in {g[0] for g in got}
    finally:
        d.Close(0)


def test_vp_from_the_rele_bom_as_tables_on_a3(be, tmp_path):
    """П2 tail (s267, s268): ВП of the Rele BOM — an A3 landscape .cdw in the text-document style, form 5 of ГОСТ Р
    2.106-2019 as one-column tables edge to edge (7 … 24 mm), a row per name with its count on the product and in
    all, «Куда входит» from where; read back after reopen."""
    from kompas_mcp.backends.com import cast, clean
    from kompas_mcp.ecad.bom import parse_bom
    from kompas_mcp.ecad.vp import COLUMNS
    rows = parse_bom(RELE / "PL_RELE.bom").rows
    count: dict[str, int] = {}
    for b in rows:
        count[b.name] = count.get(b.name, 0) + 1
    p = tmp_path / "rele_vp.cdw"
    r = be.vp_create(str(p), bom=str(RELE / "PL_RELE.bom"), where="АБВГ.468332.001")
    assert r["items"] == len(count) and r["elements"] == len(rows) and r["sheets"] == 1 and p.is_file()
    assert "Куда входит" not in r.get("empty_columns", []) and "Поставщик" in r["empty_columns"]
    be._resolve(r["doc"])[0].Close(0)
    d = be.app().Documents.Open(str(p), False, True)
    try:
        ls = cast(cast(d, "IKompasDocument").LayoutSheets.Item(0), "ILayoutSheet")
        f = cast(ls.Format, "ISheetFormat")
        assert int(ls.LayoutStyleNumber) == 3 and int(f.Format) == 3 and not f.VerticalOrientation
        tabs = cast(be._views(d).ViewByNumber(0), "ISymbols2DContainer").DrawingTables
        tt = [cast(tabs.Item(i), "ITable") for i in range(int(tabs.Count))]
        body = sorted((t for t in tt if int(t.RowsCount) > 1), key=lambda t: float(cast(t, "IDrawingTable").X))
        assert len(body) == len(COLUMNS) and len(tt) == 2 * len(COLUMNS) + 1   # + «Количество» over four
        xs = [round(float(cast(t, "IDrawingTable").X), 2) for t in body]
        assert [round(b - a, 2) for a, b in zip(xs, xs[1:], strict=False)] == [w for _, w in COLUMNS[:-1]]

        def col(c):
            return [clean(cast(cast(body[c].Cell(i, 0), "ITableCell").Text, "IText").Str)
                    for i in range(int(body[c].RowsCount))]
        names, unit, total, where = col(1), col(6), col(9), col(5)
        got = {n: int(q) for n, q, t in zip(names, unit, total, strict=True) if q and q == t}
        assert got == count and set(w for w in where if w) == {"АБВГ.468332.001"}
        assert col(0) == [str(i) for i in range(1, len(names) + 1)]
    finally:
        d.Close(0)


def test_pe3_pages_split_on_a_long_list(be, tmp_path):
    from kompas_mcp.backends.com import cast
    bom = tmp_path / "long.csv"
    lines = ["RefDes,Description"] + [f"R{i},Резистор {i} кОм" for i in range(1, 60)] + \
        [f"C{i},Конденсатор {i} мкФ" for i in range(1, 20)]
    bom.write_text("\n".join(lines), encoding="utf-8")   # kompas-closed: a new CSV, KOMPAS never opens it
    p = tmp_path / "long_pe3.cdw"
    r = be.pe3_create(str(p), bom=str(bom))
    try:
        assert r["sheets"] >= 3 and r["elements"] == 78
        d = be._resolve(r["doc"])[0]
        sheets = cast(d, "IKompasDocument").LayoutSheets
        assert [int(cast(sheets.Item(i), "ILayoutSheet").LayoutStyleNumber) for i in range(int(sheets.Count))] \
            == [3] + [4] * (int(sheets.Count) - 1)
        assert [t["lines"] for t in r["tables"]][0] <= 29
        c2 = be.view_capture(r["doc"], 1000, sheet=2)         # pass 66 F-B4: one sheet, at the size asked
        assert c2["sheets"] == r["sheets"] and c2["sheet"] == 2 and max(c2["width"], c2["height"]) >= 900
        with pytest.raises(Exception, match="sheet"):
            be.view_capture(r["doc"], 800, sheet=r["sheets"] + 1)
    finally:
        be._resolve(r["doc"])[0].Close(0)


@need_rele
def test_a_new_board_revision_updates_the_unit_was_and_now(be, tmp_path):
    """П1 «обновить состав»: the same board added again from a new revision — VD8 moved, VD7 removed, VD30 added (the
    package of VD8), one hole moved — gives added / removed / moved and a new board part, not a second board."""
    import shutil

    from kompas_mcp.backends.com import cast, clean
    rev = tmp_path / "rev"
    rev.mkdir()
    shutil.copy(RELE / "PL_RELE.pro", rev / "PL_RELE.pro")       # kompas-closed: a new copy, never opened
    src = (RELE / "PL_RELE.brd").read_text(encoding="latin-1").replace("\r\n", "\n")
    new = src.replace("SOD110 BAS216 VD7\n4600.0 2300.0 0.0 90.0 BOTTOM PLACED\n", "")
    new = new.replace("4350.0 2300.0 0.0 90.0 BOTTOM", "4350.0 2400.0 0.0 0.0 BOTTOM")
    new = new.replace(".END_PLACEMENT", "SOD110 BAS216 VD30\n4000.0 2300.0 0.0 90.0 BOTTOM PLACED\n.END_PLACEMENT")
    new = new.replace("35.433071 4650.0 2600.0 PTH K7", "35.433071 4650.0 2650.0 PTH K7")
    assert new.count("VD30") == 1 and "VD7" not in new and "4650.0 2650.0" in new
    (rev / "PL_RELE.brd").write_text(new, encoding="latin-1")   # kompas-closed: a new file, never opened
    a = _asm(be, tmp_path, "rele_rev")
    try:
        r1 = be.asm_add_component(a, str(RELE / "PL_RELE.brd"))
        assert r1["board"]["components"] == 26 and "update" not in r1["board"]
        r2 = be.asm_add_component(a, str(rev / "PL_RELE.brd"))
        u = r2["board"]["update"]
        assert u["added"] == ["VD30"] and u["removed"] == ["VD7"] and u["package_changed"] == []
        assert [m["refdes"] for m in u["moved"]] == ["VD8"]
        was, now = u["moved"][0]["was"], u["moved"][0]["now"]
        assert was[3] == now[3] == "BOTTOM" and now[1] - was[1] == pytest.approx(100 * 0.0254)
        assert was[2] == pytest.approx(90.0) and now[2] == pytest.approx(0.0)
        assert u["board_replaced"] is True and u["unchanged"] == 24
        comps = _read_components(be, a)
        refs = sorted(c["marking"] for c in comps if c["marking"])
        assert len(refs) == 26 and "VD30" in refs and "VD7" not in refs
        assert all(c["fixed"] for c in comps if c["marking"])        # VD8 moved and fixed again (pass 66 F-A7)
        d = be._resolve(a)[0]
        parts = cast(d, "IKompasDocument3D").TopPart.Parts
        boards = [cast(parts.Item(i), "IPart7") for i in range(int(parts.Count))
                  if not clean(cast(parts.Item(i), "IPart7").Marking)]
        assert len(boards) == 1 and boards[0].Fixed       # one board: the new part replaced the old
        r3 = be.asm_add_component(a, str(rev / "PL_RELE.brd"))   # the same revision again: nothing to do
        u3 = r3["board"]["update"]
        assert u3["unchanged"] == 26 and not (u3["added"] or u3["removed"] or u3["moved"] or u3["board_replaced"])
        # П4 (s269): back to ECAD — the unit as it is now gives the revision's board file; a hole the user drew in
        # the board part's sketch comes too (NPTH, said), the plated ones keep PTH from the source
        from kompas_mcp.backends.com_base import cast as c_
        from kompas_mcp.ecad.idf import parse_board
        from kompas_mcp.ecad.outline import board_area
        bp = clean(boards[0].FileName)
        pd = be.app().Documents.Open(bp, False, False)
        mc = c_(c_(pd, "IKompasDocument3D").TopPart, "IModelContainer")
        sk = c_(c_(mc.Extrusions.Extrusion(0), "IExtrusion").Sketch, "ISketch")
        frag = sk.BeginEdit()
        v0 = c_(frag, "IKompasDocument2D").ViewsAndLayersManager.Views.ViewByNumber(0)
        ci = c_(v0, "IDrawingContainer").Circles.Add()
        ci.Xc, ci.Yc, ci.Radius = 100.0, 45.0, 1.5
        ci.Update()
        sk.EndEdit()
        c_(pd, "IKompasDocument3D").TopPart.RebuildModel(True)
        c_(pd, "IKompasDocument").Save()
        pd.Close(0)
        out = tmp_path / "back.emn"
        x = be.export_one(a, "idf", str(out))["idf"]
        back, want = parse_board(out), parse_board(rev / "PL_RELE.brd")
        assert x["components"] == 26 and x["moved_since_source"] == [] and x["holes"] == 64
        assert any("NPTH" in t for t in x["assumed"])
        assert back.units == want.units and back.thickness_mm == pytest.approx(want.thickness_mm, abs=1e-6)
        assert board_area(back.outline) == pytest.approx(board_area(want.outline), rel=1e-9)
        def key(p):
            return p.refdes, p.package, p.part, round(p.x_mm, 4), round(p.y_mm, 4), round(p.rot_deg, 3) % 360, p.side

        assert sorted(map(key, back.placements)) == sorted(map(key, want.placements))

        def hk(h):
            return round(h.dia_mm, 4), round(h.x_mm, 4), round(h.y_mm, 4), h.plating

        assert set(map(hk, want.holes)) <= set(map(hk, back.holes))
        assert (3.0, 100.0, 45.0, "NPTH") in set(map(hk, back.holes))
        assert back.outline_owner == want.outline_owner                         # pass 69 F69-A2
        from kompas_mcp.ecad.idf_lib import parse_library  # pass 69: the .emp next to it
        assert x["library"] and set(parse_library(x["library"])) == {(p.package, p.part) for p in want.placements}
    finally:
        be._resolve(a)[0].Close(0)


