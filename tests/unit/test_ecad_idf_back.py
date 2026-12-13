"""IDF back to ECAD (plan 10-И П4): sketch edges into IDF loops, placement matrices back (no KOMPAS)."""
import math

import pytest

from kompas_mcp.backends.com_ecad import placement_matrix
from kompas_mcp.ecad.idf import Board, Hole, Placement, parse_board
from kompas_mcp.ecad.idf_back import Edge, LoopError, arc_edge, chain, local, outline_points, placement, tilted
from kompas_mcp.ecad.idf_write import write_board
from kompas_mcp.ecad.outline import board_area, loop_entities, loops


def _rect(x0, y0, x1, y1):
    return [Edge(x0, y0, x1, y0), Edge(x1, y0, x1, y1), Edge(x1, y1, x0, y1), Edge(x0, y1, x0, y0)]


def test_rectangle_in_any_order_and_direction_is_loop0_ccw():
    e = _rect(0, 0, 74, 44)
    mixed = [e[2].reversed(), e[0], e[3], e[1].reversed()]
    pts = outline_points(mixed)
    assert {p[0] for p in pts} == {0}
    assert len(pts) == 5 and pts[0][1:3] == pts[-1][1:3]
    assert board_area(pts) == pytest.approx(74 * 44)
    s = sum(a[1] * b[2] - b[1] * a[2] for a, b in zip(pts, pts[1:], strict=False))
    assert s > 0                                   # counter-clockwise


def test_cut_out_is_loop1_clockwise_and_area_subtracts():
    pts = outline_points(_rect(0, 0, 100, 50) + _rect(10, 10, 20, 20))
    ls = loops(pts)
    assert set(ls) == {0, 1}
    c = ls[1]
    assert sum(a[1] * b[2] - b[1] * a[2] for a, b in zip(c, c[1:], strict=False)) < 0
    assert board_area(pts) == pytest.approx(5000 - 100)


def test_rounded_corner_arc_keeps_area():
    # 40 x 20 with one corner (40, 20) rounded r=5: KOMPAS arc centre (35, 15), 0 -> 90, counter-clockwise
    edges = [Edge(0, 0, 40, 0), Edge(40, 0, 40, 15), arc_edge(35, 15, 5, 0, 90, clockwise=False),
             Edge(35, 20, 0, 20), Edge(0, 20, 0, 0)]
    pts = outline_points(edges)
    assert board_area(pts) == pytest.approx(800 - 25 + math.pi * 25 / 4, rel=1e-9)
    assert any(abs(p[3] - 90) < 1e-9 for p in pts)
    ents = loop_entities(loops(pts)[0])               # the import reads it back as the same arc
    arc = next(e for e in ents if e["type"] == "arc")
    assert (arc["xc"], arc["yc"], arc["r"]) == pytest.approx((35, 15, 5))


def test_clockwise_kompas_arc_walked_backwards():
    e = arc_edge(0, 0, 10, 90, 0, clockwise=True)     # from (0, 10) to (10, 0) clockwise: -90
    assert (e.x0, e.y0, e.x1, e.y1) == pytest.approx((0, 10, 10, 0), abs=1e-12)
    assert e.sweep == pytest.approx(-90)
    assert e.reversed().sweep == pytest.approx(90)


def test_circle_cut_out_and_circle_board():
    pts = outline_points(_rect(0, 0, 50, 50), [(25, 25, 5)])
    assert board_area(pts) == pytest.approx(2500 - math.pi * 25)
    only = outline_points([], [(0, 0, 10)])
    assert only[1][3] == 360 and board_area(only) == pytest.approx(math.pi * 100)


def test_open_contour_is_named():
    with pytest.raises(LoopError, match="open at"):
        chain([Edge(0, 0, 10, 0), Edge(10, 0, 10, 10)])


@pytest.mark.parametrize("rot", [0, 37.5, 90, 270])
@pytest.mark.parametrize("top", [True, False])
def test_placement_matrix_round_trip(rot, top):
    t = 1.6
    m = placement_matrix(12.5, -3.25, t + 0.2 if top else -0.2, rot, top)
    x, y, z, r, side = placement(m, t)
    assert (x, y, z) == pytest.approx((12.5, -3.25, 0.2))
    assert r == pytest.approx(rot) and side == ("TOP" if top else "BOTTOM")
    assert not tilted(m)


def test_local_undoes_a_moved_unit():
    board = placement_matrix(100, 50, 7, 30, True)             # the whole unit moved and turned
    comp_local = placement_matrix(10, 5, 1.6, 45, True)
    # the component's world matrix = local · board (row vectors)
    def mul(a, b):
        return [sum(a[i * 4 + k] * b[k * 4 + j] for k in range(4)) for i in range(4) for j in range(4)]
    world = mul(comp_local, board)
    back = local(world, board)
    assert back == pytest.approx(comp_local, abs=1e-9)


def test_tilted_component():
    m = placement_matrix(0, 0, 0, 0, True)
    m[8:11] = [0.0, math.sin(0.1), math.cos(0.1)]
    assert tilted(m)


def test_written_board_parses_back(tmp_path):
    pts = outline_points(_rect(0, 0, 74, 44))
    b = Board("PL", "THOU", 1.6256, pts, [Hole(0.9, 21.59, 27.94, "PTH")],
              [Placement("R0805", "10k", "R1", 10, 5, 0, 90, "TOP")], [])
    f = write_board(b, tmp_path / "b.emn", units="THOU")
    r = parse_board(f)
    assert r.thickness_mm == pytest.approx(1.6256, abs=1e-6)
    assert board_area(r.outline) == pytest.approx(74 * 44, rel=1e-6)
    assert r.holes[0].plating == "PTH" and r.placements[0].refdes == "R1"
