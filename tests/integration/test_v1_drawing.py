"""Live v1 drawings: standard associative views (front/top/left) of a flange at 1:2 with centre lines, technical
requirements. Sections and dimensions are not covered yet (see docs/phase5)."""

import base64
import os
from pathlib import Path

import pytest
from golden_out import results_dir

pytestmark = [pytest.mark.kompas,
              pytest.mark.skipif(os.environ.get("KOMPAS_INTEGRATION") != "1", reason="KOMPAS_INTEGRATION!=1")]
GOLDEN = Path(__file__).resolve().parents[2] / "tests" / "golden"


@pytest.fixture(scope="module")
def be():
    from kompas_mcp.backends.com import ComBackend
    return ComBackend(gen=71)


def test_flange_drawing_views_and_requirements(be, tmp_path):
    handles = []
    try:
        h = be.doc_create("part")["document"]["doc"]
        sk = be.sketch_create(h, "XY", [{"type": "circle", "xc": 0, "yc": 0, "r": 70}], name="Эск")
        be.part_extrude(h, sk["created"][0], depth=18, name="Диск")
        top = be.select(h, {"kind": "face", "surface_type": "plane", "extreme": "max_z", "expect_count": 1}
                        )["candidates"][0]["topo"]
        be.part_hole(h, top, at=[0, 0], diameter=50, through=True, name="Отв_центр")
        be.part_set_properties(h, marking="АБВГ.711141.010", name="Фланец")
        model = str(tmp_path / "Фланец.m3d")
        h = be.doc_save(h, model)["document"]["doc"]
        handles.append(h)
        dh = be.doc_create("drawing")["document"]["doc"]
        handles.append(dh)
        r = be.drw_create_views(dh, model, ["front", "top", "left"], scale=0.5, x=70, y=200)
        assert len(r["views"]) == 3 and all(v["scale"] == 0.5 and v["objects"] > 0 for v in r["views"])
        front, topv, left = r["views"]
        assert topv["y"] < front["y"] and left["x"] > front["x"]          # ЕСКД layout
        tr = be.drw_tech_requirements(dh, ["1. * Размеры для справок.", "2. Острые кромки притупить."])
        assert tr["after"] == ["1. * Размеры для справок.", "2. Острые кромки притупить."]
        cells = be.stamp_get(dh)["cells"]
        assert cells["2"] == "АБВГ.711141.010" and cells["6"] == "1:2"
        dh = be.doc_save(dh, str(tmp_path / "Фланец.cdw"))["document"]["doc"]
        handles[-1] = dh
        shot = be.view_capture(dh, 1200)
        results_dir()
        (results_dir() / "v1_flange_drawing.png").write_bytes(base64.b64decode(shot["png_base64"]))
    finally:
        for hh in handles:
            try:
                be._resolve(hh)[0].Close(0)
            except Exception:  # noqa: BLE001
                pass


def _flange_model(be, path):
    h = be.doc_create("part")["document"]["doc"]
    sk = be.sketch_create(h, "XY", [{"type": "circle", "xc": 0, "yc": 0, "r": 70}], name="Эск")
    be.part_extrude(h, sk["created"][0], depth=18, name="Диск")
    top = be.select(h, {"kind": "face", "surface_type": "plane", "extreme": "max_z", "expect_count": 1}
                    )["candidates"][0]["topo"]
    be.part_hole(h, top, at=[0, 0], diameter=50, through=True, name="Отв_центр")
    top = be.select(h, {"kind": "face", "surface_type": "plane", "extreme": "max_z", "expect_count": 1}
                    )["candidates"][0]["topo"]
    hole = be.part_hole(h, top, at=[55, 0], diameter=11, through=True, name="Отв")["created"][0]
    be.part_pattern(h, "circular", [hole], axis="Z", count=6, name="Отв_6")
    be.part_set_properties(h, marking="АБВГ.711141.010", name="Фланец")
    return be.doc_save(h, path)["document"]["doc"]


