"""Live (plan 10-И П8, s259, s274): connection points of a connector part (aux_plane kind=connection), the connector
twice in an assembly with its designators (asm_add_component refdes), one turned: the points in the assembly frame
with their addresses «XS1:1» (inspect_model sections=['harness'])."""

import math
import os

import pytest

MARK = "ТСТ.469135.001"            # the harness assembly's designation; its scheme is «… Э4»

pytestmark = [pytest.mark.kompas, pytest.mark.electro,
              pytest.mark.skipif(os.environ.get("KOMPAS_INTEGRATION") != "1", reason="KOMPAS_INTEGRATION!=1")]


@pytest.fixture(scope="module")
def be():
    from kompas_mcp.backends.com import ComBackend
    return ComBackend(gen=1003)


def test_connection_points_in_an_assembly(be, tmp_path):
    from kompas_mcp.backends.com import cast
    from kompas_mcp.errors import KompasMcpError
    h = be.doc_create("part")["document"]["doc"]
    a = w = None
    try:
        sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 10, "h": 20}])["created"][0]
        be.part_extrude(h, sk, depth=5.0)
        be.aux_plane(h, kind="connection", at=[10, 20, 5], name="1")
        be.aux_plane(h, kind="connection", at=[0, 20, 5], name="2")
        for bad in ({"name": "1"}, {"name": ""}):
            with pytest.raises(KompasMcpError):
                be.aux_plane(h, kind="connection", at=[5, 5, 5], **bad)
        conn = str(tmp_path / "conn.m3d")
        h = be.doc_save(h, conn)["document"]["doc"]
        pr = be.inspect_model(h, ["harness"])["harness"]
        assert [(p["name"], p["xyz"]) for p in pr["points"]] == [("1", [10, 20, 5]), ("2", [0, 20, 5])]
        be._resolve(h)[0].Close(0)
        h = None
        a = be.doc_create("assembly")["document"]["doc"]
        a = be.doc_save(a, str(tmp_path / "harness.a3d"))["document"]["doc"]
        c1 = be.asm_add_component(a, conn, refdes="XS1")
        be.asm_add_component(a, conn, refdes="XS2", fixed=False)
        assert "no_body" not in c1["component"]
        with pytest.raises(KompasMcpError):
            be.asm_add_component(a, conn, refdes="1XS")
        top = cast(be._resolve(a)[0], "IKompasDocument3D").TopPart
        p2 = cast(top.Parts.Item(1), "IPart7")
        cast(p2.Placement, "IPlacement3D").InitByMatrix3D([0.0, 1.0, 0, 0, -1.0, 0.0, 0, 0, 0, 0, 1.0, 0,
                                                            100.0, 0.0, 0.0, 1.0])     # 90° about Z, +100 on X
        p2.UpdatePlacement(True)
        p2.Update()
        hr = be.inspect_model(a, ["harness"])["harness"]
        got = {p["address"]: p["xyz"] for p in hr["points"]}
        assert got == {"XS1:1": [10, 20, 5], "XS1:2": [0, 20, 5], "XS2:1": [80, 10, 5], "XS2:2": [80, 0, 5]}
        assert "duplicate_addresses" not in hr and "no_designator" not in hr
        # the harness part in the assembly, turned and lifted: two wires from XS1:1 (s275)
        w = be.doc_create("part")["document"]["doc"]
        wp = str(tmp_path / "wires.m3d")
        w = be.doc_save(w, wp)["document"]["doc"]
        assert be.asm_add_component(a, wp, fixed=False)["component"]["no_body"] is True    # wires come later
        p3 = cast(top.Parts.Item(2), "IPart7")
        m3 = [0.0, 1.0, 0, 0, -1.0, 0.0, 0, 0, 0, 0, 1.0, 0, 0.0, 0.0, 10.0, 1.0]
        cast(p3.Placement, "IPlacement3D").InitByMatrix3D(m3)
        p3.UpdatePlacement(True)
        p3.Update()
        r1 = be.part_sweep_loft(w, kind="wire", name="1", wire={"route": ["XS1:1", [40, 40, 5], "XS2:1"],
                                                                 "diameter": 1.2, "assembly": a})
        assert r1["wire"]["length_mm"] > math.dist((10, 20, 5), (40, 40, 5)) + math.dist((40, 40, 5), (80, 10, 5))
        r2 = be.part_sweep_loft(w, kind="wire", name="2", wire={"route": ["XS1:1", [40, 40, 5], "XS2:2"],
                                                                 "diameter": 1.2, "assembly": a})
        assert r2["wire"]["length_mm"] > math.dist((10, 20, 5), (40, 40, 5)) + math.dist((40, 40, 5), (80, 0, 5))
        bodies = [b for b in be.inspect_model(w, ["bodies"])["bodies"] if b.get("kind") == "solid"]
        assert len(bodies) == 2                                        # two wires from one pin stay two
        box = be.inspect_model(w, ["bbox"])["bbox_mm"]                 # in the part: the pins turned back, z − 10
        lo = [min(c) for c in zip((20, -10, -5), (10, -80, -5), (0, -80, -5), strict=True)]
        assert box["max"][2] == pytest.approx(-5 + 0.6, abs=0.05) and box["min"][2] == pytest.approx(-5 - 0.6, abs=0.05)
        assert box["min"][1] == pytest.approx(lo[1] - 0.6, abs=0.3)
        w = be.doc_save(w, wp)["document"]["doc"]                     # the assembly sees the wires
        top.RebuildModel(True)
        ws = {x["name"]: x for x in be.inspect_model(a, ["harness"])["harness"]["wires"]}
        assert (ws["1"]["from"], ws["1"]["to"], ws["2"]["from"], ws["2"]["to"]) == ("XS1:1", "XS2:1", "XS1:1", "XS2:2")
        assert ws["1"]["length_mm"] == pytest.approx(r1["wire"]["length_mm"], abs=0.01)
        t = be.harness_table_create(str(tmp_path / "wires_table.cdw"), a)
        tdoc = t["doc"]
        assert t["wires"] == 2 and t["sheets"] == 1 and "ends_off_points" not in t
        if os.environ.get("KOMPAS_MCP_PICTURES"):                     # nothing outside the frame: look at it
            import base64
            png = base64.b64decode(be.view_capture(tdoc, size=1200)["png_base64"])
            with open(os.path.join(os.environ["KOMPAS_MCP_PICTURES"], "wires.png"), "wb") as f:
                f.write(png)
        tabs = cast(be._views(be._resolve(tdoc)[0]).ViewByNumber(0), "ISymbols2DContainer").DrawingTables
        cells = []
        for i in range(int(tabs.Count)):
            tb = cast(tabs.Item(i), "ITable")
            cells += [[str(cast(cast(tb.Cell(r, c), "ITableCell").Text, "IText").Str) for c in range(5)]
                      for r in range(int(tb.RowsCount))]
        be._resolve(tdoc)[0].Close(0)
        assert cells[0] == ["Проводник", "Поз.", "Присоединения", "Длина", "Примечание"]
        assert cells[1] == ["1", "", "XS1:1, XS2:1", f"{math.ceil(r1['wire']['length_mm']):d}", ""]
        assert cells[2][2] == "XS1:1, XS2:2"
        fl = be.harness_flat_create(str(tmp_path / "flat.cdw"), a)    # XS1 – the shared point – XS2 / XS2 (Э12)
        fdoc = fl["doc"]
        if os.environ.get("KOMPAS_MCP_PICTURES"):
            import base64
            png = base64.b64decode(be.view_capture(fdoc, size=1200)["png_base64"])
            with open(os.path.join(os.environ["KOMPAS_MCP_PICTURES"], "flat.png"), "wb") as f:
                f.write(png)
        be._resolve(fdoc)[0].Close(0)
        assert [(b["between"], b["wires"]) for b in fl["branches"]] == [("XS1–узел 1", ["1", "2"]),
                                                                         ("узел 1–XS2", ["1", "2"])]
        whole = sum(b["length_mm"] for b in fl["branches"])            # whole mm up, never shorter than a wire
        assert max(r1["wire"]["length_mm"], r2["wire"]["length_mm"]) <= whole <= max(
            r1["wire"]["length_mm"], r2["wire"]["length_mm"]) + 3
        assert "overlaps" not in fl and "ends_off_points" not in fl
        sp = be.spec_create(a, str(tmp_path / "harness.spw"))         # the connectors: «Прочие изделия», as ЭРИ
        other = [x for x in sp["rows"] if x["section"] == "Прочие изделия"]
        be._resolve(sp["document"]["doc"])[0].Close(0)
        assert len(other) == 1 and int(other[0]["quantity"]) == 2 and other[0]["note"].replace(" ", "") == "XS1,XS2"
        with pytest.raises(KompasMcpError, match="already"):
            be.part_sweep_loft(w, kind="wire", name="1", wire={"route": ["XS1:1", "XS2:2"], "diameter": 1.2,
                                                                "assembly": a})
        with pytest.raises(KompasMcpError):
            be.part_sweep_loft(w, kind="wire", name="3", wire={"route": ["XS1:1", "XS9:1"], "diameter": 1.2,
                                                                "assembly": a})
        # the wires against the scheme (Э4 of the assembly's designation, open): XS1:1–XS2:1 and XS1:2–XS2:2
        fr = be.doc_create("fragment")["document"]["doc"]
        be.drw_draw(fr, 0, [{"type": "rect", "x": -5, "y": -8, "w": 10, "h": 16}])
        fp = str(tmp_path / "XS_2414.frw")
        fr = be.doc_save(fr, fp)["document"]["doc"]
        be._resolve(fr)[0].Close(0)
        pins = {"1": [-5, 5], "2": [-5, -5]}
        s = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
        try:
            be.drw_draw(s, 0, [
                {"type": "insert", "file": fp, "x": 100, "y": 200, "refdes": "XS1", "name": "Розетка", "pins": pins},
                {"type": "insert", "file": fp, "x": 200, "y": 200, "refdes": "XS2", "name": "Розетка", "pins": pins},
                {"type": "line", "x1": 95, "y1": 205, "x2": 195, "y2": 205},
                {"type": "line", "x1": 95, "y1": 195, "x2": 195, "y2": 195}])
            be.drw_set_stamp(s, {"designation": MARK, "doc_code": "Э4"})
            be.part_set_properties(a, marking=MARK)
            er = be.electrical_review(a)
        finally:
            be._resolve(s)[0].Close(0)
        assert er["checked_with"]["scheme"]
        hf = {f["code"]: f for f in er["findings"] if f["code"].startswith("HARNESS_")}
        assert set(hf) == {"HARNESS_WIRE_JOINS_NETS", "HARNESS_NET_NOT_WIRED"}      # wire 2 is XS1:1–XS2:2
        assert hf["HARNESS_WIRE_JOINS_NETS"]["wire"] == "2"
        assert hf["HARNESS_NET_NOT_WIRED"]["pins"] == ["XS1:2", "XS2:2"]
    finally:
        if w is not None:
            be._resolve(w)[0].Close(0)
        if h is not None:
            be._resolve(h)[0].Close(0)
        if a is not None:
            be._resolve(a)[0].Close(0)


