"""Live: gaps found against other KOMPAS MCPs (docs/research/04-tool-coverage.md) — camera before a snapshot,
measurement, assembly component management, feature parameters, sweep/loft. Only our own temporary documents."""

import base64
import hashlib
import os

import pytest

pytestmark = [pytest.mark.kompas,
              pytest.mark.skipif(os.environ.get("KOMPAS_INTEGRATION") != "1", reason="KOMPAS_INTEGRATION!=1")]


@pytest.fixture(scope="module")
def be():
    from kompas_mcp.backends.com import ComBackend
    return ComBackend(gen=71)


def _close(be, h):
    try:
        be._resolve(h)[0].Close(0)
    except Exception:  # noqa: BLE001
        pass


@pytest.fixture
def plate(be, tmp_path):
    """Saved plate 100x60x10 with a through hole Ø11 at (50, 30): Changed=False at the start."""
    h = be.doc_create("part")["document"]["doc"]
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 100, "h": 60}], name="Эск")
    be.part_extrude(h, sk["created"][0], depth=10, name="Плита")
    top = be.select(h, {"kind": "face", "surface_type": "plane", "extreme": "max_z", "expect_count": 1})
    be.part_hole(h, top["candidates"][0]["topo"], at=[50, 30], diameter=11, through=True, name="Отв")
    h = be.doc_save(h, str(tmp_path / "plate.m3d"))["document"]["doc"]
    yield h
    _close(be, h)


def _face(be, h, **sel):
    return be.select(h, {"kind": "face", "expect_count": 1, **sel})["candidates"][0]["topo"]


def test_camera_turns_for_the_snapshot_only(be, plate):
    from kompas_mcp.backends.com import cast
    d, _ = be._resolve(plate)
    vpm = cast(d, "IKompasDocument3D1").ViewProjectionManager
    frame = cast(d.DocumentFrames(0), "IDocumentFrame")
    m0, z0 = list(vpm.Matrix3D), frame.GetZoomScale()
    assert not cast(d, "IKompasDocument").Changed
    cur = base64.b64decode(be.view_capture(plate, 400)["png_base64"])
    shots = {}
    for view in ("front", "top", "iso"):
        r = be.view_capture(plate, 400, view=view, fit=True)
        assert r["user_view_restored"] and r["view"] == view
        shots[view] = hashlib.sha1(base64.b64decode(r["png_base64"])).hexdigest()
    assert len(set(shots.values())) == 3 and hashlib.sha1(cur).hexdigest() not in shots.values()
    assert [round(a - b, 9) for a, b in zip(vpm.Matrix3D, m0, strict=True)] == [0.0] * len(m0)
    assert frame.GetZoomScale() == z0
    assert not cast(d, "IKompasDocument").Changed, "a snapshot must not mark the model changed"
    # no Undo entry: one Ctrl+Z removes the LAST feature (the hole), not a view change
    n = len(be._features(be._top_part(d)[1]))
    be._undo_once(d)
    assert len(be._features(be._top_part(d)[1])) == n - 1


def test_fit_frames_the_bodies_not_the_origin_planes(be):
    """Pass 69 F69-A5 (s279): a plate at x 100…170 — fit=true frames it, the origin planes (shown) do not take half
    the picture; the document's «hide all» switches are given back and the model is not marked changed."""
    from kompas_mcp.backends.com import cast
    h = be.doc_create("part")["document"]["doc"]
    try:
        sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 100, "y": 0, "w": 70, "h": 40}], name="Эск")
        be.part_extrude(h, sk["created"][0], depth=10, name="Плита")
        d, _ = be._resolve(h)
        d3, kd = cast(d, "IKompasDocument3D"), cast(d, "IKompasDocument")
        assert not d3.HideAllPlanes
        cast(d, "IKompasDocument1").SetChanged(False)
        r = be.view_capture(h, 400, view="front", fit=True)
        # the plate's front is 70 × 40: framed alone the picture is about that shape (with the planes ~1:1)
        assert r["width"] / r["height"] == pytest.approx(70 / 40, rel=0.15), (r["width"], r["height"])
        assert not d3.HideAllPlanes and not d3.HideAllAxis and not d3.HideAllAuxiliaryGeom
        assert not kd.Changed
    finally:
        _close(be, h)


def test_camera_rejects_orientation_for_drawings(be):
    from kompas_mcp.errors import KompasMcpError
    h = be.doc_create("drawing")["document"]["doc"]
    try:
        with pytest.raises(KompasMcpError, match="3D models"):
            be.view_capture(h, 400, view="iso")
        assert be.view_capture(h, 400, fit=True)["user_view_restored"]
    finally:
        _close(be, h)


