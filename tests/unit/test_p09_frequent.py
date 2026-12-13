"""Plan 09 wave П3 (frequent gaps from the tutorials): the parts that need no KOMPAS."""

from kompas_mcp.prompts import WORKFLOWS, render


def test_workflow_args_are_named_in_the_schema():
    """П.28 / gap Е11: «make_drawing needs: model» was the first place the argument name showed up."""
    import inspect

    from kompas_mcp import tools_core
    src = inspect.getsource(tools_core)
    start = src.index("workflow_args: Annotated")
    text = src[start:start + 600]
    for name, (_, _, need) in WORKFLOWS.items():
        assert name in text, name
        for arg in need:
            assert arg in text, (name, arg)


def test_axis_name_and_material_side():
    """П.15 / gaps В6, Г9: global axis names and the side of the sketch plane the material went to, from the
    centroid of the volume change."""
    from kompas_mcp.backends.com_stage import axis_name, material_side
    assert axis_name([0, 0, 2]) == "+Z" and axis_name([0, -1, 0]) == "-Y"
    assert axis_name([1, 1, 0]) == [0.7071, 0.7071, 0.0]
    frame = {"origin_mm": [0, 0, 0], "normal": "+Y", "_n": [0, 1, 0]}
    # a 10×10×10 block added on +Y of the ZX plane, to an existing 1000 mm3 block centred at the origin
    before = {"volume_mm3": 1000.0, "center_mm": [0.0, 0.0, 0.0]}
    after = {"volume_mm3": 2000.0, "center_mm": [0.0, 2.5, 0.0]}
    assert material_side(before, after, frame) == "+Y"
    # a cut that removed 500 mm3 centred at y = −2,5: the centre moves up
    cut = {"volume_mm3": 500.0, "center_mm": [0.0, 2.5, 0.0]}
    assert material_side(before, cut, frame) == "-Y"
    sym = {"volume_mm3": 2000.0, "center_mm": [0.0, 0.0, 0.0]}
    assert material_side(before, sym, frame) == "both sides"
    assert material_side(before, before, frame) is None


def test_make_drawing_names_the_traps():
    """П.28 / gaps Е11, Е21: the scenario says where sheets were lost (TT over the title block, the section line
    in model coordinates, deleting instead of recreating the sheet) and that 7 mm between rows is the minimum."""
    text = render("make_drawing", {"model": "C:/x/part.m3d"})
    assert "Ловушки" in text
    assert "drw_tech_requirements" in text and "над основной надписью" in text
    assert "координатах МОДЕЛИ" in text
    assert "delete" in text
    assert "9–10" in text


def test_dim_geometry_circle_frame_and_pairs():
    """П.16 / gaps Е2, Е3, Е26: the points of a dimension by model objects."""
    import math

    from kompas_mcp import dim_geometry as g
    c, r, n = g.circle3((25, 3, 60), (5, 23, 60), (-15, 3, 60))
    assert [round(v, 6) for v in c] == [5, 3, 60] and abs(r - 20) < 1e-9 and abs(abs(n[2]) - 1) < 1e-9
    # the left view of KOMPAS (s-p16b): view x = model z, view y = model y; it looks along -X or +X
    frame = g.view_frame((0, 0), (0, 0), (0, 1), (1, 0))
    assert abs(abs(frame[2][0]) - 1) < 1e-9
    pa, pb = g.diameter_points((0, 0, 30), (0, 0, 1), 20, frame)
    assert {round(pa[1]), round(pb[1])} == {20, -20} and pa[0] == pb[0] == 0
    assert g.side_orientation(g.in_view((0, 0, 1), frame)) == "vertical"
    front = g.view_frame((0, 0), (1, 0), (0, 1), (0, 0))
    assert g.diameter_points((0, 0, 30), (0, 0, 1), 20, front) is None          # a circle in the front view
    assert g.along_orientation((1, 0)) == "horizontal" and g.along_orientation((0.6, 0.8)) == "aligned"
    # two vertical edges' ends seen in the front view: the pair straight across, at the top for a + offset
    a = [(0, 0), (0, 20)]
    b = [(50, 0), (50, 20), (50, 5)]
    assert g.pick_pair(a, b, (1, 0), (0, 1)) == (1, 1)
    assert g.pick_pair(a, b, (1, 0), (0, -1)) == (0, 0)
    assert g.pick_pair([(0, 0)], [(3, 4), (1, 1)], None, (0, 1)) == (0, 1)
    # the line 10 sheet mm beyond the outline (box top 40) from points at y 20, view 1:2
    assert math.isclose(g.contour_offset("horizontal", [(0, 20), (50, 20)], (0, 0, 50, 40), 10, 0.5), 20)
    assert math.isclose(g.contour_offset("vertical", [(0, 0), (0, 20)], (-10, 0, 50, 40), -10, 1.0), -20)
    st = g.stack([(0, "horizontal", 10, 80), (1, "horizontal", 10, 30), (2, "vertical", 10, 5), (3, "horizontal",
                                                                                                -10, 9)])
    assert st == {1: 10, 0: 18, 2: 10, 3: -10}


