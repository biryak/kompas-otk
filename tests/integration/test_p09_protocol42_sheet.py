"""Plan 09, protocol 42 (second pass of lessons 1-3) and later passes, split from test_p09_protocol42 on 03.12.2026:
live tests of the gaps they proved in sheet metal parts - mirrors of bends, sheet bodies, unfold, bend slope, closed
corners, jogs, a flat pattern on a drawing."""
# ruff: noqa: F811  (the fixtures imported from p09_common are the tests' parameters)
import pytest
from p09_common import TUT, be, opened  # noqa: F401  (fixtures)


def test_mirror_of_a_bent_sheet_says_the_bend_was_not_copied(be, opened, tmp_path):
    """Protocol 47 (lesson 20): the mirror of a sheet body and its bend added only the flat sheet (+800 mm3, a whole
    copy is +1047.12) and was ok. A flat sheet mirrored alone is a whole copy: no word."""
    h = be.doc_create("part")["document"]["doc"]
    h = be.doc_save(h, str(tmp_path / "sh_p47.m3d"))["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 5, "w": 40, "h": 20}])["created"][0]
    body = be.part_sheet_metal(h, "body", sketch=sk, thickness=1, radius=1, k_factor=0.4)["created"][0]
    edge = be.select(h, {"kind": "edge", "at": [40, 15, 0], "expect_count": 1})["candidates"][0]["topo"]
    bend = be.part_sheet_metal(h, "bend", edges=[edge], length=10, angle=90)["created"][0]
    r = be.part_pattern(h, "mirror", [body, bend], plane="ZX")
    assert any("sheet-metal part" in w for w in r.get("warnings", [])), r.get("warnings")


def test_mirror_of_one_hole_on_a_sheet_is_not_a_missing_bend(be, opened, tmp_path):
    """Perf ce005f7: the sheet-metal mirror note is for a sheet BODY among the features — a hole mirrored alone has a
    gain (here a negative one) of its own and the answer says nothing."""
    h = be.doc_create("part")["document"]["doc"]
    h = be.doc_save(h, str(tmp_path / "sh2_p47.m3d"))["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 5, "w": 40, "h": 20}])["created"][0]
    be.part_sheet_metal(h, "body", sketch=sk, thickness=1, radius=1, k_factor=0.4)
    hole = be.sketch_create(h, "XY", [{"type": "circle", "xc": 10, "yc": 10, "r": 2}])["created"][0]
    cut = be.part_extrude(h, hole, op="cut", through=True, direction="both")["created"][0]
    r = be.part_pattern(h, "mirror", [cut], plane="ZX", geometric=True)
    assert not any("sheet-metal part" in w for w in r.get("warnings", [])), r.get("warnings")


def test_sheet_body_reverse_puts_the_sheet_on_the_other_side(be, opened, tmp_path):
    """Protocol 48 (lesson 20): part_sheet_metal(kind=body, reverse=true) on a closed contour changed nothing and said
    nothing (the sheet stayed on z 0..1); the sample's sheet is on the other side of the sketch plane."""
    zs = []
    for rev in (False, True):
        h = be.doc_create("part")["document"]["doc"]
        h = be.doc_save(h, str(tmp_path / f"rv{int(rev)}_p48.m3d"))["document"]["doc"]
        opened.append(h)
        sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 40, "h": 20}])["created"][0]
        be.part_sheet_metal(h, "body", sketch=sk, thickness=1, radius=1, k_factor=0.4, reverse=rev)
        bb = be.inspect_model(h, ["bbox"])["bbox_mm"]
        zs.append((round(bb["min"][2], 6), round(bb["max"][2], 6)))
    assert zs == [(0.0, 1.0), (-1.0, 0.0)], zs


def test_a_second_sheet_body_says_it_is_a_separate_solid(be, opened, tmp_path):
    """Protocol 48 (lesson 20): a second kind=body over the sheet is a solid of its own (the overlap counted twice) —
    taken for a plate, ok and no word. The first body gets no such word."""
    h = be.doc_create("part")["document"]["doc"]
    h = be.doc_save(h, str(tmp_path / "two_p48.m3d"))["document"]["doc"]
    opened.append(h)
    a = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 40, "h": 20}])["created"][0]
    r1 = be.part_sheet_metal(h, "body", sketch=a, thickness=1, radius=1, k_factor=0.4)
    assert not any("separate solid" in w for w in r1.get("warnings", []))
    b = be.sketch_create(h, "XY", [{"type": "rect", "x": 10, "y": 5, "w": 10, "h": 10}])["created"][0]
    r2 = be.part_sheet_metal(h, "body", sketch=b, thickness=1, radius=1, k_factor=0.4)
    assert any("separate solid" in w for w in r2.get("warnings", [])), r2.get("warnings")