def test_a_wire_with_rounded_corners(be, tmp_path):
    """s277 (pass 67 F-C12): wire.bend_radius — straight runs with rounded corners: the length is the polyline's
    (270 mm − 4·R + π·R with two right angles at R5), the wire stays inside the route's box; a spline through the
    same points bulges and says so; the развёртка reads the polyline route."""
    from kompas_mcp.backends.com import cast
    from kompas_mcp.errors import KompasMcpError
    h = be.doc_create("part")["document"]["doc"]
    a = w = None
    try:
        sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 10, "h": 20}])["created"][0]
        be.part_extrude(h, sk, depth=5.0)
        be.aux_plane(h, kind="connection", at=[10, 20, 5], name="1")
        conn = str(tmp_path / "conn.m3d")
        h = be.doc_save(h, conn)["document"]["doc"]
        be._resolve(h)[0].Close(0)
        h = None
        a = be.doc_save(be.doc_create("assembly")["document"]["doc"], str(tmp_path / "bend.a3d"))["document"]["doc"]
        be.asm_add_component(a, conn, refdes="XT1")
        be.asm_add_component(a, conn, refdes="XT2", fixed=False)
        top = cast(be._resolve(a)[0], "IKompasDocument3D").TopPart
        p2 = cast(top.Parts.Item(1), "IPart7")
        cast(p2.Placement, "IPlacement3D").InitByMatrix3D([1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0,
                                                            200.0, 0.0, 0.0, 1.0])
        p2.UpdatePlacement(True)
        p2.Update()
        wp = str(tmp_path / "bend_wires.m3d")
        w = be.doc_save(be.doc_create("part")["document"]["doc"], wp)["document"]["doc"]
        be.asm_add_component(a, wp, fixed=False)
        route = ["XT1:1", [10, 20, 40], [210, 20, 40], "XT2:1"]
        with pytest.raises(KompasMcpError, match="does not fit"):
            be.part_sweep_loft(w, kind="wire", name="9", wire={"route": route, "diameter": 1.2, "assembly": a,
                                                                "bend_radius": 40})
        r = be.part_sweep_loft(w, kind="wire", name="1", wire={"route": route, "diameter": 1.2, "assembly": a,
                                                               "bend_radius": 5})
        assert r["wire"]["length_mm"] == pytest.approx(270 - 20 + 5 * math.pi, abs=0.01)
        assert not r.get("warnings")
        box = be.inspect_model(w, ["bbox"])["bbox_mm"]
        assert box["max"][2] == pytest.approx(40.6, abs=0.05)          # no bulge over the route
        straight = [*route[:2], [110, 20, 40], *route[2:]]          # pass 68 F68-C1: a point on a straight run
        r3 = be.part_sweep_loft(w, kind="wire", name="3", wire={"route": straight, "diameter": 1.2, "assembly": a,
                                                                "bend_radius": 5})
        assert r3["wire"]["length_mm"] == pytest.approx(r["wire"]["length_mm"], abs=0.01)
        s = be.part_sweep_loft(w, kind="wire", name="2", wire={"route": route, "diameter": 1.2, "assembly": a})
        assert any("bend_radius" in x for x in s.get("warnings", [])), s.get("warnings")
        w = be.doc_save(w, wp)["document"]["doc"]
        top.RebuildModel(True)
        ws = {x["name"]: x for x in be.inspect_model(a, ["harness"])["harness"]["wires"]}
        assert (ws["1"]["from"], ws["1"]["to"]) == ("XT1:1", "XT2:1")
        fl = be.harness_flat_create(str(tmp_path / "bend_flat.cdw"), a)
        fd = be._resolve(fl["doc"])[0]
        tt = cast(fd, "IDrawingDocument").TechnicalDemand                # pass 68 F68-C4: the rule on the sheet
        assert tt.IsCreated and "Размеры ветвей" in str(tt.Text.Str)
        rv = be.doc_review(fl["doc"])
        assert rv["kind"] == "harness_flat", rv                         # the assembly has no designation here
        assert {f["code"] for f in rv["findings"] if f["severity"] != "info"} <= {"STAMP_EMPTY"}, rv
        fd.Close(0)
        one = {x["name"]: x for x in fl["wires"]}["1"]
        assert one["length_mm"] == math.ceil(270 - 20 + 5 * math.pi)
    finally:
        for x in (w, h, a):
            if x is not None:
                be._resolve(x)[0].Close(0)


