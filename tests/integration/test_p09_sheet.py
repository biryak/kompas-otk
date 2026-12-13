"""Live, plan 09 wave Л (sheet metal, spikes s78, s79): part_sheet_metal — a sheet body from a closed and an open
contour, a bend by an edge with the body's radius and K, unfold on / off. Our own temporary parts only."""
# ruff: noqa: F811  (the fixture imported from p09_common is the tests' parameter)

import math
import os

import pytest
from p09_common import be  # noqa: F401  (fixture)

from kompas_mcp.errors import KompasMcpError

pytestmark = [pytest.mark.kompas,
              pytest.mark.skipif(os.environ.get("KOMPAS_INTEGRATION") != "1", reason="KOMPAS_INTEGRATION!=1")]


@pytest.fixture
def part(be):
    h = be.doc_create("part")["document"]["doc"]
    d = be._resolve(h)[0]
    yield h
    try:
        d.Close(0)
    except Exception:  # noqa: BLE001  (closed by the test after a save under a new handle)
        pass


def _vol(be, h):
    return be.inspect_model(h, ["mass"])["mass"]["volume_mm3"]


def _one(be, h, kind, at):
    return be.select(h, {"kind": kind, "at": at, "expect_count": 1})["candidates"][0]["topo"]


def test_plate_bend_and_unfold(be, part):
    """Л.3, Л.4, Л.6: a 100 × 60 × 2 plate (r = 2, K = 0.4 from the «user»), a 20 mm flange at 90° on the edge
    y = 60 with the body's radius and K, the flat blank 60 + π/2·(r + K·t) + 20 long, and bent back."""
    sk = be.sketch_create(part, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 100, "h": 60}])["created"][0]
    r = be.part_sheet_metal(part, "body", sketch=sk, thickness=2, radius=2, k_factor=0.4, name="Лист")
    assert r["receipt"]["volume_delta_mm3"] == pytest.approx(12000, abs=0.01)
    assert r["sheet"]["box_mm"] == [100, 60, 2]
    edge = _one(be, part, "edge", [50, 60, 2])
    b = be.part_sheet_metal(part, "bend", edges=[edge], length=20, angle=90, name="Полка")
    ring = 100 * math.pi / 4 * ((2 + 2) ** 2 - 2 ** 2)
    assert b["receipt"]["volume_delta_mm3"] == pytest.approx(20 * 2 * 100 + ring, abs=0.05)
    assert b["sheet"]["radius_mm"] == 2 and b["sheet"]["k_factor"] == pytest.approx(0.4)
    assert b["sheet"]["source"] == {"radius": "the sheet body", "k_factor": "the sheet body"}
    bent = b["sheet"]["box_mm"]
    assert bent != [100, 60, 2]
    # one Ctrl+Z takes the bend away, the plate stays
    v = _vol(be, part)
    be._undo_once(be._resolve(part)[0])
    assert _vol(be, part) == pytest.approx(v - (4000 + ring), abs=0.05)
    edge = _one(be, part, "edge", [50, 60, 2])
    be.part_sheet_metal(part, "bend", edges=[edge], length=20, angle=90)
    floor = _one(be, part, "face", [50, 30, 0])
    u = be.part_sheet_metal(part, "unfold", face=floor)
    flat = 60 + math.pi / 2 * (2 + 0.4 * 2) + 20
    assert u["sheet"]["unfolded"] is True
    assert sorted(u["sheet"]["box_mm"]) == pytest.approx(sorted([100, flat, 2]), abs=0.01)
    back = be.part_sheet_metal(part, "unfold", unfold=False)
    assert back["sheet"]["box_mm"] == bent
    # protocols 52, 56 (lesson 13 steps 7.23, 7.24): another fixed face while the part IS unfolded — one call
    u1 = be.part_sheet_metal(part, "unfold", face=_one(be, part, "face", [50, 30, 0]))
    other = _one(be, part, "face", [50, 30, 2])                               # the top face of the flat blank
    u2 = be.part_sheet_metal(part, "unfold", face=other)
    assert u1["sheet"]["unfolded"] and u2["sheet"]["unfolded"] and u2["sheet"]["box_mm"] == u1["sheet"]["box_mm"]
    # protocol 59 (lesson 23, B66): the flange's face fixed — the blank stands up; box_mm was the box before
    from kompas_mcp.backends.com_sheet import _box
    u3 = be.part_sheet_metal(part, "unfold", face=_one(be, part, "face", [50, flat - 5, 0]))
    assert u3["sheet"]["box_mm"] == _box(be._top_part(be._resolve(part)[0])[1]) != u2["sheet"]["box_mm"], u3
    be.part_sheet_metal(part, "unfold", unfold=False)


