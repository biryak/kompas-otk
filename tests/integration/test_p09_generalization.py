"""Blind generalization test 30.11.2026 (docs/research/09-designer-quality/generalization-test.md): seven ordinary
tasks outside the lessons were all done, but five normal inputs were refused or answered wrongly — next to the paths
the lessons had tested. Live tests of those five."""
# ruff: noqa: F811  (the fixtures imported from p09_common are the tests' parameters)
import pytest
from p09_common import be, opened  # noqa: F401  (fixtures)


def _box(be, opened):
    """100×60×30 on XY, from z = 0 up."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": -50, "y": -30, "w": 100, "h": 60}])
    be.part_extrude(h, sk["created"][0], depth=30)
    return h


def _sides(be, h):
    return [be.select(h, {"kind": "face", "normal": n, "expect_count": 1})["candidates"][0]["topo"]
            for n in ([1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, -1, 0])]


@pytest.mark.parametrize("base", ["XY", "aux_top", "bottom_face"])
@pytest.mark.parametrize("outward", [False, True])
def test_a_draft_from_a_plane_goes_the_way_asked(be, opened, base, outward):
    """Т4: a draft about the XY plane under a box could not be made inward at all — by default KOMPAS added material
    and the call failed with a hint to a 'reverse' the tool does not take; outward=true removed material and failed as
    well. Inward must remove and outward add, whichever side of the body the neutral plane's normal looks to."""
    h = _box(be, opened)
    if base == "aux_top":
        b = be.aux_plane(h, base="XY", offset=30)["created"][0]
    elif base == "bottom_face":
        b = be.select(h, {"kind": "face", "normal": [0, 0, -1], "expect_count": 1})["candidates"][0]["topo"]
    else:
        b = "XY"
    dv = be.part_thread_rib_draft(h, "draft", faces=_sides(be, h), base=b, angle=2, outward=outward)["receipt"][
        "volume_delta_mm3"]
    assert (dv > 0) == outward and 4900 < abs(dv) < 5100, dv


@pytest.mark.parametrize("outward", [False, True])
def test_a_draft_of_a_boss_beyond_the_neutral_plane_goes_the_way_asked(be, opened, outward):
    """Replay of lesson 11 (the leg of «Корпус», red since 134ae5f): the side to flip the draft to was taken from the
    centre of the WHOLE body. A leg under the plate, drafted about the plane the plate stands on, lies on the other
    side of that plane: inward added material (and was refused), outward removed it (and was refused) — no value
    gave an inward draft. The side is the drafted faces' own."""
    import math
    h = _box(be, opened)
    sk = be.sketch_create(h, "XY", [{"type": "circle", "xc": 30, "yc": 0, "r": 10}])["created"][0]
    be.part_extrude(h, sk, depth=20, direction="reverse")              # the leg: z from 0 down to -20
    leg = be.select(h, {"kind": "face", "surface_type": "cylinder", "radius_mm": 10, "expect_count": 1})[
        "candidates"][0]["topo"]
    dv = be.part_thread_rib_draft(h, "draft", faces=[leg], base="XY", angle=10, outward=outward)["receipt"][
        "volume_delta_mm3"]
    r1 = 10 + (20 if outward else -20) * math.tan(math.radians(10))    # the radius at the free end of the leg
    want = math.pi * 20 / 3 * (100 + 10 * r1 + r1 * r1) - math.pi * 100 * 20
    assert (dv > 0) == outward and abs(dv - want) < 1.0, (dv, want)


