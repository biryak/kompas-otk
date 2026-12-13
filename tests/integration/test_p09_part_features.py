"""Live, plan 09 wave П3 and later items (split from test_p09_frequent, 02.12.2026): the forming operations of a part
- directions in the receipts (П.15), depths up to a face, extrusions, revolves, sweeps, lofts, patterns, fillets
and chamfers. Our own temporary documents only."""
# ruff: noqa: F811  (the fixtures imported from p09_common are the tests' parameters)

import os
import shutil

import pytest
from p09_common import TUT, _volume, be, opened  # noqa: F401  (fixtures)

pytestmark = [pytest.mark.kompas,
              pytest.mark.skipif(os.environ.get("KOMPAS_INTEGRATION") != "1", reason="KOMPAS_INTEGRATION!=1")]


def test_receipts_say_where_the_material_went_and_the_sketch_axes(be, opened):
    """П.15 / gaps Г9, В6 (6 lessons): from ZX a boss with direction=normal goes to +Y and a cut with the same
    normal to −Y (s-p14); nothing said so, and the axes of a sketch were named nowhere."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    base = be.sketch_create(h, "XY", [{"type": "rect", "x": -40, "y": -40, "w": 80, "h": 80}], parametric=True,
                            auto_dimensions=True)
    be.part_extrude(h, base["created"][0], depth=40, direction="both")
    zx = be.sketch_create(h, "ZX", [{"type": "circle", "xc": 0, "yc": 0, "r": 5}], parametric=True,
                          auto_dimensions=True)
    assert zx["sketch_axes"] == {"origin_mm": [0.0, 0.0, 0.0], "x": "+X", "y": "-Z", "normal": "+Y"}, zx
    r = be.part_extrude(h, zx["created"][0], depth=10, op="cut")
    assert r["receipt"]["material_went"] == "-Y" and r["receipt"]["sketch_normal"] == "+Y", r["receipt"]
    r = be.part_extrude(h, zx["created"][0], depth=10, op="cut", direction="reverse")
    assert r["receipt"]["material_went"] == "+Y", r["receipt"]


def test_depth_up_to_a_face_follows_the_edit_and_thin_wall(be, opened):
    """П.19 / gaps Г1, Г12 (5 lessons): depths were numbers only. A boss from a plane 50 mm up down to the top
    face of a 20 mm block is 30 mm long, and 25 mm once the block is made 25 mm high; «up to the nearest» stops
    at the block too; a thin wall of 2 mm along an 80×40 contour is a frame, not a solid."""
    import math
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": -40, "y": -20, "w": 80, "h": 40}], parametric=True,
                          auto_dimensions=True)
    block = be.part_extrude(h, sk["created"][0], depth=20)["created"][0]
    top = be.select(h, {"kind": "face", "surface_type": "plane", "extreme": "max_z", "expect_count": 1}
                    )["candidates"][0]["topo"]
    r = be.aux_plane(h, base="XY", offset=50)
    assert r["plane"]["normal"] in ("+Z", "-Z") and r["plane"]["distance_from_origin_mm"] == pytest.approx(50), r
    pl = r["created"][0]
    c = be.sketch_create(h, pl, [{"type": "circle", "xc": 0, "yc": 0, "r": 5}], parametric=True,
                         auto_dimensions=True)
    v0 = _volume(be, h)
    top = be.select(h, {"kind": "face", "surface_type": "plane", "extreme": "max_z", "expect_count": 1}
                    )["candidates"][0]["topo"]                       # fresh: the plane and sketch moved the revision
    be.part_extrude(h, c["created"][0], direction="reverse", until=top)
    assert abs(_volume(be, h) - v0 - math.pi * 25 * 30) < 1.0
    be.feature_set(h, block, {"depth": 25})
    assert abs(_volume(be, h) - 80 * 40 * 25 - math.pi * 25 * 25) < 1.0     # the boss followed the face
    h2 = be.doc_create("part")["document"]["doc"]
    opened.append(h2)
    s2 = be.sketch_create(h2, "XY", [{"type": "rect", "x": -40, "y": -20, "w": 80, "h": 40}], parametric=True,
                          auto_dimensions=True)
    be.part_extrude(h2, s2["created"][0], depth=10, thin=2.0)
    v = _volume(be, h2)
    assert 2 * (80 + 40) * 2 * 10 * 0.9 < v < 2 * (84 + 44) * 2 * 10 * 1.1, v           # a frame, not 32000
    c2 = be.sketch_create(h, pl, [{"type": "circle", "xc": 25, "yc": 0, "r": 3}], parametric=True,
                          auto_dimensions=True)
    v1 = _volume(be, h)
    be.part_extrude(h, c2["created"][0], direction="reverse", until_nearest=True)
    assert abs(_volume(be, h) - v1 - math.pi * 9 * 25) < 1.0                  # down to the 25 mm top face


def test_revolve_both_ways_symmetric_and_thin(be, opened):
    """П.19 for a revolve / gaps Г1, Г12: a revolve took one angle on one side only. Now direction reverse / both
    (angle + angle2) / middle (symmetric) and a thin wall; feature_edit reads and changes the angle on its side."""
    import math
    ring = math.pi * (30 ** 2 - 20 ** 2) * 10                       # the 10×10 profile at r 20..30, 360°

    def rev(**kw):
        h = be.doc_create("part")["document"]["doc"]
        opened.append(h)
        sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 20, "w": 10, "h": 10}])["created"][0]
        r = be.part_revolve(h, sk, axis="X", **kw)
        return h, r["created"][0], r["receipt"]["metrics_after"]["volume_mm3"]
    for kw, frac in (({"angle": 90, "direction": "reverse"}, 0.25), ({"angle": 90, "direction": "both",
                                                                     "angle2": 45}, 0.375),
                     ({"angle": 90, "direction": "middle"}, 0.25)):
        hh, rro, v = rev(**kw)
        assert abs(v - ring * frac) < 1, (kw, v)
        if kw["direction"] == "reverse":
            h, ro = hh, rro
    _, _, v = rev(angle=360, thin=1)
    assert 0 < v < ring, v                                           # a hollow ring of 1 mm walls
    d3, ref = be._resolve(h)
    p = be._definition(d3, ref, be._find_obj(d3, ro))["params"]
    assert (p["direction"], round(p["angle"])) == ("reverse", 90), p
    r = be.feature_set(h, ro, {"angle": 180})
    assert abs(r["receipt"]["metrics_after"]["volume_mm3"] - ring / 2) < 1, r["receipt"]
    # П.15 / Г6 (s55): the variables of the operation say which parameter they drive; reverse = side 2
    vl = be.variables_list(h, ro)
    by = {v.get("parameter"): v["value"] for v in vl["variables"]}
    assert round(by.get("Угол 2") or 0) == 180 and "note" in vl, vl
    with pytest.raises(Exception) as e:
        rev(angle=300, direction="both", angle2=90)
    assert "360" in str(e.value)


def test_a_rejected_extrusion_names_the_open_end_of_the_contour(be, opened):
    """П.35 / gap В15 (s95): an open contour (a 0.5 mm gap) said only «KOMPAS rejected the extrusion parameters»;
    now the free ends and the gap are named, and the sketch read lists open_ends."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [
        {"type": "line", "x1": 0, "y1": 0, "x2": 40, "y2": 0}, {"type": "line", "x1": 40, "y1": 0, "x2": 40, "y2": 20},
        {"type": "line", "x1": 40, "y1": 20, "x2": 0, "y2": 20},
        {"type": "line", "x1": 0, "y1": 19.5, "x2": 0, "y2": 0}])["created"][0]
    with pytest.raises(Exception) as e:
        be.part_extrude(h, sk, depth=10)
    assert "not closed" in str(e.value) and "0.5 mm" in str(e.value), e.value
    ends = be.variables_list(h, sk)["definition"]["sketch"]["open_ends"]
    assert len(ends) == 2 and ends[0]["nearest_free_end"]["distance_mm"] == pytest.approx(0.5), ends