def test_open_contour_needs_depth(be, part):
    """Л.3: an open contour without depth is refused (KOMPAS would take its own 10 mm) and the part is as before;
    with depth it is a 100 × 50 sheet 2 mm thick."""
    sk = be.sketch_create(part, "XY", [{"type": "line", "x1": 0, "y1": 0, "x2": 100, "y2": 0}])["created"][0]
    names = [t["name"] for t in be.inspect_model(part, ["tree"])["tree"]]
    with pytest.raises(KompasMcpError) as e:
        be.part_sheet_metal(part, "body", sketch=sk, thickness=2, radius=3, k_factor=0.4)
    assert "depth" in str(e.value)
    assert [t["name"] for t in be.inspect_model(part, ["tree"])["tree"]] == names
    r = be.part_sheet_metal(part, "body", sketch=sk, thickness=2, radius=3, k_factor=0.4, depth=50)
    assert r["receipt"]["volume_delta_mm3"] == pytest.approx(10000, abs=0.01)
    assert sorted(r["sheet"]["box_mm"]) == [2, 50, 100]


def test_no_server_defaults(be, part):
    """The thickness is the user's: a body without it is refused, nothing is built. Radius and K left out are
    KOMPAS's own defaults (protocol 52, s173) and the answer names them — not a value the server made up."""
    sk = be.sketch_create(part, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 50, "h": 50}])["created"][0]
    with pytest.raises(KompasMcpError, match="thickness"):
        be.part_sheet_metal(part, "body", sketch=sk, radius=2, k_factor=0.4)
    assert _vol(be, part) == 0
    b = be.part_sheet_metal(part, "body", sketch=sk, thickness=2, radius=2)
    assert "k_factor 0.4" in b["sheet"]["defaults"] and "radius" not in b["sheet"]["defaults"], b["sheet"]


def test_bend_by_a_line_keeps_the_side_asked(be, part):
    """Л.4, s80: a bend by a sketch line on the bottom face (z = 0) at x = 30 of a 100 × 60 × 2 plate, 90°: with
    keep_point on the long side the 70 mm part stays (box 74 wide), on the short side the 30 mm part stays (34
    wide); one Ctrl+Z takes the bend away; a line off the face's plane is refused."""
    sk = be.sketch_create(part, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 100, "h": 60}])["created"][0]
    be.part_sheet_metal(part, "body", sketch=sk, thickness=2, radius=2, k_factor=0.4)
    ln = be.sketch_create(part, "XY", [{"type": "line", "x1": 30, "y1": 0, "x2": 30, "y2": 60}],
                          parametric=False)["created"][0]
    top = _one(be, part, "face", [50, 30, 2])
    with pytest.raises(KompasMcpError, match="plane of face"):
        be.part_sheet_metal(part, "bend", sketch=ln, face=top, angle=90)
    floor = _one(be, part, "face", [50, 30, 0])
    v = _vol(be, part)
    b = be.part_sheet_metal(part, "bend", sketch=ln, face=floor, angle=90, keep_point=[80, 30, 0])
    assert b["sheet"]["box_mm"][0] == pytest.approx(74, abs=0.01)
    assert b["sheet"]["kept_side_of_line"] == "keep_point"
    be._undo_once(be._resolve(part)[0])
    assert _vol(be, part) == pytest.approx(v, abs=0.01)
    assert be.inspect_model(part, ["mass"])["mass"]["volume_mm3"] == pytest.approx(12000, abs=0.01)
    floor = _one(be, part, "face", [50, 30, 0])
    b = be.part_sheet_metal(part, "bend", sketch=ln, face=floor, angle=90, keep_point=[10, 30, 0])
    assert b["sheet"]["box_mm"][0] == pytest.approx(34, abs=0.01)


def _sheet(be, part):
    sk = be.sketch_create(part, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 100, "h": 60}])["created"][0]
    be.part_sheet_metal(part, "body", sketch=sk, thickness=2, radius=2, k_factor=0.4)
    return _one(be, part, "face", [50, 30, 2])


