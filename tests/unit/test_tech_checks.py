"""Plan 09 item 2.6: technology checks over face descriptors (tech.py); the live housing is in
tests/integration/test_p09_asm_checks.py."""

from kompas_mcp import tech
from kompas_mcp.findings_ru import TEXTS


def _plane(n, x0, x1, y0, y1, z0, z1):
    pts = [(x, y, z) for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)]
    return {"kind": "plane", "n": n, "p": pts[0], "pts": pts}


def test_wall_between_opposite_faces_and_not_across_air():
    outer = _plane((0, 1, 0), -50, 50, 30, 30, 0, 40)           # outer side, material at y < 30
    pocket = _plane((0, -1, 0), -28, 28, 28, 28, 0, 30)         # pocket wall, material at y > 28
    far = _plane((0, -1, 0), -50, 50, -30, -30, 0, 40)          # the other outer side: 60 mm of part
    got = tech.wall_candidates([outer, pocket, far], 4)
    assert [(g["faces"], g["thickness_mm"], g["what"]) for g in got] == [([0, 1], 2.0, "wall")]
    # two walls facing each other across air are a slot, not a wall
    a = _plane((1, 0, 0), 36, 36, -20, 20, 0, 30)
    b = _plane((-1, 0, 0), 40, 40, -20, 20, 0, 30)
    assert tech.wall_candidates([a, b], 10) == []
    assert tech.slot_candidates([a, b], 5)[0]["width_mm"] == 4


def test_faces_that_do_not_overlap_are_no_wall():
    a = _plane((0, 1, 0), 0, 10, 30, 30, 0, 10)
    b = _plane((0, -1, 0), 20, 30, 28, 28, 0, 10)               # 2 mm apart in y, but side by side in x
    assert tech.wall_candidates([a, b], 4) == []


def test_hole_near_a_face_and_a_tube():
    side = _plane((-1, 0, 0), -50, -50, -30, 30, 0, 40)
    hole = {"kind": "cyl", "r": 5, "axis": (0, 0, 1), "c": (-42, 0, 0), "concave": True, "full": True,
            "pts": [(-42 + dx, dy, z) for dx, dy in ((5, 0), (-5, 0), (0, 5), (0, -5)) for z in (20, 40)]}
    fillet = {**hole, "full": False, "r": 2}                     # a rounded corner is not a hole
    got = tech.wall_candidates([side, hole, fillet], 4)
    assert [(g["faces"], g["thickness_mm"], g["what"]) for g in got] == [([0, 1], 3.0, "hole_to_face")]
    outer = {"kind": "cyl", "r": 20, "axis": (1, 0, 0), "c": (0, 0, 0), "concave": False, "full": True,
             "pts": [(0, 20, 0), (60, 20, 0)]}
    bore = {"kind": "cyl", "r": 18.5, "axis": (-1, 0, 0), "c": (10, 0, 0), "concave": True, "full": True,
            "pts": [(0, 18.5, 0), (60, 18.5, 0)]}
    assert tech.wall_candidates([outer, bore], 2)[0]["thickness_mm"] == 1.5


def test_inner_radii_and_slot_floor():
    fillet = {"kind": "cyl", "r": 2, "axis": (0, 0, 1), "c": (-28, 26, 0), "concave": True, "full": False,
              "pts": [(-28, 28, 0), (-30, 26, 0), (-28, 28, 30), (-30, 26, 30)]}
    hole = {**fillet, "full": True}
    boss = {**fillet, "concave": False}
    assert tech.inner_radii([fillet, hole, boss], 3) == [{"face": 0, "radius_mm": 2, "depth_mm": 30}]
    assert tech.inner_radii([fillet], 2) == []
    a = _plane((1, 0, 0), 36, 36, -20, 20, 0, 30)
    b = _plane((-1, 0, 0), 40, 40, -20, 20, 0, 30)
    floor = _plane((0, 0, -1), 36, 40, -20, 20, 30, 30)
    end1 = _plane((0, 1, 0), 36, 40, -20, -20, 0, 30)
    end2 = _plane((0, -1, 0), 36, 40, 20, 20, 0, 30)
    joined = [end1, floor, end2]
    assert tech.pick_floor(joined) == [1]                       # the end walls face each other
    assert tech.slot_depth(a, b, floor) == 30


def test_codes_have_russian_texts():
    for c in ("WALL_THIN", "INNER_RADIUS_SMALL", "SLOT_DEEP"):
        assert TEXTS[c][0]


def test_neighbours_by_shared_edge_ends():
    a = _plane((1, 0, 0), 36, 36, -20, 20, 0, 30)
    floor = _plane((0, 0, -1), 36, 40, -20, 20, 30, 30)
    far = _plane((0, 0, 1), 36, 40, -20, 20, 40, 40)
    corner = {"kind": "plane", "n": (0, 1, 0), "p": (36, -20, 0), "pts": [(36, -20, 0)]}   # one common point only
    nb = tech.neighbours([a, floor, far, corner])
    assert nb.get(0) == {1} and 2 not in nb.get(1, set()) and 3 not in nb