def test_a_spring_is_a_helix_and_a_sweep_along_it(be, opened):
    """П.33 / gap Г13 (3 lessons, s96/s97): a spring could not be built. kind=helix makes the cylindric spiral
    (diameter + two of pitch / height / turns), a sweep of a circle along it is the wire: its volume is the circle's
    area times the helix length."""
    import math
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    r = be.part_sweep_loft(h, "helix", helix={"diameter": 20, "pitch": 5, "turns": 6}, name="Спираль_1")
    helix = r["created"][0]
    assert "Спираль_1" in [t["name"] for t in be.inspect_model(h, ["tree"])["tree"]]      # live recheck ПБ7
    wire = be.sketch_create(h, "ZX", [{"type": "circle", "xc": 10, "yc": 0, "r": 1}])["created"][0]
    r2 = be.part_sweep_loft(h, "sweep", profile=wire, path=[helix])
    length = 6 * math.hypot(math.pi * 20, 5)
    assert r2["receipt"]["volume_delta_mm3"] == pytest.approx(math.pi * length, rel=0.02), r2["receipt"]
    with pytest.raises(Exception) as e:
        be.part_sweep_loft(h, "helix", helix={"diameter": 20, "pitch": 5})
    assert "exactly two of pitch, height, turns" in str(e.value)


def test_a_helix_takes_its_start_angle(be, opened):
    """Lesson 5a (step 5, «начальный угол 180»): `angle` turns where the first turn starts. A wire circle at
    x = -R is swept along a helix that starts at 180 degrees (x = -R): the body begins at the profile. With the
    start at 0 it sits half a pitch lower."""
    import math
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    helix = be.part_sweep_loft(h, "helix", helix={"diameter": 20, "pitch": 5, "turns": 3, "angle": 180},
                               name="H180")["created"][0]
    wire = be.sketch_create(h, "ZX", [{"type": "circle", "xc": -10, "yc": 0, "r": 1}])["created"][0]
    r = be.part_sweep_loft(h, "sweep", profile=wire, path=[helix])
    length = 3 * math.hypot(math.pi * 20, 5)
    assert r["receipt"]["volume_delta_mm3"] == pytest.approx(math.pi * length, rel=0.02), r["receipt"]
    box = be.inspect_model(h, ["bbox"])["bbox_mm"]
    # started at 180 the wire begins at the profile (z from -1); started at 0 the profile is half a pitch off it
    # and the body sits 2.5 mm lower (z from -3.5)
    assert box["min"][2] == pytest.approx(-1.0, abs=0.05), box


def test_a_helix_takes_its_base_point(be, opened):
    """Lesson 5a (с. 3 «Лопасть»): «Точка привязки» of the spiral (s300) — the point of the plane the axis passes
    through, i.e. the centre of the first turn (before this the spiral could only spin about the plane's origin). A
    spiral of Ø20 anchored at (10, 20) turns about (10, 20), its first turn still starts at u = R = (20, 20), and a
    wire swept along it lands there: the body sits over x -1…21, y 9…31 instead of around the origin."""
    import math
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    helix = be.part_sweep_loft(h, "helix", helix={"diameter": 20, "pitch": 5, "turns": 3, "anchor": [10, 20]},
                               name="Спираль_смещённая")["created"][0]
    pl = be.aux_plane(h, base="ZX", offset=20)["created"][0]            # the plane Y = 20 the turn starts in
    wire = be.sketch_create(h, pl, [{"type": "circle", "xc": 20, "yc": 0, "r": 1}])["created"][0]
    r = be.part_sweep_loft(h, "sweep", profile=wire, path=[helix])
    length = 3 * math.hypot(math.pi * 20, 5)
    assert r["receipt"]["volume_delta_mm3"] == pytest.approx(math.pi * length, rel=0.02), r["receipt"]
    box = be.inspect_model(h, ["bbox"])["bbox_mm"]
    assert box["min"][0] == pytest.approx(-1.0, abs=0.6), box                    # spins about x = 10, not x = 0
    assert box["min"][1] == pytest.approx(9.0, abs=0.6), box                     # spins about y = 20, not y = 0
    # the refusals (three numbers, a scalar, a non-number, nan) live offline: test_helix_input_is_checked_before_kompas


