"""Live: engineer lifecycle review, top 5 — title-block cell numbers of the protected graphs, positions of an
assembly drawing vs its specification, ТЗ requirements in the review. Only our own temporary documents."""

import os

import pytest

pytestmark = [pytest.mark.kompas,
              pytest.mark.skipif(os.environ.get("KOMPAS_INTEGRATION") != "1", reason="KOMPAS_INTEGRATION!=1")]


@pytest.fixture(scope="module")
def be():
    from kompas_mcp.backends.com import ComBackend
    return ComBackend(gen=111)


def _close(be, hs):
    for h in reversed(hs):
        try:
            be._resolve(h)[0].Close(0)
        except Exception:  # noqa: BLE001
            pass


def test_protected_cells_exist_in_the_kompas_title_block(be):
    from kompas_mcp.backends.com import cast
    from kompas_mcp.stamp_cells import LITERA, PEOPLE, SIGNATURES
    h = be.doc_create("drawing")["document"]["doc"]
    try:
        st = cast(be._resolve(h)[0], "IKompasDocument").LayoutSheets.Item(0).Stamp
        present = {c for c in range(1, 400) if st.IsCellPresent(c)}
        assert LITERA <= present and {110, 111, 114, 115} <= present and {120, 121, 124, 125} <= present
        assert PEOPLE & present and SIGNATURES & present
        r = be.drw_set_stamp(h, {"developer": "Иванов", "litera1": "О"}, refresh=False)   # backend: no guard
        assert r
    finally:
        _close(be, [h])


def test_positions_vs_specification_and_requirements(be, tmp_path):
    from kompas_mcp import review
    hs = []
    try:
        files = []
        for nm, mk in (("Пластина", "АБВГ.741124.041"), ("Шайба", "АБВГ.758491.042")):
            h = be.doc_create("part")["document"]["doc"]
            sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 40 if nm == "Пластина" else 10,
                                             "h": 40 if nm == "Пластина" else 10}])
            be.part_extrude(h, sk["created"][0], depth=5)
            be.part_set_properties(h, marking=mk, name=nm)
            h = be.doc_save(h, str(tmp_path / f"{nm}.m3d"))["document"]["doc"]
            be._resolve(h)[0].Close(0)
            files.append(str(tmp_path / f"{nm}.m3d"))
        a = be.doc_create("assembly")["document"]["doc"]
        hs.append(a)
        be.asm_add_component(a, files[0], fixed=True)
        be.asm_add_component(a, files[1])
        be.part_set_properties(a, marking="АБВГ.301261.040", name="Узел")
        be.variables_set(a, [{"name": "req_mass_max_kg", "value": 0.001, "note": "ТЗ п. 1"}])
        a = be.doc_save(a, str(tmp_path / "Узел.a3d"))["document"]["doc"]
        hs[-1] = a
        rep = be.inspect_model(a, review.REVIEW_NEEDS)
        viol = [f for f in review.findings(rep) if f["code"] == "REQ_VIOLATED"]
        assert viol and viol[0]["requirement"] == "req_mass_max_kg"
        s = be.spec_create(a, str(tmp_path / "Узел СП.spw"))
        rows = s["rows"]
        hs.append(s["document"]["doc"])
        dh = be.doc_create("drawing")["document"]["doc"]
        hs.append(dh)
        v = be.drw_create_views(dh, str(tmp_path / "Узел.a3d"), ["front"], scale=1.0, x=60, y=180)["views"][0]
        codes = {f["code"] for f in be.doc_review(dh)["findings"]}
        assert "NO_POSITIONS" in codes or "POSITION_MISSING" in codes or "SPEC_NOT_OPEN" in codes
        first = next(r for r in rows if r.get("position"))
        be.drw_add_positions(dh, v["number"], [{"position": int(first["position"]), "point": [20, 20, 5]}])
        fs = be.doc_review(dh)["findings"]
        missing = [f for f in fs if f["code"] == "POSITION_MISSING"]
        assert missing and first["position"] not in missing[0]["positions"]
    finally:
        _close(be, hs)


