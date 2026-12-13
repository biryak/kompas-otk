"""Live, plan 09 item Л.9: tutorial lessons through part_sheet_metal — ASCON's «Азбука» lessons 7 «Корпус» and
8 «Планка» against ASCON's samples (read from a copy); ЮЗГУ МУ № 14 «Корпус» — test_p09_sheet_yuzgu.py. Split from
test_p09_sheet.py (perf 91f8657 P3: the longest module). Our own temporary parts only."""
# ruff: noqa: F811  (the fixture imported from p09_common is the tests' parameter)

import math
import os
import shutil
from pathlib import Path

import pytest
from p09_common import be  # noqa: F401  (fixture)

from kompas_mcp.errors import KompasMcpError

pytestmark = [pytest.mark.kompas,
              pytest.mark.skipif(os.environ.get("KOMPAS_INTEGRATION") != "1", reason="KOMPAS_INTEGRATION!=1")]


@pytest.fixture
def part(be):
    h = be.doc_create("part")["document"]["doc"]
    d = be._resolve(h)[0]
    yield h
    try:
        d.Close(0)
    except Exception:  # noqa: BLE001  (closed by the test after a save under a new handle)
        pass


def _vol(be, h):
    return be.inspect_model(h, ["mass"])["mass"]["volume_mm3"]


def _one(be, h, kind, at):
    return be.select(h, {"kind": kind, "at": at, "expect_count": 1})["candidates"][0]["topo"]


KORPUS = Path(r"C:\Program Files\ASCON\KOMPAS-3D v25\Tutorials\Азбука_КОМПАС-3D\7.Корпус\Корпус_результат.m3d")


@pytest.mark.skipif(not KORPUS.is_file(), reason="ASCON's tutorial sample is not installed")
def test_lesson_7_korpus_matches_ascons_sample(be, part, tmp_path):
    """Л.9, lesson 7 «Корпус» of «Азбука КОМПАС-3D» through part_sheet_metal: a 376 × 276 plate 1 mm (r 5, K 0.4),
    walls 76 mm (r 10) on its four edges, flanges 33 mm inward, the four corners closed «встык», «стык по кромке»,
    gap 1, onto the flanges — the volume, the box and the flat blank (size and area) equal those of ASCON's
    Корпус_результат.m3d, read from a COPY of it."""
    sample = tmp_path / "sample.m3d"
    shutil.copyfile(KORPUS, sample)   # kompas-closed: a copy of ASCON's sample in tmp_path
    sh = be.doc_open(str(sample), read_only=True)["document"]["doc"]
    try:
        want = be.inspect_model(sh, ["mass", "bbox", "unfold"])
    finally:
        be._resolve(sh)[0].Close(0)

    def edges(at):
        return [c["topo"] for c in be.select(part, {"kind": "edge", "at": at})["candidates"]]
    sk = be.sketch_create(part, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 376, "h": 276}])["created"][0]
    be.part_sheet_metal(part, "body", sketch=sk, thickness=1, radius=5, k_factor=0.4)
    be.part_sheet_metal(part, "bend", edges=edges([188, 0, 1]), length=76, angle=90, radius=10)
    be.part_sheet_metal(part, "bend", edges=edges([188, 276, 1]) + edges([0, 138, 1]) + edges([376, 138, 1]),
                        length=76, angle=90, radius=10)
    for at in ([188, -10, 87], [188, 286, 87], [-10, 138, 87], [386, 138, 87]):     # the walls' inner top edges
        be.part_sheet_metal(part, "bend", edges=edges(at), length=33, angle=90, radius=10)
    for cx, cy in ((376, 0), (0, 0), (0, 276), (376, 276)):
        ring = [f for f in be.select(part, {"kind": "face", "surface_type": "plane"})["candidates"]
                if abs(f["area_mm2"] - math.pi / 4 * (11 ** 2 - 10 ** 2)) < 0.1 and f["point"][2] < 50
                and abs(f["point"][0] - cx) < 15 and abs(f["point"][1] - cy) < 15]   # the point is ON the ring
        if (cx, cy) == (376, 0):
            # protocol 52 (lesson 13, S-14): closure=joint without cornering → error 54 with no word
            with pytest.raises(KompasMcpError) as e:
                be.part_sheet_metal(part, "corner", face=ring[0]["topo"], gap=1, closure="joint", extend=True)
            assert "cornering='border'" in e.value.hint, e.value
        target = ring[0]["topo"]
        if (cx, cy) == (376, 276):
            # protocols 52, 56 (lesson 13 step 7.18): «указать ребро замыкаемого угла» — an arc edge of the ring
            arcs = [e for e in be.select(part, {"kind": "edge", "curve_type": "arc"})["candidates"]
                    if abs(e["start"][0] - cx) < 15 and abs(e["start"][1] - cy) < 15 and e["start"][2] < 50]
            target = arcs[0]["topo"]
        c = be.part_sheet_metal(part, "corner", face=target, gap=1, closure="joint", cornering="border",
                                extend=True)
        assert c["sheet"]["gap_mm"] == 1 and c["sheet"]["extend"] is True
    path = str(tmp_path / "korpus.m3d")
    h = be.doc_save(part, path)["document"]["doc"]
    got = be.inspect_model(h, ["mass", "bbox", "unfold"])
    assert got["mass"]["volume_mm3"] == pytest.approx(want["mass"]["volume_mm3"], abs=0.05)
    assert got["bbox_mm"]["size"] == pytest.approx(want["bbox_mm"]["size"], abs=0.01)
    assert got["unfold"]["blank_mm"] == pytest.approx(want["unfold"]["blank_mm"], abs=0.01)
    assert got["unfold"]["blank_area_mm2"] == pytest.approx(want["unfold"]["blank_area_mm2"], abs=0.5)