def test_cut_stamp_and_louver_on_the_sheet_face(be, part):
    """Л.5, s81: a Ø20 cut-out takes π·10²·2 exactly; one Ctrl+Z puts it back; a cut sketched on XY (a plane
    through the bottom face, not the face) is refused — KOMPAS would answer ok and cut nothing; a closed stamping
    5 mm high adds material and raises the box, an open one takes it; a louver adds."""
    top = _sheet(be, part)
    off = be.sketch_create(part, "XY", [{"type": "circle", "xc": 50, "yc": 30, "r": 10}], parametric=False)
    with pytest.raises(KompasMcpError, match="face of the sheet"):
        be.part_sheet_metal(part, "cut", sketch=off["created"][0])
    top = _one(be, part, "face", [50, 30, 2])
    hole = be.sketch_create(part, top, [{"type": "circle", "xc": 50, "yc": 30, "r": 10}], parametric=False)
    c = be.part_sheet_metal(part, "cut", sketch=hole["created"][0])
    assert c["receipt"]["volume_delta_mm3"] == pytest.approx(-math.pi * 200, abs=0.01)
    be._undo_once(be._resolve(part)[0])
    assert _vol(be, part) == pytest.approx(12000, abs=0.01)
    top = _one(be, part, "face", [10, 10, 2])
    r = be.sketch_create(part, top, [{"type": "rect", "x": 10, "y": 10, "w": 30, "h": 20}], parametric=False)
    s = be.part_sheet_metal(part, "stamp", sketch=r["created"][0], height=5)
    assert s["receipt"]["volume_delta_mm3"] > 0 and s["sheet"]["box_mm"][2] == pytest.approx(5, abs=0.01)
    assert s["sheet"]["height_mm"] == 5 and s["sheet"]["open"] is False
    top = _one(be, part, "face", [80, 10, 2])
    r = be.sketch_create(part, top, [{"type": "rect", "x": 60, "y": 5, "w": 30, "h": 15}], parametric=False)
    o = be.part_sheet_metal(part, "stamp", sketch=r["created"][0], height=5, open_=True)
    assert o["receipt"]["volume_delta_mm3"] < 0
    assert isinstance(o["sheet"]["fixed_face"], bool) and isinstance(o["sheet"]["wall_inside"], bool)
    top = _one(be, part, "face", [70, 45, 2])
    ln = be.sketch_create(part, top, [{"type": "line", "x1": 55, "y1": 45, "x2": 90, "y2": 45}], parametric=False)
    lv = be.part_sheet_metal(part, "louver", sketch=ln["created"][0], width=8, height=4)
    assert lv["receipt"]["volume_delta_mm3"] > 0


def test_closed_corner_between_two_flanges(be, part):
    """Л.5, s81: two 20 mm flanges at 90° on the edges y = 60 and x = 100 meet at a corner; the closed corner by
    the first flange's end face at the bend fills the gap (the volume grows)."""
    _sheet(be, part)
    be.part_sheet_metal(part, "bend", edges=[_one(be, part, "edge", [50, 60, 2])], length=20, angle=90)
    be.part_sheet_metal(part, "bend", edges=[_one(be, part, "edge", [100, 30, 2])], length=20, angle=90)
    end = _one(be, part, "face", [100, 62, 2])
    cc = be.part_sheet_metal(part, "corner", face=end, gap=0)
    assert cc["receipt"]["volume_delta_mm3"] > 0


def test_unfold_section_reads_a_copy(be, part, tmp_path):
    """Л.6, s82: KOMPAS's properties carry no unfold size, so inspect_model(sections=['unfold']) unfolds a COPY of
    the saved file: the blank of the 100 × 60 × 2 plate with a 20 mm flange is 100 × (60 + π/2·(r + K·t) + 20),
    its area one side of it; the user's file keeps its time, the model stays bent, no document is left open."""
    _sheet(be, part)
    be.part_sheet_metal(part, "bend", edges=[_one(be, part, "edge", [50, 60, 2])], length=20, angle=90)
    assert be.inspect_model(part, ["unfold"])["unfold"]["note"].startswith("the part is not saved")
    path = str(tmp_path / "sheet.m3d")
    h = be.doc_save(part, path)["document"]["doc"]
    part_doc = be._resolve(h)[0]
    t0 = os.stat(path).st_mtime_ns
    n0 = be.app().Documents.Count
    u = be.inspect_model(h, ["unfold", "bbox"])
    flat = 60 + math.pi / 2 * (2 + 0.4 * 2) + 20
    assert u["unfold"]["blank_mm"] == pytest.approx([100, flat], abs=0.01)
    assert u["unfold"]["blank_area_mm2"] == pytest.approx(100 * flat, abs=0.5)
    assert u["bbox_mm"]["size"][2] > 20                         # the model itself is still bent
    assert os.stat(path).st_mtime_ns == t0 and be.app().Documents.Count == n0
    assert "note" not in u["unfold"]
    part_doc.Close(0)