def _shot(be, dh, name):
    shot = be.view_capture(dh, 1200)
    results_dir()
    (results_dir() / name).write_bytes(base64.b64decode(shot["png_base64"]))


def test_G10_flange_full_section(be, tmp_path):
    handles = []
    try:
        handles.append(_flange_model(be, str(tmp_path / "Фланец.m3d")))
        dh = be.doc_create("drawing")["document"]["doc"]
        handles.append(dh)
        v = be.drw_create_views(dh, str(tmp_path / "Фланец.m3d"), ["front"], scale=0.5, x=70, y=200)["views"][0]
        # П.16 / Е2: the circle of centres of the six holes, bound to them, and its ⌀
        holes = [c["topo"] for c in be.select(handles[0], {"kind": "face", "surface_type": "cylinder",
                                                           "radius_mm": 5.5, "expect_count": 6})["candidates"]]
        r = be.drw_add_dimension(dh, v["number"], [{"centres": holes}])
        x = r["dimensions"][0]
        assert (x["kind"], x["value"], x["centres"]) == ("diameter", 110.0, 6), r
        r = be.drw_add_section(dh, v["number"], [-80, 0, 80, 0], letter="А", kind="section", x=70, y=100)
        sv = r["section_view"]
        assert sv["objects"] > 8 and sv["scale"] == 0.5
        # one Ctrl+Z removes the section view and the cutting line together
        from kompas_mcp.backends.com import cast
        d = be._resolve(dh)[0]
        views = cast(cast(d, "IKompasDocument2D").ViewsAndLayersManager, "IViewsAndLayersManager").Views
        n = views.Count
        d.DocumentFrames(0).ExecuteKompasCommand(57643, False)
        assert views.Count == n - 1
        be.drw_add_section(dh, v["number"], [-80, 0, 80, 0], letter="А", kind="section", x=70, y=100)
        dh = be.doc_save(dh, str(tmp_path / "Фланец.cdw"))["document"]["doc"]
        handles[-1] = dh
        _shot(be, dh, "G10_flange_section.png")
    finally:
        for hh in handles:
            try:
                be._resolve(hh)[0].Close(0)
            except Exception:  # noqa: BLE001
                pass


def test_G9_shaft_with_keyway_cross_section(be, tmp_path):
    handles = []
    try:
        h = be.doc_create("part")["document"]["doc"]
        be.batch(h, [{"op": "sketch", "plane": "XY", "name": "Эск_профиль", "entities": [
                     {"type": "polyline", "points": [[0, 0], [100, 0], [100, 20], [40, 20], [40, 15], [0, 15]]}]},
                     {"op": "revolve", "sketch": "$0", "axis": "X", "angle": 360, "name": "Вал"}])
        pl = be.aux_plane(h, base="ZX", offset=20, name="Пл_шпонка")
        slot = [{"type": "line", "x1": 51, "y1": -6, "x2": 89, "y2": -6},
                {"type": "arc", "xc": 89, "yc": 0, "r": 6, "a1": -90, "a2": 90, "ccw": True},
                {"type": "line", "x1": 89, "y1": 6, "x2": 51, "y2": 6},
                {"type": "arc", "xc": 51, "yc": 0, "r": 6, "a1": 90, "a2": 270, "ccw": True}]
        sk = be.sketch_create(h, pl["created"][0], slot, name="Эск_паз")
        be.part_extrude(h, sk["created"][0], depth=5, op="cut", name="Паз")
        be.part_set_properties(h, marking="АБВГ.715311.001", name="Вал")
        h = be.doc_save(h, str(tmp_path / "Вал.m3d"))["document"]["doc"]
        handles.append(h)
        dh = be.doc_create("drawing")["document"]["doc"]
        handles.append(dh)
        bad = be.drw_create_views(dh, str(tmp_path / "Вал.m3d"), ["front", "top", "left"], scale=1.0, x=70,
                                  y=210)
        assert bad.get("warnings"), "the left view sticks out of A4 at x=70: a warning is expected"
        d = be._resolve(dh)[0]
        d.DocumentFrames(0).ExecuteKompasCommand(57643, False)          # Ctrl+Z: views gone
        r0 = be.drw_create_views(dh, str(tmp_path / "Вал.m3d"), ["front", "top", "left"], scale=1.0, x=35, y=210)
        v = r0["views"]
        layout = [w for w in r0.get("warnings", []) if "shaft" not in w]
        assert len(v) == 3 and not layout, r0
        assert any("shaft" in w for w in r0["warnings"])          # plan 08, item 1.1: a shaft in three views
        r = be.drw_add_section(dh, v[0]["number"], [70, -30, 70, 30], letter="А", kind="cut", x=160, y=80)
        sv = r["section_view"]
        assert sv["objects"] > 0 and abs(sv["x"] - 160) < 1e-6 and abs(sv["y"] - 80) < 1e-6
        assert not [w for w in r.get("warnings", []) if "apart" not in w], r     # VIEWS_TOO_CLOSE is right here
        dh = be.doc_save(dh, str(tmp_path / "Вал.cdw"))["document"]["doc"]
        handles[-1] = dh
        _shot(be, dh, "G9_shaft_drawing.png")
    finally:
        for hh in handles:
            try:
                be._resolve(hh)[0].Close(0)
            except Exception:  # noqa: BLE001
                pass

