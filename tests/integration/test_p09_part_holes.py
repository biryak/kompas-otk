"""Live, plan 09 (split from test_p09_frequent, 02.12.2026): holes, threads and ГОСТ elements of a part - hole forms,
holes on a cylinder, a cone and a side face, grooves, undercuts and keyways, the start face of a thread. Our own
temporary documents only."""
# ruff: noqa: F811  (the fixtures imported from p09_common are the tests' parameters)

import math
import os

import pytest
from p09_common import _volume, be, opened  # noqa: F401  (fixtures)

pytestmark = [pytest.mark.kompas,
              pytest.mark.skipif(os.environ.get("KOMPAS_INTEGRATION") != "1", reason="KOMPAS_INTEGRATION!=1")]


def test_hole_forms_and_holes_on_a_cylinder(be, opened):
    """П.20 / gaps Г2, Г10 (5 lessons): counterbores, countersinks and cones were sketch cuts, and a hole on a
    cylindrical face was refused. Each is a hole feature, read back in `holes` with its form and sizes."""
    import math
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": -60, "y": -20, "w": 120, "h": 40}])
    be.part_extrude(h, sk["created"][0], depth=20)

    def top():
        return be.select(h, {"kind": "face", "surface_type": "plane", "extreme": "max_z", "expect_count": 1}
                         )["candidates"][0]["topo"]
    v0 = _volume(be, h)
    be.part_hole(h, top(), at=[-40, 0], diameter=6.6, through=True, form="counterbore",
                 counterbore={"diameter": 11, "depth": 6.5}, name="Под винт")
    want = math.pi / 4 * (6.6 ** 2 * 20 + (11 ** 2 - 6.6 ** 2) * 6.5)
    assert abs(v0 - _volume(be, h) - want) < 1.0
    be.part_hole(h, top(), at=[0, 0], diameter=6.6, through=True, form="countersink",
                 countersink={"diameter": 13, "angle": 90})
    be.part_hole(h, top(), at=[40, 0], diameter=6, depth=12, form="cone", cone={"diameter": 10, "angle": 60})
    with pytest.raises(Exception) as e:
        be.part_hole(h, top(), at=[20, 0], diameter=6, through=True, form="counterbore")
    assert "needs" in str(e.value)
    holes = {x["name"]: x for x in be.inspect_model(h, ["holes"])["holes"]}
    assert holes["Под винт"]["form"] == "counterbore" and holes["Под винт"]["counterbore"] == {
        "diameter": 11.0, "depth": 6.5}, holes
    assert sorted(x.get("form") for x in holes.values()) == ["cone", "counterbore", "countersink"], holes
    # a radial hole in a bush
    b = be.doc_create("part")["document"]["doc"]
    opened.append(b)
    s2 = be.sketch_create(b, "XY", [{"type": "circle", "xc": 0, "yc": 0, "r": 20}])
    be.part_extrude(b, s2["created"][0], depth=60)
    cyl = be.select(b, {"kind": "face", "surface_type": "cylinder", "at": [20, 0, 30], "expect_count": 1}
                    )["candidates"][0]["topo"]
    r = be.part_hole(b, cyl, at=[20, 0, 30], diameter=6, depth=10, end="flat")
    c = r["receipt"]["removed_centroid_mm"]
    assert abs(c[1]) < 0.05 and abs(c[2] - 30) < 0.05 and 14 < c[0] < 20, c        # radial, at z=30
    assert len(be.inspect_model(b, ["holes"])["holes"]) == 1


def _removed_by_revolve(segs, r):
    """Pappus: the volume a revolved cut profile removes from a cylinder of radius r (the part of it below r)."""
    pts = []
    for s in segs:
        if s["type"] == "line":
            pts.append(s["p"])
            continue
        a1, a2 = s["a1"], s["a2"] + (360 if s["a2"] < s["a1"] else 0)
        pts += [(s["c"][0] + s["r"] * math.cos(math.radians(a1 + (a2 - a1) * i / 400)),
                 s["c"][1] + s["r"] * math.sin(math.radians(a1 + (a2 - a1) * i / 400))) for i in range(400)]
    clip = []                                         # Sutherland–Hodgman against rho <= r
    for p, q in zip(pts, pts[1:] + pts[:1], strict=True):
        if p[1] <= r:
            clip.append(p)
        if (p[1] - r) * (q[1] - r) < 0:
            t = (r - p[1]) / (q[1] - p[1])
            clip.append((p[0] + t * (q[0] - p[0]), r))
    a = cy = 0.0
    for (x1, y1), (x2, y2) in zip(clip, clip[1:] + clip[:1], strict=True):
        c = x1 * y2 - x2 * y1
        a += c / 2
        cy += (y1 + y2) * c / 6
    return 2 * math.pi * abs(cy)                       # 2π · A · ȳ = 2π · |∫ y dA|