def test_extrusion_with_a_draft_narrows_or_widens(be, opened):
    """П.33 / gap Г16 (2 lessons): part_extrude had no taper. Positive narrows along the extrusion, negative widens;
    a 40 x 20 x 20 block with 5° is a truncated pyramid: V ≈ 16000 − the taper, and the other sign adds as much."""
    vols = {}
    for dr in (0, 5, -5):
        h = be.doc_create("part")["document"]["doc"]
        opened.append(h)
        sk = be.sketch_create(h, "XY", [{"type": "rect", "x": -20, "y": -10, "w": 40, "h": 20}])["created"][0]
        r = be.part_extrude(h, sk, depth=20, draft=dr or None)
        vols[dr] = r["receipt"]["volume_delta_mm3"]
    assert vols[0] == pytest.approx(16000, rel=1e-4), vols
    assert vols[5] < vols[0] < vols[-5], vols
    assert vols[5] == pytest.approx(16000 - (vols[-5] - 16000), rel=0.1), vols       # symmetric to first order
    with pytest.raises(Exception) as e:
        be.part_extrude(h, sk, depth=5, draft=60)
    assert "−45…45" in str(e.value) or "45" in str(e.value)


def test_a_geometric_pattern_copies_the_shape(be, opened):
    """П.33 / gap Г18 (s105): part_pattern(geometric=true) sets IPattern.GeometryPattern — the result of identical
    through holes in a flat plate is the same volume as the ordinary pattern (linear is run; circular and mirror write
    the same property)."""
    vols = {}
    for geo in (False, True):
        h = be.doc_create("part")["document"]["doc"]
        opened.append(h)
        sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 100, "h": 40}])["created"][0]
        be.part_extrude(h, sk, depth=10)
        top = be.select(h, {"kind": "face", "surface_type": "plane", "extreme": "max_z", "expect_count": 1}
                        )["candidates"][0]["topo"]
        hole = be.part_hole(h, top, at=[10, 10], diameter=4, through=True)["created"][0]
        be.part_pattern(h, "linear", [hole], axis="X", count=5, step=20, geometric=geo)
        vols[geo] = be.inspect_model(h, ["mass"])["mass"]["volume_mm3"]
    assert vols[True] == pytest.approx(vols[False], rel=1e-6), vols
    assert vols[True] == pytest.approx(40000 - 5 * 3.141592653589793 * 4 * 10, rel=1e-4), vols


def test_a_loft_takes_a_guide_and_a_centre_line(be, opened):
    """П.33 / gap Г14 (s107): part_sweep_loft(kind=loft, guides=[…], center_line=…) — ILoft.DirectionalLines /
    AxisLine; two circles r=10 on planes 50 mm apart with a straight guide on the contour and a straight centre line
    make the cylinder (V = π·r²·h)."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    c1 = be.sketch_create(h, "XY", [{"type": "circle", "xc": 0, "yc": 0, "r": 10}])["created"][0]
    pl = be.aux_plane(h, base="XY", offset=50)["created"][0]
    c2 = be.sketch_create(h, pl, [{"type": "circle", "xc": 0, "yc": 0, "r": 10}])["created"][0]
    axis = be.sketch_create(h, "ZY", [{"type": "line", "x1": 0, "y1": 0, "x2": 50, "y2": 0}])
    guide = be.sketch_create(h, "ZY", [{"type": "line", "x1": 0, "y1": 10, "x2": 50, "y2": 10}])
    assert axis["sketch_axes"]["x"] and guide["created"], (axis, guide)
    r = be.part_sweep_loft(h, "loft", sections=[c1, c2], guides=[guide["created"][0]],
                           center_line=axis["created"][0])
    assert r["receipt"]["volume_delta_mm3"] == pytest.approx(3.141592653589793 * 100 * 50, rel=1e-3), r["receipt"]


def test_a_linear_pattern_with_a_second_direction_is_one_feature(be, opened):
    """П.33 / gap Г17 (2 lessons): a grid of holes took one pattern per direction; part_pattern(grid=…) gives both
    directions in one element (the backend had count2/step2/axis2, the tool did not expose them)."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 100, "h": 60}])["created"][0]
    be.part_extrude(h, sk, depth=10)
    top = be.select(h, {"kind": "face", "surface_type": "plane", "extreme": "max_z", "expect_count": 1}
                    )["candidates"][0]["topo"]
    hole = be.part_hole(h, top, at=[10, 10], diameter=4, through=True)["created"][0]
    v0 = be.inspect_model(h, ["mass"])["mass"]["volume_mm3"]
    r = be.part_pattern(h, "linear", [hole], axis="X", count=4, step=25, axis2="Y", count2=3, step2=20)
    v1 = be.inspect_model(h, ["mass"])["mass"]["volume_mm3"]
    one_hole = (60000 - v0)
    assert (60000 - v1) == pytest.approx(12 * one_hole, rel=1e-3), (v0, v1, r["receipt"])
    assert len(r["created"]) == 1