def test_shaft_dimensions(be, tmp_path):
    handles = []
    try:
        h = be.doc_create("part")["document"]["doc"]
        be.batch(h, [{"op": "sketch", "plane": "XY", "name": "Эск_профиль", "entities": [
                     {"type": "polyline", "points": [[0, 0], [100, 0], [100, 20], [40, 20], [40, 15], [0, 15]]}]},
                     {"op": "revolve", "sketch": "$0", "axis": "X", "angle": 360, "name": "Вал"}])
        be.part_set_properties(h, marking="АБВГ.715311.002", name="Вал")
        h = be.doc_save(h, str(tmp_path / "Вал.m3d"))["document"]["doc"]
        handles.append(h)
        dh = be.doc_create("drawing")["document"]["doc"]
        handles.append(dh)
        v = be.drw_create_views(dh, str(tmp_path / "Вал.m3d"), ["front", "left"], scale=1.0, x=45, y=200)["views"]
        front, left = v[0]["number"], v[1]["number"]
        dims = [{"kind": "linear", "p1": [0, -15, 0], "p2": [100, -20, 0], "offset": -20},
                {"kind": "linear", "p1": [0, 15, 0], "p2": [40, 20, 0], "offset": 15},
                {"kind": "linear", "p1": [100, 20, 0], "p2": [100, -20, 0], "offset": 15, "diameter_sign": True,
                 "suffix": "h7"},
                {"kind": "linear", "p1": [0, 15, 0], "p2": [0, -15, 0], "offset": -12, "diameter_sign": True}]
        r = be.drw_add_dimension(dh, front, dims)
        got = [(x["kind"], x["value"], x["associative"]) for x in r["dimensions"]]
        assert got == [("linear", 100.0, True), ("linear", 40.0, True), ("linear", 40.0, True),
                       ("linear", 30.0, True)], r
        assert [x["orientation"] for x in r["dimensions"]] == ["horizontal", "horizontal", "vertical", "vertical"]
        # the ⌀ dimensions push the front view to 1 mm from the left one: VIEWS_TOO_CLOSE (plan 08, 2.6) is right
        assert not [w for w in r.get("warnings", []) if "apart" not in w], r
        # one Ctrl+Z removes all four
        from kompas_mcp.backends.com import cast
        d = be._resolve(dh)[0]
        views = cast(cast(d, "IKompasDocument2D").ViewsAndLayersManager, "IViewsAndLayersManager").Views
        sym = cast(views.ViewByNumber(front), "ISymbols2DContainer")
        assert sym.LineDimensions.Count == 4
        d.DocumentFrames(0).ExecuteKompasCommand(57643, False)
        assert sym.LineDimensions.Count == 0
        be.drw_add_dimension(dh, front, dims)
        rl = be.drw_add_dimension(dh, left, [{"kind": "diameter", "center": [0, 0, 0], "radius": 20},
                                             {"kind": "radius", "center": [0, 0, 0], "radius": 15, "angle": 225}])
        assert [(x["kind"], x["value"]) for x in rl["dimensions"]] == [("diameter", 40.0), ("radius", 15.0)], rl
        dh = be.doc_save(dh, str(tmp_path / "Вал.cdw"))["document"]["doc"]
        handles[-1] = dh
        _shot(be, dh, "v1_shaft_dimensions.png")
    finally:
        for hh in handles:
            try:
                be._resolve(hh)[0].Close(0)
            except Exception:  # noqa: BLE001
                pass