def test_groove_undercut_and_keyway_by_gost_in_one_call_each(be, opened):
    """Plan 09 п. 2.5: a shaft gets a grinding groove (ГОСТ 8820 исп. 1), a thread undercut (ГОСТ 10549 тип 1) and a
    keyway (ГОСТ 23360) — one call each, sized by the server's tables; the removed volume matches the profile of
    POLYNOM's method, the keyway sits on +Y at the offset asked. A size outside ГОСТ 6636 Ra40 is named."""
    from kompas_mcp import gost_build as gb
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    pts = [[0, 0], [150, 0], [150, 10], [120, 10], [120, 16], [60, 16], [60, 25], [50, 25], [50, 20], [0, 20]]
    sk = be.sketch_create(h, "XY", [{"type": "polyline", "closed": True, "points": pts}])["created"][0]
    be.part_revolve(h, sk, axis="X", name="Вал")

    def cyl(x, r):
        return be.select(h, {"kind": "face", "surface_type": "cylinder", "at": [x, r, 0], "expect_count": 1}
                         )["candidates"][0]["topo"]
    v0 = _volume(be, h)
    g = be.part_gost_element(h, "groove", cyl(25, 20), end="right")
    sz = g["gost"]["sizes"]
    assert (sz["b"], sz["h"], g["gost"]["source"]["standard"]) == (3, 0.3, "ГОСТ 8820-69"), g["gost"]
    want = _removed_by_revolve(gb.profile("flank", 20, 0.3, 3, 1, 0.5), 20)
    v1 = _volume(be, h)
    assert abs(v0 - v1 - want) < 0.01 * want, (v0 - v1, want)
    u = be.part_gost_element(h, "undercut", cyl(135, 10), end="left", thread="M20x1.5")
    us = gb.undercut_sizes("M20x1.5", 20, "1")
    want = _removed_by_revolve(gb.profile("flank", 10, us["h"], us["b"], us["rr"], us["rr1"]), 10)
    v2 = _volume(be, h)
    assert abs(v1 - v2 - want) < 0.01 * want and u["gost"]["sizes"]["df"] == 17.8, (v1 - v2, want)
    k = be.part_gost_element(h, "keyway", cyl(90, 16), end="left", length=40, offset=10)
    assert k["gost"]["sizes"]["x_from"] == 70 and not k.get("warnings"), k["gost"]
    b0, a0 = k["receipt"]["metrics_before"], k["receipt"]["metrics_after"]
    dv = b0["volume_mm3"] - a0["volume_mm3"]
    want = sum((math.sqrt(256 - z * z) - 11) * 0.01 * (30 + 2 * math.sqrt(25 - z * z))
               for z in (-5 + 0.01 * (i + 0.5) for i in range(1000)))      # (cap height) × (slot length at z) dz
    assert abs(dv - want) < 0.01 * want, (dv, want)
    cy = [(b0["volume_mm3"] * b0["center_mm"][i] - a0["volume_mm3"] * a0["center_mm"][i]) / dv for i in range(3)]
    assert cy[1] > 11 and abs(cy[0] - 90) < 0.5 and abs(cy[2]) < 0.05, cy
    names = [t["name"] for t in be.inspect_model(h, ["tree"])["tree"]]
    assert any("8820" in n for n in names) and any("23360" in n for n in names), names
    with pytest.raises(Exception, match="does not fit"):
        be.part_gost_element(h, "keyway", cyl(90, -16), length=56, offset=10)
    be.variables_set(h, [{"name": "Lb", "value": 47.3, "note": "Длина бурта"}])
    from kompas_mcp import review
    fs = review.findings(be.inspect_model(h, review.REVIEW_NEEDS))
    hit = [f for f in fs if f["code"] == "SIZE_NOT_IN_ROW"]
    assert hit and hit[0]["sizes"][0]["name"] == "Lb", fs
    # refused: a bore (a bush about X) and a cylinder whose axis is not X (perf 0689cb6 P3; one part, 3919e27)
    b = be.doc_create("part")["document"]["doc"]
    opened.append(b)
    s2 = be.sketch_create(b, "XY", [{"type": "polyline", "closed": True,
                                     "points": [[0, 10], [40, 10], [40, 20], [0, 20]]}])["created"][0]
    be.part_revolve(b, s2, axis="X")
    s3 = be.sketch_create(b, "XY", [{"type": "circle", "xc": 20, "yc": 0, "r": 3}])["created"][0]
    be.part_extrude(b, s3, depth=30)                                   # a boss along Z through the bush

    def face(at):
        return be.select(b, {"kind": "face", "surface_type": "cylinder", "at": at, "expect_count": 1}
                         )["candidates"][0]["topo"]
    with pytest.raises(Exception, match="bore"):
        be.part_gost_element(b, "groove", face([30, 10, 0]))
    with pytest.raises(Exception, match="not the model X axis"):
        be.part_gost_element(b, "groove", face([23, 0, 25]))