def test_dimension_spec_by_model_objects():
    import pytest

    from kompas_mcp.tools_drawing import DimensionSpec
    s = DimensionSpec(of="topo:1:0123abcd:r3:0")
    assert s.kind == "diameter"
    assert DimensionSpec(kind="radius", of="topo:1:0123abcd:r3:0").kind == "radius"
    assert DimensionSpec(between=["topo:1:0123abcd:r3:0", "topo:1:0123abcd:r3:1"]).kind == "linear"
    assert "offset" not in DimensionSpec(p1=[0, 0, 0], p2=[1, 0, 0]).model_dump(exclude_none=True)
    with pytest.raises(ValueError):
        DimensionSpec(kind="angle", of="topo:1:0123abcd:r3:0")
    with pytest.raises(ValueError):
        DimensionSpec(kind="diameter", between=["topo:1:0123abcd:r3:0", "topo:1:0123abcd:r3:1"])
    with pytest.raises(ValueError):
        DimensionSpec(kind="linear")


def test_section_arrows_line_checks_wavy_and_half():
    """П.21: the look direction -> ICutLine.ArrowPos (s51: left-to-right with True looks DOWN — the SDK says the
    opposite, so every direction is pinned), the cutting line checks, the wavy outline, the half-section outline."""
    import math

    import pytest

    from kompas_mcp import dim_geometry as g
    right, left, up, down = [0, 0, 10, 0], [10, 0, 0, 0], [0, 0, 0, 10], [0, 10, 0, 0]
    assert g.arrow_pos(right, None) is True
    assert (g.arrow_pos(right, "down"), g.arrow_pos(right, "up")) == (True, False)
    assert (g.arrow_pos(left, "up"), g.arrow_pos(left, "down")) == (True, False)
    assert (g.arrow_pos(up, "right"), g.arrow_pos(up, "left")) == (True, False)
    assert (g.arrow_pos(down, "left"), g.arrow_pos(down, "right")) == (True, False)
    assert g.arrow_pos([0, 5, 30, 5, 30, -5, 70, -5], "up") is False          # the first segment decides
    for bad_look in ((right, "left"), (up, "down"), (right, "north")):
        with pytest.raises(ValueError):
            g.arrow_pos(*bad_look)
    g.check_cut_line([0, 5, 30, 5, 30, -5, 70, -5])
    for bad in ([0, 0, 1], [0, 0, 1, 1, 2], [0] * 18, [0, 0, 0, 0], [0, 0, 5, 0, 5, 0, 9, 9]):
        with pytest.raises(ValueError):
            g.check_cut_line(bad)
    w = g.wavy([15, 15], 9)
    rs = [math.hypot(w[k] - 15, w[k + 1] - 15) for k in range(0, len(w), 2)]
    assert len(rs) == 12 and min(rs) > 8.5 and max(rs) < 9.7 and len({round(r, 3) for r in rs}) == 2
    box = (0.0, -20.0, 60.0, 20.0)
    (r, s) = g.half_rect([0, 0, 60, 0], None, box)
    assert s == "below" and r[3] == 0 and r[1] < -20 and r[0] < 0 < 60 < r[2]
    (r, s) = g.half_rect([0, 0, 60, 0], "above", box)
    assert s == "above" and r[1] == 0 and r[3] > 20
    (r, s) = g.half_rect([30, -25, 30, 25], None, box)
    assert s == "right" and r[0] == 30 and r[2] > 60
    (r, s) = g.half_rect([30, -25, 30, 25], "left", box)
    assert s == "left" and r[2] == 30 and r[0] < 0
    for axis, side in (([0, 0, 10, 10], None), ([0, 0, 60, 0], "left"), ([30, 0, 30, 9], "below")):
        with pytest.raises(ValueError):
            g.half_rect(axis, side, box)