PLANKA = KORPUS.parents[1] / "8.Планка" / "Планка_результат.m3d"


def _face_sketch(be, h, at, loops=(), circles=(), lines=(), arcs=()):
    """A sketch on the face at `at` from MODEL points — sketch_create(model_points=true) turns them into the face's
    own axes (perf 91f8657 P2: before, a probe sketch and an undo for the axes). loops: closed point lists, lines:
    point pairs, arcs: (start, a point on it, end)."""
    def ln(a, b):
        return {"type": "line", "x1": a[0], "y1": a[1], "z1": a[2], "x2": b[0], "y2": b[1], "z2": b[2]}
    geo = []
    for lp in loops:
        geo += [ln(lp[i], lp[(i + 1) % len(lp)]) for i in range(len(lp) if len(lp) > 2 else 1)]
    geo += [{"type": "circle", "xc": c[0], "yc": c[1], "zc": c[2], "r": r} for c, r in circles]
    geo += [ln(a, b) for a, b in lines]
    geo += [{"type": "arc", **{f"{k}{n}": v for n, p in (("1", a), ("m", m), ("2", b))
                               for k, v in zip("xyz", p, strict=True)}} for a, m, b in arcs]
    return be.sketch_create(h, _one(be, h, "face", at), geo, parametric=False, model_points=True)["created"][0]