def test_measure(be, plate):
    from kompas_mcp.backends.com import cast
    top = _face(be, plate, surface_type="plane", extreme="max_z")
    bot = _face(be, plate, surface_type="plane", extreme="min_z")
    side = _face(be, plate, surface_type="plane", extreme="max_x")
    r = be.measure(plate, top, bot)
    assert r["relation"] == "surfaces_parallel" and r["min_distance_mm"] == pytest.approx(10)
    assert r["normal_distance_mm"] == pytest.approx(10) and r["angle_deg"] == pytest.approx(0)
    r = be.measure(plate, top, side)
    assert r["relation"] == "surfaces_intersect" and r["angle_deg"] == pytest.approx(90)
    hole = _face(be, plate, surface_type="cylinder")
    r = be.measure(plate, hole, "ZY")                       # hole axis at x=50 from the ZY plane
    assert r["min_distance_mm"] == pytest.approx(50 - 5.5, abs=1e-6), r
    d, _ = be._resolve(plate)
    assert not cast(d, "IKompasDocument").Changed
    assert [cast(f, "IFeature7").Name for f in be._features(be._top_part(d)[1])][-1] == "Отв"


# ------------------------------------------------------------------------------------------- assembly editing
@pytest.fixture(scope="module")
def files(be, tmp_path_factory):
    d = tmp_path_factory.mktemp("asm15")

    def part(name, entities, depth, hole=None):
        h = be.doc_create("part")["document"]["doc"]
        sk = be.sketch_create(h, "XY", entities, name="Эск")
        be.part_extrude(h, sk["created"][0], depth=depth, name=name)
        if hole:
            be.part_hole(h, _face(be, h, surface_type="plane", extreme="max_z"), at=hole[0], diameter=hole[1],
                         through=True, name="Отв")
        h = be.doc_save(h, str(d / f"{name}.m3d"))["document"]["doc"]
        be.part_set_properties(h, name=name)
        be.doc_save(h)
        be.doc_close(h)
        return str(d / f"{name}.m3d")
    return {"plate": part("Плита", [{"type": "rect", "x": 0, "y": 0, "w": 100, "h": 60}], 10, ([50, 30], 11)),
            "pin10": part("Штифт10", [{"type": "circle", "xc": 0, "yc": 0, "r": 5}], 30),
            "pin12": part("Штифт12", [{"type": "circle", "xc": 0, "yc": 0, "r": 6}], 30)}


@pytest.fixture
def asm(be, files):
    h = be.doc_create("assembly")["document"]["doc"]
    plate = be.asm_add_component(h, files["plate"], fixed=True)["created"][0]
    pin = be.asm_add_component(h, files["pin10"])["created"][0]
    yield h, plate, pin
    _close(be, h)


def _undo(be, h):
    be._undo_once(be._resolve(h)[0])


def _comp(be, h, obj):
    return next(c for c in be.asm_components(h)["components"] if c["obj"] == obj)


def test_move_and_turn_free_component(be, asm):
    h, _, pin = asm
    r = be.asm_edit(h, "move", pin, origin=[10, 20, 30])
    assert r["placement"]["origin_mm"] == pytest.approx([10, 20, 30]) and "held_by_mates" not in r
    assert _comp(be, h, pin)["bbox_mm"]["min"] == pytest.approx([5, 15, 30])
    r = be.asm_edit(h, "move", pin, x_axis=[0, 1, 0], z_axis=[1, 0, 0])          # lay the pin along X
    assert r["placement"]["z_axis"] == pytest.approx([1, 0, 0], abs=1e-9)
    assert _comp(be, h, pin)["bbox_mm"]["max"][0] == pytest.approx(10 + 30)
    _undo(be, h)
    assert "z_axis" not in _comp(be, h, pin)["placement"]               # standard axes are not repeated
    _undo(be, h)
    assert _comp(be, h, pin)["placement"]["origin_mm"] == pytest.approx([0, 0, 0])


