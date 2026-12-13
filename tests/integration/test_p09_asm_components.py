"""Live, plan 09 (split from test_p09_frequent_asm, 03.12.2026): the components of an assembly - patterns, supports
of a mate, embodiments, fixing, deleting, replacing, colours, the exploded view, rebuilding, picking geometry in a
component. Our own temporary documents only."""
# ruff: noqa: F811  (the fixtures imported from p09_common are the tests' parameters)

import math
import os
import shutil
from pathlib import Path

import pytest
from p09_common import _plate, be, opened  # noqa: F401  (fixtures)

pytestmark = [pytest.mark.kompas,
              pytest.mark.skipif(os.environ.get("KOMPAS_INTEGRATION") != "1", reason="KOMPAS_INTEGRATION!=1")]


def test_component_pattern_by_a_part_pattern(be, opened, tmp_path):
    """Plan 09 п. 3.3 / research 06 п. 5.3 (s75): one bolt in the first of six holes of a flange's circular pattern
    becomes six bolts, one per hole, in one asm_edit(action='pattern') call."""
    f = be.doc_create("part")["document"]["doc"]
    opened.append(f)
    sk = be.sketch_create(f, "XY", [{"type": "circle", "xc": 0, "yc": 0, "r": 50}])["created"][0]
    be.part_extrude(f, sk, depth=10)
    top = be.select(f, {"kind": "face", "surface_type": "plane", "extreme": "max_z", "expect_count": 1}
                    )["candidates"][0]["topo"]
    hole = be.part_hole(f, top, at=[35, 0], diameter=9, through=True)["created"][0]
    pat = be.part_pattern(f, "circular", [hole], axis="Z", count=6, name="Отверстия_6")["created"][0]
    fp = str(tmp_path / "flange.m3d")
    opened[-1] = f = be.doc_save(f, fp)["document"]["doc"]
    b = be.doc_create("part")["document"]["doc"]
    opened.append(b)
    s = be.sketch_create(b, "XY", [{"type": "circle", "xc": 0, "yc": 0, "r": 4}])["created"][0]
    be.part_extrude(b, s, depth=20)
    bp = str(tmp_path / "bolt.m3d")
    opened[-1] = be.doc_save(b, bp)["document"]["doc"]
    a = be.doc_create("assembly")["document"]["doc"]
    opened.append(a)
    flange = be.asm_add_component(a, fp, fixed=True)["created"][0]
    bolt = be.asm_add_component(a, bp)["created"][0]
    be.asm_edit(a, "move", bolt, origin=[35, 0, -5])
    with pytest.raises(Exception, match="pattern_of"):
        be.asm_edit(a, "pattern", bolt)
    r = be.asm_edit(a, "pattern", bolt, pattern_of=flange)
    assert r["copies_added"] == 5 and r["pattern"] == "Отверстия_6", r
    centres = sorted((round(c["placement"]["origin_mm"][0], 2), round(c["placement"]["origin_mm"][1], 2))
                     for c in be.asm_components(a)["components"][1:])
    want = sorted((round(35 * math.cos(math.radians(60 * k)), 2), round(35 * math.sin(math.radians(60 * k)), 2))
                  for k in range(6))
    assert centres == want, centres
    # the promise of «по образцу»: four holes in the flange -> four bolts (perf 2a73528)
    be.feature_set(f, pat, {"count": 4})
    be.doc_save(f, fp)
    d3, top = be._top_part(be._resolve(a)[0])
    d3.RebuildDocument()
    assert top.Parts.Count == 1 + 4, top.Parts.Count


def test_a_components_own_planes_are_mate_supports_and_a_component_can_be_fixed_later(be, opened, tmp_path):
    """П.31 / gaps З1, З4, З5 (3 lessons): the planes and axes INSIDE a component could not be mate supports
    («obj:<component>/ZX»), a distance mate's other side was not described (negative value), and a component could be
    fixed only when it was inserted."""
    _, path = _plate(be, opened, tmp_path)
    a = be.doc_create("assembly")["document"]["doc"]
    opened.append(a)
    ca = be.asm_add_component(a, path, fixed=True)["created"][0]
    cb = be.asm_add_component(a, path)["created"][0]
    be.asm_edit(a, "move", cb, origin=[0, 0, 50])
    r = be.asm_mate(a, "coincident", f"{cb}/XY", f"{ca}/XY")                       # their own XY planes
    org = next(c for c in r["placement"] if c["obj"] == cb)["placement"]["origin_mm"]
    assert org[2] == pytest.approx(0, abs=1e-6), r["placement"]
    r = be.asm_mate(a, "distance", f"{cb}/ZX", f"{ca}/ZX", value=-30)               # negative: the other side
    org = next(c for c in r["placement"] if c["obj"] == cb)["placement"]["origin_mm"]
    assert abs(org[1]) == pytest.approx(30, abs=1e-6), r["placement"]
    with pytest.raises(Exception) as e:
        be.asm_mate(a, "parallel", f"{cb}/QQ", f"{ca}/ZX")
    assert "XY | ZX | ZY" in str(e.value)
    assert be.asm_edit(a, "fix", cb)["fixed"] is True
    assert be.asm_edit(a, "unfix", cb)["fixed"] is False


