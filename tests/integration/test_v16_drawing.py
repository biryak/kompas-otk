"""Live: reading and editing a drawing (research 04, gap 7; spike s30) — inspect_model on a .cdw (sheets, views,
dimensions, technical requirements), drw_view_edit (scale, position, rotation, one Ctrl+Z), angular dimension.
Only our own temporary documents."""

import math
import os

import pytest

pytestmark = [pytest.mark.kompas,
              pytest.mark.skipif(os.environ.get("KOMPAS_INTEGRATION") != "1", reason="KOMPAS_INTEGRATION!=1")]


@pytest.fixture(scope="module")
def be():
    from kompas_mcp.backends.com import ComBackend
    return ComBackend(gen=91)


@pytest.fixture(scope="module")
def drawing(be, tmp_path_factory):
    """Plate 100x60x10 with a slanted corner (100,40)-(60,60); drawing: front + top at 1:1, two dimensions, TT.
    One drawing for the module (perf 3647802 P3: built three times, 15 s of setup for 1,7 s of checks): the tests
    leave it as they found it, the one that adds a dimension runs last."""
    tmp_path = tmp_path_factory.mktemp("v16_drawing")
    handles = []
    try:
        h = be.doc_create("part")["document"]["doc"]
        sk = be.sketch_create(h, "XY", [{"type": "polyline",
                                         "points": [[0, 0], [100, 0], [100, 40], [60, 60], [0, 60]]}])
        be.part_extrude(h, sk["created"][0], depth=10, name="Плита")
        model = str(tmp_path / "plate.m3d")
        h = be.doc_save(h, model)["document"]["doc"]
        handles.append(h)
        dh = be.doc_create("drawing")["document"]["doc"]
        handles.append(dh)
        views = be.drw_create_views(dh, model, ["front", "top"], scale=1.0, x=60, y=180)["views"]
        be.drw_add_dimension(dh, views[0]["number"], [{"kind": "linear", "p1": [0, 0, 10], "p2": [100, 0, 10]},
                                                      {"kind": "linear", "p1": [100, 0, 10], "p2": [100, 40, 10],
                                                       "orientation": "vertical"}])
        be.drw_tech_requirements(dh, ["1. Острые кромки притупить."])
        yield dh, views[0]["number"], views[1]["number"], model
    finally:
        for hh in reversed(handles):
            try:
                be._resolve(hh)[0].Close(0)
            except Exception:  # noqa: BLE001
                pass


def test_inspect_drawing_lists_views_dimensions_and_requirements(be, drawing):
    dh, front, top, model = drawing
    r = be.inspect_model(dh, ["tree"])
    assert r["type"] == "drawing" and r["sheets"][0]["format"] == "A4"
    by_n = {v["number"]: v for v in r["views"]}
    assert by_n[0].get("system") is True
    fv = by_n[front]
    assert fv["scale"] == 1.0 and (fv["x"], fv["y"]) == (60.0, 180.0)
    assert os.path.normcase(fv["model"]) == os.path.normcase(model) and fv["section"] is False
    assert sorted(d["value"] for d in fv["dimensions"]) == [40.0, 100.0]
    assert all(d["kind"] == "linear" and d["associative"] for d in fv["dimensions"])
    assert by_n[top]["dimensions"] == []
    assert r["technical_requirements"] == ["1. Острые кромки притупить."]


def test_view_edit_scale_position_rotation_one_undo(be, drawing):
    from kompas_mcp.errors import KompasMcpError
    dh, front, _, _ = drawing
    r = be.drw_view_edit(dh, front, scale=2.0, x=50, y=150)
    assert r["before"]["scale"] == 1.0 and r["after"]["scale"] == 2.0
    assert (r["after"]["x"], r["after"]["y"]) == (50, 150)
    fv = {v["number"]: v for v in be.inspect_model(dh, [])["views"]}[front]
    assert sorted(d["value"] for d in fv["dimensions"]) == [40.0, 100.0], "dimensions keep model values"
    be._resolve(dh)[0].DocumentFrames(0).ExecuteKompasCommand(57643, False)
    fv = {v["number"]: v for v in be.inspect_model(dh, [])["views"]}[front]
    assert (fv["scale"], fv["x"], fv["y"]) == (1.0, 60.0, 180.0)
    r = be.drw_view_edit(dh, front, angle=30)
    assert r["after"]["angle_deg"] == pytest.approx(30)
    be.drw_view_edit(dh, front, angle=0)                       # the next test wants the view as built
    with pytest.raises(KompasMcpError) as e:
        be.drw_view_edit(dh, 0, x=10)
    assert e.value.code.value == "VALIDATION"
    with pytest.raises(KompasMcpError) as e:
        be.drw_view_edit(dh, 99, x=10)
    assert e.value.code.value == "NOT_FOUND"


def test_angular_dimension_on_a_slanted_edge(be, drawing):
    from kompas_mcp.errors import KompasMcpError
    dh, front, _, _ = drawing
    r = be.drw_add_dimension(dh, front, [{"kind": "angle", "vertex": [60, 60, 10], "p1": [0, 60, 10],
                                          "p2": [100, 40, 10], "arc_radius": 15}])
    d = r["dimensions"][0]
    assert d["kind"] == "angle" and d["value"] == pytest.approx(180 - math.degrees(math.atan2(20, 40)), abs=1e-3)
    assert "warnings" not in r or not any("measured" in w for w in r["warnings"])
    fv = {v["number"]: v for v in be.inspect_model(dh, [])["views"]}[front]
    assert [x["kind"] for x in fv["dimensions"]].count("angle") == 1
    with pytest.raises(KompasMcpError) as e:
        be.drw_add_dimension(dh, front, [{"kind": "angle", "vertex": [0, 0, 10], "p1": [50, 0, 10],
                                          "p2": [100, 0, 10]}])
    assert e.value.code.value == "VALIDATION"