@pytest.mark.skipif(not PLANKA.is_file(), reason="ASCON's tutorial sample is not installed")
def test_lesson_8_planka_matches_ascons_sample(be, part, tmp_path):
    """Л.9, lesson 8 «Планка» through part_sheet_metal: a 67 × 18 plate 0.3 mm (r 5, K 0.4); a bend placed on 14
    of its edge with a widening, a window in it; a centred bend shifted 5 inward and two more on its end (a hook);
    two closed stampings with their own radii; «Разогнуть», a cut across the flat bend zone, «Согнуть» both halves;
    a jog (подсечка) 0.5 inside with material added — the volume, the box, the centre of mass and the flat blank
    equal those of ASCON's Планка_результат.m3d, read from a COPY of it."""
    sample = tmp_path / "sample.m3d"
    shutil.copyfile(PLANKA, sample)   # kompas-closed: a copy of ASCON's sample in tmp_path
    sh = be.doc_open(str(sample), read_only=True)["document"]["doc"]
    try:
        want = be.inspect_model(sh, ["mass", "bbox", "unfold"])
    finally:
        be._resolve(sh)[0].Close(0)
    sm = be.part_sheet_metal
    sk = be.sketch_create(part, "XY", [{"type": "rect", "x": 0, "y": -18, "w": 67, "h": 18}])["created"][0]
    sm(part, "body", sketch=sk, thickness=0.3, radius=5, k_factor=0.4)
    b1 = sm(part, "bend", edges=[_one(be, part, "edge", [0, -9, 0.3])], length=12, angle=90, radius=1,
            place={"disposal": "right_width", "width": 14, "left": 4, "widen_right": 4})
    assert b1["sheet"]["place"]["disposal"] == "right_width" and b1["sheet"]["box_mm"][1] == pytest.approx(22)
    sm(part, "cut", sketch=_face_sketch(be, part, [-1.3, -5, 8], [[(-1.3, 4, 4.8), (-1.3, -2, 4.8), (-1.3, -2, 9.8),
                                                                    (-1.3, 4, 9.8)]]))
    v0 = _vol(be, part)
    b2 = sm(part, "bend", edges=[_one(be, part, "edge", [67, -9, 0.3])], length=0.5, angle=80, radius=0.5,
            place={"disposal": "centre", "width": 11, "left": 3.5, "right": 3.5, "offset": 5, "offset_type": "in"})
    assert b2["sheet"]["place"]["offset"] == 5 and _vol(be, part) < v0      # shifted inward: the plate shrinks
    sm(part, "bend", edges=[_one(be, part, "edge", [62.875, -9, 1.153])], length=5, angle=90, radius=1)
    sm(part, "bend", edges=[_one(be, part, "edge", [68.957, -9, 1.096])], length=5, angle=19, radius=1,
       reverse=True)
    s1 = sm(part, "stamp", sketch=_face_sketch(be, part, [30, -9, 0], [[(4, -14, 0), (58, -14, 0), (58, -4, 0),
                                                                       (4, -4, 0)]]),
            height=1, radii=[1, 1, 1], reverse=True)
    assert s1["sheet"]["radii_mm"] == [1, 1, 1]
    s2 = sm(part, "stamp", sketch=_face_sketch(be, part, [70.327, -9, 1.5454], circles=[((70.327, -9, 1.5454), 0.75)]),
            height=1, radii=[0.1, 0.1, 0.2], reverse=True)
    assert s2["sheet"]["radii_mm"] == pytest.approx([0.1, 0.1, 0.2])
    fixed = [65.5, -16.25, 0.3]
    st = sm(part, "straighten", edges=[_one(be, part, "face", [-0.919, -7, 0.381])], face=_one(be, part, "face", fixed))
    assert st["sheet"]["box_mm"][2] < 3                                   # the flange lies flat
    sm(part, "cut", sketch=_face_sketch(be, part, [-4, -9, 0.3], [[(-7, -7.5, 0.3), (-7, -10.5, 0.3), (1, -10.5, 0.3),
                                                                  (1, -7.5, 0.3)]]))
    zones = [_one(be, part, "face", [-0.88, y, 0]) for y in (-3.75, -12.25)]
    sm(part, "rebend", edges=zones, face=_one(be, part, "face", fixed))
    j = sm(part, "jog", sketch=_face_sketch(be, part, fixed, [[(64, 0, 0.3), (64, -18, 0.3)]]),
           face=_one(be, part, "face", fixed), angle=90, radius=0.5, length=0.5, measure="inside", add_material=True,
           keep_point=[66, -16, 0.3])
    assert j["sheet"]["jog_mm"] == 0.5 and j["sheet"]["measure"] == "inside"
    h = be.doc_save(part, str(tmp_path / "planka.m3d"))["document"]["doc"]
    got = be.inspect_model(h, ["mass", "bbox", "unfold"])
    assert got["mass"]["volume_mm3"] == pytest.approx(want["mass"]["volume_mm3"], abs=0.005)
    assert got["mass"]["center_mm"] == pytest.approx(want["mass"]["center_mm"], abs=0.001)
    assert got["bbox_mm"]["size"] == pytest.approx(want["bbox_mm"]["size"], abs=0.001)
    assert got["unfold"]["blank_mm"] == pytest.approx(want["unfold"]["blank_mm"], abs=0.01)
    assert got["unfold"]["blank_area_mm2"] == pytest.approx(want["unfold"]["blank_area_mm2"], abs=0.1)


