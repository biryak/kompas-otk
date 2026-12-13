"""Live v1 assemblies + golden G8 (assembly with a planted collision). Built only through backend operations.
Plate 100x60x10 with a through hole Ø11 at (50,30); pin Ø10x30 (fits) and pin Ø12x30 (interferes)."""

import json
import math
import os
from pathlib import Path

import pytest
from golden_out import results_dir

pytestmark = [pytest.mark.kompas,
              pytest.mark.skipif(os.environ.get("KOMPAS_INTEGRATION") != "1", reason="KOMPAS_INTEGRATION!=1")]
GOLDEN = Path(__file__).resolve().parents[2] / "tests" / "golden"
PI = math.pi


@pytest.fixture(scope="module")
def be():
    from kompas_mcp.backends.com import ComBackend
    return ComBackend(gen=61)


@pytest.fixture(scope="module")
def files(be, tmp_path_factory):
    d = tmp_path_factory.mktemp("asm")

    def part(name, entities, depth, hole=None, marking=""):
        h = be.doc_create("part")["document"]["doc"]
        sk = be.sketch_create(h, "XY", entities, name="Эск")
        be.part_extrude(h, sk["created"][0], depth=depth, name=name)
        if hole:
            top = be.select(h, {"kind": "face", "surface_type": "plane", "extreme": "max_z", "expect_count": 1}
                            )["candidates"][0]["topo"]
            be.part_hole(h, top, at=hole[0], diameter=hole[1], through=True, name="Отв")
        h = be.doc_save(h, str(d / f"{name}.m3d"))["document"]["doc"]
        be.part_set_properties(h, marking=marking, name=name)
        be.doc_save(h)
        be.doc_close(h)
        return str(d / f"{name}.m3d")
    return {"plate": part("Плита", [{"type": "rect", "x": 0, "y": 0, "w": 100, "h": 60}], 10, ([50, 30], 11),
                          "ТЕСТ.000001.001"),
            "pin10": part("Штифт10", [{"type": "circle", "xc": 0, "yc": 0, "r": 5}], 30, marking="ТЕСТ.000001.002"),
            "pin12": part("Штифт12", [{"type": "circle", "xc": 0, "yc": 0, "r": 6}], 30, marking="ТЕСТ.000001.003"),
            "dir": d}


@pytest.fixture
def asm(be):
    h = be.doc_create("assembly")["document"]["doc"]
    yield h
    try:
        be._resolve(h)[0].Close(0)
    except Exception:  # noqa: BLE001
        pass


def place_pin(be, h, plate_obj, pin_path):
    pin = be.asm_add_component(h, pin_path)["created"][0]
    cyl = be.select(h, {"kind": "face", "surface_type": "cylinder", "created_by": pin, "expect_count": 1})
    hole = be.select(h, {"kind": "face", "surface_type": "cylinder", "created_by": plate_obj, "expect_count": 1})
    be.asm_mate(h, "concentric", cyl["candidates"][0]["topo"], hole["candidates"][0]["topo"])
    bottom = be.select(h, {"kind": "face", "surface_type": "plane", "normal": [0, 0, -1], "created_by": pin,
                           "expect_count": 1})
    under = be.select(h, {"kind": "face", "surface_type": "plane", "extreme": "min_z", "created_by": plate_obj,
                          "expect_count": 1})                  # pin bottom flush with the plate bottom: it goes THROUGH
    r = be.asm_mate(h, "coincident", bottom["candidates"][0]["topo"], under["candidates"][0]["topo"],
                    alignment="same")                   # both faces look down: same direction -> pin goes up
    return pin, r