def test_unfold_false_says_it_dropped_the_cut_made_after_the_unfold(be, opened, tmp_path):
    """Protocol 49 (lesson 23): «bend back» (unfold=false) removed every operation made after the unfold (the cut on
    the flat blank) and answered ok. The way that keeps them (straighten, cut, rebend) is named in the warning."""
    h = be.doc_create("part")["document"]["doc"]
    h = be.doc_save(h, str(tmp_path / "unf_p49.m3d"))["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 100, "h": 60}])["created"][0]
    be.part_sheet_metal(h, "body", sketch=sk, thickness=2, radius=2, k_factor=0.4)
    edge = be.select(h, {"kind": "edge", "at": [50, 60, 2], "expect_count": 1})["candidates"][0]["topo"]
    be.part_sheet_metal(h, "bend", edges=[edge], length=20, angle=90)
    floor = be.select(h, {"kind": "face", "at": [50, 30, 0], "expect_count": 1})["candidates"][0]["topo"]
    be.part_sheet_metal(h, "unfold", face=floor)
    top = be.select(h, {"kind": "face", "at": [50, 30, 2], "expect_count": 1})["candidates"][0]["topo"]
    cs = be.sketch_create(h, top, [{"type": "circle", "xc": 50, "yc": 30, "r": 5}])["created"][0]
    be.part_sheet_metal(h, "cut", sketch=cs)
    back = be.part_sheet_metal(h, "unfold", unfold=False)
    # the cut and its sketch, not «Развертка»; they are not deleted — they live in the unfolded state (spike 01.12)
    assert any("2 operation(s) made on the unfolded part" in w for w in back.get("warnings", [])), back.get("warnings")
    # protocol 52 (lessons 14, ЮЗГУ): with nothing made after the unfold the «Развертка» node itself was counted —
    # «1 operation(s) … gone» with nothing lost
    h2 = be.doc_create("part")["document"]["doc"]
    opened.append(h2)
    sk2 = be.sketch_create(h2, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 100, "h": 60}])["created"][0]
    be.part_sheet_metal(h2, "body", sketch=sk2, thickness=2, radius=2, k_factor=0.4)
    floor2 = be.select(h2, {"kind": "face", "at": [50, 30, 0], "expect_count": 1})["candidates"][0]["topo"]
    be.part_sheet_metal(h2, "unfold", face=floor2)
    back = be.part_sheet_metal(h2, "unfold", unfold=False)
    assert not any("unfolded part" in w for w in back.get("warnings", [])), back.get("warnings")


def test_bend_slope_names_the_end_of_the_edge_it_lands_at(be, opened, tmp_path):
    """Protocols 49, 50: slope_left / slope_right follow the edge's direction, not the view; the same words on the
    opposite end put the slope at the wrong end and nothing said so. The answer names the end (spike: left = the end of
    the edge); here the flange is as low at that end as the sloped side is."""
    h = be.doc_create("part")["document"]["doc"]
    h = be.doc_save(h, str(tmp_path / "slope_p52.m3d"))["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 100, "h": 60}])["created"][0]
    be.part_sheet_metal(h, "body", sketch=sk, thickness=2, radius=2, k_factor=0.4)
    e = be.select(h, {"kind": "edge", "at": [50, 60, 2], "expect_count": 1})["candidates"][0]
    r = be.part_sheet_metal(h, "bend", edges=[e["topo"]], length=20, angle=90, place={"slope_left": 45})
    at = r["sheet"]["slope_at_mm"]
    assert at == {"slope_left": e["end"]}, (at, e["end"])
    zs = [v["point"][2] for v in be.select(h, {"kind": "vertex", "extreme": "min_x"})["candidates"]]
    assert max(zs) < 10, zs                 # the flange at the named end (x = 0) is only the bend zone's height


KORPUS = TUT / "Азбука_КОМПАС-3D" / "7.Корпус" / "Корпус_результат.m3d"


def _korpus_to_corners(be, h):
    """Lesson 7 up to the closed corners: a 376 x 276 plate 1 mm (r 5, K 0.4), walls 76 mm on the four edges (r 10),
    flanges 33 mm inward. Returns the topo of the four quarter-ring end faces."""
    import math

    def edges(at):
        return [c["topo"] for c in be.select(h, {"kind": "edge", "at": at})["candidates"]]
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 376, "h": 276}])["created"][0]
    be.part_sheet_metal(h, "body", sketch=sk, thickness=1, radius=5, k_factor=0.4)
    be.part_sheet_metal(h, "bend", edges=edges([188, 0, 1]), length=76, angle=90, radius=10)
    be.part_sheet_metal(h, "bend", edges=edges([188, 276, 1]) + edges([0, 138, 1]) + edges([376, 138, 1]),
                        length=76, angle=90, radius=10)
    for at in ([188, -10, 87], [188, 286, 87], [-10, 138, 87], [386, 138, 87]):     # the walls' inner top edges
        be.part_sheet_metal(h, "bend", edges=edges(at), length=33, angle=90, radius=10)
    out = []
    for cx, cy in ((376, 0), (0, 0), (0, 276), (376, 276)):
        ring = [f for f in be.select(h, {"kind": "face", "surface_type": "plane"})["candidates"]
                if abs(f["area_mm2"] - math.pi / 4 * (11 ** 2 - 10 ** 2)) < 0.1 and f["point"][2] < 50
                and abs(f["point"][0] - cx) < 15 and abs(f["point"][1] - cy) < 15]
        # protocol 52 (7.18): the ring's `point` was the middle of its parameters, off the ring — select(at=point)
        # found 0 faces; now it is a point ON the ring, and at= finds that one face
        again = be.select(h, {"kind": "face", "at": ring[0]["point"], "surface_type": "plane", "expect_count": 1})
        assert again["candidates"][0]["area_mm2"] == pytest.approx(ring[0]["area_mm2"]), again
        out.append(again["candidates"][0]["topo"])
    return out