@pytest.mark.parametrize("case", ["sharp_wedge", "plates_through_the_hub"])
def test_a_draft_is_not_refused_for_what_the_drafted_faces_do_themselves(be, opened, case):
    """Replay of lesson 05 (03.12.2026): a draft that leaves the body without material beyond the reach of the
    drafted faces is refused (KOMPAS answered Valid for a hub with two lofted blades and left one blade; the
    refusal itself is held by that replay and by tests/unit/test_draft_reach.py). Two sound drafts next to that
    rule stay: a face whose sharp neighbour slides the corner 1.7 times further than the face moves (a 20° wedge
    about a plane 50 mm away), and a hub with plates through it, whose far ends the draft does not touch."""
    import math
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    if case == "sharp_wedge":
        sk = be.sketch_create(h, "XY", [{"type": "polyline", "closed": True,
                                         "points": [[0, 0], [100, 0], [100, 36.397]]}])["created"][0]
        be.part_extrude(h, sk, depth=30)
        base = be.aux_plane(h, base="XY", offset=-50)["created"][0]
        faces = [be.select(h, {"kind": "face", "normal": [0, -1, 0], "expect_count": 1})["candidates"][0]["topo"]]
        reach = 80 * math.tan(math.radians(10))
    else:
        sk = be.sketch_create(h, "XY", [{"type": "circle", "xc": 0, "yc": 0, "r": 100}])["created"][0]
        be.part_extrude(h, sk, direction="both", depth=220, depth2=20)
        for z, y0 in ((90, 0), (150, -250)):
            pl = be.aux_plane(h, base="XY", offset=z)["created"][0]
            s2 = be.sketch_create(h, pl, [{"type": "rect", "x": -249, "y": y0, "w": 498, "h": 250}])["created"][0]
            be.part_extrude(h, s2, depth=20)
        base = "XY"
        faces = [c["topo"] for c in be.select(h, {"kind": "face", "surface_type": "cylinder", "radius_mm": 100})[
            "candidates"]]
        reach = 220 * math.tan(math.radians(10))
    b0 = be.inspect_model(h, ["bbox"])["bbox_mm"]
    dv = be.part_thread_rib_draft(h, "draft", faces=faces, base=base, angle=10)["receipt"]["volume_delta_mm3"]
    b1 = be.inspect_model(h, ["bbox"])["bbox_mm"]
    moved = max([b1["min"][k] - b0["min"][k] for k in range(3)] + [b0["max"][k] - b1["max"][k] for k in range(3)])
    if case == "sharp_wedge":
        assert dv < -28000 and moved > 1.5 * reach, (dv, moved, reach)      # the corner went further than the face
    else:
        assert dv < -2000000 and moved < 1e-6, (dv, moved)                  # the plates' far ends stayed


def test_a_through_cut_the_wrong_way_names_the_side_of_the_body(be, opened):
    """Т1: part_extrude(op=cut, through=true) from a sketch on XY under the body came back as KOMPAS error 28 with no
    hint; with a depth the hint named the other direction. A cut's 'normal' goes against the sketch normal."""
    h = _box(be, opened)
    sk = be.sketch_create(h, "XY", [{"type": "circle", "xc": 0, "yc": 0, "r": 5}])["created"][0]
    with pytest.raises(Exception) as ei:
        be.part_extrude(h, sk, op="cut", through=True)
    assert "direction='reverse'" in getattr(ei.value, "hint", ""), (str(ei.value), getattr(ei.value, "hint", ""))
    sk = be.sketch_create(h, "XY", [{"type": "circle", "xc": 0, "yc": 0, "r": 5}])["created"][0]
    r = be.part_extrude(h, sk, op="cut", through=True, direction="reverse")       # the side the hint named works
    assert r["receipt"]["volume_delta_mm3"] < -2000, r["receipt"]


@pytest.mark.parametrize(("base", "offset", "reverse", "at"), [
    ("ZY", 25, False, [-25.0, 0.0, 0.0]), ("ZY", -25, False, [25.0, 0.0, 0.0]), ("ZY", 25, True, [25.0, 0.0, 0.0]),
    ("XY", 25, False, [0.0, 0.0, 25.0]), ("ZX", 25, False, [0.0, 25.0, 0.0])])