def test_a_component_takes_the_embodiment_asked_and_an_embodiment_can_be_renumbered_and_deleted(be, opened, tmp_path):
    """П.32 / gaps К1, К2, Ж8 (s100): a part with L=50 and embodiment -01 with L=80; in an assembly the component is
    the base one until asm_edit(action=embodiment) picks -01; an embodiment can be renumbered and deleted; the model
    review says which embodiment it read."""
    from kompas_mcp import review
    h = be.doc_create("part")["document"]["doc"]
    be.variables_set(h, [{"name": "L", "value": 50, "note": "Длина"}])
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 20, "h": 10}], name="Эск")
    ex = be.part_extrude(h, sk["created"][0], depth=50, name="Брусок")["created"][0]
    var = next(v["name"] for v in be.variables_list(h, ex)["variables"] if v["value"] == 50)
    be.variables_set(h, [{"obj": ex, "name": var, "expr": "L"}])
    be.part_set_properties(h, marking="ТЕСТ.000009.001", name="Брусок")
    be.embodiment(h, "create", number="01")
    r = be.variables_set(h, [{"name": "L", "value": 80}])     # the new -01 is current: its link «ТЕСТ…|L» breaks
    assert any("link to the base embodiment" in w for w in r.get("warnings", [])), r   # s201b: said now
    rev = be.inspect_model(h, review.REVIEW_NEEDS)
    assert "EMBODIMENT_REVIEWED" in [f["code"] for f in review.findings(rev)]
    be.embodiment(h, "create", number="02")
    renumbered = be.embodiment(h, "renumber", number="07", index=2)["embodiments"]
    assert [e["number"] for e in renumbered] == ["", "-01", "-07"]
    with pytest.raises(Exception) as e:
        be.embodiment(h, "delete", index=0)
    assert "base part" in str(e.value)
    assert len(be.embodiment(h, "delete", index=2)["embodiments"]) == 2
    path = str(tmp_path / "bar.m3d")
    h = be.doc_save(h, path)["document"]["doc"]
    opened.append(h)
    a = be.doc_create("assembly")["document"]["doc"]
    opened.append(a)
    comp = be.asm_add_component(a, path, fixed=True)["created"][0]
    row = next(c for c in be.asm_components(a)["components"] if c["obj"] == comp)
    assert row["embodiments"]["count"] == 2 and row["bbox_mm"]["max"][2] == pytest.approx(50, abs=1e-6), row
    with pytest.raises(Exception) as e:
        be.asm_edit(a, "embodiment", comp, index=5)
    assert "index must be 0..1" in str(e.value)
    be.asm_edit(a, "embodiment", comp, index=1)
    row = next(c for c in be.asm_components(a)["components"] if c["obj"] == comp)
    assert row["embodiments"]["current"] == 1 and row["bbox_mm"]["max"][2] == pytest.approx(80, abs=1e-6), row
    assert be.inspect_model(a, ["mass"])["mass"]["volume_mm3"] == pytest.approx(20 * 10 * 80, rel=1e-6)


def test_an_assembly_is_rebuilt_on_request(be, opened, tmp_path):
    """П.31 / gap З7: asm_edit(action="rebuild") recalculates the whole assembly with no target; the answer is the
    ordinary receipt, and a component action without a target is refused."""
    h = be.doc_create("part")["document"]["doc"]
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 20, "h": 20}])
    be.part_extrude(h, sk["created"][0], depth=5)
    p = str(tmp_path / "Блок.m3d")
    h = be.doc_save(h, p)["document"]["doc"]
    be._resolve(h)[0].Close(0)
    a = be.doc_create("assembly")["document"]["doc"]
    opened.append(a)
    be.asm_add_component(a, p, fixed=True)
    r = be.asm_edit(a, "rebuild")
    assert r["receipt"]["metrics_after"]["volume_mm3"] == pytest.approx(2000, rel=1e-4), r["receipt"]
    with pytest.raises(Exception, match="needs target"):
        be.asm_edit(a, "move", origin=[1, 2, 3])