@pytest.mark.skipif(not KORPUS.is_file(), reason="ASCON sample not installed")
def test_one_closed_corner_operation_for_all_four_corners_matches_the_sample_tree(be, opened, tmp_path):
    """Protocol/R3 blocker 46 (s171): part_sheet_metal(kind=corner, face=[four rings]) is ONE operation
    (ISheetMetalClosedCorner.AddCornerObject x4): the tree has the sample's rows (10 for ASCON's «Корпус», 13 with four
    separate operations), and the volume, the box and the blank equal the sample's."""
    import shutil
    sample = tmp_path / "sample.m3d"
    shutil.copyfile(KORPUS, sample)   # kompas-closed: a copy of ASCON's sample in tmp_path
    sh = be.doc_open(str(sample), read_only=True)["document"]["doc"]
    opened.append(sh)
    want = be.inspect_model(sh, ["mass", "bbox", "unfold", "tree"])
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    rings = _korpus_to_corners(be, h)
    with pytest.raises(Exception, match="each once"):
        be.part_sheet_metal(h, "corner", face=[rings[0], rings[0]], gap=1)
    with pytest.raises(Exception, match="ONE face"):
        be.part_sheet_metal(h, "bend", face=rings, edges=[], length=1, angle=90)
    c = be.part_sheet_metal(h, "corner", face=rings, gap=1, closure="joint", cornering="border", extend=True)
    assert c["sheet"]["corners"] == 4 and c["sheet"]["gap_mm"] == 1 and c["sheet"]["extend"] is True, c["sheet"]
    path = str(tmp_path / "korpus_one.m3d")
    h = be.doc_save(h, path)["document"]["doc"]
    opened.append(h)
    got = be.inspect_model(h, ["mass", "bbox", "unfold", "tree"])
    assert got["tree_total"] == want["tree_total"], (got["tree_total"], want["tree_total"])
    assert got["mass"]["volume_mm3"] == pytest.approx(want["mass"]["volume_mm3"], abs=0.05)
    assert got["bbox_mm"]["size"] == pytest.approx(want["bbox_mm"]["size"], abs=0.01)
    assert got["unfold"]["blank_mm"] == pytest.approx(want["unfold"]["blank_mm"], abs=0.01)


# ---- R3 blocker 23 (lessons 8 / 14 «Планка», step 46: edit a jog; spike s172) ----------------------------------