def test_a_plane_perpendicular_to_a_curve_takes_the_profile_of_a_sweep(be, opened):
    """П.33 / gap Г15 (s99): aux_plane(kind=perpendicular, line=curve, at=point) — the profile plane of a sweep along a
    helix: a circle sketched on it and swept along the helix gives the wire's volume."""
    import math
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    helix = be.part_sweep_loft(h, "helix", helix={"diameter": 20, "pitch": 5, "turns": 3})["created"][0]
    pl = be.aux_plane(h, kind="perpendicular", line=helix, at=[10, 0, 0])
    assert pl["created"], pl
    sk = be.sketch_create(h, pl["created"][0], [{"type": "circle", "xc": 10, "yc": 0, "zc": 0, "r": 1}],
                          parametric=False, model_points=True)["created"][0]       # centred on the helix start
    r = be.part_sweep_loft(h, "sweep", profile=sk, path=[helix])
    length = 3 * math.hypot(math.pi * 20, 5)
    assert r["receipt"]["volume_delta_mm3"] == pytest.approx(math.pi * length, rel=0.03), r["receipt"]
    with pytest.raises(Exception) as e:
        be.aux_plane(h, kind="perpendicular", line=helix)
    assert "needs line" in str(e.value)


def test_a_fillet_follows_the_tangent_edges_when_asked(be, opened):
    """backlog-next ПК2 (lessons 1–2): part_fillet_chamfer(tangent=True) rounds the edge AND the edges tangent to it —
    the whole top outline of a block with rounded corners — so it removes more material than the one edge."""
    taken = {}
    for tangent in (False, True):
        h = be.doc_create("part")["document"]["doc"]
        opened.append(h)
        sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 40, "h": 30, "fillet": 5}])["created"][0]
        be.part_extrude(h, sk, depth=20)
        top = be.select(h, {"kind": "face", "surface_type": "plane", "extreme": "max_z", "expect_count": 1}
                        )["candidates"][0]["topo"]
        edge = be.select(h, {"kind": "edge", "adjacent_to": top, "curve_type": "line", "length_mm": 30.0 - 10.0})
        e0 = edge["candidates"][0]["topo"]
        r = be.part_fillet_chamfer(h, "fillet", [e0], 2.0, tangent=tangent)
        taken[tangent] = -r["receipt"]["volume_delta_mm3"]
    assert taken[True] > taken[False] * 2, taken


def test_a_pattern_by_points_puts_copies_where_the_points_are(be, opened):
    """backlog-next Г9 (lesson 14, s147): part_pattern(kind=points, points=[…]) — IPointDrivenPattern: a Ø6 through hole
    at x=10 copied to x=40 and x=70 (a point on the original adds nothing): two more holes' volume."""
    import math
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 100, "h": 40}])["created"][0]
    be.part_extrude(h, sk, depth=10)
    top = be.select(h, {"kind": "face", "surface_type": "plane", "extreme": "max_z", "expect_count": 1}
                    )["candidates"][0]["topo"]
    hole = be.part_hole(h, top, at=[10, 10], diameter=6, through=True)["created"][0]
    r = be.part_pattern(h, "points", [hole], points=[[10, 10, 10], [40, 10, 10], [70, 10, 10]])
    assert -r["receipt"]["volume_delta_mm3"] == pytest.approx(2 * math.pi * 9 * 10, rel=1e-3), r["receipt"]
    with pytest.raises(Exception, match="needs points"):
        be.part_pattern(h, "points", [hole])


def test_a_revolve_without_axis_takes_the_sketch_axial_line(be, opened):
    """Lesson 32 pass: part_revolve without `axis` revolved about X and ignored the sketch's axial line (ok, wrong
    body). The axial line is the axis now: a 30 × 40 rectangle about the line x = 50 is a cylinder R30, h40."""
    import math
    part = be.doc_create("part")["document"]["doc"]
    opened.append(part)
    sk = be.sketch_create(part, "XY", [{"type": "line", "x1": 50, "y1": -5, "x2": 50, "y2": 45, "axis": True},
                                       {"type": "polyline", "points": [[50, 0], [80, 0], [80, 40], [50, 40]]}]
                          )["created"][0]
    r = be.part_revolve(part, sk)
    assert r["receipt"]["volume_delta_mm3"] == pytest.approx(math.pi * 30 ** 2 * 40, rel=1e-3), r


def test_an_asymmetric_chamfer_can_swap_its_sides(be, opened):
    """Lesson 32 pass: size=20, angle=5.71° gave 20 on one face or the other by the face order of the edge, and the
    answer said ok either way. swap=true puts `size` on the other face: the top face's width differs."""
    part = be.doc_create("part")["document"]["doc"]
    opened.append(part)
    sk = be.sketch_create(part, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 100, "h": 50}])["created"][0]
    be.part_extrude(part, sk, depth=30)
    tops = []
    for swap in (False, True):
        if swap:
            be._undo_once(be._resolve(part)[0])
        e = be.select(part, {"kind": "edge", "at": [50, 50, 30], "expect_count": 1})["candidates"][0]["topo"]
        be.part_fillet_chamfer(part, "chamfer", [e], size=20, angle=5.71, swap=swap)
        top = be.select(part, {"kind": "face", "at": [50, 10, 30], "expect_count": 1})["candidates"][0]
        tops.append(round(top["area_mm2"] / 100.0))
    assert sorted(tops) == [30, 48], tops


def test_a_negative_second_depth_is_refused_not_cut_through(be, opened):
    """Lesson 32 pass: depth2=-47 («50 and −47») cut the whole 97 mm and answered ok."""
    part = be.doc_create("part")["document"]["doc"]
    opened.append(part)
    sk = be.sketch_create(part, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 100, "h": 50}])["created"][0]
    with pytest.raises(Exception, match="positive depth"):
        be.part_extrude(part, sk, depth=50, direction="both", depth2=-47)