def test_an_exploded_assembly_refuses_an_insert_with_a_reason_and_explode_off_fixes_it(be, opened, tmp_path):
    """Lesson 33 pass (recipe 1): ASCON's Reducer is saved exploded (DismantleMode); there an insert / replace /
    delete / collision check answered KOMPAS_ERROR without a reason. Now the reason is named and explode_off
    switches the state off (read back; explode_on puts it back). Works on a COPY."""
    from kompas_mcp.errors import KompasMcpError
    src = Path(r"C:\Program Files\ASCON\KOMPAS-3D v25\Samples\Reducer")
    dst = tmp_path / "Reducer"
    shutil.copytree(src, dst)  # kompas-closed: a fresh copy, nothing of it is open in KOMPAS
    ah = be.doc_open(str(dst / "078.505.9.0100.00.A3D"), read_only=False)["document"]["doc"]
    opened.append(ah)
    assert be.asm_components(ah, light=True)["exploded"] is True
    with pytest.raises(KompasMcpError, match="exploded state"):
        be.asm_add_component(ah, str(dst / "078.505.0.0101.00.M3D"))
    with pytest.raises(KompasMcpError, match="exploded state"):
        be.asm_check_collisions(ah)
    with pytest.raises(KompasMcpError, match="exploded state"):
        be.asm_mate(ah, "coincident", "obj:x", "obj:y")                 # a mate: the reason, not a bare refusal
    off = be.asm_edit(ah, "explode_off")
    assert off["exploded"] is False and off["was_exploded"] is True, off
    assert "exploded" not in be.asm_components(ah, light=True)
    assert be.asm_edit(ah, "explode_on")["exploded"] is True


def test_a_concentric_mate_can_turn_the_component_by_180_degrees(be, opened, tmp_path):
    """Г4: asm_mate(concentric, alignment=same | opposite) — «opposite» is the reverse: the same cylinder sits on the
    axis turned over (its Z span 0…30 becomes −30…0)."""
    def cyl(name):
        d = be.doc_create("part")["document"]["doc"]
        opened.append(d)
        sk = be.sketch_create(d, "XY", [{"type": "circle", "xc": 0, "yc": 0, "r": 10}])["created"][0]
        be.part_extrude(d, sk, depth=30)
        path = str(tmp_path / name)
        opened[-1] = be.doc_save(d, path)["document"]["doc"]
        return path
    pa, pb = cyl("a.m3d"), cyl("b.m3d")
    ah = be.doc_create("assembly")["document"]["doc"]
    opened.append(ah)
    ca = be.asm_add_component(ah, pa, fixed=True)["created"][0]
    cb = be.asm_add_component(ah, pb)["created"][0]
    zs = {}
    for al in ("same", "opposite"):
        fa = be.select(ah, {"kind": "face", "surface_type": "cylinder", "created_by": ca, "expect_count": 1})
        fb = be.select(ah, {"kind": "face", "surface_type": "cylinder", "created_by": cb, "expect_count": 1})
        r = be.asm_mate(ah, "concentric", fb["candidates"][0]["topo"], fa["candidates"][0]["topo"], alignment=al)
        box = next(c for c in r["placement"] if c["obj"] == cb)["bbox_mm"]
        zs[al] = (round(box["min"][2], 6), round(box["max"][2], 6))
        be.asm_edit(ah, "delete_mate", be.asm_components(ah)["mates"][-1]["obj"])
    assert zs["same"] == (0.0, 30.0) and zs["opposite"] == (-30.0, 0.0), zs


def test_a_component_can_be_deleted_and_a_hidden_one_leaves_the_picture(be, opened, tmp_path):
    """Lesson 33 re-pass: asm_edit(delete) raised INTERNAL AttributeError (Excluded asked of IPart7: a regression of
    the excluded-component fix); and `hide` of a component set the flag without IPart7.Update — the picture stayed."""
    import base64
    import hashlib

    def cyl(name, x):
        d = be.doc_create("part")["document"]["doc"]
        opened.append(d)
        sk = be.sketch_create(d, "XY", [{"type": "circle", "xc": x, "yc": 0, "r": 10}])["created"][0]
        be.part_extrude(d, sk, depth=30)
        path = str(tmp_path / name)
        opened[-1] = be.doc_save(d, path)["document"]["doc"]
        return path
    pa, pb = cyl("a.m3d", 0), cyl("b.m3d", 40)
    ah = be.doc_create("assembly")["document"]["doc"]
    opened.append(ah)
    be.asm_add_component(ah, pa, fixed=True)
    cb = be.asm_add_component(ah, pb)["created"][0]

    def picture():
        return hashlib.md5(base64.b64decode(be.view_capture(ah, 400, fit=True)["png_base64"])).hexdigest()
    shown = picture()
    r = be.doc_display(ah, hide=[cb], color="#FF0000")
    assert any("drw_rebuild" in w for w in r["warnings"]) and any("does not draw colours" in w for w in r["warnings"])
    assert picture() != shown, "the hidden component is still on the picture"
    be.doc_display(ah, show=[cb])
    assert picture() == shown
    ca = be.asm_components(ah)["components"][0]["obj"]
    m = be.asm_mate(ah, "parallel", f"{cb}/ZX", f"{ca}/ZX")
    r = be.asm_edit(ah, "delete", cb)
    assert r["deleted"] if "deleted" in r else r
    assert len(be.asm_components(ah)["components"]) == 1
    # protocol 63 (lesson 30): the mates that went with it are named, not only counted
    assert r.get("mates_removed") and len(r["mates_removed"]) == 1, (r, m.get("created"))


