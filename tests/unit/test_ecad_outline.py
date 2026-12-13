"""IDF outlines into sketch entities and areas (plan 10-И, after s253)."""

import math
from pathlib import Path

import pytest

from kompas_mcp.ecad.idf import parse_board
from kompas_mcp.ecad.idf_lib import parse_library
from kompas_mcp.ecad.outline import OutlineError, board_area, loop_area, loop_entities, loops, package_entities

SAMPLES = Path(r"C:\Program Files\ASCON\KOMPAS-3D v25\Samples\ECAD_KOMPAS\3D")
needs_samples = pytest.mark.skipif(not SAMPLES.exists(), reason="KOMPAS samples are not installed")

SQUARE = [(0, 0.0, 0.0, 0.0), (0, 10.0, 0.0, 0.0), (0, 10.0, 10.0, 0.0), (0, 0.0, 10.0, 0.0), (0, 0.0, 0.0, 0.0)]


def test_square():
    ents = loop_entities(SQUARE)
    assert [e["type"] for e in ents] == ["line"] * 4 and loop_area(SQUARE) == pytest.approx(100)


def test_circle_360():
    c = [(0, 0.04, 0.0, 0.0), (0, -2.96, 0.0, 360.0)]          # Rele ECAP6
    assert loop_entities(c) == [{"type": "circle", "xc": 0.04, "yc": 0.0, "r": pytest.approx(3.0)}]
    assert loop_area(c) == pytest.approx(math.pi * 9)


def test_square_with_a_half_round_end():
    # 10 x 10 square whose right side is a half circle bulging out (counter-clockwise loop)
    lp = [(0, 0.0, 0.0, 0.0), (0, 10.0, 0.0, 0.0), (0, 10.0, 10.0, 180.0), (0, 0.0, 10.0, 0.0), (0, 0.0, 0.0, 0.0)]
    ents = loop_entities(lp)
    arc = ents[1]
    assert arc["type"] == "arc" and arc["ccw"] is True
    assert (arc["xc"], arc["yc"], arc["r"]) == (pytest.approx(10.0), pytest.approx(5.0), pytest.approx(5.0))
    assert loop_area(lp) == pytest.approx(100 + math.pi * 25 / 2)


def test_inward_arc_takes_area_away():
    lp = [(0, 0.0, 0.0, 0.0), (0, 10.0, 0.0, 0.0), (0, 10.0, 10.0, -180.0), (0, 0.0, 10.0, 0.0), (0, 0.0, 0.0, 0.0)]
    assert loop_entities(lp)[1]["ccw"] is False
    assert loop_area(lp) == pytest.approx(100 - math.pi * 25 / 2)


def test_open_loop_is_closed_and_two_points_refused():
    assert len(loop_entities(SQUARE[:-1])) == 4
    with pytest.raises(OutlineError, match="loop 0 has 2 points"):
        loop_entities([(0, -1.905, 1.27, 0.0), (0, -0.635, 1.27, 0.0)])


def test_board_area_takes_the_cut_outs_away():
    cut = [(1, 2.0, 2.0, 0.0), (1, 4.0, 2.0, 0.0), (1, 4.0, 4.0, 0.0), (1, 2.0, 4.0, 0.0), (1, 2.0, 2.0, 0.0)]
    assert board_area(SQUARE + cut) == pytest.approx(96)
    assert set(loops(SQUARE + cut)) == {0, 1}


@needs_samples
def test_mentor_outline_has_arcs_and_a_cut_out():
    b = parse_board(SAMPLES / "03_Demo_Mentor.emn")
    ls = loops(b.outline)
    assert set(ls) == {0, 1}
    kinds = [e["type"] for k in ls for e in loop_entities(ls[k])]
    assert kinds.count("arc") == 7
    assert 0 < board_area(b.outline) < loop_area(ls[0])


@needs_samples
def test_every_rele_package_makes_a_contour():
    for pkg in parse_library(SAMPLES / "Rele_board" / "PL_RELE.pro").values():
        assert loop_entities(pkg.outline) and loop_area(pkg.outline) > 0, pkg.package


def test_a_package_outline_of_no_area_becomes_its_box_or_is_left_out():
    """pass 66 F-A2: «DB15M/RA» of Digdemo is a line drawn there and back; the body broke the whole board."""
    ents, note = package_entities(SQUARE)
    assert len(ents) == 4 and note is None
    there_and_back = [(0, 0.0, 0.0, 0.0), (0, 10.0, 0.0, 0.0), (0, 10.0, 3.0, 0.0), (0, 10.0, 0.0, 0.0),
                      (0, 0.0, 0.0, 0.0)]
    ents, note = package_entities(there_and_back)
    assert note.startswith("no area: the box") and {(e["x1"], e["y1"]) for e in ents} == {(0, 0), (10, 0), (10, 3),
                                                                                           (0, 3)}
    ents, note = package_entities([(0, 0.0, 0.0, 0.0), (0, 10.0, 0.0, 0.0), (0, 0.0, 0.0, 0.0)])
    assert ents == [] and "left out" in note