def test_move_held_by_mate_then_measure_gap(be, asm):
    h, plate, pin = asm
    cyl = _face(be, h, surface_type="cylinder", created_by=pin)
    hole = _face(be, h, surface_type="cylinder", created_by=plate)
    be.asm_mate(h, "concentric", cyl, hole)
    r = be.asm_edit(h, "move", pin, origin=[0, 0, 50])
    assert r["placement"]["origin_mm"] == pytest.approx([50, 30, 50]) and r["held_by_mates"] == ["origin_mm"]
    assert "moved only where it is free" in r["note"], r["note"]          # z went to 50: it moved in part
    r2 = be.asm_edit(h, "move", pin, origin=[10, 10, 50])                  # x, y held, z already 50
    assert "did not move at all" in r2["note"], r2["note"]               # protocol 63 (lesson 30, B18)
    pin_bottom = _face(be, h, surface_type="plane", created_by=pin, extreme="min_z")
    plate_top = _face(be, h, surface_type="plane", created_by=plate, extreme="max_z")
    gap = be.measure(h, pin_bottom, plate_top)
    # the pin end hangs over the Ø11 hole: the closest points are diagonal, the gap along the normal is 40
    assert gap["relation"] == "surfaces_parallel" and gap["normal_distance_mm"] == pytest.approx(40)
    assert gap["min_distance_mm"] == pytest.approx((40**2 + 0.5**2) ** 0.5)
    cyl = _face(be, h, surface_type="cylinder", created_by=pin)            # topology handles are per revision
    hole = _face(be, h, surface_type="cylinder", created_by=plate)
    co = be.measure(h, cyl, hole)
    assert co["relation"] == "axes_coaxial" or co["min_distance_mm"] == pytest.approx(0.5), co


def test_replace_delete_mate_delete_component(be, files, asm):
    h, plate, pin = asm
    be.asm_mate(h, "concentric", _face(be, h, surface_type="cylinder", created_by=pin),
                _face(be, h, surface_type="cylinder", created_by=plate))
    mates = be.asm_components(h)["mates"]
    assert len(mates) == 1 and mates[0]["valid"] and set(mates[0]["components"]) == {"Плита", "Штифт10"}
    r = be.asm_edit(h, "replace", pin, path=files["pin12"])
    assert r["mate_count"] == 1
    assert r["replaced"]["new_file"].endswith("Штифт12.m3d") and _comp(be, h, pin)["name"] == "Штифт12"
    _undo(be, h)
    assert _comp(be, h, pin)["name"] == "Штифт10"
    mate = be.asm_components(h)["mates"][0]["obj"]
    r = be.asm_edit(h, "delete_mate", mate)
    assert r["mate_count"] == 0 and "broken_mates" not in r
    _undo(be, h)
    assert len(be.asm_components(h)["mates"]) == 1
    r = be.asm_edit(h, "delete", pin)
    assert r["deleted"] == "Штифт10" and len(be.asm_components(h)["components"]) == 1
    _undo(be, h)
    assert len(be.asm_components(h)["components"]) == 2
    from kompas_mcp.errors import KompasMcpError
    with pytest.raises(KompasMcpError, match="delete_mate takes a mate"):
        be.asm_edit(h, "delete_mate", pin)


# ------------------------------------------------------------------------------------------- feature parameters
def _vol(be, h):
    return be.inspect_model(h, ["mass"])["mass"]["volume_mm3"]


def test_feature_definition_and_edit(be):
    from kompas_mcp.errors import KompasMcpError
    h = be.doc_create("part")["document"]["doc"]
    try:
        sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 100, "h": 60}], name="Эск")
        ex = be.part_extrude(h, sk["created"][0], depth=10, name="Плита")["created"][0]
        top_edges = be.select(h, {"kind": "edge", "curve_type": "line", "extreme": "max_z"})["candidates"]
        fil = be.part_fillet_chamfer(h, "fillet", [top_edges[0]["topo"]], size=2, name="Скр")["created"][0]
        hole = be.part_hole(h, _face(be, h, surface_type="plane", extreme="max_z"), at=[20, 30], diameter=8,
                            through=True, name="Отв")["created"][0]
        pat = be.part_pattern(h, "circular", [hole], axis="Z", count=4)["created"][0]
        d = be.variables_list(h, ex)["definition"]
        assert d["kind"] == "extrusion" and d["params"]["depth"] == 10 and d["params"]["direction"] == "normal"
        assert d["params"]["op"] == "boss" and "depth" in d["editable"]
        assert be.variables_list(h, hole)["definition"]["params"] == {"diameter": 8, "through": True}
        assert be.variables_list(h, pat)["definition"]["params"]["count"] == 4
        v0 = _vol(be, h)
        r = be.feature_set(h, ex, {"depth": 15, "direction": "reverse"})
        assert r["after"]["depth"] == 15 and r["after"]["direction"] == "reverse" and r["before"]["depth"] == 10
        assert _vol(be, h) > v0 * 1.4
        bbox = be.inspect_model(h, ["bbox"])["bbox_mm"]
        assert bbox["min"][2] == pytest.approx(-15) and bbox["max"][2] == pytest.approx(0)
        _undo(be, h)                                           # one Ctrl+Z restores both depth and direction
        assert be.variables_list(h, ex)["definition"]["params"]["direction"] == "normal" and _vol(be, h) == \
            pytest.approx(v0)
        r = be.feature_set(h, hole, {"diameter": 6})
        assert r["after"]["diameter"] == 6 and _vol(be, h) > v0
        be.feature_set(h, pat, {"count": 6})
        assert be.variables_list(h, pat)["definition"]["params"]["count"] == 6
        n = len(be.inspect_model(h, ["tree"])["tree"])
        assert be.feature_set(h, fil, {"radius": 3})["after"]["radius"] == 3
        v1 = _vol(be, h)
        with pytest.raises(KompasMcpError):
            be.feature_set(h, ex, {"depth": 0})                     # impossible: rejected, model restored
        assert be.variables_list(h, ex)["definition"]["params"]["depth"] == 10
        assert len(be.inspect_model(h, ["tree"])["tree"]) == n and _vol(be, h) == pytest.approx(v1)
        with pytest.raises(KompasMcpError, match="cannot change"):
            be.feature_set(h, ex, {"radius": 3})
    finally:
        _close(be, h)