def test_projection_references_pass_the_sketch_check():
    """П.18: a projection's kind is known only after KOMPAS makes it, so the check before drawing lets the point
    suffixes of a line / circle / vertex through, and still refuses unknown ids."""
    import pytest

    from kompas_mcp.backends.com_sketch import POINT_INDEX, SketchOps, TakenNames
    from kompas_mcp.errors import KompasMcpError
    ents = [{"id": "kr", "type": "projection", "of": "topo:1:abcdef01:r1:2"},
            {"id": "o", "type": "circle", "xc": 0, "yc": 0, "r": 5}]
    ids, kinds, _ = SketchOps._sketch_validate(SketchOps(), ents, [
        {"type": "coincident", "a": "o:center", "b": "kr:start"}, {"type": "point_on", "a": "o:center", "b": "kr"}],
        [{"type": "horizontal", "a": "kr:end", "b": "o:center"}], TakenNames())
    assert ids == ["kr", "o"] and kinds["kr"] == "projection"
    assert POINT_INDEX["point"]["center"] == 0
    with pytest.raises(KompasMcpError):
        SketchOps._sketch_validate(SketchOps(), ents, [{"type": "coincident", "a": "o:center", "b": "zz:start"}],
                                   [], TakenNames())


def test_circle_of_centres_geometry_and_schema():
    """П.16 / Е2: the ⌀ through hole centres; holes off the circle and too few holes are refused."""
    import math

    import pytest

    from kompas_mcp import dim_geometry as g
    from kompas_mcp.tools_drawing import DimensionSpec
    pts = [(30 * math.cos(a), 30 * math.sin(a), 10.0) for a in (0, 1.2, 2.5, 4.0)]
    c, r = g.centres_circle(pts)
    assert r == pytest.approx(30) and all(abs(v - w) < 1e-9 for v, w in zip(c, (0, 0, 10), strict=True))
    with pytest.raises(ValueError, match="hole 3"):
        g.centres_circle([*pts[:3], (31, 0, 10)])
    with pytest.raises(ValueError):
        g.centres_circle(pts[:2])
    t = ["topo:1:0123abcd:r3:0"] * 3
    assert DimensionSpec(centres=t).kind == "diameter"
    with pytest.raises(ValueError):
        DimensionSpec(centres=t, of=t[0])
    with pytest.raises(ValueError):
        DimensionSpec(centres=t[:2])


def test_sketch_edit_names_a_drawn_object_and_its_sizes():
    """П.22 / gap В8: `edit` changes a drawn object in place; an unknown ref, a key its kind has not, a non-number
    and an empty edit are refused before the sketch is touched."""
    import pytest

    from kompas_mcp.backends.com_sketch import check_edits
    from kompas_mcp.errors import KompasMcpError
    kinds = {"x0": "line", "x1": "circle", "x2": "polygon"}
    check_edits([{"ref": "x1", "r": 12}, {"ref": "x0", "x2": 5, "y2": 0}], kinds)
    for bad, msg in (({"ref": "x9", "r": 1}, "no drawn object"), ({"ref": "x2", "count": 8}, "unknown"),
                     ({"ref": "x1", "r": "12"}, "numbers"), ({"ref": "x1"}, "nothing to change"),
                     ({"ref": "x1", "r": True}, "numbers")):
        with pytest.raises(KompasMcpError, match=msg):
            check_edits([bad], kinds)