def test_archived_original_is_recognised(be):
    from kompas_mcp.stamp_cells import ARCHIVE, guard
    h = be.doc_create("drawing")["document"]["doc"]
    try:
        assert be.doc_original(h) == {"original": False, "inventory": None}
        be.drw_set_stamp(h, {"19": "4567"}, refresh=False)     # the backend itself has no guard: an archive clerk
        assert be.doc_original(h) == {"original": True, "inventory": "4567"}
        assert guard({str(c): "x" for c in ARCHIVE}, True, False)[0] == [str(c) for c in ARCHIVE]
    finally:
        _close(be, [h])


def test_dimension_tolerance_by_kompas(be, tmp_path):
    hs = []
    try:
        h = be.doc_create("part")["document"]["doc"]
        hs.append(h)
        sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 30, "h": 20}])
        be.part_extrude(h, sk["created"][0], depth=10)
        model = str(tmp_path / "p.m3d")
        h = be.doc_save(h, model)["document"]["doc"]
        hs[-1] = h
        dh = be.doc_create("drawing")["document"]["doc"]
        hs.append(dh)
        front = be.drw_create_views(dh, model, ["front"], scale=1.0, x=60, y=180)["views"][0]["number"]
        r = be.drw_add_dimension(dh, front, [
            {"kind": "linear", "p1": [0, 0, 10], "p2": [30, 0, 10], "tolerance": "k6"},
            {"kind": "linear", "p1": [30, 0, 10], "p2": [30, 20, 10], "deviations": [0.1, -0.2]}])
        a, b = r["dimensions"]
        assert a["tolerance"] == "k6" and (a["upper_mm"], a["lower_mm"]) == (0.015, 0.002)   # ГОСТ 25347, 30 mm
        assert (b["upper_mm"], b["lower_mm"]) == (0.1, -0.2)
        fv = {v["number"]: v for v in be.inspect_model(dh, [])["views"]}[front]
        assert {d.get("tolerance") for d in fv["dimensions"]} >= {"k6"}
    finally:
        _close(be, hs)


def test_project_check_reads_a_set_without_leaving_documents_open(be, tmp_path):
    from kompas_mcp import review
    hs = []
    try:
        for nm, mk in (("Плита", "АБВГ.741124.051"), ("Шайба", "АБВГ.758491.052")):
            h = be.doc_create("part")["document"]["doc"]
            sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 20, "h": 20}])
            be.part_extrude(h, sk["created"][0], depth=3)
            be.part_set_properties(h, marking=mk, name=nm)
            h = be.doc_save(h, str(tmp_path / f"{nm}.m3d"))["document"]["doc"]
            be._resolve(h)[0].Close(0)
        a = be.doc_create("assembly")["document"]["doc"]
        hs.append(a)
        be.asm_add_component(a, str(tmp_path / "Плита.m3d"), fixed=True)
        be.asm_add_component(a, str(tmp_path / "Шайба.m3d"))
        be.part_set_properties(a, marking="АБВГ.301261.050", name="Узел")
        a = be.doc_save(a, str(tmp_path / "Узел.a3d"))["document"]["doc"]
        hs[-1] = a
        s = be.spec_create(a, str(tmp_path / "Узел СП.spw"))["document"]["doc"]
        be._resolve(s)[0].Close(0)                         # closed: set_inventory opens it invisibly
        before = len(be.doc_list()["documents"])
        paths = sorted(str(p) for p in tmp_path.iterdir() if p.suffix in (".m3d", ".a3d", ".spw"))
        inv = be.set_inventory(paths)
        assert len(be.doc_list()["documents"]) == before, "documents opened for reading are closed again"
        by = {f["file"]: f for f in inv["files"]}
        assert by["Узел СП.spw"]["designation"].startswith("АБВГ.301261.050")
        assert {r["designation"] for r in by["Узел СП.spw"]["rows"]} >= {"АБВГ.741124.051", "АБВГ.758491.052"}
        matrix, fs = review.set_findings(inv["files"])
        codes = {f["code"] for f in fs}
        assert "SET_NO_ASSEMBLY_DRAWING" in codes and "SET_NO_SPECIFICATION" not in codes
        assert {r["designation"] for r in matrix} == {"АБВГ.741124.051", "АБВГ.758491.052", "АБВГ.301261.050"}
    finally:
        _close(be, hs)