def test_a_thin_wall_on_the_reverse_side_is_a_wall_not_a_solid(be, opened):
    """Lessons 30 / 32 pass: thin_side=reverse sent the thickness to the wrong side: a closed circle came out solid
    (ok), an open contour was refused as «not closed». A ring either way: the volume is far below the solid's."""
    import math
    part = be.doc_create("part")["document"]["doc"]
    opened.append(part)
    sk = be.sketch_create(part, "XY", [{"type": "circle", "xc": 0, "yc": 0, "r": 20}])["created"][0]
    r = be.part_extrude(part, sk, depth=10, thin=2, thin_side="reverse")
    vol = r["receipt"]["volume_delta_mm3"]
    assert 0 < vol < 0.5 * math.pi * 400 * 10, vol          # the solid would be 12 566 mm3; the ring ≈ 2 260


def test_a_chamfer_by_two_legs_removes_the_volume_the_legs_say(be, opened):
    """Lesson 32 pass: «chamfer 2 × 20» went ok with +333 instead of 1 717 (the legs by the face order of the edge).
    size + size2 (ksChamferTwoSides): the removed volume is size·size2/2 · length whatever the order; swap flips the
    faces' widths."""
    part = be.doc_create("part")["document"]["doc"]
    opened.append(part)
    sk = be.sketch_create(part, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 100, "h": 50}])["created"][0]
    be.part_extrude(part, sk, depth=30)
    v0 = be.inspect_model(part, ["mass"])["mass"]["volume_mm3"]
    e = be.select(part, {"kind": "edge", "at": [50, 50, 30], "expect_count": 1})["candidates"][0]["topo"]
    be.part_fillet_chamfer(part, "chamfer", [e], size=20, size2=2)
    v1 = be.inspect_model(part, ["mass"])["mass"]["volume_mm3"]
    assert v0 - v1 == pytest.approx(20 * 2 / 2 * 100, rel=1e-3), (v0, v1)


def _lug_on_a_block(be, opened):
    """A block x 40…80, y ±30, z −10…30 and a lug x 0…40: sides y ±20 from z −50 to 0, a half-cylinder r20 on top.
    Where the lug meets the block (x = 40) its half-circle and the sides down to z −10 are CONCAVE edges; below the
    block they run on tangentially into the CONVEX edges of the lug's end — the Вилка's R2 (protocol 52)."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    pl = be.aux_plane(h, base="XY", offset=-10)["created"][0]
    be.part_extrude(h, be.sketch_create(h, pl, [{"type": "rect", "x": 40, "y": -30, "w": 40, "h": 60}]
                                        )["created"][0], depth=40)
    lug = be.sketch_create(h, "ZY", [
        {"type": "polyline", "id": "s", "closed": False, "points": [[0, 20, 0], [0, 20, -50], [0, -20, -50],
                                                                     [0, -20, 0]]},
        {"type": "arc", "x1": 0, "y1": -20, "z1": 0, "xm": 0, "ym": 0, "zm": 20, "x2": 0, "y2": 20, "z2": 0}],
        model_points=True)["created"][0]
    be.part_extrude(h, lug, depth=40, direction="reverse")
    return h


def test_a_tangent_fillet_does_not_run_onto_edges_of_the_other_convexity(be, opened):
    """Protocol 52 (lesson 1 «Вилка», R2; s175, s175d): tangent=true on a concave half-circle gathered the convex
    edges it touches tangentially too (25 edges on the Вилка) and KOMPAS refused the set (error 38). KOMPAS's own «по
    касательным» (ASCON's sample, Tangent read true — not writable through the API, s175b/c) stops where the
    convexity changes: so does the chain now — the concave sides down to the block's bottom join, the convex edges
    below do not, and the fillet builds."""
    dv = {}
    for tangent in (False, True):
        h = _lug_on_a_block(be, opened)
        assert be.inspect_model(h, ["bbox"])["bbox_mm"]["size"] == pytest.approx([80, 60, 80]), "the lug is off"
        e = be.select(h, {"kind": "edge", "curve_type": "arc", "radius_mm": 20, "at": [40, 0, 20],
                          "expect_count": 1})["candidates"][0]["topo"]
        dv[tangent] = be.part_fillet_chamfer(h, "fillet", [e], 2.0, tangent=tangent)["receipt"]["volume_delta_mm3"]
    # the two concave sides 10 mm long add (1 − π/4)·2² mm² of section each: 2 · 10 · 0.8584 = 17.17 mm³
    assert dv[True] - dv[False] == pytest.approx(2 * 10 * (4 - 3.14159265 * 4 / 4) / 1, abs=0.05), dv


def test_the_edges_of_a_fillet_are_edited_in_place(be, opened):
    """Protocol 52 (lesson 1 «Вилка», «Редактирование»): the set of edges of a rounding could not be changed — only
    deleted and built again (the tree's order and the name lost). feature_edit(params={edges, tangent}) puts the new
    set in the same operation: a rounding of the block's top edge moved onto the lug's half-circle (+ its concave
    chain) gives the same volume as that rounding built anew."""
    h0 = _lug_on_a_block(be, opened)
    e = be.select(h0, {"kind": "edge", "curve_type": "arc", "radius_mm": 20, "at": [40, 0, 20],
                       "expect_count": 1})["candidates"][0]["topo"]
    anew = be.part_fillet_chamfer(h0, "fillet", [e], 2.0, tangent=True)["receipt"]["volume_delta_mm3"]
    h = _lug_on_a_block(be, opened)
    top = be.select(h, {"kind": "edge", "at": [80, 0, 30], "expect_count": 1})["candidates"][0]["topo"]
    f = be.part_fillet_chamfer(h, "fillet", [top], 2.0)
    first = f["receipt"]["volume_delta_mm3"]
    assert first == pytest.approx(-60 * (4 - 3.14159265), abs=0.01), first
    e = be.select(h, {"kind": "edge", "curve_type": "arc", "radius_mm": 20, "at": [40, 0, 20],
                      "expect_count": 1})["candidates"][0]["topo"]
    r = be.feature_set(h, f["created"][0], {"edges": [e], "tangent": True})
    assert r["after"]["edge_count"] == 3 and r["before"]["edge_count"] == 1, r
    assert r["receipt"]["volume_delta_mm3"] == pytest.approx(anew - first, abs=1e-3), (anew, first, r["receipt"])


def test_a_constant_chord_fillet(be, opened):
    """R3 blocker 13 (lessons 24, 29, 26-В1; s179): «скругление с постоянной хордой» could not be given. chord=true:
    size is the chord — on a cube's 90° edge the chord 2 is r = √2, the volume (1 − π/4)·2·100."""
    import math
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    be.part_extrude(h, be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 100, "h": 100}])["created"][0],
                    depth=100)
    e = be.select(h, {"kind": "edge", "at": [50, 0, 100], "expect_count": 1})["candidates"][0]["topo"]
    r = be.part_fillet_chamfer(h, "fillet", [e], 2.0, chord=True)
    assert r["receipt"]["volume_delta_mm3"] == pytest.approx(-(1 - math.pi / 4) * 2 * 100, abs=1e-3), r["receipt"]
    assert be.variables_list(h, r["created"][0])["definition"]["params"]["chord"] == 2