# ------------------------------------------------------------------------------------------- sweep / loft
def test_sweep_pipe_and_cut(be):
    import math

    from kompas_mcp.errors import KompasMcpError
    h = be.doc_create("part")["document"]["doc"]
    try:
        prof = be.sketch_create(h, "ZY", [{"type": "circle", "xc": 0, "yc": 0, "r": 5}], name="Профиль")
        path = be.sketch_create(h, "XY", [{"type": "line", "x1": 0, "y1": 0, "x2": 50, "y2": 0},
                                          {"type": "arc", "xc": 50, "yc": 20, "r": 20, "a1": -90, "a2": 0}],
                                name="Путь")["created"][0]
        r = be.part_sweep_loft(h, "sweep", profile=prof["created"][0], path=[path], name="Труба")
        length = 50 + math.pi * 20 / 2
        assert r["receipt"]["volume_delta_mm3"] == pytest.approx(math.pi * 25 * length, rel=1e-6)
        assert r["receipt"]["new_features"] == ["Труба"]
        r = be.batch(h, [{"op": "sketch", "plane": "ZY", "entities": [{"type": "circle", "xc": 0, "yc": 0, "r": 3}],
                          "name": "Канал"},
                         {"op": "sweep", "operation": "cut", "profile": "$0", "path": [path], "name": "Канал_выр"}])
        assert r["receipt"]["volume_delta_mm3"] == pytest.approx(-math.pi * 9 * length, rel=1e-6)
    finally:
        _close(be, h)
    h = be.doc_create("part")["document"]["doc"]
    try:
        prof = be.sketch_create(h, "ZY", [{"type": "circle", "xc": 0, "yc": 0, "r": 5}], name="Профиль")["created"][0]
        path = be.sketch_create(h, "XY", [{"type": "line", "x1": 0, "y1": 0, "x2": 100, "y2": 0}],
                                name="Путь")["created"][0]
        be.part_sweep_loft(h, "sweep", profile=prof, path=[path], name="Пруток")
        inner = be.sketch_create(h, "ZY", [{"type": "circle", "xc": 0, "yc": 0, "r": 3}], name="Канал")["created"][0]
        r = be.part_sweep_loft(h, "sweep", op="cut", profile=inner, path=[path], name="Канал_выр")
        assert r["receipt"]["metrics_after"]["volume_mm3"] == pytest.approx(math.pi * (25 - 9) * 100, rel=1e-6)
        wall = be.measure(h, _face(be, h, surface_type="cylinder", radius_mm=5),
                          _face(be, h, surface_type="cylinder", radius_mm=3))
        assert wall["min_distance_mm"] == pytest.approx(2)
        far = be.sketch_create(h, "ZY", [{"type": "circle", "xc": 40, "yc": 40, "r": 2}], name="Мимо")["created"][0]
        n = len(be.inspect_model(h, ["tree"])["tree"])
        with pytest.raises(KompasMcpError):                     # a cut outside the material is rolled back
            be.part_sweep_loft(h, "sweep", op="cut", profile=far, path=[path])
        assert len(be.inspect_model(h, ["tree"])["tree"]) == n
    finally:
        _close(be, h)


