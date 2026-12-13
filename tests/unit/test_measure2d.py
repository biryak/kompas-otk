"""R3 blocker 14: exact 2D distances between drawn objects (kompas_mcp.measure2d) — no KOMPAS."""

import math

import pytest

from kompas_mcp.measure2d import arc, distance, point, segment


def test_points_and_segments():
    assert distance(point(0, 0), point(3, 4))[0] == pytest.approx(5)
    assert distance(point(5, 2), segment(0, 0, 10, 0))[0] == pytest.approx(2)
    assert distance(segment(0, 0, 10, 0), segment(12, 3, 20, 3))[0] == pytest.approx(math.hypot(2, 3))
    d, a, b = distance(segment(0, 0, 10, 10), segment(0, 10, 10, 0))
    assert d == 0 and a == pytest.approx((5, 5))


def test_lesson_ch1_22_number():
    # lessons 22/1, 32/10 Ч1.22: 3 − 2 / tg 60° = 1,845299 — a vertical line x = 0 and a line through (3, 0) at 60°
    # seen from the point where the 60° line meets y = 2
    x = 3 - 2 / math.tan(math.radians(60))
    assert distance(segment(0, 0, 0, 10), point(x, 2))[0] == pytest.approx(1.845299, abs=1e-6)


def test_circles_and_arcs():
    assert distance(arc(0, 0, 10), arc(30, 0, 5))[0] == pytest.approx(15)
    assert distance(arc(0, 0, 10), arc(0, 0, 4))[0] == pytest.approx(6)                 # one centre
    assert distance(arc(0, 0, 10), arc(15, 0, 10))[0] == 0                              # they cross
    assert distance(arc(0, 0, 10), segment(-20, 15, 20, 15))[0] == pytest.approx(5)
    assert distance(arc(0, 0, 10), segment(-20, 5, 20, 5))[0] == 0                       # the line cuts it
    # an upper half arc and a line below it: the nearest points are the arc's ends
    upper = arc(0, 0, 10, 0, 180)
    assert distance(upper, segment(-20, -3, 20, -3))[0] == pytest.approx(3)
    assert distance(upper, point(0, -10))[0] == pytest.approx(math.hypot(10, 10))


def test_clockwise_arc_is_the_other_part():
    lower_cw = arc(0, 0, 10, 0, 180, ccw=False)               # from 0° clockwise to 180°: the lower half
    assert distance(lower_cw, point(0, -12))[0] == pytest.approx(2)
    assert distance(lower_cw, point(0, 12))[0] == pytest.approx(math.hypot(10, 12))