def test_flat_pattern_view_and_dxf(be, part, tmp_path):
    """Л.7, s84: a view of its own «Развертка» of a saved sheet part — 100 × (60 + π/2·(r + K·t) + 20) on the sheet
    at 1:1, bend lines on; refused while the model has no unfold parameters (KOMPAS would draw it bent); the
    drawing's DXF for cutting is written."""
    _sheet(be, part)
    be.part_sheet_metal(part, "bend", edges=[_one(be, part, "edge", [50, 60, 2])], length=20, angle=90)
    bare = str(tmp_path / "bare.m3d")
    h = be.doc_save(part, bare)["document"]["doc"]
    dh = be.doc_create("drawing")["document"]["doc"]
    try:
        with pytest.raises(KompasMcpError, match="unfold parameters"):
            be.drw_create_views(dh, bare, ["flat"], scale=1.0, x=60, y=150, alone=True)
        n_views = be._views(be._resolve(dh)[0]).Count
        with pytest.raises(KompasMcpError, match="unfold parameters"):    # perf 486a497: the front goes too
            be.drw_create_views(dh, bare, ["front", "flat"], scale=1.0, x=60, y=150, alone=True)
        assert be._views(be._resolve(dh)[0]).Count == n_views
        be.part_sheet_metal(h, "unfold", face=_one(be, h, "face", [50, 30, 0]))
        be.part_sheet_metal(h, "unfold", unfold=False)
        path = str(tmp_path / "sheet.m3d")
        h = be.doc_save(h, path)["document"]["doc"]
        r = be.drw_create_views(dh, path, ["flat"], scale=1.0, x=60, y=150, alone=True)
        v = r["views"][0]
        assert v["name"] == "Развертка"
        d = be._resolve(dh)[0]
        box = be._group_box(d, [v["number"]])
        flat = 60 + math.pi / 2 * (2 + 0.4 * 2) + 20
        assert sorted([box[2] - box[0], box[3] - box[1]]) == pytest.approx(sorted([100, flat]), abs=0.05)
        assert not [w for w in r.get("warnings", []) if "edge-on" in w]
        dh = be.doc_save(dh, str(tmp_path / "flat.cdw"))["document"]["doc"]
        dxf = tmp_path / "flat.dxf"
        be.export_one(dh, "dxf", str(dxf))
        text = dxf.read_text(encoding="cp1251", errors="replace")
        assert dxf.stat().st_size > 1000 and "LINE" in text
    finally:
        be._resolve(dh)[0].Close(0)
        be._resolve(h)[0].Close(0)


def test_a_ruled_shell_is_a_sheet_body_for_bends(be, part):
    """Lesson 30 pass (В10): kind=shell makes an «Обечайка» (SheetMetalRuledShells); a bend on its edge no longer
    answers «the part has no sheet body»."""
    sk = be.sketch_create(part, "XY", [{"type": "polyline", "closed": False,
                                        "points": [[0, 0], [0, 50], [100, 50], [100, 0]]}])["created"][0]
    r = be.part_sheet_metal(part, "shell", sketch=sk, thickness=1, radius=2, k_factor=0.4, depth=100)
    assert r["receipt"]["volume_delta_mm3"] > 10000, r
    from kompas_mcp.backends.com import cast
    assert be._sheet_bodies(cast(be._resolve(part)[0], "IKompasDocument3D").TopPart)
    edge = _one(be, part, "edge", [0, 0, 50])
    b = be.part_sheet_metal(part, "bend", edges=[edge], length=20, angle=90)
    assert b["receipt"]["volume_delta_mm3"] > 0, b