def test_an_offset_plane_lies_where_its_description_says(be, opened, base, offset, reverse, at):
    """Т4: aux_plane(offset=25, base=ZY) put the plane at x = −25 and «reverse: the other side» did not say of what.
    The offset goes along the base normal — XY +Z, ZX +Y, ZY −X — as the description now says."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    pl = be.aux_plane(h, base=base, offset=offset, reverse=reverse)["plane"]
    assert pl["nearest_to_origin_mm"] == at and not any(k.startswith("_") for k in pl), pl


def test_holes_placed_by_expressions_get_their_diameters_and_follow_the_plate(be, opened):
    """Т7: a plate L×W with four holes placed by dimensions (10 from the origin, L−20 and W−20 apart, centres aligned):
    auto_dimensions sized one hole of four and anchored it, the sketch stayed under-defined and variables_set(L, W)
    answered «the change breaks ['Контур пластины']». Every hole is sized; the plate and the holes follow L and W."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    be.variables_set(h, [{"name": "L", "value": 120}, {"name": "W", "value": 80}])
    sk = be.sketch_create(h, "XY", [
        {"type": "rect", "id": "p", "x": 0, "y": 0, "w": 120, "h": 80},
        *({"type": "circle", "id": f"h{i}", "xc": x, "yc": y, "r": 5}
          for i, (x, y) in enumerate(((10, 10), (110, 10), (110, 70), (10, 70)), 1))],
        constraints=[{"type": "coincident", "a": "p.0:start", "b": "origin"},
                     *({"type": t, "a": f"{a}:center", "b": f"{b}:center"} for t, a, b in (
                         ("h_align", "h1", "h2"), ("v_align", "h1", "h4"), ("h_align", "h4", "h3"),
                         ("v_align", "h2", "h3")))],
        dimensions=[{"type": "length", "of": "p.0", "expr": "L"}, {"type": "length", "of": "p.1", "expr": "W"},
                    {"type": "horizontal", "a": "origin", "b": "h1:center", "value": 10},
                    {"type": "vertical", "a": "origin", "b": "h1:center", "value": 10},
                    {"type": "horizontal", "a": "h1:center", "b": "h2:center", "expr": "L-20"},
                    {"type": "vertical", "a": "h1:center", "b": "h4:center", "expr": "W-20"}],
        name="Контур пластины", parametric=True, auto_dimensions=True)     # the tool's defaults
    info = sk["sketch"]
    assert len([v for v in info.get("auto_dimension_vars", []) if v.startswith("D")]) == 4, info
    be.part_extrude(h, sk["created"][0], depth=8)
    be.variables_set(h, [{"name": "L", "value": 150}, {"name": "W", "value": 100}])
    box = be.inspect_model(h, ["bbox"])["bbox_mm"]
    assert [round(x, 3) for x in box["size"]] == [150.0, 100.0, 8.0], box
    assert be.select(h, {"kind": "face", "surface_type": "cylinder", "radius_mm": 5, "at": [145, 90, 4],
                         "expect_count": 1})["count"] == 1                           # h3 moved to (140, 90)


def test_the_circle_of_centres_on_a_projection_view(be, opened, tmp_path):
    """Т5: with main='left' the holes of a disc are circles on the PROJECTION view, and drw_add_dimension(centres)
    answered «found 0 of 6 hole circles in the view» — the view just made current was searched before its Update
    (Scale read 0, FindObject looked 67–137 mm off). On the main view (main='front') it always worked."""
    import math
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "circle", "xc": 0, "yc": 0, "r": 60}])["created"][0]
    be.part_extrude(h, sk, depth=12)
    top = be.select(h, {"kind": "face", "normal": [0, 0, 1], "expect_count": 1})["candidates"][0]["topo"]
    holes = [{"type": "circle", "xc": 40 * math.cos(math.radians(60 * k)), "yc": 40 * math.sin(math.radians(60 * k)),
              "r": 4} for k in range(6)]
    be.part_extrude(h, be.sketch_create(h, top, holes)["created"][0], op="cut", through=True)
    path = str(tmp_path / "disc6_gen.m3d")
    h = be.doc_save(h, path)["document"]["doc"]
    opened.append(h)
    cyl = [c["topo"] for c in be.select(h, {"kind": "face", "surface_type": "cylinder", "radius_mm": 4,
                                            "expect_count": 6})["candidates"]]
    dh = be.doc_create("drawing")["document"]["doc"]
    opened.append(dh)
    views = be.drw_create_views(dh, path, ["front", "left"], scale=1, main="left")["views"]
    r = be.drw_add_dimension(dh, views[1]["number"], [{"kind": "diameter", "centres": cyl}])
    assert r["dimensions"][0]["value"] == 80.0 and r["dimensions"][0]["centres"] == 6, r


@pytest.mark.parametrize(("depth", "until2", "depth2", "height"), [
    (6, False, None, 44), (-6, False, None, 56), (6, True, 4, 60), (0, True, None, 70)])
