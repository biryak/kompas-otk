"""Plan 09 item 2.5: profiles of the typical elements by the ГОСТ tables (gost_build.py) and «size not in row»."""

import math

import pytest

from kompas_mcp import gost_build as gb
from kompas_mcp import review
from kompas_mcp.errors import KompasMcpError
from kompas_mcp.findings_ru import FIX, TEXTS


def _closed_area(segs):
    pts = []
    for a, b in zip(segs, segs[1:] + segs[:1], strict=True):
        assert math.dist(a["q"], b["p"]) < 1e-9, (a, b)
    for s in segs:
        if s["type"] == "line":
            pts.append(s["p"])
            continue
        a1, a2 = s["a1"], s["a2"]
        if a2 < a1:
            a2 += 360
        for i in range(200):
            t = math.radians(a1 + (a2 - a1) * i / 200)
            pts.append((s["c"][0] + s["r"] * math.cos(t), s["c"][1] + s["r"] * math.sin(t)))
    return sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1], strict=True)) / 2


def test_groove_by_table_is_closed_and_follows_polynom():
    sz = gb.groove_sizes(40, 1, None)
    assert (sz["b"], sz["h"], sz["rr"], sz["rr1"]) == (3, 0.3, 1, 0.5) and "8820" in sz["name"]
    segs = gb.profile(sz["shape"], 20, sz["h"], sz["b"], sz["rr"], sz["rr1"])
    assert _closed_area(segs) > 0                     # counter-clockwise, no gap between segments
    # the 45° flank of POLYNOM's исп. 1 ends on the surface at b + h from the shoulder
    assert max(max(s["p"][0], s["q"][0]) for s in segs) == pytest.approx(3.3)
    # nothing below the groove bottom
    assert min(min(s["p"][1], s["q"][1]) for s in segs) == pytest.approx(19.7)
    t = gb.profile("tangent", 20, 0.3, 3, 1)
    assert _closed_area(t) > 0
    line = next(s for s in t if s["type"] == "line" and s["q"] == (3, 20))
    arc = next(s for s in t if s["type"] == "arc")
    v = (line["q"][0] - line["p"][0], line["q"][1] - line["p"][1])
    rad = (line["p"][0] - arc["c"][0], line["p"][1] - arc["c"][1])
    assert abs(v[0] * rad[0] + v[1] * rad[1]) < 1e-9     # the flank is tangent to the arc


def test_undercut_types_and_face_check():
    t1 = gb.undercut_sizes("M20x1.5", 20, "1")
    assert t1["df"] == 17.8 and t1["h"] == pytest.approx(1.1) and t1["shape"] == "flank"
    t2 = gb.undercut_sizes("M20x1.5", 20, "2")
    assert t2["shape"] == "trapezoid" and t2["rr"] == 2.5
    for sz in (t1, t2):
        assert _closed_area(gb.profile(sz["shape"], 10, sz["h"], sz["b"], sz["rr"], sz["rr1"])) > 0
    with pytest.raises(KompasMcpError, match="needs a shaft"):
        gb.undercut_sizes("M20x1.5", 24, "1")


def test_keyway_length_row_and_slot():
    sz = gb.keyway_sizes(32, 40)
    assert (sz["b"], sz["t1"], sz["warnings"]) == (10, 5.0, [])
    assert gb.keyway_sizes(32, 41)["warnings"]
    with pytest.raises(KompasMcpError, match="lengths"):
        gb.keyway_sizes(32, 200)
    assert _closed_area(gb.slot(0, 40, 10)) == pytest.approx(30 * 10 + math.pi * 25, rel=1e-3)


def test_mirrored_sketch_keeps_arcs_counter_clockwise():
    ents = gb.to_sketch(gb.slot(10, 40, 10), lambda a, b: (-a, b))
    arcs = [e for e in ents if e["type"] == "arc"]
    assert all(e["ccw"] for e in arcs)
    left = next(e for e in arcs if e["xc"] == -45)       # the far end, mirrored to the left
    assert (left["a1"], left["a2"]) == (90, 270)


def test_profile_that_does_not_fit_is_refused():
    with pytest.raises(KompasMcpError, match="do not fit"):
        gb.profile("flank", 20, 0.3, 0.5, 1, 0.5)


def test_size_not_in_row():
    fs = review.normal_size_findings([
        {"name": "L", "value": 47.3, "expression": "47.3", "note": "Длина"},
        {"name": "D", "value": 40.0, "expression": "40", "note": "Диаметр"},
        {"name": "D2", "value": 47.3, "expression": "D+7.3", "note": ""},          # an expression
        {"name": "n", "value": 7.0, "expression": "7", "note": ""},                 # a count
        {"name": "B", "value": 62.0, "expression": "62", "note": "по подшипнику 6206"},
        {"name": "req_mass_max_kg", "value": 1.3, "expression": "1.3", "note": ""}])
    assert len(fs) == 1 and fs[0]["code"] == "SIZE_NOT_IN_ROW"
    assert [s["name"] for s in fs[0]["sizes"]] == ["L"] and fs[0]["sizes"][0]["above"] == 48
    assert "SIZE_NOT_IN_ROW" in TEXTS and "SIZE_NOT_IN_ROW" in FIX