def test_drawing_rebuild_after_model_change(be, tmp_path):
    """Model saved while its drawing is open -> doc_save warns; drw_rebuild updates the dimension 100 -> 90."""
    from kompas_mcp.errors import KompasMcpError
    handles = []
    try:
        model, cdw = str(tmp_path / "Вал.m3d"), str(tmp_path / "Вал.cdw")
        h = be.doc_create("part")["document"]["doc"]
        be.batch(h, [{"op": "sketch", "plane": "XY", "name": "Эск_профиль", "entities": [
                     {"type": "polyline", "points": [[0, 0], [100, 0], [100, 20], [40, 20], [40, 15], [0, 15]]}]},
                     {"op": "revolve", "sketch": "$0", "axis": "X", "angle": 360, "name": "Вал"}])
        h = be.doc_save(h, model)["document"]["doc"]
        handles.append(h)
        dh = be.doc_create("drawing")["document"]["doc"]
        handles.append(dh)
        front = be.drw_create_views(dh, model, ["front"], scale=1.0, x=45, y=200)["views"][0]["number"]
        be.drw_add_dimension(dh, front, [{"kind": "linear", "p1": [0, -15, 0], "p2": [100, -20, 0], "offset": -20}])
        with pytest.raises(KompasMcpError) as e:              # never saved
            be.drw_rebuild(dh)
        assert e.value.code.name == "VALIDATION"
        dh = be.doc_save(dh, cdw)["document"]["doc"]
        handles[-1] = dh
        pl = be.aux_plane(h, base="ZY", offset=-90.0, name="Пл_торец")       # cut x 90..100 off
        sk = be.sketch_create(h, pl["created"][0], [{"type": "circle", "xc": 0, "yc": 0, "r": 30}], name="Эск_срез")
        be.part_extrude(h, sk["created"][0], depth=10, op="cut", name="Срез")
        rs = be.doc_save(h)
        assert rs["open_drawings"] == [dh] and rs["warnings"], rs
        r = be.drw_rebuild(dh)
        assert r["document"]["doc"] == dh, r
        # s23: the cut replaces the end face the dimension was attached to; in 30-50 % of runs KOMPAS does not
        # re-bind it, the dimension keeps 100 although the view shows 90 -> the tool must name it
        if list(r["dimensions"].values()) == [90.0]:
            assert not r.get("warnings") and r["unbound_dimensions"] == [], r
        else:
            assert list(r["dimensions"].values()) == [100.0], r
            assert r["unbound_dimensions"] == ["view1.linear0"], r
            assert "lost their binding" in " ".join(r.get("warnings", [])), r
        assert be.modal_dialog() is None
    finally:
        for hh in handles:
            try:
                be._resolve(hh)[0].Close(0)
            except Exception:  # noqa: BLE001
                pass
