"""Live, plan 09 item Л.9: ЮЗГУ МУ № 14 «Корпус» through part_sheet_metal (no ASCON sample). Its own module (perf
c606c7d P3: 275 s, a tenth of the set — with --dist loadfile it held test_p09_sheet_lessons' worker)."""

import math
import os

import pytest

pytestmark = [pytest.mark.kompas,
              pytest.mark.skipif(os.environ.get("KOMPAS_INTEGRATION") != "1", reason="KOMPAS_INTEGRATION!=1")]


@pytest.fixture(scope="module")
def be():
    from kompas_mcp.backends.com import ComBackend
    return ComBackend(gen=112)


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


def _face_box(be, h, at):
    """Min / max of a face's vertices, model mm."""
    from kompas_mcp.backends.com_sheet import face_points
    pts = face_points(be.resolve_topo(h, _one(be, h, "face", at)))
    return [min(p[i] for p in pts) for i in range(3)], [max(p[i] for p in pts) for i in range(3)]


def test_yuzgu_korpus_through_part_sheet_metal(be, part, tmp_path):
    """Л.9, ЮЗГУ МУ № 14 «Корпус» (S14) through part_sheet_metal — no ASCON sample: the sizes of the text and of
    the figures, the exact volumes where a step allows it, the rest pinned to this build (protocol
    tutorials/15-list-korpus-yuzgu.md). A line 298 at the mid-plane 198, t 1, r 1, K 0.4; walls 52 by a sketch
    profile along four edges, corners closed; corner tabs with a relief, jogs 3 and hems 180°; top flanges and
    lips, the short ones with two offsets 12; a ledge sloped 45°; a cut with holes, a closed and an open stamping,
    beads, louvers with a radius, two keyholes; the blank."""
    sm = be.part_sheet_metal
    sk = be.sketch_create(part, "XY", [{"type": "line", "x1": 0, "y1": 0, "x2": 298, "y2": 0}])["created"][0]
    b = sm(part, "body", sketch=sk, thickness=1, radius=1, k_factor=0.4, depth=198, mid_plane=True)
    assert b["sheet"]["mid_plane"] and _vol(be, part) == pytest.approx(298 * 198 * 1)
    # walls: the profile on the face across the first edge, from its end; the edges as a chain
    walls = sm(part, "bend", sketch=_face_sketch(be, part, [100, 0.5, 99], lines=[((0, 0, 99), (0, 52, 99))]),
               edges=[_one(be, part, "edge", a) for a in ([0, 0, 0], [149, 0, 99], [298, 0, 0], [149, 0, -99])],
               gap=0, cornering="border")
    assert walls["sheet"]["edges"] == 4 and walls["sheet"]["box_mm"] == pytest.approx([298, 52, 198])
    assert _vol(be, part) == pytest.approx(108546.144, abs=0.01)
    tab = {"disposal": "centre", "width": 20, "offset_type": "outline", "relief": "round", "relief_depth": 1,
           "relief_width": 2}
    for x, z in ((1, 99), (297, 99), (1, -99), (297, -99)):
        t = sm(part, "bend", edges=[_one(be, part, "edge", [x, 27, z])], length=20, angle=90, place=tab,
               reverse=True)
        assert t["sheet"]["box_mm"] == pytest.approx([298, 52, 198])            # inside the box
    assert t["sheet"]["place"]["relief"] == "round" and t["sheet"]["place"]["relief_width"] == 2
    for x, z in ((2, 87), (296, 87), (2, -87), (296, -87)):
        zl, zf = (z + 2, z + 6) if z > 0 else (z - 2, z - 6)                       # 12 from the tab's free end
        j = sm(part, "jog", sketch=_face_sketch(be, part, [x, 27, z], lines=[((x, 17, zl), (x, 37, zl))]),
               face=_one(be, part, "face", [x, 27, zf]), angle=90, length=3, measure="outside",
               keep_point=[x, 27, zf])
        assert j["sheet"]["kept_side_of_line"] == "keep_point"
        assert "add_material=false" in j["sheet"]["note"], j      # lesson 8 re-pass: said, not silent
    hem = {"disposal": "all", "offset_type": "in"}
    for x, z in ((5, 82), (293, 82), (5, -82), (293, -82)):
        for y in (37, 17):
            sm(part, "bend", edges=[_one(be, part, "edge", [x, y, z])], length=5, angle=180, place=hem)
    assert _vol(be, part) == pytest.approx(110729.857, abs=0.01)
    for z in (99, -99):                    # a top flange 8 inward, a lip 8 down on its free edge
        sm(part, "bend", edges=[_one(be, part, "edge", [149, 52, z])], length=8, angle=90, reverse=True)
        sm(part, "bend", edges=[_one(be, part, "edge", [149, 54, z - 10 if z > 0 else z + 10])], length=8,
           angle=90, reverse=True)
    for x in (0, 298):
        sm(part, "bend", edges=[_one(be, part, "edge", [x, 52, 0])], length=8, angle=90, reverse=True,
           place={"disposal": "two", "left": 12, "right": 12})
        sm(part, "bend", edges=[_one(be, part, "edge", [x + 10 if x == 0 else x - 10, 54, 0])], length=8,
           angle=90, reverse=True)
    slope = {"slope_left": 45, "slope_right": 45}
    for x in (12, 286):
        s1 = sm(part, "bend", edges=[_one(be, part, "edge", [x, 44, 0])], length=8, angle=90,
                place=dict(slope, disposal="all"))
    assert s1["sheet"]["place"]["slope_left"] == 45
    for z in (87, -87):
        sm(part, "bend", edges=[_one(be, part, "edge", [149, 44, z])], length=8, angle=90,
           place=dict(slope, disposal="two", left=12, right=12))
    assert len(be.select(part, {"kind": "face", "at": [18, 43, 0]})["candidates"]) == 1   # the ledge: inward
    v = _vol(be, part)
    assert v == pytest.approx(139056.947, abs=0.01)
    assert be.inspect_model(part, ["bbox"])["bbox_mm"]["size"] == pytest.approx([298, 54, 198])
    # a cut 50 × 25 with four holes Ø3.5 on the back wall: exactly that much material goes
    lo, hi = _face_box(be, part, [149, 27, -99])
    yc, x1 = (lo[1] + hi[1]) / 2, hi[0] - 30
    xc = x1 - 25
    sm(part, "cut", sketch=_face_sketch(
        be, part, [149, yc, -99], [[(x1, yc - 12.5, -99), (x1 - 50, yc - 12.5, -99), (x1 - 50, yc + 12.5, -99),
                                    (x1, yc + 12.5, -99)]],
        circles=[((xc + sx * 30, yc + sy * 17.5, -99), 1.75) for sx in (1, -1) for sy in (1, -1)]))
    assert v - _vol(be, part) == pytest.approx(50 * 25 + 4 * math.pi * 1.75 ** 2, abs=0.001)
    lo, hi = _face_box(be, part, [149, 0, 0])
    st = sm(part, "stamp", sketch=_face_sketch(be, part, [149, 0, 0], [[
        (lo[0] + 15, 0, lo[2] + 15), (hi[0] - 15, 0, lo[2] + 15), (hi[0] - 15, 0, hi[2] - 15),
        (lo[0] + 15, 0, hi[2] - 15)]]), height=3, radii=[0, 2, 2], reverse=True)
    assert st["sheet"]["radii_mm"] == [0, 2, 2]
    lo, hi = _face_box(be, part, [298, 27, 0])
    sm(part, "stamp", sketch=_face_sketch(be, part, [298, 27, 0], circles=[((298, (lo[1] + hi[1]) / 2, 0), 12.5)]),
       height=4, radii=[0, 2, 0], open_=True)
    lo, hi = _face_box(be, part, [149, 3, 0])                 # the stamping's bottom
    cx, cz, w, hh = (lo[0] + hi[0]) / 2, (lo[2] + hi[2]) / 2, hi[0] - lo[0], hi[2] - lo[2]
    segs = [tuple((cx + sx * w / 2 * (1 - d / (hh / 2)), 3, cz + sz * hh / 2 * (1 - d / (hh / 2))) for d in (10, 35))
            for sx in (1, -1) for sz in (1, -1)]
    ring = math.hypot(segs[0][1][0] - cx, segs[0][1][2] - cz) - 20
    bd = sm(part, "bead", sketch=_face_sketch(be, part, [149, 3, 0], circles=[((cx, 3, cz), ring)], lines=segs),
            height=2, radius=3, radii=[2])
    assert bd["sheet"]["radius_mm"] == 3 and bd["sheet"]["radii_mm"] == [2]
    lo, hi = _face_box(be, part, [149, 27, 99])
    lv = sm(part, "louver", sketch=_face_sketch(be, part, [149, 27, 99], lines=[
        ((lo[0] + 20 + 10 * i, lo[1] + 8, 99), (lo[0] + 20 + 10 * i, hi[1] - 12, 99)) for i in range(6)]),
        width=5, height=3, radius=3)
    assert lv["sheet"]["radius_mm"] == 3
    v = _vol(be, part)
    lo, hi = _face_box(be, part, [288, 0, 91])                # the bottom's frame round the stamping
    dx = math.sqrt(4 ** 2 - 1.8 ** 2)
    for sz in (1, -1):                                         # keyholes: Ø8 and a slot R1.8 to 10 from the edge
        zc, xe, xh = sz * (hi[2] - 6), hi[0] - 10, hi[0] - 18
        sm(part, "cut", sketch=_face_sketch(be, part, [288, 0, 91 * sz], arcs=[
            ((xh + dx, 0, zc + 1.8), (xh - 4, 0, zc), (xh + dx, 0, zc - 1.8)),
            ((xe, 0, zc + 1.8), (xe + 1.8, 0, zc), (xe, 0, zc - 1.8))],
            lines=[((xh + dx, 0, zc + 1.8), (xe, 0, zc + 1.8)), ((xh + dx, 0, zc - 1.8), (xe, 0, zc - 1.8))]))
    a = math.degrees(math.asin(1.8 / 4))
    key = 16 * math.pi * (360 - 2 * a) / 360 + 1.8 * dx + (8 - dx) * 3.6 + math.pi * 1.8 ** 2 / 2
    assert v - _vol(be, part) == pytest.approx(2 * key, abs=0.001)
    h = be.doc_save(part, str(tmp_path / "korpus.m3d"))["document"]["doc"]
    got = be.inspect_model(h, ["mass", "bbox", "unfold"])
    assert got["mass"]["volume_mm3"] == pytest.approx(138717.054, abs=0.01)
    assert got["bbox_mm"]["size"] == pytest.approx([301, 54, 200], abs=0.001)
    assert got["unfold"]["blank_mm"] == pytest.approx([459.59, 359.59], abs=0.01)