def test_up_to_an_object_with_an_offset_and_on_both_sides(be, opened, depth, until2, depth2, height):
    """Protocol 52 (lesson 1 «Вилка», step 35: «до объекта — внешняя грань проушины, смещение 6», both ways): the
    offset and a second side's object could not be given. s174: with until the side's depth IS the offset (+ short
    of the object, − past it); direction='both' takes until2 for the second side (depth2 its offset)."""
    import math
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    up = be.aux_plane(h, base="XY", offset=50)["created"][0]
    down = be.aux_plane(h, base="XY", offset=-20)["created"][0]
    sk = be.sketch_create(h, "XY", [{"type": "circle", "xc": 0, "yc": 0, "r": 5}])["created"][0]
    kw = {"direction": "both", "until2": down, "depth2": depth2} if until2 else {}
    r = be.part_extrude(h, sk, depth=depth, until=up, **kw)
    assert r["receipt"]["volume_delta_mm3"] == pytest.approx(math.pi * 25 * height, rel=1e-6), r["receipt"]
    got = be.variables_list(h, r["created"][0])["definition"]
    assert got["params"]["until"] and got["params"]["depth"] == depth, got
    if until2:
        assert got["params"]["until2"], got


def test_until2_and_a_negative_depth_are_refused_where_they_mean_nothing(be, opened):
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    up = be.aux_plane(h, base="XY", offset=50)["created"][0]
    sk = be.sketch_create(h, "XY", [{"type": "circle", "xc": 0, "yc": 0, "r": 5}])["created"][0]
    with pytest.raises(Exception, match="until2 is the second side"):
        be.part_extrude(h, sk, depth=1, until=up, until2=up)
    with pytest.raises(Exception, match="offset past the until"):
        be.part_extrude(h, sk, depth=-5)


def test_editing_the_offset_keeps_the_up_to_object(be, opened):
    """Protocol 52 (s174): feature_edit of an «up to an object» extrusion wrote its side as a plain depth with no
    object — the offset 6 became a 6 mm boss, ok and no word. The object stays; the depth is its offset."""
    import math
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    up = be.aux_plane(h, base="XY", offset=50)["created"][0]
    sk = be.sketch_create(h, "XY", [{"type": "circle", "xc": 0, "yc": 0, "r": 5}])["created"][0]
    ex = be.part_extrude(h, sk, depth=6, until=up)["created"][0]
    r = be.feature_set(h, ex, {"depth": -4})
    assert r["after"]["until"] and r["after"]["depth"] == -4, r
    assert be.inspect_model(h, ["mass"])["mass"]["volume_mm3"] == pytest.approx(math.pi * 25 * 54, rel=1e-6)