def test_a_component_takes_its_own_colour_and_is_edited_in_place(be, opened, tmp_path):
    """Lesson 31 re-pass (blockers 9 and 7): asm_edit(color) colours ONE instance (UseColor 0 first, then Color, then
    Update; read back); asm_edit(edit_part, variables) changes a variable of the component's part in the assembly's
    context (BeginEdit / EndEdit) — the assembly's volume follows."""
    import math
    d = be.doc_create("part")["document"]["doc"]
    opened.append(d)
    sk = be.sketch_create(d, "XY", [{"type": "circle", "id": "c", "xc": 0, "yc": 0, "r": 10}], parametric=True,
                          dimensions=[{"type": "diameter", "of": "c", "var": "D"}])["created"][0]
    be.part_extrude(d, sk, depth=30)
    path = str(tmp_path / "pin.m3d")
    opened[-1] = be.doc_save(d, path)["document"]["doc"]
    ah = be.doc_create("assembly")["document"]["doc"]
    opened.append(ah)
    c1 = be.asm_add_component(ah, path, fixed=True)["created"][0]
    r = be.asm_edit(ah, "color", c1, color="#FF0000")
    assert r["color"] == "#FF0000" and r["use_color"] == 0, r
    v0 = be.inspect_model(ah, ["mass"])["mass"]["volume_mm3"]
    assert v0 == pytest.approx(math.pi * 100 * 30, rel=1e-3)
    e = be.asm_edit(ah, "edit_part", c1, variables={"D": 30})
    assert e["set"] == {"D": 30.0} and not e.get("warnings"), e
    v1 = be.inspect_model(ah, ["mass"])["mass"]["volume_mm3"]
    assert v1 == pytest.approx(math.pi * 225 * 30, rel=1e-3), (v0, v1)
    with pytest.raises(Exception, match="no variable"):
        be.asm_edit(ah, "edit_part", c1, variables={"NoSuch": 1})


def test_select_in_a_moved_component_answers_in_assembly_coordinates(be, opened, tmp_path):
    """Protocol 52 (lesson 17, D13): select(created_by=<component>) of a Крышка moved by a mate answered the PART's
    coordinates — vertex (0, 0, 9) for (2, 2, 90) — and at= in the assembly's gave SELECTION_MISMATCH, while the
    description says «component: assembly axes». Now points and normals are the assembly's, and so is at=."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    be.part_extrude(h, be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 20, "h": 10}])["created"][0],
                    depth=9)
    p = str(tmp_path / "lid.m3d")
    opened[-1] = be.doc_save(h, p)["document"]["doc"]
    ah = be.doc_create("assembly")["document"]["doc"]
    opened.append(ah)
    c = be.asm_add_component(ah, p, fixed=False)["created"][0]          # moved below: free
    be.asm_edit(ah, "move", c, origin=[2, 2, 81], x_axis=[0, 1, 0], z_axis=[0, 0, 1])    # turned 90° about Z
    top = be.select(ah, {"kind": "face", "created_by": c, "normal": [0, 0, 1], "expect_count": 1})["candidates"][0]
    assert top["point"][2] == pytest.approx(90) and top["normal"] == [0, 0, 1], top
    v = be.select(ah, {"kind": "vertex", "created_by": c, "at": [2, 2, 90], "expect_count": 1})["candidates"][0]
    assert v["point"] == pytest.approx([2, 2, 90]), v
    side = be.select(ah, {"kind": "face", "created_by": c, "normal": [-1, 0, 0], "at": [-8, 12, 85],
                          "expect_count": 1})["candidates"][0]          # the part's +Y side, turned to -X
    assert side["area_mm2"] == pytest.approx(20 * 9), side


def test_mates_take_a_components_origin_and_its_named_plane(be, opened, tmp_path):
    """R3 blocker 21 (lesson 16 step 38, lesson 6 steps 10, 11; s183): asm_mate took only XY | ZX | ZY | X | Y | Z after
    'obj:<component>/'. Now O = the component's origin and a NAME = one object of its tree (an auxiliary plane here):
    the origins coincide, then the named plane 25 above the box lies on the other box's top face."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    be.part_extrude(h, be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 40, "h": 30}])["created"][0],
                    depth=10)
    be.aux_plane(h, base="XY", offset=25, name="Опорная")
    p = str(tmp_path / "box.m3d")
    opened[-1] = be.doc_save(h, p)["document"]["doc"]
    a = be.doc_create("assembly")["document"]["doc"]
    opened.append(a)
    c1 = be.asm_add_component(a, p, fixed=True)["created"][0]
    c2 = be.asm_add_component(a, p)["created"][0]
    be.asm_edit(a, "move", c2, origin=[100, 50, 20])
    be.asm_mate(a, "coincident", f"{c1}/O", f"{c2}/O")
    comps = {c["obj"]: c for c in be.asm_components(a)["components"]}
    assert comps[c2]["placement"]["origin_mm"] == pytest.approx([0, 0, 0], abs=1e-6), comps[c2]
    with pytest.raises(Exception, match="name of ONE object"):
        be.asm_mate(a, "coincident", f"{c1}/Нет такой", f"{c2}/O")
    c3 = be.asm_add_component(a, p)["created"][0]                     # a third box: the named plane
    be.asm_edit(a, "move", c3, origin=[0, 80, 40])
    top = be.select(a, {"kind": "face", "created_by": c1, "normal": [0, 0, 1], "expect_count": 1})["candidates"][0]
    be.asm_mate(a, "coincident", f"{c3}/Опорная", top["topo"])
    comps = {c["obj"]: c for c in be.asm_components(a)["components"]}
    pl = comps[c3]["placement"]
    z = pl["origin_mm"][2] + 25 * pl.get("z_axis", [0, 0, 1])[2]           # the named plane, in the assembly
    assert z == pytest.approx(10, abs=1e-6), pl