def test_an_open_stamping_takes_the_fixed_face_and_the_wall_side(be, part):
    """Lesson 30 pass (recipe 2): fixed_face (Side) and wall_inside (ThicknessDirection) are set and read back."""
    _sheet(be, part)
    top = _one(be, part, "face", [80, 10, 2])
    r = be.sketch_create(part, top, [{"type": "rect", "x": 60, "y": 5, "w": 30, "h": 15}], parametric=False)
    o = be.part_sheet_metal(part, "stamp", sketch=r["created"][0], height=5, open_=True, fixed_face=False,
                            wall_inside=True)
    assert o["sheet"]["fixed_face"] is False and o["sheet"]["wall_inside"] is True, o["sheet"]


def test_a_sheet_template_variable_says_it_is_not_linked_to_the_body(be, part):
    """Lesson 30 re-pass: variables_set(SM_Radius=3) answered ok and the sheet body kept its radius."""
    sk = be.sketch_create(part, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 100, "h": 60}])["created"][0]
    be.part_sheet_metal(part, "body", sketch=sk, thickness=2, radius=2, k_factor=0.4)
    r = be.variables_set(part, [{"name": "SM_Radius", "value": 3}])
    assert "not linked to the sheet body" in r.get("warning", ""), r


def test_a_sheet_body_with_its_bend_is_mirrored_whole(be, part):
    """R3 blocker 22 (lessons 20 В14 / Н13; s197): a mirror of the OPERATIONS left the bend out (+12 000 of a body of
    16 942,478 mm³); kind=mirror_body («Зеркально отразить тело») doubles the body with its bend."""
    sk = be.sketch_create(part, "XY", [{"type": "rect", "x": 10, "y": 0, "w": 100, "h": 60}])["created"][0]
    be.part_sheet_metal(part, "body", sketch=sk, thickness=2, radius=2, k_factor=0.4)
    be.part_sheet_metal(part, "bend", edges=[_one(be, part, "edge", [60, 60, 2])], length=20, angle=90)
    r = be.part_pattern(part, "mirror_body", [], plane="ZY")
    rc = r["receipt"]
    assert rc["metrics_after"]["volume_mm3"] == pytest.approx(2 * rc["metrics_before"]["volume_mm3"], abs=1e-3), rc
    with pytest.raises(KompasMcpError):
        be.part_pattern(part, "mirror_body", [r["created"][0]], plane="ZY")


def test_a_tail_bent_under_the_base_is_said(be, part):
    """Protocols 52, 56 (lesson 14 step 8.24; s203): the third bend of a tail (19°, reverse=true) went 1.4 mm under
    the base, ok and no word — its face is 10° off the Z axis, and the «went outside» check took only axis normals."""
    sk = be.sketch_create(part, "XY", [{"type": "rect", "x": -67, "y": 0, "w": 67, "h": 18}])["created"][0]
    be.part_sheet_metal(part, "body", sketch=sk, thickness=0.3)
    e1 = _one(be, part, "edge", [-67, 9, 0.3])
    b1 = be.part_sheet_metal(part, "bend", edges=[e1], place={"disposal": "centre", "width": 11, "offset": 5,
                                                                "offset_type": "in"}, length=0.5, angle=80, radius=0.5)
    e2 = be.select(part, {"kind": "edge", "created_by": b1["created"][0], "curve_type": "line", "length_mm": 11,
                          "extreme": "max_z"})["candidates"][0]["topo"]
    b2 = be.part_sheet_metal(part, "bend", edges=[e2], place={"disposal": "all"}, length=5, angle=90, radius=1,
                             reverse=True)
    e3 = be.select(part, {"kind": "edge", "created_by": b2["created"][0], "curve_type": "line", "length_mm": 11,
                          "extreme": "min_x"})["candidates"][0]["topo"]
    b3 = be.part_sheet_metal(part, "bend", edges=[e3], place={"disposal": "all"}, length=5, angle=19, radius=1,
                             reverse=True)
    assert any("went outside" in w and "reverse=true put it there" in w for w in b3.get("warnings", [])), b3