def test_mating_connectors_between_subassemblies(be, tmp_path):
    """pass 67 F-C2 (МПС): a product of two devices and a harness, each a subassembly. XS1 of the harness sits on
    XP1 of device A1 (touching boxes); XP2 of device A2 is 100 mm away — the only connector without a mate."""
    from kompas_mcp.backends.com import cast
    h = be.doc_create("part")["document"]["doc"]
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 10, "h": 20}])["created"][0]
    be.part_extrude(h, sk, depth=5.0)
    conn = str(tmp_path / "conn.m3d")
    h = be.doc_save(h, conn)["document"]["doc"]
    be._resolve(h)[0].Close(0)
    subs = {}
    for name, ref in (("dev1", "XP1"), ("dev2", "XP2"), ("harn", "XS1")):
        s = be.doc_save(be.doc_create("assembly")["document"]["doc"], str(tmp_path / f"{name}.a3d"))["document"]["doc"]
        be.asm_add_component(s, conn, refdes=ref)
        subs[name] = str(tmp_path / f"{name}.a3d")
        be.doc_save(s)
        be._resolve(s)[0].Close(0)
    a = be.doc_save(be.doc_create("assembly")["document"]["doc"], str(tmp_path / "product.a3d"))["document"]["doc"]
    try:
        for name, (dx, dz) in (("dev1", (0.0, 0.0)), ("dev2", (100.0, 0.0)), ("harn", (0.0, 5.0))):
            be.asm_add_component(a, subs[name], fixed=False)
            top = cast(be._resolve(a)[0], "IKompasDocument3D").TopPart
            p = cast(top.Parts.Item(int(top.Parts.Count) - 1), "IPart7")
            cast(p.Placement, "IPlacement3D").InitByMatrix3D([1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0,
                                                               dx, 0.0, dz, 1.0])
            p.UpdatePlacement(True)
            p.Update()
        er = be.electrical_review(a)
        assert "connectors" in er["checked_with"], er
        nm = [f for f in er["findings"] if f["code"] == "CONNECTOR_NO_MATE"]
        assert len(nm) == 1 and nm[0]["designators"] == ["XP2"], er["findings"]
        assert "CONNECTORS_NOT_CHECKED" not in {f["code"] for f in er["findings"]}
    finally:
        be._resolve(a)[0].Close(0)