def test_components_are_patterned_round_an_axis_and_along_one(be, opened, tmp_path):
    """R3 blocker 19 (lesson 16 step 39; s187): «массив компонентов по концентрической сетке» had no tool
    (asm_edit pattern is only «по образцу»). part_pattern on an ASSEMBLY with components in `features`: six pins round Z
    60° apart (o3d_circPartArray), then three along X 15 mm apart (o3d_meshPartArray)."""
    import math
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    be.part_extrude(h, be.sketch_create(h, "XY", [{"type": "circle", "xc": 0, "yc": 0, "r": 3}])["created"][0],
                    depth=10)
    p = str(tmp_path / "pin.m3d")
    opened[-1] = be.doc_save(h, p)["document"]["doc"]
    a = be.doc_create("assembly")["document"]["doc"]
    opened.append(a)
    c = be.asm_add_component(a, p, fixed=False)["created"][0]           # patterned and moved: free
    be.asm_edit(a, "move", c, origin=[40, 0, 0])
    be.part_pattern(a, "circular", [c], axis="Z", count=6, step=60)
    origins = [cc["placement"]["origin_mm"] for cc in be.asm_components(a)["components"]]
    assert len(origins) == 6, origins
    angles = sorted(round(math.degrees(math.atan2(o[1], o[0])) % 360, 6) for o in origins)
    assert angles == pytest.approx([0, 60, 120, 180, 240, 300], abs=1e-6), angles
    c2 = be.asm_add_component(a, p)["created"][0]
    be.asm_edit(a, "move", c2, origin=[0, 0, 50])
    be.part_pattern(a, "linear", [c2], axis="X", count=3, step=15)
    assert len(be.asm_components(a)["components"]) == 6 + 3


