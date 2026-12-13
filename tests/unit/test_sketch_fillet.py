"""plan 09 П.22 (s61): rounded corners of a rect / polyline are computed without KOMPAS — sides shortened, one arc per
corner, always counter-clockwise; bad radii are refused before anything is drawn."""

import math

import pytest

from kompas_mcp.backends.com_sketch import CONSTRAINTS, check_keys, entity_fillet, fillet_corners, outline
from kompas_mcp.errors import KompasMcpError


def _on_arc(a, x, y):
    return abs(math.hypot(x - a["xc"], y - a["yc"]) - a["r"]) < 1e-9


def _arc_end(a, which):
    t = math.radians(a["a1" if which == 1 else "a2"])
    return a["xc"] + a["r"] * math.cos(t), a["yc"] + a["r"] * math.sin(t)


def test_a_rect_gets_four_arcs_that_meet_its_shortened_sides():
    segs, arcs = fillet_corners(*outline({"type": "rect", "x": 0, "y": 0, "w": 60, "h": 40}), 5.0)
    assert [tuple(round(v, 9) for v in s) for s in segs] == [(5, 0, 55, 0), (60, 5, 60, 35), (55, 40, 5, 40),
                                                              (0, 35, 0, 5)]
    assert [(round(a["xc"], 9), round(a["yc"], 9), a["in"], a["out"], a["left"]) for a in arcs] == [
        (55, 5, 0, 1, True), (55, 35, 1, 2, True), (5, 35, 2, 3, True), (5, 5, 3, 0, True)]
    for a in arcs:                     # a left turn: the arc starts at the end of side `in`, ends at `out`'s start
        assert math.dist(_arc_end(a, 1), segs[a["in"]][2:]) < 1e-9
        assert math.dist(_arc_end(a, 2), segs[a["out"]][:2]) < 1e-9


def test_a_right_turn_starts_on_the_side_after_it():
    segs, arcs = fillet_corners([(0, 0), (50, 0), (50, 30), (80, 30)], False, 4.0)
    assert len(segs) == 3 and [a["left"] for a in arcs] == [True, False]
    right = arcs[1]
    assert math.dist(_arc_end(right, 1), segs[2][:2]) < 1e-9 and math.dist(_arc_end(right, 2), segs[1][2:]) < 1e-9
    assert all(_on_arc(right, *p) for p in (segs[1][2:], segs[2][:2]))


def test_an_open_polyline_keeps_its_ends_and_a_straight_corner_gets_no_arc():
    segs, arcs = fillet_corners([(0, 0), (20, 0), (40, 0), (40, 30)], False, 3.0)
    assert segs[0][:2] == (0, 0) and segs[-1][2:] == (40, 30) and len(arcs) == 1


def test_bad_fillets_are_refused():
    with pytest.raises(KompasMcpError, match="does not fit"):
        entity_fillet({"type": "rect", "x": 0, "y": 0, "w": 8, "h": 40, "fillet": 5})
    with pytest.raises(KompasMcpError, match="radius > 0"):
        entity_fillet({"type": "rect", "x": 0, "y": 0, "w": 60, "h": 40, "fillet": 0})
    with pytest.raises(KompasMcpError, match="zero length"):
        fillet_corners([(0, 0), (0, 0), (5, 5)], False, 1.0)
    with pytest.raises(KompasMcpError, match="turns back"):
        fillet_corners([(0, 0), (20, 0), (5, 0)], False, 1.0)
    assert entity_fillet({"type": "rect", "x": 0, "y": 0, "w": 60, "h": 40}) is None
    check_keys([{"type": "polyline", "points": [[0, 0], [1, 0], [1, 1]], "fillet": 0.2}], [], [])
    assert CONSTRAINTS["midpoint"] == (20, "pc")


def test_open_contour_ends_are_found_with_their_gap():
    from kompas_mcp.backends.com_sketch import sketch_open_ends
    sq = [{"type": "line", "x1": 0, "y1": 0, "x2": 40, "y2": 0, "ref": "x0"},
          {"type": "line", "x1": 40, "y1": 0, "x2": 40, "y2": 20, "ref": "x1"},
          {"type": "line", "x1": 40, "y1": 20, "x2": 0, "y2": 20, "ref": "x2"},
          {"type": "line", "x1": 0, "y1": 19.5, "x2": 0, "y2": 0, "ref": "x3"}]
    ends = sketch_open_ends(sq)
    assert {(e["x"], e["y"]) for e in ends} == {(0.0, 20.0), (0.0, 19.5)}
    assert ends[0]["nearest_free_end"]["distance_mm"] == 0.5
    sq[3]["y1"] = 20
    assert sketch_open_ends(sq) == []
    assert sketch_open_ends([{"type": "circle", "xc": 0, "yc": 0, "r": 5, "ref": "x0"},
                             {"type": "line", "x1": 0, "y1": 0, "x2": 9, "y2": 0, "axis": True, "ref": "x1"}]) == []