def test_sheet_metal_operations_can_be_edited(be, part):
    """Lesson 8 step 46 «Редактирование операции» (re-pass): feature_edit showed `editable: []` for a bend and a
    stamping. Now the bend's angle / radius / length and the stamping's height / angle are edited in place."""
    sm = be.part_sheet_metal
    sk = be.sketch_create(part, "XY", [{"type": "rect", "x": 0, "y": -18, "w": 67, "h": 18}])["created"][0]
    sm(part, "body", sketch=sk, thickness=0.3, radius=5, k_factor=0.4)
    sm(part, "bend", edges=[_one(be, part, "edge", [0, -9, 0.3])], length=12, angle=90, radius=1)
    sm(part, "stamp", sketch=_face_sketch(be, part, [30, -9, 0], [[(20, -14, 0), (40, -14, 0), (40, -4, 0),
                                                                  (20, -4, 0)]]), height=1, radii=[1, 1, 1],
       reverse=True)
    tree = be.inspect_model(part, ["tree"])["tree"]
    bend = next(n["obj"] for n in tree if n["index"] == 3)
    stamp = next(n["obj"] for n in tree if n["index"] == 5)
    r = be.feature_set(part, bend, {"angle": 60, "length": 8})
    assert r["before"]["angle"] == 90 and r["after"]["angle"] == 60 and r["after"]["length"] == 8, r
    assert be.inspect_model(part, ["bbox"])["bbox_mm"]["size"][2] < 9, "the flange did not follow the new angle"
    r = be.feature_set(part, stamp, {"height": 2})
    assert r["before"]["height"] == 1 and r["after"]["height"] == 2, r
    with pytest.raises(Exception, match="cannot change"):
        be.feature_set(part, bend, {"thickness": 1})


@pytest.mark.parametrize("gap", [None, 0])
def test_a_bend_along_a_chain_without_gap_names_its_open_corners(be, part, gap):
    """Protocol 52 (ЮЗГУ, Y03): walls by a sketch profile along a chain of edges without gap left the corners open,
    ok and no word (only the flag corners_closed: false). With gap the corners close and nothing is said."""
    sm = be.part_sheet_metal
    sk = be.sketch_create(part, "XY", [{"type": "line", "x1": 0, "y1": 0, "x2": 120, "y2": 0}])["created"][0]
    sm(part, "body", sketch=sk, thickness=1, radius=1, k_factor=0.4, depth=80, mid_plane=True)
    prof = _face_sketch(be, part, [30, 0.5, 40], lines=[((0, 0, 40), (0, 30, 40))])
    edges = [_one(be, part, "edge", a) for a in ([0, 0, 0], [60, 0, 40], [120, 0, 0])]
    kw = {} if gap is None else {"gap": gap, "cornering": "border"}
    w = sm(part, "bend", sketch=prof, edges=edges, **kw)
    assert w["sheet"]["edges"] == 3 and w["sheet"]["corners_closed"] == (gap is not None), w["sheet"]
    said = any("left open" in x for x in w.get("warnings", []))
    assert said == (gap is None), w.get("warnings")
    if gap is None:                                    # an open chain of 3 edges: 2 corners between them
        assert any("the 2 corner(s) between the 3 edges" in x for x in w["warnings"]), w["warnings"]


def test_a_bend_around_a_closed_chain_counts_its_corners(be, part):
    """Protocol 60 (lesson 15, B14 [6]): walls round the 4 edges of a plate's top — «the 3 corner(s) between the 4
    edges are left open», and a closed chain has 4 (gap=0 then closed 4 × 100 mm³)."""
    sm = be.part_sheet_metal
    sk = be.sketch_create(part, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 100, "h": 60}])["created"][0]
    sm(part, "body", sketch=sk, thickness=1, radius=1, k_factor=0.4)
    top = 1.0                                          # the plate's top face
    prof = _face_sketch(be, part, [0, 30, 0.5], lines=[((0, 0, top), (0, 0, top + 30))])
    edges = [_one(be, part, "edge", a) for a in ([50, 0, top], [100, 30, top], [50, 60, top], [0, 30, top])]
    w = sm(part, "bend", sketch=prof, edges=edges)
    assert w["sheet"]["edges"] == 4, w["sheet"]
    assert any("the 4 corner(s) between the 4 edges" in x for x in w.get("warnings", [])), w.get("warnings")