def test_a_thread_can_start_from_a_chosen_end_face(be, opened):
    """П.33 / gap Г25 (s106): IThread.InitialBorder — part_thread_rib_draft(kind=thread, start=<end face>) starts the
    cosmetic thread there; a cylinder as the start is refused."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 40, "h": 10},
                                    {"type": "line", "x1": 0, "y1": 0, "x2": 40, "y2": 0, "axis": True}])["created"][0]
    be.part_revolve(h, sk, axis="X")
    cyl = be.select(h, {"kind": "face", "surface_type": "cylinder", "expect_count": 1})["candidates"][0]["topo"]
    end = be.select(h, {"kind": "face", "surface_type": "plane", "extreme": "max_x", "expect_count": 1}
                    )["candidates"][0]["topo"]
    with pytest.raises(Exception) as e:
        be.part_thread_rib_draft(h, "thread", face=cyl, thread="M20", length=15, start=cyl)
    assert "planar end face" in str(e.value)
    cyl = be.select(h, {"kind": "face", "surface_type": "cylinder", "expect_count": 1})["candidates"][0]["topo"]
    end = be.select(h, {"kind": "face", "surface_type": "plane", "extreme": "max_x", "expect_count": 1}
                    )["candidates"][0]["topo"]
    r = be.part_thread_rib_draft(h, "thread", face=cyl, thread="M20", length=15, start=end)
    assert r["threads"][0]["length_mm"] == pytest.approx(15)


def test_a_thread_start_face_must_touch_its_cylinder(be, opened):
    """backlog-next A5 (perf 4c29b41): the thread on the Ø10 step of a stepped shaft cannot start from the far end
    face of the Ø20 step — it does not touch that cylinder."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "polyline", "closed": True, "points": [
        [0, 0], [0, 10], [20, 10], [20, 5], [40, 5], [40, 0]]},
        {"type": "line", "x1": 0, "y1": 0, "x2": 40, "y2": 0, "axis": True}])["created"][0]
    be.part_revolve(h, sk, axis="X")
    small = be.select(h, {"kind": "face", "surface_type": "cylinder", "radius_mm": 5, "expect_count": 1}
                      )["candidates"][0]["topo"]
    far = be.select(h, {"kind": "face", "surface_type": "plane", "extreme": "min_x", "expect_count": 1}
                    )["candidates"][0]["topo"]
    with pytest.raises(Exception) as e:
        be.part_thread_rib_draft(h, "thread", face=small, thread="M10", length=10, start=far)
    assert "does not touch" in str(e.value)
    small = be.select(h, {"kind": "face", "surface_type": "cylinder", "radius_mm": 5, "expect_count": 1}
                      )["candidates"][0]["topo"]
    near = be.select(h, {"kind": "face", "surface_type": "plane", "extreme": "max_x", "expect_count": 1}
                     )["candidates"][0]["topo"]
    assert be.part_thread_rib_draft(h, "thread", face=small, thread="M10", length=10, start=near)["threads"]