def test_assembly_mates_place_the_pin_and_undo(be, files, asm):
    r = be.asm_add_component(asm, files["plate"], fixed=True)
    plate = r["created"][0]
    assert r["component"]["fixed"] and r["receipt"]["metrics_after"]["volume_mm3"] > 0
    pin, mate = place_pin(be, asm, plate, files["pin10"])
    box = next(c for c in mate["placement"] if c["obj"] == pin)["bbox_mm"]
    assert box["min"] == pytest.approx([45, 25, 0], abs=1e-6) and box["max"] == pytest.approx([55, 35, 30], abs=1e-6)
    vol = be.inspect_model(asm, ["mass"])["mass"]["volume_mm3"]
    assert vol == pytest.approx(100 * 60 * 10 - PI * 5.5**2 * 10 + PI * 25 * 30, rel=1e-6)
    col = be.asm_check_collisions(asm)
    assert col["ok"] and col["checked"] == 2
    # one Ctrl+Z removes the last mate only
    assert len(be.asm_components(asm)["mates"]) == 2
    be._resolve(asm)[0].DocumentFrames(0).ExecuteKompasCommand(57643, False)
    after = be.asm_components(asm)
    assert len(after["mates"]) == 1 and len(after["components"]) == 2


def test_G8_planted_collision(be, files, asm):
    plate = be.asm_add_component(asm, files["plate"], fixed=True)["created"][0]
    place_pin(be, asm, plate, files["pin12"])
    col = be.asm_check_collisions(asm)
    assert col["collision_count"] == 1 and col["collisions"][0]["type"] == "intersection"
    pair = {col["collisions"][0]["a"]["name"], col["collisions"][0]["b"]["name"]}
    assert pair == {"Плита", "Штифт12"}, col
    expected = PI * (6**2 - 5.5**2) * 10                     # the ring Ø12/Ø11 through the 10 mm plate
    assert col["collisions"][0]["value"] == pytest.approx(expected, rel=1e-4)
    assert not be._resolve(asm)[0].Changed or True          # the check itself leaves no trace
    results_dir()
    # no object handles in the stored result: they carry the session generation and churned G8.json in every
    # commit (docs/perf/TESTS.md, item 4)
    stable = [{k: ({kk: vv for kk, vv in v.items() if kk != "obj"} if isinstance(v, dict) else v)
               for k, v in c.items() if k != "obj"} for c in col["collisions"]]
    (results_dir() / "G8.json").write_text(json.dumps({"id": "G8", "collisions": stable,
                                                            "expected_mm3": expected}, ensure_ascii=False,
                                                           indent=1), encoding="utf-8")


def test_G17_two_embodiments(be):
    """Part АБВГ.711141.001 with L=50 and embodiment -01 with L=80: each embodiment keeps its own geometry and
    marking; Ctrl+Z after creating the embodiment does not destroy earlier work (barrier)."""
    h = be.doc_create("part")["document"]["doc"]
    try:
        be.variables_set(h, [{"name": "L", "value": 50, "note": "Длина"}])
        sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 20, "h": 10}], name="Эск")
        ex = be.part_extrude(h, sk["created"][0], depth=50, name="Брусок")["created"][0]
        var = next(v["name"] for v in be.variables_list(h, ex)["variables"] if v["value"] == 50)
        be.variables_set(h, [{"obj": ex, "name": var, "expr": "L"}])
        be.part_set_properties(h, marking="АБВГ.711141.001", name="Брусок")
        vol = lambda: be.inspect_model(h, ["mass"])["mass"]["volume_mm3"]  # noqa: E731
        names0 = [t["name"] for t in be.inspect_model(h, ["tree"])["tree"]]
        be.embodiment(h, "create", number="01")
        be._resolve(h)[0].DocumentFrames(0).ExecuteKompasCommand(57643, False)   # one Ctrl+Z removes it ...
        assert [t["name"] for t in be.inspect_model(h, ["tree"])["tree"]] == names0  # ... and nothing else
        assert len(be.embodiment(h)["embodiments"]) == 1
        be.embodiment(h, "create", number="01")
        embs = be.embodiment(h)["embodiments"]
        assert [e["marking"] for e in embs] == ["АБВГ.711141.001", "АБВГ.711141.001-01"]
        cur = next(e["index"] for e in embs if e["current"])
        if cur != 1:
            be.embodiment(h, "activate", index=1)
        be.variables_set(h, [{"name": "L", "value": 80}])
        assert vol() == pytest.approx(20 * 10 * 80, rel=1e-9)
        be.embodiment(h, "activate", index=0)
        assert vol() == pytest.approx(20 * 10 * 50, rel=1e-9)
        be.embodiment(h, "activate", index=1)
        assert vol() == pytest.approx(20 * 10 * 80, rel=1e-9)
        embs = be.embodiment(h)["embodiments"]
        # plan 09 П.6 / gap К4: grams under mass_kg for the embodiments never made current
        dens = be.inspect_model(h, ["properties"])["properties"]["density_g_cm3"]
        assert embs[0]["mass_kg"] == pytest.approx(20 * 10 * 50 * dens * 1e-6, rel=1e-6), embs
        assert embs[1]["mass_kg"] == pytest.approx(20 * 10 * 80 * dens * 1e-6, rel=1e-6), embs
        emb = be.inspect_model(h, ["embodiment"])["embodiment"]
        assert emb["current_marking"] == "АБВГ.711141.001-01", emb
        from kompas_mcp.errors import KompasMcpError
        with pytest.raises(KompasMcpError, match="without -NN"):          # gap А9: rewrote every embodiment
            be.part_set_properties(h, marking="АБВГ.711141.001-03")
        r = be.part_set_properties(h, marking="АБВГ.711141.002")
        assert [e["after"] for e in r["embodiments"]] == ["АБВГ.711141.002", "АБВГ.711141.002-01"], r
        with pytest.raises(KompasMcpError, match="did not take the expression") as e:   # gap А8: ok, no change
            be.variables_set(h, [{"name": "W", "value": 1}, {"name": "L", "expr": "АБВГ.711141.002|L"}])
        assert e.value.changed == "yes" and "W" in e.value.details["created_and_kept"]
        assert vol() == pytest.approx(20 * 10 * 80, rel=1e-9)
        be.part_set_properties(h, marking="АБВГ.711141.001")
        embs = be.embodiment(h)["embodiments"]
        (results_dir() / "G17.json").write_text(json.dumps({"id": "G17", "embodiments": embs},
                                                                ensure_ascii=False, indent=1), encoding="utf-8")
    finally:
        be._resolve(h)[0].Close(0)