def test_a_pattern_by_a_table_file_is_one_operation(be, opened, tmp_path):
    """R3 blocker 7 (lessons 19 P-2/4/7–9, 20 Н9; s186): «Массив по таблице» was built as a points pattern (24 tree
    rows for the sample's 9). part_pattern(kind=table, file) makes ONE operation from a text file of 'x y z' lines: four
    copies of a pin, one more tree row; a file of 'x y' is refused by KOMPAS (honest error)."""
    import math
    table = tmp_path / "pins.txt"
    table.write_text("10\t10\t0\n30\t10\t0\n50\t20\t0\n70\t35\t0\n", encoding="ascii")  # kompas-closed: new file
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    be.part_extrude(h, be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 100, "h": 60}])["created"][0],
                    depth=5)
    pin = be.part_extrude(h, be.sketch_create(h, "XY", [{"type": "circle", "xc": 0, "yc": 0, "r": 2}])["created"][0],
                          depth=10)["created"][0]
    rows = len(be.inspect_model(h, ["tree"])["tree"])
    r = be.part_pattern(h, "table", [pin], file=str(table))
    assert r["receipt"]["volume_delta_mm3"] == pytest.approx(4 * math.pi * 4 * 5, rel=1e-6), r["receipt"]
    assert len(be.inspect_model(h, ["tree"])["tree"]) == rows + 1
    with pytest.raises(Exception, match="kind=table needs file"):
        be.part_pattern(h, "table", [pin], file=str(tmp_path / "none.txt"))


def test_a_cut_says_it_went_against_the_sketch_normal(be, opened):
    """Protocol 58 (lesson 4, A08 / A13; 36 and 43 had it «done»): a cut with direction=normal goes AGAINST the
    sketch normal (a boss along it) — the receipt says so beside material_went and sketch_normal."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": -20, "y": -20, "w": 40, "h": 40}])["created"][0]
    be.part_extrude(h, sk, depth=20, direction="reverse")                 # the box below XY: z −20…0
    c = be.sketch_create(h, "XY", [{"type": "circle", "xc": 0, "yc": 0, "r": 5}])["created"][0]
    rc = be.part_extrude(h, c, depth=5, op="cut")["receipt"]
    assert rc["sketch_normal"] == "+Z" and rc["material_went"] == "-Z" and "against" in rc["cut_went"], rc


def test_a_tangent_chain_names_the_ends_of_its_edges(be, opened):
    """Protocol 59 (A86, s208): `rounded_edge_ends_mm` was all zeros — after the rebuild the rounded edges are gone
    (GetPoint answers False); the ends are read before it. A block with one corner R5: the top back edge with
    tangent=true takes the line, the arc and the side line."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 40, "h": 20}])["created"][0]
    be.part_extrude(h, sk, depth=10)
    v = be.select(h, {"kind": "edge", "at": [40, 20, 5], "expect_count": 1})["candidates"][0]["topo"]
    be.part_fillet_chamfer(h, "fillet", [v], size=5)
    top = be.select(h, {"kind": "edge", "at": [20, 20, 10], "expect_count": 1})["candidates"][0]["topo"]
    ch = be.part_fillet_chamfer(h, "fillet", [top], size=1, tangent=True)["chain"]
    ends = ch.get("rounded_edge_ends_mm") or ch.get("chain_edge_ends_mm")
    assert ends and len(ends) == ch["edges_in_chain"] == 3, ch
    pts = [p for e in ends for p in e]
    assert any(p != [0.0, 0.0, 0.0] for p in pts), ch
    assert any(abs(p[0]) < 1e-6 and abs(p[1] - 20) < 1e-6 and abs(p[2] - 10) < 1e-6 for p in pts), ch