def test_a_hole_runs_to_a_face(be, opened):
    """backlog-next ПК2 (lessons 4, 5; s133): part_hole(until=<face>) — «до объекта»: from the top of a 40x40x30 block
    to the floor of a pocket (z = 20), a flat-ended Ø6 hole removes π·3²·10 mm³."""
    import math
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 40, "h": 40}])["created"][0]
    be.part_extrude(h, sk, depth=30)
    top = be.select(h, {"kind": "face", "surface_type": "plane", "extreme": "max_z", "expect_count": 1}
                    )["candidates"][0]["topo"]
    pk = be.sketch_create(h, top, [{"type": "rect", "x": 5, "y": 5, "w": 10, "h": 10}])["created"][0]
    be.part_extrude(h, pk, depth=10, op="cut")
    top = be.select(h, {"kind": "face", "surface_type": "plane", "normal": [0, 0, 1]})
    faces = top["candidates"]
    upper = max(faces, key=lambda c: c["point"][2])
    floor = min(faces, key=lambda c: c["point"][2])
    assert abs(upper["point"][2] - 30) < 1e-6 and abs(floor["point"][2] - 20) < 1e-6, [f["point"] for f in faces]
    r = be.part_hole(h, upper["topo"], at=[30, 30], diameter=6, until=floor["topo"], end="flat")
    assert -r["receipt"]["volume_delta_mm3"] == pytest.approx(math.pi * 9 * 10, rel=1e-3), r["receipt"]


def test_a_keyway_can_be_turned_about_the_shaft_axis(be, opened):
    """backlog-next ПК2 (lesson 3): part_thread_rib_draft(kind=keyway, rotation=θ) — the cut lies at θ from +Y toward
    +Z: the removed material's centroid is on that ray, and the volume equals the unturned keyway's."""
    removed = {}
    for rot in (0.0, 90.0, -60.0):
        h = be.doc_create("part")["document"]["doc"]
        opened.append(h)
        sk = be.sketch_create(h, "XY", [{"type": "polyline", "closed": True, "points": [[0, 0], [100, 0], [100, 16],
                                                                                          [0, 16]]}])["created"][0]
        be.part_revolve(h, sk, axis="X", name="Вал")
        cyl = be.select(h, {"kind": "face", "surface_type": "cylinder", "expect_count": 1})["candidates"][0]["topo"]
        k = be.part_gost_element(h, "keyway", cyl, end="left", length=40, offset=10, rotation=rot)
        b0, a0 = k["receipt"]["metrics_before"], k["receipt"]["metrics_after"]
        dv = b0["volume_mm3"] - a0["volume_mm3"]
        cy = [(b0["volume_mm3"] * b0["center_mm"][i] - a0["volume_mm3"] * a0["center_mm"][i]) / dv for i in range(3)]
        removed[rot] = (dv, cy)
    dv0, c0 = removed[0.0]
    assert c0[1] > 11 and abs(c0[2]) < 0.05, c0
    for rot in (90.0, -60.0):
        dv, c = removed[rot]
        assert abs(dv - dv0) < 0.01 * dv0, (rot, dv, dv0)
        th = math.radians(rot)
        r = math.hypot(c[1], c[2])
        assert abs(c[1] / r - math.cos(th)) < 0.02 and abs(c[2] / r - math.sin(th)) < 0.02, (rot, c)


def test_a_countersunk_hole_on_a_cylinder_is_not_refused(be, opened):
    """backlog-next В0 (live recheck of lesson 2, step 25): the landing check read the distance to the hole's bore
    (r = 3) while a ⌀12 countersink put the entry point on its cone (≈ 3.46) — VERIFY_FAILED on a good hole."""
    import math
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "polyline", "closed": True, "points": [[0, 0], [60, 0], [60, 20],
                                                                                      [0, 20]]}])["created"][0]
    be.part_revolve(h, sk, axis="X", name="Вал")
    cyl = be.select(h, {"kind": "face", "surface_type": "cylinder", "expect_count": 1})["candidates"][0]["topo"]
    r = be.part_hole(h, cyl, at=[30, 0, 20], diameter=6, through=True, form="countersink",
                     countersink={"diameter": 12, "angle": 120})
    plain = math.pi * 9 * 40
    assert -r["receipt"]["volume_delta_mm3"] > plain * 0.5, r["receipt"]