def _wedge(be, opened):
    """A wedge: the triangle (0,0)–(20,0)–(0,20) in x / z, 30 along y."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "ZX", [{"type": "polyline", "closed": True,
                                     "points": [[0, 0, 0], [20, 0, 0], [0, 0, 20]]}], model_points=True)
    be.part_extrude(h, sk["created"][0], depth=30)
    return h, be.inspect_model(h, ["bbox"])["bbox_mm"]


def test_a_face_is_extruded_and_along_an_edge(be, opened):
    """Protocol 52 (lesson 1 «Вилка», steps 19, 34; s177): ASCON's sample extrudes a FACE of the body and goes
    along an EDGE («направляющий объект»); the server took only a sketch along its normal. A wedge 20 × 20 × 30: its
    bottom face 20 × 30 extruded 10 straight down adds 6 000 mm³, along the 45° edge 10 · sin 45° · 600."""
    import math
    for along in (False, True):
        h, box = _wedge(be, opened)
        assert box["size"] == pytest.approx([20, 30, 20]), box
        bottom = be.select(h, {"kind": "face", "normal": [0, 0, -1], "expect_count": 1})["candidates"][0]["topo"]
        kw = {"along": be.select(h, {"kind": "edge", "at": [10, box["min"][1], 10], "expect_count": 1}
                                 )["candidates"][0]["topo"]} if along else {}
        r = be.part_extrude(h, bottom, depth=10, **kw)
        want = 600 * 10 * (math.sin(math.radians(45)) if along else 1)
        assert r["receipt"]["volume_delta_mm3"] == pytest.approx(want, abs=1e-3), r["receipt"]
        if along:
            got = be.variables_list(h, r["created"][0])["definition"]["params"]
            assert got["along"] and got["sketch"] == "a face of the body", got


def test_only_the_regions_asked_are_extruded(be, opened):
    """Protocol 52 (lesson 1 «Вилка», steps 17, 31, 45, 46; s177c): «контуры и области эскиза как сечение» — a sketch
    of two concentric circles and one apart was always extruded whole. regions=[points] takes only the regions that
    hold them: the inner disc alone, then the ring and the small circle."""
    import math
    for pts, area in (([[0, 0, 0]], 100 * math.pi), ([[15, 0, 0], [50, 0, 0]], 300 * math.pi + 25 * math.pi)):
        h = be.doc_create("part")["document"]["doc"]
        opened.append(h)
        sk = be.sketch_create(h, "XY", [{"type": "circle", "xc": 0, "yc": 0, "r": 10},
                                        {"type": "circle", "xc": 0, "yc": 0, "r": 20},
                                        {"type": "circle", "xc": 50, "yc": 0, "r": 5}])["created"][0]
        r = be.part_extrude(h, sk, depth=10, regions=pts)
        assert r["receipt"]["volume_delta_mm3"] == pytest.approx(area * 10, rel=1e-6), r["receipt"]
    with pytest.raises(Exception, match="lies in 0 regions"):
        be.part_extrude(h, be.sketch_create(h, "XY", [{"type": "circle", "xc": 0, "yc": 0, "r": 5}])["created"][0],
                        depth=5, regions=[[30, 0, 0]])


def test_a_revolve_runs_up_to_a_plane(be, opened):
    """Protocol 53 (lesson 2 «Вкладыш» К12: «вырезать вращением до объекта»; s189): part_revolve had no until — the
    old note said KOMPAS refuses it through API7. RotatedType «surface» + AngleObject builds it: a ring section swept
    up to a plane through the axis at 60° from ZX sweeps 150°, and inspect_model(obj) names the object, not angle
    360."""
    import math
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    pl = be.aux_plane(h, kind="angle", base="ZX", line="X", angle=60)["created"][0]
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 10, "w": 20, "h": 10}])["created"][0]
    r = be.part_revolve(h, sk, axis="X", until=pl)
    assert r["receipt"]["volume_delta_mm3"] == pytest.approx(math.pi * 300 * 20 * 150 / 360, rel=1e-6), r["receipt"]
    got = be.variables_list(h, r["created"][0])["definition"]["params"]
    assert got.get("until") and "angle" not in got, got


def test_a_hole_on_a_cylinder_says_how_to_tie_its_angle(be, opened):
    """Protocol 53 (lesson 2, К26–К29: «v42/2 has nowhere to be tied»): the hole on a cylinder IS placed by its own
    variables «Смещение (U, %)» / «(V, %)»; the answer now says what 1 % is (3.6° round a whole cylinder, 0.6 mm along a
    60 mm one) and tying U to an angle by expr turns the hole round."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    be.part_extrude(h, be.sketch_create(h, "XY", [{"type": "circle", "xc": 0, "yc": 0, "r": 20}])["created"][0],
                    depth=60)
    cyl = be.select(h, {"kind": "face", "surface_type": "cylinder", "expect_count": 1})["candidates"][0]["topo"]
    r = be.part_hole(h, cyl, at=[20, 0, 30], diameter=6, depth=10)
    pl = r["placement"]
    assert pl["u_percent_deg"] == pytest.approx(3.6) and pl["v_percent_mm"] == pytest.approx(0.6), pl
    u = next(v["name"] for v in be.variables_list(h, r["created"][0])["variables"] if "(U" in v["parameter"])
    be.variables_set(h, [{"name": "ang", "value": 90}])
    be.variables_set(h, [{"name": u, "obj": r["created"][0], "expr": "ang / 3.6"}])
    c = be.inspect_model(h, ["mass"])["mass"]["center_mm"]
    assert abs(c[0]) < 1e-3, c          # the hole turned 90° round Z: off the X axis now