def test_holes_and_threads_in_the_review(be):
    """ESKD plan item 8 (s40): a blind M8 hole whose thread runs to the drill depth is a finding; one with a reserve
    is not; d1 comes from KOMPAS's thread table."""
    from kompas_mcp import review
    h = be.doc_create("part")["document"]["doc"]
    try:
        sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 80, "h": 40}])
        be.part_extrude(h, sk["created"][0], depth=30)

        def top():
            return next(c["topo"] for c in be.select(h, {"kind": "face", "surface_type": "plane"})["candidates"]
                        if abs(c["point"][2] - 30) < 1e-6 and c["normal"][2] > 0.5)
        be.part_hole(h, top(), at=[20, 20], depth=12, thread="M8", thread_length=12, name="Отв_без_запаса")
        be.part_hole(h, top(), at=[60, 20], depth=20, thread="M8", thread_length=12, name="Отв_с_запасом")
        rep = be.inspect_model(h, review.REVIEW_NEEDS)
        holes = {x["name"]: x for x in rep["holes"]}
        th = holes["Отв_с_запасом"]["thread"]
        assert th["d1"] == pytest.approx(8 - 1.0825317547 * 1.25) and th["p"] == 1.25
        fs = [f for f in review.findings(rep) if f["code"].startswith(("THREAD_", "HOLE_"))]
        assert [(f["code"], f["names"]) for f in fs] == [("THREAD_TO_BOTTOM", ["Отв_без_запаса"])]
    finally:
        _close(be, [h])


def test_multi_level_bom(be, tmp_path):
    """ESKD plan item 9 (s41): two levels — quantity per product, where used, mass per piece in kg."""
    def part(name, w, depth, marking):
        h = be.doc_create("part")["document"]["doc"]
        sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": w, "h": 20}])
        be.part_extrude(h, sk["created"][0], depth=depth)
        p = str(tmp_path / f"{name}.m3d")
        h = be.doc_save(h, p)["document"]["doc"]
        be.part_set_properties(h, marking=marking, name=name)
        be.doc_save(h)
        be.doc_close(h)
        return p
    a = part("Деталь_А", 40, 10, "Т.000001.001")
    b = part("Деталь_Б", 20, 5, "Т.000001.002")
    sub = be.doc_create("assembly")["document"]["doc"]
    be.asm_add_component(sub, a, fixed=True)
    be.asm_add_component(sub, b)
    be.asm_add_component(sub, b)
    sp = str(tmp_path / "Узел.a3d")
    sub = be.doc_save(sub, sp)["document"]["doc"]
    be.part_set_properties(sub, marking="Т.000001.100", name="Узел")
    be.doc_save(sub)
    be.doc_close(sub)
    top = be.doc_create("assembly")["document"]["doc"]
    try:
        r = be.asm_add_component(top, sp, fixed=True)
        assert r["component"]["linked"] and r["component"]["file"].lower().endswith("узел.a3d"), r["component"]
        assert not be.asm_add_component(top, a, embed=True)["component"]["linked"]
        be.asm_add_component(top, sp)
        flat = be.asm_bom(top)
        assert {r["designation"]: r["quantity"] for r in flat["items"]} == {"Т.000001.100": 2, "Т.000001.001": 1}
        res = be.asm_bom(top, levels="all")
        by = {r["designation"]: r for r in res["items"]}
        assert by["Т.000001.100"]["quantity"] == 2 and by["Т.000001.002"]["quantity"] == 4
        assert by["Т.000001.001"]["quantity"] == 3
        assert {u["in"]: u["per_unit"] for u in by["Т.000001.002"]["used_in"]} == {"Т.000001.100": 2}
        assert by["Т.000001.001"]["mass_kg"] == pytest.approx(0.062848, rel=1e-3)
        assert res["mass_of_parts_kg"] == pytest.approx(3 * 0.062848 + 4 * 0.015712, rel=1e-3)
    finally:
        _close(be, [top])


