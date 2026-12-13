"""perf 91f8657 P2: sketch_create(model_points=true) — entities in model mm turned into the sketch's own axes."""

import math

import pytest

from kompas_mcp.backends.com_sketch import to_sketch
from kompas_mcp.errors import KompasMcpError

# a sketch on the face x = 2 with the normal +X: its x runs along -Z, its y along +Y, origin at (2, 0, 0)
FR = {"_o": [2.0, 0.0, 0.0], "_x": [0.0, 0.0, -1.0], "_y": [0.0, 1.0, 0.0], "_n": [1.0, 0.0, 0.0]}


def test_line_circle_polyline_go_into_the_sketch_axes():
    got = to_sketch([{"type": "line", "x1": 2, "y1": 17, "z1": 89, "x2": 2, "y2": 37, "z2": 89, "id": "a"},
                     {"type": "circle", "xc": 2, "yc": 5, "zc": -3, "r": 1.5},
                     {"type": "polyline", "points": [[2, 0, 0], [2, 1, -1]], "closed": False}], FR)
    assert got[0] == {"type": "line", "x1": -89, "y1": 17, "x2": -89, "y2": 37, "id": "a"}
    assert got[1] == {"type": "circle", "xc": 3, "yc": 5, "r": 1.5}
    assert got[2]["points"] == [[0, 0], [1, 1]] and got[2]["closed"] is False


def test_an_arc_by_three_points_keeps_its_sense_whatever_the_normal():
    # a half circle r 2 round (2, 0, 0) through z = +2: from y = 2 to y = -2
    e = {"type": "arc", "x1": 2, "y1": 2, "z1": 0, "xm": 2, "ym": 0, "zm": 2, "x2": 2, "y2": -2, "z2": 0}
    for fr in (FR, {**FR, "_x": [0.0, 0.0, 1.0], "_n": [-1.0, 0.0, 0.0]}):          # the mirrored frame too
        a = to_sketch([e], fr)[0]
        assert a["r"] == pytest.approx(2) and (a["xc"], a["yc"]) == pytest.approx((0, 0))
        sweep = (a["a2"] - a["a1"]) % 360 if a.get("ccw", True) else -((a["a1"] - a["a2"]) % 360)
        mid = math.radians(a["a1"] + sweep / 2)                                     # the middle of its sweep
        zm = (math.cos(mid) * fr["_x"][2])                                          # its model z
        assert zm == pytest.approx(1, abs=1e-9)                                     # on the side of (2, 0, 2)
        # protocol 60 (B55): the start stays the point given first, whichever way the arc goes
        s_ = math.radians(a["a1"])
        assert 2 * math.sin(s_) == pytest.approx(2, abs=1e-9)                       # y1 = 2: the given start


def test_off_the_plane_and_unknown_keys_are_refused():
    with pytest.raises(KompasMcpError, match="off the sketch's plane"):
        to_sketch([{"type": "circle", "xc": 3, "yc": 0, "zc": 0, "r": 1}], FR)
    with pytest.raises(KompasMcpError, match="missing"):
        to_sketch([{"type": "line", "x1": 2, "y1": 0, "x2": 2, "y2": 1}], FR)
    with pytest.raises(KompasMcpError, match="model_points"):
        to_sketch([{"type": "rect", "x": 0, "y": 0, "w": 1, "h": 1}], FR)
    with pytest.raises(KompasMcpError, match="one line"):
        to_sketch([{"type": "arc", "x1": 2, "y1": 0, "z1": 0, "xm": 2, "ym": 1, "zm": 0, "x2": 2, "y2": 2,
                    "z2": 0}], FR)