def test_hole_defaults_and_the_exact_minor_diameter(be, opened):
    """Protocol 53 (lesson 1: V15 — a countersink «the rest as it is» was refused for want of an angle; V65 — M20
    drilled 17.294 from the table where KOMPAS builds 17.2936706): the countersink takes KOMPAS's default angle and
    names it; a metric thread's hole is the exact ISO minor diameter."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    be.part_extrude(h, be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 80, "h": 40}])["created"][0],
                    depth=30)
    top = be.select(h, {"kind": "face", "normal": [0, 0, 1], "expect_count": 1})["candidates"][0]["topo"]
    r = be.part_hole(h, top, at=[20, 20], diameter=8, depth=10, form="countersink", countersink={"diameter": 12})
    assert "countersink angle" in r["defaults"], r
    top = be.select(h, {"kind": "face", "normal": [0, 0, 1], "expect_count": 1})["candidates"][0]["topo"]
    r = be.part_hole(h, top, at=[60, 20], thread="M20", depth=20)
    dia = next(v["value"] for v in be.variables_list(h, r["created"][0])["variables"] if "Диаметр" in v["parameter"])
    assert dia == pytest.approx(17.2936706, abs=1e-6), dia


def test_a_hole_is_placed_by_the_default_planes(be, opened):
    """Protocol 53 (lesson 1, V55; s190): part_hole(ref1=ZX, ref2=ZY) was refused — «KOMPAS takes no default plane» —
    while ASCON's samples hold their holes by those planes. The references go in before OffsetType now: the hole lands
    10 from ZX and 15 from ZY."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": -40, "y": -30, "w": 80, "h": 60}])["created"][0]
    be.part_extrude(h, sk, depth=20)
    top = be.select(h, {"kind": "face", "normal": [0, 0, 1], "expect_count": 1})["candidates"][0]["topo"]
    r = be.part_hole(h, top, ref1="ZX", dist1=10, ref2="ZY", dist2=15, diameter=5, through=True)
    c = r["receipt"]["removed_centroid_mm"]
    assert abs(abs(c[1]) - 10) < 1e-3 and abs(abs(c[0]) - 15) < 1e-3, c


def test_the_until_object_and_the_along_edge_are_edited(be, opened):
    """Protocol 53 (lesson 1, V52, V43 / step 34): «until» and «along» could not be changed after the creation. Now
    feature_edit(params={until}) moves the end to another plane and the volume follows."""
    import math
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    p30 = be.aux_plane(h, base="XY", offset=30)["created"][0]
    p50 = be.aux_plane(h, base="XY", offset=50)["created"][0]
    sk = be.sketch_create(h, "XY", [{"type": "circle", "xc": 0, "yc": 0, "r": 5}])["created"][0]
    ex = be.part_extrude(h, sk, until=p30)["created"][0]
    be.feature_set(h, ex, {"until": p50})
    assert be.inspect_model(h, ["mass"])["mass"]["volume_mm3"] == pytest.approx(math.pi * 25 * 50, rel=1e-6)


def test_a_part_of_a_sketch_curve_is_the_section(be, opened):
    """Protocol 53 (lesson 1 «Другой способ» step 17; s192): «Контур» — a part of an open sketch curve as the section
    — was «не получилось». contour=[a point on each segment] takes two of the three segments: a thin wall 2 mm, 10
    high, along 40 + 20 mm."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "polyline", "closed": False,
                                     "points": [[0, 0], [40, 0], [40, 20], [0, 20]]}])["created"][0]
    r = be.part_extrude(h, sk, depth=10, contour=[[20, 0, 0], [40, 10, 0]], thin=2)
    assert r["receipt"]["volume_delta_mm3"] == pytest.approx(1240, abs=1e-3), r["receipt"]


def test_a_thin_ring_face_gets_a_point_on_it(be, opened):
    """perf 3c88f40 P2: the face point of a thin ring (⌀100 / ⌀96) — a 7 × 7 grid of its parameters misses the 2 mm
    band, the point stayed at the centre, off the face, and select(at=point) found nothing. A point off the middle of
    an edge is taken then: it lies on the ring, and at= finds the ring."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "circle", "xc": 0, "yc": 0, "r": 50},
                                    {"type": "circle", "xc": 0, "yc": 0, "r": 48}])["created"][0]
    be.part_extrude(h, sk, depth=5)
    ring = be.select(h, {"kind": "face", "normal": [0, 0, 1], "expect_count": 1})["candidates"][0]
    x, y, z = ring["point"]
    assert 48 - 1e-6 <= (x * x + y * y) ** 0.5 <= 50 + 1e-6 and abs(z - 5) < 1e-6, ring["point"]
    be.select(h, {"kind": "face", "at": ring["point"], "expect_count": 1})