def test_kompas_defaults_are_taken_and_named(be, part):
    """Protocol 52 (lessons 13, 14, ЮЗГУ: «остальное без изменений», «угол по умолчанию»): a body without radius /
    k_factor, a bend and a jog without angle / measure were refused (VALIDATION) where the KOMPAS dialog has
    defaults. Now KOMPAS's own (s173: a fresh body r 5, K 0.4; a fresh edge bend 90°; a jog «outside») are taken
    and named in the answer."""
    sm = be.part_sheet_metal
    sk = be.sketch_create(part, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 100, "h": 60}])["created"][0]
    b = sm(part, "body", sketch=sk, thickness=2)
    assert b["sheet"]["radius_mm"] == 5 and b["sheet"]["k_factor"] == pytest.approx(0.4), b["sheet"]
    assert "radius 5" in b["sheet"]["defaults"] and "k_factor 0.4" in b["sheet"]["defaults"], b["sheet"]
    top = _one(be, part, "face", [50, 30, 2])
    line = be.sketch_create(part, top, [{"type": "line", "x1": 50, "y1": 0, "z1": 2, "x2": 50, "y2": 60, "z2": 2}],
                            parametric=False, model_points=True)["created"][0]
    j = sm(part, "jog", sketch=line, face=_one(be, part, "face", [50, 30, 2]), length=3, keep_point=[75, 30, 2])
    assert j["sheet"]["measure"] == "outside" and "angle 90" in j["sheet"]["defaults"], j["sheet"]
    assert "measure outside" in j["sheet"]["defaults"] and "add_material=false" in j["sheet"]["note"], j["sheet"]
    e = sm(part, "bend", edges=[_one(be, part, "edge", [100, 30, 2])], length=10)
    assert "angle 90" in e["sheet"]["defaults"], e["sheet"]
    with pytest.raises(KompasMcpError, match="thickness"):
        sm(part, "body", sketch=sk)


@pytest.mark.parametrize("reverse", [False, True])
def test_a_flange_out_of_the_box_is_named(be, part, reverse):
    """Protocol 52 (ЮЗГУ 8.1, lesson 13 7.15): a flange on the OUTER top edge of a wall went outward (the box grew
    207 for 198), ok and no word. Now the answer warns with the axis and the ranges; inward (reverse) says nothing.
    On a flat sheet (the walls themselves) either side is a new height — no word either."""
    sm = be.part_sheet_metal
    sk = be.sketch_create(part, "XY", [{"type": "line", "x1": 0, "y1": 0, "x2": 120, "y2": 0}])["created"][0]
    sm(part, "body", sketch=sk, thickness=1, radius=1, k_factor=0.4, depth=80, mid_plane=True)
    prof = _face_sketch(be, part, [30, 0.5, 40], lines=[((0, 0, 40), (0, 30, 40))])
    w = sm(part, "bend", sketch=prof, edges=[_one(be, part, "edge", a) for a in ([0, 0, 0], [60, 0, 40],
                                                                                [120, 0, 0])], gap=0,
           cornering="border")
    assert not [x for x in w.get("warnings", []) if "outside the part's box" in x], w.get("warnings")
    f = sm(part, "bend", edges=[_one(be, part, "edge", [60, 30, 40])], length=8, angle=90, reverse=reverse)
    said = [x for x in f.get("warnings", []) if "outside the part's box" in x]
    grew = f["sheet"]["box_mm"][2] > 80 + 1e-3
    assert bool(said) == grew, (f["sheet"], said)
    assert grew != reverse, f["sheet"]            # protocol 52: the outer edge's default side is outward
    if said:
        assert "+Z" in said[0] and "reverse=true" in said[0], said


def test_a_stamping_names_its_bulge_side(be, part):
    """Protocol 52 (lesson 14, 8.28): a stamping's bulge went down, ok and no word (z min alone told it). Now the
    answer names the side against the sketch face; reverse gives the other one."""
    sm = be.part_sheet_metal
    sk = be.sketch_create(part, "XY", [{"type": "rect", "x": 0, "y": -18, "w": 67, "h": 18}])["created"][0]
    sm(part, "body", sketch=sk, thickness=0.3, radius=5, k_factor=0.4)
    sides = []
    for x0, rev in ((5, False), (40, True)):
        st = sm(part, "stamp", sketch=_face_sketch(be, part, [x0 + 10, -9, 0], [[
            (x0, -14, 0), (x0 + 20, -14, 0), (x0 + 20, -4, 0), (x0, -4, 0)]]), height=1, radii=[1, 1, 1],
            reverse=rev)
        sides.append(st["sheet"]["bulge"])
    assert sides[0] != sides[1] and all(("Z" in s_) for s_ in sides), sides
    assert sum("sketch face's side" in s_ for s_ in sides) == 1, sides