def test_loft_round_to_square(be):
    h = be.doc_create("part")["document"]["doc"]
    try:
        r = be.batch(h, [{"op": "sketch", "plane": "XY", "entities": [{"type": "circle", "xc": 0, "yc": 0, "r": 10}],
                          "name": "Сеч1"},
                         {"op": "aux_plane", "base": "XY", "offset": 50, "name": "Пл50"},
                         {"op": "sketch", "plane": "$1",
                          "entities": [{"type": "rect", "x": -10, "y": -10, "w": 20, "h": 20}], "name": "Сеч2"},
                         {"op": "loft", "sections": ["$0", "$2"], "name": "Переход"}])
        assert r["receipt"]["new_features"][-1] == "Переход"
        bbox = be.inspect_model(h, ["bbox"])["bbox_mm"]
        assert bbox["min"] == pytest.approx([-10, -10, 0]) and bbox["max"] == pytest.approx([10, 10, 50])
        v = r["receipt"]["metrics_after"]["volume_mm3"]
        assert 3.1416 * 100 * 50 < v < 400 * 50                 # between the cylinder and the prism
        # plan 09 П.3 / gap А6 (s64): sections out of order along their planes are refused before KOMPAS folds the
        # body on itself (it accepted z 0, 40, 20 with IsSolid True)
        mid = be.aux_plane(h, base="XY", offset=25)["created"][0]
        c = be.sketch_create(h, mid, [{"type": "circle", "xc": 0, "yc": 0, "r": 12}])["created"][0]
        secs = [r["created"][0], r["created"][2]]                        # Сеч1 (z 0), Сеч2 (z 50)
        n = len(be.inspect_model(h, ["tree"])["tree"])
        with pytest.raises(Exception, match="not in order"):
            be.part_sweep_loft(h, "loft", sections=[secs[0], secs[1], c])
        assert len(be.inspect_model(h, ["tree"])["tree"]) == n
    finally:
        _close(be, h)


def test_rebuild_names_what_it_left_broken(be, files, asm, tmp_path):
    """backlog-next A3 (perf 92e7c45): asm_edit(rebuild) says which component / mate is invalid after it, not only
    that it ran. A box in place of the pin leaves the concentric mate with no cylinder."""
    h, _plate, pin = asm
    r = be.asm_edit(h, "rebuild")
    assert r["invalid_after"] == [] and r["newly_invalid"] == [] and "warning" not in r, r
    be.asm_mate(h, "concentric", _face(be, h, surface_type="cylinder", created_by=pin),
                _face(be, h, surface_type="cylinder", created_by=_plate))
    bx = be.doc_create("part")["document"]["doc"]
    sk = be.sketch_create(bx, "XY", [{"type": "rect", "x": -5, "y": -5, "w": 10, "h": 10}], name="Эск")
    be.part_extrude(bx, sk["created"][0], depth=30, name="Брусок")
    box = str(tmp_path / "Брусок.m3d")
    bx = be.doc_save(bx, box)["document"]["doc"]
    be.doc_close(bx)
    rep = be.asm_edit(h, "replace", pin, path=box)
    r = be.asm_edit(h, "rebuild")
    bad = rep.get("broken_mates") or []
    if bad:                                           # KOMPAS kept the mate and marked it invalid
        assert any(x.startswith("mate ") for x in r["invalid_after"]), (rep, r)
        assert "after the rebuild these are invalid" in r["warning"]
    else:                                             # KOMPAS dropped the mate: nothing left to name
        assert r["invalid_after"] == [], (rep, r)

def test_inspect_model_mates_section_gives_the_delete_mate_handle(be, asm):
    """Plan 09 F8-26 (pass 78, lesson 24): inspect_model(sections=['mates']) lists an assembly's mates with the obj:
    handle asm_edit(delete_mate) takes — without the components walk; after the deletion the list is empty and the
    component moves freely (before, the mate had no readable handle and held it for ever)."""
    h, plate, pin = asm
    be.asm_mate(h, "concentric", _face(be, h, surface_type="cylinder", created_by=pin),
                _face(be, h, surface_type="cylinder", created_by=plate))
    rep = be.inspect_model(h, ["mates"])
    mates = rep.get("mates") or []
    assert len(mates) == 1 and "components" not in rep, rep
    m = mates[0]
    assert m["obj"].startswith("obj:") and m["kind"] == "concentric" and m["valid"] is True, m
    assert set(m["components"]) == {"Плита", "Штифт10"}, m
    r = be.asm_edit(h, "delete_mate", m["obj"])
    assert r["mate_count"] == 0, r
    assert be.inspect_model(h, ["mates"])["mates"] == []
    mv = be.asm_edit(h, "move", pin, origin=[0, 0, 50])
    assert "held_by_mates" not in mv, mv