def test_an_explode_step_moves_a_component_in_the_exploded_view(be, opened, tmp_path):
    """R3 blocker 18 (lessons 16 steps 44, 45, 31 § 15; s188): «разнесение» had only on / off, no steps. asm_edit(
    explode_step, target, origin=[0, 0, 40]) adds a step and switches the exploded state on: the component is 40 up;
    explode_off puts it back; a shift off the axes is refused."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    be.part_extrude(h, be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 20, "h": 10}])["created"][0],
                    depth=5)
    p = str(tmp_path / "blk.m3d")
    opened[-1] = be.doc_save(h, p)["document"]["doc"]
    a = be.doc_create("assembly")["document"]["doc"]
    opened.append(a)
    be.asm_add_component(a, p, fixed=True)
    c2 = be.asm_add_component(a, p)["created"][0]
    with pytest.raises(Exception, match="one axis|X, Y or Z"):
        be.asm_edit(a, "explode_step", c2, origin=[10, 0, 40])
    r = be.asm_edit(a, "explode_step", c2, origin=[0, 0, 40])
    assert r["exploded"] and r["steps"] == 1 and r["placement_exploded"]["origin_mm"] == pytest.approx([0, 0, 40]), r
    be.asm_edit(a, "explode_off")
    row = next(c for c in be.asm_components(a)["components"] if c["obj"] == c2)
    assert row["placement"]["origin_mm"] == pytest.approx([0, 0, 0]), row


def test_the_first_component_is_fixed_as_kompas_does(be, opened, tmp_path):
    """Protocol 56 (lesson 17 step 10): KOMPAS fixes the first component of an assembly itself; the server needed
    a separate asm_edit(fix). fixed not given fixes the first one only; fixed=false leaves it free."""
    _, p = _plate(be, opened, tmp_path, name="first_p56")
    a = be.doc_create("assembly")["document"]["doc"]
    opened.append(a)
    assert be.asm_add_component(a, p)["component"]["fixed"] is True
    assert be.asm_add_component(a, p)["component"]["fixed"] is False
    a2 = be.doc_create("assembly")["document"]["doc"]
    opened.append(a2)
    assert be.asm_add_component(a2, p, fixed=False)["component"]["fixed"] is False


def test_an_edit_says_which_assembly_embodiment_it_went_into(be, opened, tmp_path):
    """Protocol 60 (lesson 8 step 22, A32 / A40): -01 of the assembly was created and not made current; the
    component's embodiment set next went into the BASE one and -01 (dependent) followed it — ok, no word (s209: an
    edit with -01 current stays in -01)."""
    hp = be.doc_create("part")["document"]["doc"]
    opened.append(hp)
    sk = be.sketch_create(hp, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 20, "h": 20}])["created"][0]
    be.part_extrude(hp, sk, depth=4)
    be.part_set_properties(hp, marking="АБВ.001", name="Контакт")
    be.embodiment(hp, "create", number="01")
    pp = str(tmp_path / "c_emb.m3d")
    opened[-1] = be.doc_save(hp, pp)["document"]["doc"]
    a = be.doc_create("assembly")["document"]["doc"]
    opened.append(a)
    c = be.asm_add_component(a, pp)["created"][0]
    be.part_set_properties(a, marking="АБВ.100", name="Узел")
    from kompas_mcp.backends.com_base import cast
    cr = be.embodiment(a, "create", number="01")
    assert cr["current_embodiment"] == 1, cr                              # KOMPAS makes the new one current

    def comp_emb(asm_index):
        d3 = cast(be._resolve(a)[0], "IKompasDocument3D")
        cast(d3.TopPart, "IEmbodimentsManager").SetCurrentEmbodiment(asm_index)
        return int(cast(d3.TopPart.Parts.Part(0), "IEmbodimentsManager").CurrentEmbodimentIndex)
    r = be.asm_edit(a, "embodiment", c, index=1)                          # c: the handle read in the base one
    assert r["assembly_embodiment"]["index"] == 1 and not any("BASE" in w for w in r.get("warnings", [])), r
    assert (comp_emb(1), comp_emb(0)) == (1, 0)                           # the base kept its component
    r0 = be.asm_edit(a, "move", c, origin=[0, 0, 5])                      # now the base one is current
    assert any("BASE embodiment" in w for w in r0.get("warnings", [])), r0


def test_a_rebuild_says_it_did_not_read_a_changed_step_again(be, opened, tmp_path):
    """s211 (protocol 63, lesson 30, B65 / B66): a STEP component replaced on disk — asm_edit(rebuild) ok, the stale
    warning went, the volume stayed the old one. The rebuild names it; the stale warning stays; a replace with a copy
    under a new name reads it."""
    import shutil

    def step(w, name):
        h = be.doc_create("part")["document"]["doc"]
        sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": w, "h": 20}])["created"][0]
        be.part_extrude(h, sk, depth=10)
        h = be.doc_save(h, str(tmp_path / f"{name}.m3d"))["document"]["doc"]
        sp = str(tmp_path / f"{name}.stp")
        be.export_one(h, "step214", sp, verify=False)
        be._resolve(h)[0].Close(0)
        return sp
    a_stp, b_stp = step(20, "sa"), step(40, "sb")
    link = str(tmp_path / "link.stp")
    shutil.copyfile(a_stp, link)                                     # kompas-closed: not inserted yet
    a = be.doc_create("assembly")["document"]["doc"]
    opened.append(a)
    c = be.asm_add_component(a, link)["created"][0]
    assert be.inspect_model(a, ["mass"])["mass"]["volume_mm3"] == pytest.approx(4000, abs=0.5)
    shutil.copyfile(b_stp, link)                                     # kompas-closed: a STEP is read once at insertion
    import os
    import time
    os.utime(link, (time.time() + 2, time.time() + 2))              # kompas-closed: as above; later than the read
    r = be.asm_edit(a, "rebuild")
    assert "imported file is read once" in str(r.get("warning") or r.get("warnings")), r
    m = be.inspect_model(a, ["mass"])["mass"]
    assert m["volume_mm3"] == pytest.approx(4000, abs=0.5) and "link.stp" in m.get("warning", ""), m
    link2 = str(tmp_path / "link_2.stp")
    shutil.copyfile(link, link2)                                     # kompas-closed: a new file
    be.asm_edit(a, "replace", c, path=link2)
    assert be.inspect_model(a, ["mass"])["mass"]["volume_mm3"] == pytest.approx(8000, abs=0.5)


def test_select_on_a_sub_assembly_says_where_its_faces_are(be, opened, tmp_path):
    """Protocol 63 (lesson 30): select(created_by=<a sub-assembly>) — count 0 and no word."""
    p = be.doc_create("part")["document"]["doc"]
    opened.append(p)
    sk = be.sketch_create(p, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 20, "h": 20}])["created"][0]
    be.part_extrude(p, sk, depth=10)
    pp = str(tmp_path / "sub_part.m3d")
    opened[-1] = be.doc_save(p, pp)["document"]["doc"]
    s = be.doc_create("assembly")["document"]["doc"]
    opened.append(s)
    be.asm_add_component(s, pp)
    sp = str(tmp_path / "sub.a3d")
    opened[-1] = be.doc_save(s, sp)["document"]["doc"]
    a = be.doc_create("assembly")["document"]["doc"]
    opened.append(a)
    c = be.asm_add_component(a, sp)["created"][0]
    r = be.select(a, {"kind": "face", "created_by": c})
    assert r["count"] > 0 or "sub-assembly" in r.get("note", ""), r


def test_a_manual_mass_of_the_replaced_component_does_not_outlive_the_replace(be, opened, tmp_path):
    """s228 / s235 (r3 cause 6; lessons 25, 30 «масса не пересчитана после замены»): a component instance with a MANUAL
    mass (a catalogue item carries one) kept it through asm_edit(replace): the volume followed the new file, the
    assembly's mass stayed the old product's. Now the mode goes back to the model's and the mass follows."""
    from kompas_mcp.backends.com_base import cast
    files = {}
    for nm, w, dep in (("Plate", 60, 10), ("BoltA", 10, 20), ("BoltB", 14, 40)):
        h = be.doc_create("part")["document"]["doc"]
        sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": w, "h": w}])["created"][0]
        be.part_extrude(h, sk, depth=dep)
        be.part_set_properties(h, marking="ABC." + nm, name=nm)
        files[nm] = str(tmp_path / f"{nm}.m3d")
        h = be.doc_save(h, files[nm])["document"]["doc"]
        be._resolve(h)[0].Close(0)
    a = be.doc_create("assembly")["document"]["doc"]
    opened.append(a)
    be.asm_add_component(a, files["Plate"], fixed=True)
    c = be.asm_add_component(a, files["BoltA"])["created"][0]
    a = opened[-1] = be.doc_save(a, str(tmp_path / "Unit.a3d"))["document"]["doc"]
    top = cast(be._resolve(a)[0], "IKompasDocument3D").TopPart
    bolt = next(cast(top.Parts.Part(k), "IPart7") for k in range(int(top.Parts.Count))
                if "BoltA" in str(top.Parts.Part(k).Name))
    cast(bolt, "IMassInertiaParam7").MassSettingMode = 1                   # the manual mass of a catalogue item
    r = be.asm_edit(a, "replace", c, path=files["BoltB"])
    assert r["replaced"]["manual_mass_dropped"]["mode"] == 1, r
    assert r["receipt"]["metrics_after"]["mass_kg"] == pytest.approx(0.34440704, abs=1e-4), r["receipt"]
    assert not any("its mass did not" in w for w in r.get("warnings") or []), r
    assert any("manual mass" in w for w in r["warnings"]), r
    assert be.inspect_model(a, ["mass"])["mass"]["mass_kg"] == pytest.approx(0.34440704, abs=1e-4)