def _jogged_plate(be, opened, **jog):
    """A 100 x 60 x 2 sheet with a jog on the line x = 50 (3 mm inside, the right half stays by default)."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 100, "h": 60}])["created"][0]
    be.part_sheet_metal(h, "body", sketch=sk, thickness=2, radius=2, k_factor=0.4)
    line = be.sketch_create(h, be.select(h, {"kind": "face", "at": [50, 30, 2], "expect_count": 1}
                                         )["candidates"][0]["topo"],
                            [{"type": "line", "x1": 50, "y1": 0, "z1": 2, "x2": 50, "y2": 60, "z2": 2}],
                            parametric=False, model_points=True)["created"][0]
    top = be.select(h, {"kind": "face", "at": [50, 30, 2], "expect_count": 1})["candidates"][0]["topo"]
    args = {"angle": 90, "radius": 1, "length": 3, "measure": "inside", "keep_point": [75, 30, 2], **jog}
    r = be.part_sheet_metal(h, "jog", sketch=line, face=top, **args)
    return h, r["created"][0]


def _shape(be, h):
    m = be.inspect_model(h, ["mass", "bbox"])
    return (round(m["mass"]["volume_mm3"], 3), [round(c, 3) for c in m["mass"]["center_mm"]],
            [round(c, 3) for c in m["bbox_mm"]["size"]])


def test_protocol42_a_jog_is_edited_in_place_like_a_new_one_made_with_the_same_values(be, opened):
    """Protocol/R3 blocker 23 (s172): feature_edit(params) opens the jog (ModelObjectType 533 was «kind: null»):
    distance, measure, add_material, angle, radius, k_factor, reverse, keep_point are written and read back, and the
    result (volume, centre of mass, box) equals a jog made from scratch with those values."""
    h, jog = _jogged_plate(be, opened)
    df = be.variables_list(h, jog)["definition"]
    assert df["kind"] == "sheet_metal_jog" and "keep_point" in df["editable"], df
    assert df["params"]["distance"] == 3 and df["params"]["measure"] == "inside"
    assert df["params"]["add_material"] is False
    assert df["params"]["reverse"] is False and df["params"]["angle"] == 90
    for edit, fresh in (
            ({"distance": 5.0, "measure": "outside", "add_material": True, "angle": 60.0, "radius": 2.0},
             {"length": 5.0, "measure": "outside", "add_material": True, "angle": 60, "radius": 2}),
            ({"reverse": True}, {"length": 5.0, "measure": "outside", "add_material": True, "angle": 60, "radius": 2,
                                 "reverse": True}),
            ({"reverse": False, "keep_point": [25, 30, 2]},
             {"length": 5.0, "measure": "outside", "add_material": True, "angle": 60, "radius": 2,
              "keep_point": [25, 30, 2]})):
        r = be.feature_set(h, jog, edit)
        for k, v in edit.items():
            if k != "keep_point":
                assert r["after"][k] == pytest.approx(v) if not isinstance(v, str) else r["after"][k] == v, (k, r)
        h2, _ = _jogged_plate(be, opened, **fresh)
        assert _shape(be, h) == _shape(be, h2), (edit, _shape(be, h), _shape(be, h2))
    with pytest.raises(Exception, match="on the jog line"):
        be.feature_set(h, jog, {"keep_point": [50, 30, 2]})
    with pytest.raises(Exception, match="measure"):
        be.feature_set(h, jog, {"measure": "middle"})
    with pytest.raises(Exception, match="cannot change"):
        be.feature_set(h, jog, {"colour": 1})


@pytest.mark.parametrize(("main", "strip"), [("front", False), ("top", True)])
def test_a_flat_pattern_seen_edge_on_is_named(be, opened, tmp_path, main, strip):
    """Protocol 52 (ЮЗГУ, probe Y53): drw_create_views(views=[flat], alone=true) of a blank seen edge-on drew a strip
    and answered ok — the «развернуто» sign above the strip made the view 17.8 mm tall, so the thin-strip check never
    fired. The view's geometry is measured with its designation hidden for the reading."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 100, "h": 60}])["created"][0]
    be.part_sheet_metal(h, "body", sketch=sk, thickness=2, radius=2, k_factor=0.4)
    edge = be.select(h, {"kind": "edge", "at": [50, 60, 2], "expect_count": 1})["candidates"][0]["topo"]
    be.part_sheet_metal(h, "bend", edges=[edge], length=20, angle=90)
    floor = be.select(h, {"kind": "face", "at": [50, 30, 0], "expect_count": 1})["candidates"][0]["topo"]
    be.part_sheet_metal(h, "unfold", face=floor)
    be.part_sheet_metal(h, "unfold", unfold=False)
    path = str(tmp_path / f"flat_{main}_p52.m3d")
    h = be.doc_save(h, path)["document"]["doc"]
    opened.append(h)
    dh = be.doc_create("drawing")["document"]["doc"]
    opened.append(dh)
    r = be.drw_create_views(dh, path, ["flat"], alone=True, scale=0.5, main=main)
    said = any("thin strip" in w for w in r.get("warnings", []))
    assert said == strip, r.get("warnings")