def test_a_pattern_whose_copies_miss_the_body_says_so(be, opened):
    """Protocol 61 (lesson 24, A18 [4] / A90 [7]): a pattern of a hole with every copy off the part — ok, the
    volume as before, no word. A pattern that cuts says nothing."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 30, "h": 20}])["created"][0]
    be.part_extrude(h, sk, depth=10)
    top = be.select(h, {"kind": "face", "surface_type": "plane", "extreme": "max_z", "expect_count": 1}
                    )["candidates"][0]["topo"]
    hole = be.sketch_create(h, top, [{"type": "circle", "xc": 10, "yc": 10, "r": 3}])["created"][0]
    c = be.part_extrude(h, hole, depth=5, op="cut")["created"][0]
    r = be.part_pattern(h, "linear", [c], axis="X", count=3, step=50)          # copies at x = 60, 110
    assert any("no copy reached the body" in w for w in r.get("warnings", [])), r
    r2 = be.part_pattern(h, "linear", [c], axis="X", count=2, step=10)         # a copy at x = 20: it cuts
    assert not any("no copy reached" in w for w in r2.get("warnings", [])), r2


def test_a_tangent_chain_is_the_one_kompas_rounds(be, opened, tmp_path):
    """Cause 17 (lesson 2 «Вкладыш» К17, s288): from the lesson's three edges the chain took 17 edges, ASCON's sample
    («по касательным» on) rounds 16 - at a point where two arcs of one circle meet the incoming edge it went on along
    both, and on from the first arc through that point again. It goes on along the one sharing a face with the incoming
    edge, and from an edge's far end only. A copy of the Tutorials sample, the pointer before its R1,5."""
    import shutil

    from p09_common import TUT
    src = TUT / "Азбука_КОМПАС-3D" / "2.Вкладыш" / "Вкладыш_результат.m3d"
    if not src.is_file():
        pytest.skip("no Tutorials sample")
    p = str(tmp_path / "v.m3d")
    shutil.copyfile(src, p)  # kompas-closed: the Tutorials sample is not open in KOMPAS
    h = be.doc_open(p, read_only=False)["document"]["doc"]
    opened.append(h)
    tree = be.inspect_model(h, ["tree"])["tree"]
    fil = [n for n in tree if str(n["name"]).startswith("Скругление")]
    k = next(i for i, n in enumerate(tree) if n["name"] == fil[1]["name"])      # «Скругление:2» is the R1,5
    be.feature_pointer(h, tree[k - 1]["obj"])
    hs = [be.select(h, {"kind": "edge", "curve_type": "line", "at": m, "expect_count": 1})["candidates"][0]["topo"]
          for m in ([67.7925, 68.668, 21.651], [53.0, 72.721, 22.929], [86.821, 74.292, 23.424])]
    d, _ = be._resolve(h)
    d3, part = be._top_part(d)
    chain = be._tangent_chain({"part": part, "d3": d3, "doc": h}, [be.resolve_topo(h, t) for t in hs])
    assert len(chain) == 16, len(chain)


def test_a_vertex_is_measured_to_a_plane_a_face_an_edge_and_a_vertex(be, opened):
    """Pass 71 (lesson 12 step 17, B51): KOMPAS's measurer took no vertex (XY-vertex, face-vertex: KOMPAS_ERROR) and
    the hint said «measure to a vertex instead». The distance from a vertex is computed from its point."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 20, "h": 10}])["created"][0]
    be.part_extrude(h, sk, depth=50)

    def one(kind, at):
        return be.select(h, {"kind": kind, "at": at, "expect_count": 1})["candidates"][0]["topo"]

    v = one("vertex", [20, 10, 50])
    assert be.measure(h, "XY", v)["min_distance_mm"] == pytest.approx(50.0, abs=1e-6)
    assert be.measure(h, one("face", [10, 5, 0]), v)["min_distance_mm"] == pytest.approx(50.0, abs=1e-6)
    assert be.measure(h, v, one("vertex", [0, 0, 0]))["min_distance_mm"] == pytest.approx(
        (20 ** 2 + 10 ** 2 + 50 ** 2) ** 0.5, abs=1e-6)
    assert be.measure(h, v, one("edge", [0, 0, 25]))["min_distance_mm"] == pytest.approx(
        (20 ** 2 + 10 ** 2) ** 0.5, abs=1e-6)


def test_a_table_pattern_places_the_base_point_given(be, opened, tmp_path):
    """Pass 71 (lesson 20 Н9, A74; s295): a line of the table places KOMPAS's base point of the source - the centre of
    its sketch outline by length (an L: (21.25, 6.25)), not an arc's centre - the copies came 0.84 mm off, ok and no
    word. The answer now says which point; base_point=[x, y, z] places the point given."""
    table = tmp_path / "t.txt"
    table.write_text("100 100 0\n", encoding="ascii")  # kompas-closed: a new text file
    ell = [[10, 0], [40, 0], [40, 5], [15, 5], [15, 20], [10, 20]]
    for base, low in ((None, [88.75, 93.75]), ([10, 0, 0], [100.0, 100.0])):
        h = be.doc_create("part")["document"]["doc"]
        opened.append(h)
        src = be.part_extrude(h, be.sketch_create(h, "XY", [{"type": "polyline", "closed": True, "points": ell}])
                              ["created"][0], depth=5)["created"][0]
        r = be.part_pattern(h, "table", [src], file=str(table), **({"base_point": base} if base else {}))
        said = any("base point of the source" in w for w in r.get("warnings", []))
        assert said == (base is None), r
        box = be.inspect_model(h, ["bbox"])["bbox_mm"]
        assert box["max"][0] == pytest.approx(low[0] + 30, abs=1e-6) and box["max"][1] == pytest.approx(
            low[1] + 20, abs=1e-6), box


def test_one_side_blind_the_other_up_to_a_vertex(be, opened):
    """Pass 71 (lesson 20 КЛ5, A141): «2 mm one way, the other up to a vertex» was refused (until2 wanted until); the
    executor gave the second side a computed depth and the plate missed the body by a hair - a second body, and union
    refused («Объекты не пересекаются»). The vertex lands the plate on the body: one body."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    be.part_extrude(h, be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 40, "h": 20}])["created"][0],
                    depth=10)
    pl = be.aux_plane(h, base="XY", offset=20)["created"][0]
    sk = be.sketch_create(h, pl, [{"type": "rect", "x": 5, "y": 5, "w": 10, "h": 10}])["created"][0]
    v = be.select(h, {"kind": "vertex", "at": [40, 20, 10], "expect_count": 1})["candidates"][0]["topo"]
    r = be.part_extrude(h, sk, depth=2, direction="both", until2=v)
    assert r["receipt"]["volume_delta_mm3"] == pytest.approx(10 * 10 * 12, rel=1e-6), r
    assert not any("does not touch" in w for w in r.get("warnings", [])), r
    assert len(be.inspect_model(h, ["bodies"])["bodies"]) == 1