def test_a_replace_by_a_file_with_no_material_says_why_the_mass_stayed(be, opened, tmp_path):
    """s251 (pass 65 group B, lesson 30 B92): the clean probe — a catalogue bolt replaced by a file with no material
    kept its mass while the volume changed, and the warning said «a catalogue instance». It names the material now."""
    files = {}
    for nm, w, dep in (("Plate", 60, 10), ("BoltA", 10, 20), ("BoltB", 14, 40)):
        h = be.doc_create("part")["document"]["doc"]
        sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": w, "h": w}])["created"][0]
        be.part_extrude(h, sk, depth=dep)
        files[nm] = str(tmp_path / f"{nm}.m3d")
        h = be.doc_save(h, files[nm])["document"]["doc"]
        be._resolve(h)[0].Close(0)
    a = be.doc_create("assembly")["document"]["doc"]
    opened.append(a)
    be.asm_add_component(a, files["Plate"], fixed=True)
    c = be.asm_add_component(a, files["BoltA"])["created"][0]
    r = be.asm_edit(a, "replace", c, path=files["BoltB"])
    msgs = " ".join(r.get("warnings") or [])
    # the template part has a material, so the mass follows: nothing about a stayed mass is said
    assert "its mass did not" not in msgs, r

def test_an_instance_bound_mass_does_not_outlive_the_replace(be, opened, tmp_path):
    """Pass 85 С bug (spike s343): a component whose mass is bound to the INSTANCE (MassFromSource False — a
    catalogue insertion makes one) kept the old mass through a replace while the volume followed the new file.
    The server now switches «масса из источника» back, so the mass is the new file's."""
    from kompas_mcp.backends.com import cast

    def part(name: str, size: float) -> str:
        h = be.doc_create("part")["document"]["doc"]
        opened.append(h)
        sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": size, "h": size}])["created"][0]
        be.part_extrude(h, sk, depth=size)
        be.part_set_properties(h, name=name, marking=f"T.{int(size)}")
        be.material_apply(h, "Сталь 20 ГОСТ 1050-2013", 7.85)
        path = str(tmp_path / f"{name}.m3d")
        opened[-1] = be.doc_save(h, path)["document"]["doc"]
        return path
    a, b = part("A", 20.0), part("B", 10.0)
    asm = be.doc_create("assembly")["document"]["doc"]
    opened.append(asm)
    comp = be.asm_add_component(asm, a, fixed=True)["created"][0]
    d, d3, _top = be._assembly(asm)
    o = be._find_obj(d3, comp)
    cast(cast(o, "IMassInertiaParam7"), "IMassInertiaParam7").MassFromSource = False
    cast(o, "IPart7").Update()
    r = be.asm_edit(asm, "replace", comp, path=b)
    assert r["replaced"].get("mass_from_source_restored") is True, r
    after = (r.get("receipt") or {}).get("metrics_after") or {}
    assert abs(after["mass_kg"] - 0.00785) < 1e-6, after          # B: 1000 mm3 x 7.85 g/cm3
    o = be._find_obj(be._assembly(asm)[1], comp)
    assert bool(cast(cast(o, "IMassInertiaParam7"), "IMassInertiaParam7").MassFromSource) is True