def test_oblique_exit_and_stock(be):
    """Item 8 rest (s42): a through hole leaving on a sloped face; item 9 rest: blank data — a round bar Ø20×50."""
    from kompas_mcp import review
    h = be.doc_create("part")["document"]["doc"]
    r = be.doc_create("part")["document"]["doc"]
    try:
        sk = be.sketch_create(h, "XY", [{"type": "polyline", "points": [[0, 0], [60, 0], [60, 20], [0, 40]],
                                         "closed": True}], parametric=False)
        be.part_extrude(h, sk["created"][0], depth=30)
        bottom = next(c["topo"] for c in be.select(h, {"kind": "face", "surface_type": "plane"})["candidates"]
                      if c["normal"][1] < -0.99)
        be.part_hole(h, bottom, at=[30, 15], diameter=8, through=True, name="Отв_выход_наклон")
        rep = be.inspect_model(h, ["holes"])
        assert rep["holes"][0]["oblique_faces_deg"] == [pytest.approx(18.4, abs=0.1)]
        assert [f["code"] for f in review.hole_findings(rep["holes"])] == ["HOLE_OBLIQUE_FACE"]

        sk = be.sketch_create(r, "XY", [{"type": "circle", "xc": 0, "yc": 0, "r": 10}])
        be.part_extrude(r, sk["created"][0], depth=50)
        st = be.inspect_model(r, ["stock"])["stock"]
        assert st["shape"] == "round" and st["diameter_mm"] == pytest.approx(20)
        assert st["length_mm"] == pytest.approx(50)
        assert st["mass_over_envelope"] == pytest.approx(1.0, abs=1e-3)
    finally:
        _close(be, [r, h])


def test_bom_by_embodiment(be, tmp_path):
    """Item 9 rest (s42): a component excluded only in embodiment 01 — quantities per embodiment, read without
    switching; ВС draft rows."""
    def part(name, w, marking):
        h = be.doc_create("part")["document"]["doc"]
        sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": w, "h": 20}])
        be.part_extrude(h, sk["created"][0], depth=5)
        p = str(tmp_path / f"{name}.m3d")
        h = be.doc_save(h, p)["document"]["doc"]
        be.part_set_properties(h, marking=marking, name=name)
        be.doc_save(h)
        be.doc_close(h)
        return p
    a, b = part("А", 40, "Т.2.001"), part("Б", 20, "Т.2.002")
    top = be.doc_create("assembly")["document"]["doc"]
    try:
        be.asm_add_component(top, a, fixed=True)
        be.asm_add_component(top, b)
        be.asm_add_component(top, b)
        top = be.doc_save(top, str(tmp_path / "Сб.a3d"))["document"]["doc"]
        be.part_set_properties(top, marking="Т.2.000", name="Сб")
        be.embodiment(top, "create", number="01")
        d, _ = be._resolve(top)
        _, tp = be._top_part(d)
        last = tp.Parts.Part(tp.Parts.Count - 1)
        from kompas_mcp.backends.com import cast
        cast(last, "IFeature7").Excluded = True
        tp.RebuildModel(True)
        res = be.asm_bom(top, embodiments="all")
        by = {r["designation"]: r["by_embodiment"] for r in res["items"]}
        assert len(res["embodiments"]) == 2
        q = list(by["Т.2.002"].values())
        assert sorted(q) == [1, 2] and list(by["Т.2.001"].values()) == [1, 1]
        cur = be.asm_bom(top)
        assert {r["designation"]: r["quantity"] for r in cur["items"]}["Т.2.002"] == 1
        assert cur["excluded_skipped"] == 1
    finally:
        _close(be, [top])


def test_view_capture_size_for_any_extent(be):
    """s43: the raster used to be the model at 1:1 × dpi — a 950 mm bar gave ~2900 px and a black frame. Now the
    PNG fits size × size for a small block and a long bar, and is not black."""
    import base64
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from _png import dark_share
    hs = []
    try:
        for kind, depth in (("rect", 20), ("circle", 950)):
            h = be.doc_create("part")["document"]["doc"]
            hs.append(h)
            ent = ({"type": "rect", "x": 0, "y": 0, "w": 60, "h": 40} if kind == "rect"
                   else {"type": "circle", "xc": 0, "yc": 0, "r": 50})
            sk = be.sketch_create(h, "XY", [ent])
            be.part_extrude(h, sk["created"][0], depth=depth)
            for kw in ({"size": 400}, {"size": 800, "view": "iso", "fit": True}):
                r = be.view_capture(h, **kw)
                assert max(r["width"], r["height"]) <= kw["size"] + 2, (kind, kw, r["width"], r["height"])
                assert max(r["width"], r["height"]) >= kw["size"] * 0.8, (kind, kw, r["width"], r["height"])
                assert dark_share(base64.b64decode(r["png_base64"])) < 0.95, (kind, kw)
    finally:
        _close(be, hs)