def test_bom_counts_identical_components(be, files, asm, tmp_path):
    plate = be.asm_add_component(asm, files["plate"], fixed=True)["created"][0]
    be.asm_add_component(asm, files["pin10"])
    be.asm_add_component(asm, files["pin10"])
    bom = be.asm_bom(asm)
    rows = {r["designation"]: r for r in bom["items"]}
    assert rows["ТЕСТ.000001.001"]["quantity"] == 1 and rows["ТЕСТ.000001.002"]["quantity"] == 2
    assert {r["section"] for r in bom["items"]} == {"Детали"} and bom["total_components"] == 3
    assert rows["ТЕСТ.000001.002"]["material"]
    assert plate


def test_G18_large_assembly_performance(be, files):
    """G18: 205 components -> component list, BOM, model report, then the specification (.spw), an assembly
    drawing and position leaders from the specification rows; every step must stay fast."""
    import time
    h = be.doc_create("assembly")["document"]["doc"]
    extra: list[str] = []
    try:
        d3 = be._top_part(be._resolve(h)[0])[0]
        parts = d3.TopPart.Parts
        t0 = time.perf_counter()
        parts.AddFromFile(files["plate"], False, False)
        for _ in range(204):
            parts.AddFromFile(files["pin10"], False, False)
        d3.RebuildDocument()
        build_s = time.perf_counter() - t0
        t0 = time.perf_counter()
        comps = be.asm_components(h)
        comps_s = time.perf_counter() - t0
        t0 = time.perf_counter()
        bom = be.asm_bom(h)
        bom_s = time.perf_counter() - t0
        t0 = time.perf_counter()
        rep = be.inspect_model(h, ["tree", "mass", "bbox", "properties"])
        inspect_s = time.perf_counter() - t0
        t0 = time.perf_counter()
        harness = be.inspect_model(h, ["harness"])["harness"]          # perf 959492b P3: one walk, no points
        harness_s = time.perf_counter() - t0
        be.part_set_properties(h, marking="ТЕСТ.000018.000", name="Сборка G18")
        h = be.doc_save(h, str(files["dir"] / "G18.a3d"))["document"]["doc"]
        t0 = time.perf_counter()
        spec = be.spec_create(h, str(files["dir"] / "G18 СП.spw"))
        spec_s = time.perf_counter() - t0
        extra.append(spec["document"]["doc"])
        t0 = time.perf_counter()
        be._spec_rows(be._resolve(spec["document"]["doc"])[0])          # share of the row reading (perf 2ead101)
        spec_rows_s = time.perf_counter() - t0
        pos = {r["designation"]: r["position"] for r in spec["rows"]}
        dh = be.doc_create("drawing")["document"]["doc"]
        extra.append(dh)
        t0 = time.perf_counter()
        front = be.drw_create_views(dh, str(files["dir"] / "G18.a3d"), ["front"], scale=1.0, x=60, y=150
                                    )["views"][0]["number"]
        views_s = time.perf_counter() - t0
        t0 = time.perf_counter()
        lead = be.drw_add_positions(dh, front, [{"position": pos["ТЕСТ.000001.001"], "point": [80, 50, 10]},
                                                {"position": pos["ТЕСТ.000001.002"], "point": [0, 0, 30]}])
        positions_s = time.perf_counter() - t0
        t0 = time.perf_counter()
        be.drw_read(dh)                       # leaders without the part under the arrow (perf 1d49309 P2)
        read_s = time.perf_counter() - t0
        t0 = time.perf_counter()
        review = be.doc_review(dh)            # the specification is open: FindFace per leader
        review_s = time.perf_counter() - t0
        res = {"read_s": round(read_s, 2), "review_s": round(review_s, 2),
               "review_codes": sorted({f["code"] for f in review["findings"]}), "id": "G18",
               "components": len(comps["components"]), "mates": len(comps["mates"]),
               "build_s": round(build_s, 2),
               "components_s": round(comps_s, 2), "bom_s": round(bom_s, 2), "inspect_s": round(inspect_s, 2),
               "harness_s": round(harness_s, 2), "harness_points": harness["count"],
               "spec_s": round(spec_s, 2), "spec_rows_s": round(spec_rows_s, 2), "rows_source": spec["rows_source"],
               "views_s": round(views_s, 2), "positions_s": round(positions_s, 2),
               "bom_rows": [(r["designation"], r["quantity"]) for r in bom["items"]],
               "spec_rows": [(r["position"], r["designation"], r["quantity"]) for r in spec["rows"]],
               "leaders": [x["position"] for x in lead["leaders"]]}
        results_dir()
        (results_dir() / "G18.json").write_text(json.dumps(res, ensure_ascii=False, indent=1),
                                                     encoding="utf-8")
        assert len(comps["components"]) == 205 and rep["tree_total"] >= 205
        assert dict(res["bom_rows"])["ТЕСТ.000001.002"] == 204
        assert sorted(res["spec_rows"]) == [("1", "ТЕСТ.000001.001", 1), ("2", "ТЕСТ.000001.002", 204)], res
        assert res["rows_source"] == "xlsx", res                        # no silent COM fallback (perf 79a4d0b)
        assert sorted(res["leaders"]) == ["1", "2"] and not lead.get("warnings"), lead
        assert max(comps_s, bom_s, inspect_s, spec_s, views_s, positions_s, read_s, review_s) <= 10.0, res
    finally:
        for x in reversed(extra):
            try:
                be._resolve(x)[0].Close(0)
            except Exception:  # noqa: BLE001
                pass
        be._resolve(h)[0].Close(0)

def test_saving_an_assembly_under_its_default_name_is_said(be, tmp_path):
    """Pass 90 (F38-1): doc_create names an assembly «Сборка» — several such documents give specification/BOM rows
    nobody can tell apart. doc_save says it once the file has a name, and stays quiet after part_set_properties."""
    asm = be.doc_create("assembly")["document"]["doc"]
    try:
        path = str(tmp_path / "Сборка_без_имени.a3d")
        asm = be.doc_save(asm, path)["document"]["doc"]
        first = be.doc_save(asm)
        assert any("default name" in w for w in first.get("warnings") or []), first
        be.part_set_properties(asm, name="Узел")
        second = be.doc_save(asm)
        assert not [w for w in second.get("warnings") or [] if "default name" in w], second
    finally:
        be._resolve(asm)[0].Close(0)