def test_a_detail_of_a_flat_pattern_leaves_the_model_unchanged(be, part, tmp_path):
    """s210 (protocols 52, 59, 62): a detail view of the flat pattern left the sheet model «changed» (KOMPAS unfolds
    it to draw the detail) — the next close asked «Сохранить изменения?» about a model nobody edited. The flag goes
    back; the model stays bent with its volume."""
    from kompas_mcp.backends.com_base import cast
    sk = be.sketch_create(part, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 60, "h": 40}])["created"][0]
    be.part_sheet_metal(part, "body", sketch=sk, thickness=1, radius=1, k_factor=0.4)
    be.part_sheet_metal(part, "bend", edges=[_one(be, part, "edge", [30, 40, 1])], length=20, angle=90)
    be.part_sheet_metal(part, "unfold", unfold=True, face=_one(be, part, "face", [30, 20, 0]))
    be.part_sheet_metal(part, "unfold", unfold=False)
    mp = str(tmp_path / "flat_detail.m3d")
    h = be.doc_save(part, mp)["document"]["doc"]
    v0 = _vol(be, h)
    dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    try:
        fl = be.drw_create_views(dh, mp, ["flat"], alone=True, main="top", x=150, y=150)["views"][0]["number"]
        be.drw_add_detail(dh, fl, [0, 0], 5, 2, x=330, y=230)
        assert not cast(be._resolve(h)[0], "IKompasDocument").Changed
        assert _vol(be, h) == pytest.approx(v0, abs=1e-6)
        assert not be.inspect_model(h, ["unfold"]).get("unfold", {}).get("unfolded", False)
    finally:
        be._resolve(dh)[0].Close(0)


def test_the_blank_of_a_sheet_leaves_a_cut_sketch_past_its_edge_out(be, part, tmp_path):
    """Protocol 63 (lesson 28, A46 / A48): a cut on the straightened sheet whose sketch runs 1 mm past the edges —
    blank_mm 77,4 × 41 for a body 76,398 × 40: the sketch's corners were counted; no warning."""
    sm = be.part_sheet_metal
    sk = be.sketch_create(part, "XY", [{"type": "polyline", "closed": False, "points": [[0, 0], [50, 0], [50, -30]]}],
                          parametric=False)["created"][0]
    sm(part, "body", sketch=sk, thickness=2, radius=2, k_factor=0.4, depth=40, reverse=True)
    zone = be.select(part, {"kind": "face", "surface_type": "cylinder", "radius_mm": 2, "expect_count": 1}
                     )["candidates"][0]["topo"]
    flat = be.select(part, {"kind": "face", "normal": [0, 1, 0], "expect_count": 1})["candidates"][0]["topo"]
    sm(part, "straighten", edges=[zone], face=flat)
    on = be.select(part, {"kind": "face", "normal": [0, 1, 0], "at": [20, 0, 20], "expect_count": 1}
                   )["candidates"][0]["topo"]
    pts = [(-1, -1), (10, -1), (10, 10), (-1, 10)]
    cut = be.sketch_create(part, on, [{"type": "line", "x1": a[0], "y1": 0, "z1": a[1], "x2": b[0], "y2": 0, "z2": b[1]}
                                      for a, b in zip(pts, pts[1:] + pts[:1], strict=True)],
                           model_points=True, parametric=False)["created"][0]
    sm(part, "cut", sketch=cut)
    h = be.doc_save(part, str(tmp_path / "blank_cut.m3d"))["document"]["doc"]
    u = be.inspect_model(h, ["unfold"])["unfold"]
    assert u["blank_mm"][1] == pytest.approx(40, abs=0.05), u            # not 41: the sketch is not the blank


def test_a_stamping_with_the_sheet_moved_says_where_the_bulge_stands(be, part):
    """Pass 71 (lesson 20 A44 / A65, s292): with fixed_face=false the outline stays and the rest of the sheet moves
    1.5 mm down - the answer said «bulge -Z», on the sheet it stands +Z."""
    sk = be.sketch_create(part, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 100, "h": 100}])["created"][0]
    be.part_sheet_metal(part, "body", sketch=sk, thickness=0.5, radius=1, k_factor=0.4)
    f = _one(be, part, "face", [50, 50, 0])
    s2 = be.sketch_create(part, f, [{"type": "circle", "xc": 50, "yc": 50, "zc": 0, "r": 20}], model_points=True)
    r = be.part_sheet_metal(part, "stamp", sketch=s2["created"][0], height=2, radii=[1, 1, 1], fixed_face=False)
    assert r["sheet"]["fixed_face"] is False and r["sheet"]["bulge"].startswith("+Z of the sheet"), r["sheet"]