def test_a_rounding_shows_its_own_switches_and_takes_a_face(be, opened):
    """F16 (lesson 3, 23.12): inspect_model(obj=<fillet>) reads KOMPAS's switches — «По касательным рёбрам» (Tangent),
    smooth corner, round corners — which the API cannot write, so a sample built with them can differ; and a FACE in
    `edges` rounds all its edges exactly as listing them does."""
    def block():
        h = be.doc_create("part")["document"]["doc"]
        opened.append(h)
        sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 60, "h": 40}])["created"][0]
        be.part_extrude(h, sk, depth=20)
        return h
    h1 = block()
    top = be.select(h1, {"kind": "face", "surface_type": "plane", "extreme": "max_z", "expect_count": 1}
                    )["candidates"][0]["topo"]
    e = be.select(h1, {"kind": "edge", "adjacent_to": top, "curve_type": "line", "length_mm": 60.0}
                  )["candidates"][0]["topo"]
    be.part_fillet_chamfer(h1, "fillet", [e], 3.0)
    tree = be.inspect_model(h1, ["tree"])["tree"]
    fil = next(f for f in tree if "Скругление" in (f.get("name") or ""))
    fl = be.variables_list(h1, obj=fil["obj"])["definition"]
    assert fl["kind"] == "fillet", fl
    assert fl["params"]["tangent"] is False and "smooth_corner" in fl["params"], fl
    assert "tangent" not in fl["editable"], fl      # KOMPAS cannot write it: no silent no-op through feature_set
    # a face rounds all its edges: the same four top edges give the same removed volume
    h2, h3 = block(), block()
    top2 = be.select(h2, {"kind": "face", "surface_type": "plane", "extreme": "max_z", "expect_count": 1}
                     )["candidates"][0]["topo"]
    edges = [c["topo"] for c in be.select(h2, {"kind": "edge", "adjacent_to": top2, "curve_type": "line"}
                                          )["candidates"]]
    by_edges = -be.part_fillet_chamfer(h2, "fillet", edges, 3.0)["receipt"]["volume_delta_mm3"]
    top3 = be.select(h3, {"kind": "face", "surface_type": "plane", "extreme": "max_z", "expect_count": 1}
                     )["candidates"][0]["topo"]
    by_face = -be.part_fillet_chamfer(h3, "fillet", [top3], 3.0)["receipt"]["volume_delta_mm3"]
    assert by_face == pytest.approx(by_edges, rel=0.05), (by_face, by_edges)

def test_a_spiral_on_an_auxiliary_plane_is_refused_with_the_real_reason(be, opened):
    """F1 (lesson 5а): a 3D point cannot be attached to a spiral (SetLocation/SetBasePoint take u, v in the plane) and
    KOMPAS itself refuses a spiral on an auxiliary plane with error 145 «Операция потеряла опорные объекты». The server
    now refuses a plane handle up front and names the way out instead of letting KOMPAS's error through."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    pl = be.aux_plane(h, kind="offset", base="XY", offset=200)["created"][0]
    with pytest.raises(Exception, match="standard plane") as e:
        be.part_sweep_loft(h, "helix", helix={"diameter": 500, "pitch": 200, "turns": 1, "plane": pl})
    assert "145" in str(e.value) and "part_body(move)" in (e.value.hint or "")


def test_a_dropped_tangent_chain_edge_is_named_by_its_ends(be, opened, tmp_path):
    """s370 (plan 09, lesson 2 «Вкладыш», C-mark): the sample's R1,5 fillet has 3 base edges and KOMPAS's own
    «По касательным рёбрам» switch (Tangent=True — not writable through the API, F16), so its 13 rounded edges cannot
    be reproduced exactly. What the server CAN do is say which chain edge KOMPAS leaves out: on a copy of the sample
    with that fillet switched off, the chain from the outer inclined edge gathers 4 edges, KOMPAS builds 3, and the
    answer names the 4th — the inner-corner edge at x = 80 (the one pass 53 could only describe by its face area)."""
    src = TUT / "Азбука_КОМПАС-3D" / "2.Вкладыш" / "Вкладыш_результат.m3d"
    if not src.is_file():
        pytest.skip("no Tutorials sample")
    copy = tmp_path / "vkladysh.m3d"
    shutil.copyfile(src, copy)          # kompas-closed: the Tutorials sample is not open in KOMPAS
    h = be.doc_open(str(copy), read_only=False)["document"]["doc"]
    opened.append(h)
    tree = be.inspect_model(h, ["tree"])["tree"]
    fillet = next(t for t in tree if t["name"] == "Скругление:2")
    assert fillet["excluded"] is False
    from kompas_mcp.backends.com import cast
    d, _ = be._resolve(h)
    f = cast(be._find_obj(d, fillet["obj"]), "IFillet")
    assert bool(f.Tangent) and len(f.BaseObjects or ()) == 3, (f.Tangent, len(f.BaseObjects or ()))
    be.feature_edit(h, fillet["obj"], exclude=True)
    cands = be.select(h, {"kind": "edge", "at": [93.545, 83.45, 26.312], "expect_count": 3})["candidates"]
    line = next(c for c in cands if c.get("curve_type") == "line" and 20 < float(c.get("length_mm") or 0) < 26)
    r = be.part_fillet_chamfer(h, "fillet", [line["topo"]], size=1.5, tangent=True)
    ch = r["chain"]
    assert ch["edges_in_chain"] == 4 and ch["edges_rounded"] == 3, ch
    dropped = ch.get("dropped_edge_ends_mm") or []
    assert len(dropped) == 1, ch
    assert all(abs(p[0] - 80.0) < 1e-6 for p in dropped[0]), dropped
    warn = " ".join(r.get("warnings") or ())
    assert "1 left out" in warn and "80.000" in warn, warn