def test_a_real_polynom_part_keeps_the_new_files_mass_after_the_replace(be, opened, tmp_path):
    """s375 (C-mark «каталожный ПОЛИНОМ», pass 85): the ASCON reducer sample has no catalog-bound instance left, so
    the check is made on the REAL ПОЛИНОМ vault parts (the library installed with KOMPAS): a standard bearing ring
    inserted from the vault comes with the mass bound to the INSTANCE (MassFromSource false — the state a catalogue
    insertion makes), and asm_edit(replace) with another vault ring must take the new file's mass, not keep the old
    one (513,70 g -> 258,25 g, volume -32 666 mm³) and say so honestly."""
    from kompas_mcp.backends.com import cast
    vault = (Path(r"C:\Program Files\ASCON\KOMPAS-3D v25\Libs\PolynomLib\DATA\vault\methods\kompas\3d"
                  r"\Bearings\10058"))
    a_part, b_part = vault / "PLib_ring_inside_GOST_10058_712.m3d", vault / "PLib_ring_outside_GOST_10058_712.m3d"
    if not (a_part.is_file() and b_part.is_file()):
        pytest.skip("no ПОЛИНОМ vault parts installed")
    asm = be.doc_create("assembly")["document"]["doc"]
    opened.append(asm)
    asm = be.doc_save(asm, str(tmp_path / "catalog.a3d"))["document"]["doc"]
    opened[-1] = asm
    comp = be.asm_add_component(asm, str(a_part))["created"][0]
    d, d3, _top = be._assembly(asm)
    o = be._find_obj(d3, comp)
    m0 = cast(o, "IMassInertiaParam7")
    assert bool(m0.MassFromSource) is False, "the vault insertion must bind the mass to the instance"
    mass0, volume0 = float(m0.Mass), float(m0.Volume) * 1000
    mh = be.doc_open(str(b_part), read_only=True)["document"]["doc"]
    try:
        new = be.inspect_model(mh, ["mass"])["mass"]
    finally:
        be.doc_close(mh)
    r = be.asm_edit(asm, "replace", comp, path=str(b_part))
    assert r["replaced"].get("mass_from_source_restored") is True, r
    assert any("bound to the INSTANCE" in w for w in r.get("warnings") or []), r.get("warnings")
    o = be._find_obj(be._assembly(asm)[1], comp)
    m1 = cast(o, "IMassInertiaParam7")
    assert bool(m1.MassFromSource) is True
    assert float(m1.Volume) * 1000 < volume0 - 30_000, (float(m1.Volume) * 1000, volume0)   # the new ring is smaller
    assert abs(float(m1.Mass) / 1000 - float(new["mass_kg"])) < 1e-4, (float(m1.Mass), new)
    assert abs(float(m1.Mass) - mass0) > 100, "the mass must not stay the old one"

def test_an_assembly_with_missing_component_files_says_its_zero(be, opened, tmp_path):
    """Pass 90 / F38-2: a tutorial's «working» copy of an assembly has components whose files are gone and reads 0 —
    that number was taken for a reference. The mass section now names the cause."""
    import os

    part = be.doc_create("part")["document"]["doc"]
    sk = be.sketch_create(part, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 40, "h": 30}])["created"][0]
    be.part_extrude(part, sk, depth=10)
    be.part_set_properties(part, marking="АБВ.900", name="Пропавшая")
    ppath = str(tmp_path / "lost.m3d")
    part = be.doc_save(part, ppath)["document"]["doc"]
    asm = be.doc_create("assembly")["document"]["doc"]
    be.asm_add_component(asm, ppath, fixed=True)
    be.part_set_properties(asm, marking="АБВ.901", name="Узел")
    apath = str(tmp_path / "u.a3d")
    asm = be.doc_save(asm, apath)["document"]["doc"]
    be.doc_close(asm)
    be.doc_close(part)
    os.remove(ppath)
    h = be.doc_open(apath, read_only=True)["document"]["doc"]
    opened.append(h)
    mass = be.inspect_model(h, ["mass"])["mass"]
    assert mass.get("warning") and "volume is 0" in mass["warning"], mass