def test_a_60_degree_entry_of_a_centre_hole_is_a_countersink(be, opened):
    """backlog-next В0 (live recheck of lesson 3, steps 11–14): the 60° entry of a ГОСТ 14034 centre hole is the
    `countersink` form (⌀ at the face + angle), not `cone` (a conic hole over the whole depth: ⌀ 9.77, not 8.5)."""
    import math
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "polyline", "closed": True, "points": [[0, 0], [40, 0], [40, 10],
                                                                                      [0, 10]]}])["created"][0]
    be.part_revolve(h, sk, axis="X", name="Вал")
    end = be.select(h, {"kind": "face", "surface_type": "plane", "extreme": "min_x", "expect_count": 1}
                    )["candidates"][0]["topo"]
    r = be.part_hole(h, end, at=[0, 0], diameter=4, depth=5, end="flat", form="countersink",
                     countersink={"diameter": 8.5, "angle": 60})
    hh = (8.5 - 4) / 2 / math.tan(math.radians(30))
    want = math.pi * 4 * 5 + (math.pi * hh / 3 * (4.25 ** 2 + 4.25 * 2 + 4) - math.pi * 4 * hh)
    assert -r["receipt"]["volume_delta_mm3"] == pytest.approx(want, rel=0.01), (r["receipt"], want)


def test_a_hole_on_a_cone_goes_into_the_body(be, opened):
    """backlog-next В0 (live recheck ПБ4): a hole on a conical face follows the normal INTO the body; the landing check
    also refuses one that would run outward (a hole that cut the neighbouring blades and answered ok)."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "polyline", "closed": True, "points": [[0, 0], [60, 0], [60, 40],
                                                                                      [30, 40]]}])["created"][0]
    be.part_revolve(h, sk, axis="X", name="Конус")
    cone = be.select(h, {"kind": "face", "surface_type": "cone", "expect_count": 1})["candidates"][0]
    px, py, pz = cone["point"]
    r = be.part_hole(h, cone["topo"], at=[px, py, pz], diameter=4, depth=8)
    assert r["receipt"]["volume_delta_mm3"] < 0, r["receipt"]
    c = r["removed_centroid_mm"] if "removed_centroid_mm" in r else r["receipt"].get("removed_centroid_mm")
    assert c is not None and (c[1] ** 2 + c[2] ** 2) ** 0.5 < (py ** 2 + pz ** 2) ** 0.5, (c, cone["point"])


def test_a_hole_on_a_side_face_by_a_point_on_it(be, opened):
    """Lessons 3, 32 / gap «at only for faces parallel to XY»: on a side face, `at=[x, y, z]` (a point ON it) puts the
    hole there (the way of a round face); the volume falls by the hole and its axis stands at the point."""
    import math
    part = be.doc_create("part")["document"]["doc"]
    opened.append(part)
    sk = be.sketch_create(part, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 60, "h": 40}])["created"][0]
    be.part_extrude(part, sk, depth=30)
    m0 = be.inspect_model(part, ["mass"])["mass"]
    v0 = m0["volume_mm3"]
    side = be.select(part, {"kind": "face", "at": [60, 20, 15], "expect_count": 1})["candidates"][0]["topo"]
    be.part_hole(part, side, at=[60, 25, 10], diameter=8, depth=20)
    m1 = be.inspect_model(part, ["mass"])["mass"]
    v1 = m1["volume_mm3"]
    # the centroid of what was removed lies on the hole's axis: y = 25, z = 10 (the point asked for)
    yz = [(v0 * a - v1 * b) / (v0 - v1) for a, b in zip(m0["center_mm"], m1["center_mm"], strict=True)][1:]
    assert yz == pytest.approx([25.0, 10.0], abs=0.01), yz
    cyl = math.pi * 16 * 20
    assert cyl <= v0 - v1 <= cyl * 1.06, (v0, v1)       # the drill's cone tip adds ≈ 4 %
    wall = be.select(part, {"kind": "face", "surface_type": "cylinder", "expect_count": 1})["candidates"][0]
    assert wall["radius_mm"] == pytest.approx(4.0)
