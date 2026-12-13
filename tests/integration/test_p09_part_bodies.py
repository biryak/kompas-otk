"""Live, plan 09 (split from test_p09_frequent, 02.12.2026): surfaces, 3D curves and bodies of a part - surfaces made
into solids, trimmed surfaces, «Копировать объекты», collections of geometry, local coordinate systems, a second
body. Our own temporary documents only."""
# ruff: noqa: F811  (the fixtures imported from p09_common are the tests' parameters)

import os

import pytest
from p09_common import be, opened  # noqa: F401  (fixtures)

pytestmark = [pytest.mark.kompas,
              pytest.mark.skipif(os.environ.get("KOMPAS_INTEGRATION") != "1", reason="KOMPAS_INTEGRATION!=1")]


def test_an_intersect_extrusion_and_revolve_keep_only_the_overlap(be, opened):
    """П.33 / gap Г24 (s104: OperationResult 3): op=intersect keeps what the new feature and the body share — a
    40 x 40 x 20 block meets a quarter-sized boss (0..40 x 0..40 x 30): V = 20 x 20 x 20; the feature reads back as
    intersect; a revolve of a rectangle about X keeps the shared part of a cylinder."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    s1 = be.sketch_create(h, "XY", [{"type": "rect", "x": -20, "y": -20, "w": 40, "h": 40}])["created"][0]
    be.part_extrude(h, s1, depth=20)
    s2 = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 40, "h": 40}])["created"][0]
    r = be.part_extrude(h, s2, depth=30, op="intersect")
    assert be.inspect_model(h, ["mass"])["mass"]["volume_mm3"] == pytest.approx(8000, rel=1e-4), r["receipt"]
    assert r["receipt"]["volume_delta_mm3"] == pytest.approx(-24000, rel=1e-4)
    assert be.variables_list(h, r["created"][0])["definition"]["params"]["op"] == "intersect"
    with pytest.raises(Exception) as e:
        be.part_extrude(h, s2, depth=5, op="intersect", new_body=True)
    assert "new_body" in str(e.value)
    h2 = be.doc_create("part")["document"]["doc"]
    opened.append(h2)
    b = be.sketch_create(h2, "XY", [{"type": "rect", "x": -20, "y": -20, "w": 40, "h": 40}])["created"][0]
    be.part_extrude(h2, b, depth=40)
    p = be.sketch_create(h2, "XY", [{"type": "rect", "x": -20, "y": 0, "w": 40, "h": 10}])["created"][0]
    r2 = be.part_revolve(h2, p, axis="X", op="intersect")
    assert be.inspect_model(h2, ["mass"])["mass"]["volume_mm3"] == pytest.approx(3.141592653589793 * 100 * 40 / 2,
                                                                                rel=1e-3), r2["receipt"]
    # perf d72e7c5 P2: a sketch beside the body / one that encloses it is refused with its own wording
    h3 = be.doc_create("part")["document"]["doc"]
    opened.append(h3)
    b3 = be.sketch_create(h3, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 20, "h": 20}])["created"][0]
    be.part_extrude(h3, b3, depth=10)
    beside = be.sketch_create(h3, "XY", [{"type": "rect", "x": 50, "y": 50, "w": 10, "h": 10}])["created"][0]
    with pytest.raises(Exception, match="did not verify"):          # KOMPAS itself marks it invalid (error 54)
        be.part_extrude(h3, beside, depth=10, op="intersect")
    around = be.sketch_create(h3, "XY", [{"type": "rect", "x": -5, "y": -5, "w": 40, "h": 40}])["created"][0]
    with pytest.raises(Exception, match="encloses the whole body"):
        be.part_extrude(h3, around, depth=30, op="intersect")


def test_a_surface_by_a_mesh_of_points_is_thickened_into_a_body(be, opened):
    """backlog-next block ПВ (lesson 9; s145): part_sweep_loft(kind=surface) — a mesh of points makes a surface
    (IMeshPointsSurface), `thicken` makes a solid of it: a FLAT 40 x 40 mesh thickened by 3 mm is 4 800 mm³; a refused
    spec says what is wrong."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    rows = [[[x * 20.0, y * 20.0, 0.0] for y in range(3)] for x in range(3)]
    s = be.part_sweep_loft(h, "surface", surface={"op": "points", "rows": rows}, name="Сетка")
    surf = s["created"][0]
    assert s["degree"] == 3, s          # protocol 59: KOMPAS's 4, capped by the 3 points a row
    assert be.inspect_model(h, ["mass"])["mass"]["volume_mm3"] == pytest.approx(0, abs=1e-6)
    assert [b["kind"] for b in be.inspect_model(h, ["bodies"])["bodies"]] == ["surface"]       # ПВ.2
    m = be.part_pattern(h, "mirror_body", [], plane="ZY")       # protocol 59 (A11): not «nothing was copied»
    assert not any("nothing was copied" in w for w in m.get("warnings", [])), m
    assert any("do not see surfaces" in w for w in m.get("warnings", [])), m
    t = be.part_sweep_loft(h, "surface", surface={"op": "thicken", "surfaces": [surf], "thickness": 3.0})
    assert t["receipt"]["volume_delta_mm3"] == pytest.approx(4800, rel=1e-3), t["receipt"]
    assert "solid" in [b["kind"] for b in be.inspect_model(h, ["bodies"])["bodies"]]
    with pytest.raises(Exception, match="at least 2 rows"):
        be.part_sweep_loft(h, "surface", surface={"op": "points", "rows": [[[0, 0, 0], [1, 0, 0]]]})
    with pytest.raises(Exception, match="unknown"):
        be.part_sweep_loft(h, "surface", surface={"op": "thicken", "surfaces": [surf], "thickness": 1, "depth": 2})


def test_a_boss_that_misses_the_base_says_it_made_a_second_body(be, opened):
    """backlog-next В5 (lesson 24 pass, false success): a boss not touching the body is a second body — named in the
    answer; one that overlaps the base is not."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    a = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 20, "h": 20}])["created"][0]
    first = be.part_extrude(h, a, depth=10)
    assert not [w for w in first.get("warnings", []) if "second" in w], first.get("warnings")   # lesson 18 pass
    far = be.sketch_create(h, "XY", [{"type": "rect", "x": 100, "y": 0, "w": 20, "h": 20}])["created"][0]
    r = be.part_extrude(h, far, depth=10)
    assert any("second, separate body" in w for w in r.get("warnings", [])), r.get("warnings")
    near = be.sketch_create(h, "XY", [{"type": "rect", "x": 10, "y": 0, "w": 20, "h": 20}])["created"][0]
    r2 = be.part_extrude(h, near, depth=5)
    assert not [w for w in r2.get("warnings", []) if "second" in w], r2.get("warnings")


def test_the_first_solid_beside_surfaces_is_no_second_body(be, opened):
    """Pass 72 (lesson 20 П3, О2, К2, КЛ3, ПЛ3): in a part holding only the surfaces of a copy the first boss was
    answered «does not touch the existing body» - a surface is no body a boss joins; a boss away from that solid is."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    rows = [[[x * 20.0, y * 20.0, 0.0] for y in range(3)] for x in range(3)]
    be.part_sweep_loft(h, "surface", surface={"op": "points", "rows": rows})
    a = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 20, "h": 20}])["created"][0]
    first = be.part_extrude(h, a, depth=10)
    assert not [w for w in first.get("warnings", []) if "does not touch" in w], first.get("warnings")
    far = be.sketch_create(h, "XY", [{"type": "rect", "x": 100, "y": 0, "w": 20, "h": 20}])["created"][0]
    r = be.part_extrude(h, far, depth=10)
    assert any("second, separate body" in w for w in r.get("warnings", [])), r.get("warnings")


def test_a_boss_joins_only_the_bodies_given(be, opened):
    """Plan 09 cause 1 (lesson 20, pass 59: a boss swallowed copied bodies, 12 -> 11, and said nothing); s280: a boss
    over two bodies joins both and the answer says so; with bodies=[A] («Область применения») B stays apart."""
    def two_bodies():
        h = be.doc_create("part")["document"]["doc"]
        opened.append(h)
        a = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 20, "h": 20}])["created"][0]
        be.part_extrude(h, a, depth=10)
        b = be.sketch_create(h, "XY", [{"type": "rect", "x": 30, "y": 0, "w": 20, "h": 20}])["created"][0]
        be.part_extrude(h, b, depth=10, new_body=True)
        c = be.sketch_create(h, "XY", [{"type": "rect", "x": 15, "y": 5, "w": 20, "h": 10}])["created"][0]
        return h, c
    h, c = two_bodies()
    r = be.part_extrude(h, c, depth=10)
    assert any("joined 2 bodies into one" in w for w in r.get("warnings", [])), r.get("warnings")
    assert len(be.inspect_model(h, ["bodies"])["bodies"]) == 1
    h, c = two_bodies()
    bs = be.inspect_model(h, ["bodies"])["bodies"]
    a_obj = next(b["obj"] for b in bs if b["bbox_mm"][0] < 1)
    r = be.part_extrude(h, c, depth=10, bodies=[a_obj])
    assert not [w for w in r.get("warnings", []) if "joined" in w], r.get("warnings")
    boxes = sorted(b["bbox_mm"][:4:3] for b in be.inspect_model(h, ["bodies"])["bodies"])
    assert boxes == [[0.0, 35.0], [30.0, 50.0]], boxes
    with pytest.raises(Exception) as e:
        be.part_extrude(h, c, depth=5, bodies=[a_obj], new_body=True)
    assert "new_body" in str(e.value)


def test_3d_curves_and_a_surface_by_a_mesh_of_curves(be, opened):
    """backlog-next ПВ (lesson 9 pass, the recipe of the probes): aux_plane(kind=polyline|spline, points) makes a
    3D curve (AddVertex + SetParamVertex), surface(op=curves) a surface by a mesh of them (two U curves and two V
    curves through shared corner points), thicken makes a body of it."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    a = be.aux_plane(h, kind="polyline", points=[[0, 0, 0], [40, 0, 0]])["created"][0]
    b = be.aux_plane(h, kind="polyline", points=[[0, 30, 0], [40, 30, 0]])["created"][0]
    c = be.aux_plane(h, kind="polyline", points=[[0, 0, 0], [0, 30, 0]])["created"][0]
    d = be.aux_plane(h, kind="polyline", points=[[40, 0, 0], [40, 30, 0]])["created"][0]
    s = be.part_sweep_loft(h, "surface", surface={"op": "curves", "u_curves": [a, b], "v_curves": [c, d]})
    t = be.part_sweep_loft(h, "surface", surface={"op": "thicken", "surfaces": [s["created"][0]], "thickness": 2.0})
    assert t["receipt"]["volume_delta_mm3"] == pytest.approx(40 * 30 * 2, rel=1e-3), t["receipt"]
    sp = be.aux_plane(h, kind="spline", points=[[0, 0, 50], [20, 10, 55], [40, 0, 50]])
    assert sp["created"]
    with pytest.raises(Exception, match="needs points"):
        be.aux_plane(h, kind="polyline", points=[[0, 0, 0]])


def test_a_ruled_surface_takes_split_edges(be, opened):
    """Ш10 lesson 21 (s301): «Разбивать на грани» decides whether a guide of two COLLINEAR segments gives one face or
    one per segment (2). A corner splits the surface anyway, so only the collinear pair is a control; KOMPAS's
    default is on."""
    from kompas_mcp.backends.com import as_list, cast
    from kompas_mcp.backends.com_select import o3d_face
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    segs = {}
    for key, pts in (("a1", [[0, 0, 0], [20, 20, 0]]), ("a2", [[20, 20, 0], [40, 40, 0]]),
                     ("b1", [[0, 30, 0], [20, 50, 0]]), ("b2", [[20, 50, 0], [40, 70, 0]])):
        segs[key] = be.aux_plane(h, kind="polyline", points=pts)["created"][0]
    for name, split in (("Р1", False), ("Р2", True)):
        r = be.part_sweep_loft(h, "surface", surface={"op": "ruled", "curves1": [segs["a1"], segs["a2"]],
                                                      "curves2": [segs["b1"], segs["b2"]], "split_edges": split},
                               name=name)
        assert r["created"], r
    part = be._top_part(be._resolve(h)[0])[1]
    faces = {}
    for f in as_list(cast(part, "IFeature7").SubFeatures(0, True, False)):
        f7 = cast(f, "IFeature7")
        name = str(f7.Name).strip()
        if name in ("Р1", "Р2"):
            faces[name] = len(as_list(f7.ModelObjects(o3d_face)))
    assert faces == {"Р1": 1, "Р2": 2}, faces
    with pytest.raises(Exception) as e:
        be.part_sweep_loft(h, "surface", surface={"op": "ruled", "curves1": [segs["a1"]],
                                                  "curves2": [segs["b1"]], "split": True})
    assert "unknown" in str(e.value), e.value


def test_select_body_only_leaves_the_trajectory_out(be, opened):
    """Pass 21 F3 (lesson 3 step 17): a sweep keeps its trajectory as an o3d_edge of the part, so
    select(kind='edge') counted 13 for a 12-edge swept body and the lesson had to take edges by list position.
    body_only keeps the edges that bound a face, and `created_by=<the sweep>` names its own 12."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    path = be.aux_plane(h, kind="polyline", points=[[0, 0, 0], [100, 0, 0]])["created"][0]
    prof = be.sketch_create(h, "ZY", [{"type": "rect", "x": -10, "y": -10, "w": 20, "h": 20}])["created"][0]
    sweep = be.part_sweep_loft(h, "sweep", profile=prof, path=[path], name="Элемент")["created"][0]
    assert be.select(h, {"kind": "edge"})["count"] == 13            # 12 body edges + the trajectory curve
    assert be.select(h, {"kind": "edge", "body_only": True})["count"] == 12
    assert be.select(h, {"kind": "edge", "created_by": sweep})["count"] == 12
    with pytest.raises(Exception) as e:
        be.select(h, {"kind": "face", "body_only": True})
    assert "only" in str(e.value), e.value


def test_select_finds_the_points_of_a_3d_curve(be, opened):
    """Pass 73 F1 (s302): a 3D spline's own point («Вершина ( 13 )», type 572) is no topology vertex, so
    select(kind=vertex) counted nothing and lesson 21's nose surface had to take the handle from inspect_model's
    variables. Now the owner decides — a curve of the part counts, the outlines of the default planes do not."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sp = be.aux_plane(h, kind="spline", points=[[0, 0, 0], [20, 10, 5], [40, 0, 0]])["created"][0]
    be.aux_plane(h, kind="polyline", points=[[0, 0, 30], [20, 10, 35], [40, 0, 30], [60, 0, 35]])
    got = sorted(tuple(round(c, 6) for c in x["point"])
                 for x in be.select(h, {"kind": "vertex", "created_by": sp})["candidates"])
    assert got == [(0.0, 0.0, 0.0), (20.0, 10.0, 5.0), (40.0, 0.0, 0.0)], got
    assert be.select(h, {"kind": "vertex"})["count"] == 7            # 3 spline + 4 polyline, no plane corners


def test_copy_objects_brings_the_bodies_of_another_part(be, opened, tmp_path):
    """Г10 (lessons 18, 32): part_body(kind=copy, source=file) — the bodies of a saved part come into a new part as a
    feature; the source is read hidden and left as it was."""
    src = be.doc_create("part")["document"]["doc"]
    opened.append(src)
    sk = be.sketch_create(src, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 40, "h": 20}])["created"][0]
    be.part_extrude(src, sk, depth=10, name="Блок")
    path = str(tmp_path / "src.m3d")
    opened[-1] = be.doc_save(src, path)["document"]["doc"]
    dst = be.doc_create("part")["document"]["doc"]
    opened.append(dst)
    r = be.part_body(dst, "copy", source=path, name="Копия")
    assert r["receipt"]["volume_delta_mm3"] == pytest.approx(8000, abs=0.01), r
    assert be.inspect_model(dst, ["mass"])["mass"]["volume_mm3"] == pytest.approx(8000, abs=0.01)
    with pytest.raises(Exception, match="source"):
        be.part_body(dst, "copy")


def test_surfaces_by_extrusion_and_revolution_become_solids(be, opened):
    """Lesson 32 pass (lesson 6 of the series): part_sweep_loft(kind=surface, op=extrude | revolve) — an extruded
    surface of an open profile has no volume (kind «surface»), `thicken` turns it into a solid; a vertical line
    revolved about Y makes a surface of revolution 20 wide (⌀20) and 30 high."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "polyline", "closed": False,
                                     "points": [[0, 0], [40, 0], [40, 30]]}])["created"][0]
    s = be.part_sweep_loft(h, "surface", surface={"op": "extrude", "sketch": sk, "depth": 20}, name="Выдавл")
    assert be.inspect_model(h, ["mass"])["mass"]["volume_mm3"] == pytest.approx(0, abs=1e-6)
    assert [b["kind"] for b in be.inspect_model(h, ["bodies"])["bodies"]] == ["surface"]
    t = be.part_sweep_loft(h, "surface", surface={"op": "thicken", "surfaces": [s["created"][0]], "thickness": 2.0})
    assert t["receipt"]["volume_delta_mm3"] > 0, t["receipt"]
    h2 = be.doc_create("part")["document"]["doc"]
    opened.append(h2)
    sk2 = be.sketch_create(h2, "XY", [{"type": "line", "x1": 10, "y1": 0, "x2": 10, "y2": 30}])["created"][0]
    r = be.part_sweep_loft(h2, "surface", surface={"op": "revolve", "sketch": sk2, "axis": "Y"})
    assert r["created"], r
    box = be.inspect_model(h2, ["bbox"])["bbox_mm"]
    assert box["size"][0] == pytest.approx(20, abs=0.01) and box["size"][1] == pytest.approx(30, abs=0.01), box


def test_a_surface_is_trimmed_by_a_plane_and_a_face_is_removed(be, opened):
    """Lesson 32 pass (lesson 6): surface ops trim (TrimmedSurfaces: a plane cuts the surface, `reverse` keeps the
    other side) and remove_faces (FaceRemovers)."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "polyline", "closed": False,
                                     "points": [[0, 0], [40, 0], [40, 30]]}])["created"][0]
    s = be.part_sweep_loft(h, "surface", surface={"op": "extrude", "sketch": sk, "depth": 20})["created"][0]
    pl = be.aux_plane(h, "XY", offset=10)["created"][0]
    tr = be.part_sweep_loft(h, "surface", surface={"op": "trim", "surface": s, "cutter": pl})
    assert tr["trim"]["box_before_mm"]["max"][2] == pytest.approx(20, abs=0.01)
    assert tr["trim"]["box_after_mm"]["min"][2] == pytest.approx(10, abs=0.01)         # the kept side is named
    box = be.inspect_model(h, ["bbox"])["bbox_mm"]
    assert (box["min"][2], box["max"][2]) == (pytest.approx(10, abs=0.01), pytest.approx(20, abs=0.01)), box
    faces = be.select(h, {"kind": "face"})["candidates"]
    assert len(faces) == 2, faces                               # the two sides of the open profile
    be.part_sweep_loft(h, "surface", surface={"op": "remove_faces", "faces": [faces[0]["topo"]]})
    assert len(be.select(h, {"kind": "face"})["candidates"]) == 1


def test_a_local_coordinate_system_is_made_at_a_point(be, opened):
    """Lesson 32 pass (lesson 6): aux_plane(kind=cs, at=[x, y, z]) — «ЛСК» (LocalCoordinateSystems); named, in the
    tree, origin read back."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    r = be.aux_plane(h, kind="cs", at=[10, 20, 30], name="ЛСК1")
    assert r["created"], r
    names = [t["name"] for t in be.inspect_model(h, ["tree"])["tree"]]
    assert "ЛСК1" in names, names
    with pytest.raises(Exception, match="origin"):
        be.aux_plane(h, kind="cs")


def test_a_collection_of_geometry_holds_the_bodies(be, opened):
    """Lesson 32 pass (lesson 6): part_body(kind=collection, bodies=[obj:…]) — «Коллекция геометрии»."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 40, "h": 30}])["created"][0]
    be.part_extrude(h, sk, depth=20)
    body = be.inspect_model(h, ["bodies"])["bodies"][0]["obj"]
    r = be.part_body(h, "collection", bodies=[body], name="Коллекция1")
    assert r["created"], r
    with pytest.raises(Exception, match="collection needs bodies"):
        be.part_body(h, "collection")


def test_copy_objects_takes_one_collection_of_the_source(be, opened, tmp_path):
    """Protocols 59, 61 (lessons 20, 24; s212): «Копировать объекты: коллекция «Для Верха корпуса»» — part_body(copy)
    took ALL the source's bodies and surfaces; a collection could not be chosen. collection=<name> copies what it
    holds; an unknown name lists the source's collections."""
    src = be.doc_create("part")["document"]["doc"]
    opened.append(src)
    for x, w in ((0, 10), (50, 20)):
        sk = be.sketch_create(src, "XY", [{"type": "rect", "x": x, "y": 0, "w": w, "h": 10}])["created"][0]
        be.part_extrude(src, sk, depth=10)                                 # 1 000 and 2 000 mm³, two bodies
    big = be.inspect_model(src, ["bodies"])["bodies"][-1]["obj"]
    be.part_body(src, "collection", bodies=[big], name="Для копии")
    path = str(tmp_path / "src_col.m3d")
    opened[-1] = be.doc_save(src, path)["document"]["doc"]
    dst = be.doc_create("part")["document"]["doc"]
    opened.append(dst)
    r = be.part_body(dst, "copy", source=path, collection="Для копии")
    assert r["receipt"]["volume_delta_mm3"] == pytest.approx(2000, abs=0.01), r
    assert r["copy_source"]["collection"] == "Для копии", r
    with pytest.raises(Exception, match="no collection"):
        be.part_body(dst, "copy", source=path, collection="Нет такой")
    whole = be.part_body(be.doc_create("part")["document"]["doc"], "copy", source=path)
    opened.append(whole["doc"])
    assert whole["copy_source"]["collections_in_source"] == ["Для копии"], whole


def test_a_collection_of_surfaces_only_is_copied(be, opened, tmp_path):
    """Pass 72 (lesson 20 В15, A28-A29): «Копировать объекты: коллекция «Для Верха корпуса_2»» - a collection of
    surfaces only - was refused by the volume check (VERIFY_FAILED «surfaces add no volume»); the lesson copies just
    that. Its surfaces coming over is what is checked."""
    src = be.doc_create("part")["document"]["doc"]
    opened.append(src)
    rows = [[[x * 20.0, y * 20.0, 0.0] for y in range(3)] for x in range(3)]
    be.part_sweep_loft(src, "surface", surface={"op": "points", "rows": rows})
    sk = be.sketch_create(src, "XY", [{"type": "rect", "x": 100, "y": 0, "w": 10, "h": 10}])["created"][0]
    be.part_extrude(src, sk, depth=10)
    sobj = next(b["obj"] for b in be.inspect_model(src, ["bodies"])["bodies"] if b["kind"] == "surface")
    be.part_body(src, "collection", bodies=[sobj], name="Поверхности")
    path = str(tmp_path / "src_surf.m3d")
    opened[-1] = be.doc_save(src, path)["document"]["doc"]
    dst = be.doc_create("part")["document"]["doc"]
    opened.append(dst)
    r = be.part_body(dst, "copy", source=path, collection="Поверхности")
    assert r["copy_source"].get("surfaces_only") is True, r
    assert [b["kind"] for b in be.inspect_model(dst, ["bodies"])["bodies"]] == ["surface"]


def test_copy_objects_places_the_copy_by_a_local_cs_of_the_source(be, opened, tmp_path):
    """Protocol 61 (lesson 24, Ч5.37): «ЛСК источника» — part_body(copy) had no key for it. cs=<name> places the copy by
    that local CS of the source; an unknown name lists them."""
    src = be.doc_create("part")["document"]["doc"]
    opened.append(src)
    sk = be.sketch_create(src, "XY", [{"type": "rect", "x": 100, "y": 0, "w": 10, "h": 10}])["created"][0]
    be.part_extrude(src, sk, depth=10)
    be.aux_plane(src, kind="cs", at=[100, 0, 0], name="ЛСК: Дышло")
    path = str(tmp_path / "src_cs.m3d")
    opened[-1] = be.doc_save(src, path)["document"]["doc"]
    dst = be.doc_create("part")["document"]["doc"]
    opened.append(dst)
    r = be.part_body(dst, "copy", source=path, cs="ЛСК: Дышло")
    assert r["copy_source"]["cs"] == "ЛСК: Дышло" and r["receipt"]["volume_delta_mm3"] == pytest.approx(1000), r
    box = be.inspect_model(dst, ["bbox"])["bbox_mm"]["min"]
    plain = be.doc_create("part")["document"]["doc"]
    opened.append(plain)
    be.part_body(plain, "copy", source=path)
    assert box != be.inspect_model(plain, ["bbox"])["bbox_mm"]["min"], box               # the local CS moved it
    with pytest.raises(Exception, match="no local CS"):
        be.part_body(dst, "copy", source=path, cs="Нет")


def test_a_collection_copied_by_a_local_cs_is_placed_by_it(be, opened, tmp_path):
    """Pass 70 (lesson 24 ч. 6): part_body(copy, collection=, cs=) answered ok with the copy where it lies in the
    source - KOMPAS drops the local CS of a collection. The collection's bodies are given instead and the copy moves."""
    src = be.doc_create("part")["document"]["doc"]
    opened.append(src)
    sk = be.sketch_create(src, "XY", [{"type": "rect", "x": 100, "y": 0, "w": 10, "h": 10}])["created"][0]
    be.part_extrude(src, sk, depth=10)
    cs = be.aux_plane(src, kind="cs", at=[100, 0, 0], name="ЛСК: Куб")["created"][0]
    col = be.part_body(src, "collection", bodies=[be.inspect_model(src, ["bodies"])["bodies"][0]["obj"], cs],
                       name="Куб")
    # the local CS went into the collection without a word; a copy of it takes bodies only
    assert col["collection"]["not_bodies"] and any("no bodies" in w for w in col.get("warnings", [])), col
    path = str(tmp_path / "src_col_cs.m3d")
    opened[-1] = be.doc_save(src, path)["document"]["doc"]
    dst = be.doc_create("part")["document"]["doc"]
    opened.append(dst)
    r = be.part_body(dst, "copy", source=path, collection="Куб", cs="ЛСК: Куб")
    assert r["receipt"]["volume_delta_mm3"] == pytest.approx(1000), r
    assert be.inspect_model(dst, ["bbox"])["bbox_mm"]["min"][0] == pytest.approx(0, abs=0.01), r   # not 100
    assert any("collection holds now" in w for w in r.get("warnings", [])), r


def test_a_sketch_that_breaks_an_earlier_feature_says_so(be, opened):
    """Pass 70 F70-A7: a sketch_create answered ok while an earlier boss went invalid (-137.5 mm3) and said nothing
    (only the receipt's volume delta). A sketch or a construction element takes no material: when the part lost
    some, the answer names the features that are invalid now."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    a = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 20, "h": 20}])["created"][0]
    be.part_extrude(h, a, depth=10)
    b = be.sketch_create(h, "XY", [{"type": "circle", "xc": 50, "yc": 10, "r": 5}])["created"][0]
    be.part_extrude(h, b, depth=10, new_body=True)
    r = be.sketch_create(h, "XY", [{"type": "line", "x1": 45, "y1": 0, "x2": 55, "y2": 0}], into=b, remove=["x0"])
    assert r["receipt"]["volume_delta_mm3"] < -100, r["receipt"]
    assert any("invalid now" in w for w in r.get("warnings", [])), r.get("warnings")


def test_excluding_a_feature_names_the_ones_kompas_excluded_with_it(be, opened):
    """Pass 70 F70-A6: feature_edit(exclude=true) of a copy took all 17 features after it along and the answer said
    only that the part lost its volume. Now it names the features KOMPAS excluded with the one asked."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    a = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 20, "h": 20}])["created"][0]
    base = be.part_extrude(h, a, depth=10)["created"][0]
    top = be.select(h, {"kind": "face", "normal": [0, 0, 1], "at": [10, 10, 10], "expect_count": 1})
    s = be.sketch_create(h, top["candidates"][0]["topo"], [{"type": "circle", "xc": 10, "yc": 10, "zc": 10, "r": 3}],
                         model_points=True)["created"][0]
    be.part_extrude(h, s, depth=5)
    r = be.feature_edit(h, base, exclude=True)
    assert r.get("also_excluded"), r
    assert any("more feature" in w for w in r.get("warnings", [])), r.get("warnings")


def test_a_body_is_mirrored_beside_surfaces(be, opened):
    """Pass 71 (lesson 20 В14 / Н13, s291): with surfaces among the part's bodies (a copied collection brought 9)
    «Зеркально отразить тело» with no bodies given failed - ok, Δ0, «nothing was copied». The solids are mirrored,
    the answer names the surfaces left; a body can be named."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    rows = [[[x * 20.0, y * 20.0, 50.0] for y in range(3)] for x in range(3)]
    be.part_sweep_loft(h, "surface", surface={"op": "points", "rows": rows}, name="Сетка")
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 10, "y": 0, "w": 100, "h": 40}])["created"][0]
    be.part_extrude(h, sk, depth=10)
    m = be.part_pattern(h, "mirror_body", [], plane="ZY")
    rc = m["receipt"]
    assert rc["metrics_after"]["volume_mm3"] == pytest.approx(2 * rc["metrics_before"]["volume_mm3"], abs=1e-3), m
    assert any("surface(s) of the part were not mirrored" in w for w in m.get("warnings", [])), m
    solid = [b for b in be.inspect_model(h, ["bodies"])["bodies"] if b["kind"] == "solid"]
    n = be.part_pattern(h, "mirror_body", [solid[0]["obj"]], plane="XY")
    assert n["receipt"]["volume_delta_mm3"] == pytest.approx(40000, rel=1e-6), n["receipt"]


def test_single_faces_of_a_layout_component_are_copied(be, opened, tmp_path):
    """Pass 71 (lesson 20 К1, ПЛ1, КЛ1; s294): ASCON's Кнопки copy 3 single faces of the layout (one of it, two of its
    component Опоры); part_body(copy) took a whole collection or a whole file. Faces picked with select in the open
    layout (created_by=<component>) are copied as surfaces that follow the layout file."""
    import shutil

    from p09_common import TUT
    src = TUT / "Приемы_работы_в_КОМПАС-3D" / "12.Дисковод"
    if not src.is_dir():
        pytest.skip("no Tutorials sample")
    lay = tmp_path / "lay"
    shutil.copytree(src, lay)  # kompas-closed: the Tutorials sample is not open in KOMPAS
    lh = be.doc_open(str(lay / "Компоновка.a3d"), read_only=True)["document"]["doc"]
    opened.append(lh)
    op = next(c for c in be.asm_components(lh)["components"] if c["name"].startswith("Опоры"))
    face = be.select(lh, {"kind": "face", "created_by": op["obj"]})["candidates"][0]["topo"]
    own = be.select(lh, {"kind": "face", "surface_type": "plane"})["candidates"][0]["topo"]
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    r = be.part_body(h, "copy", bodies=[own, face])
    assert r["copy_source"]["picked"] == 2 and r["copy_source"]["file"].endswith("Компоновка.a3d"), r
    kinds = [b["kind"] for b in be.inspect_model(h, ["bodies"])["bodies"]]
    assert kinds and set(kinds) == {"surface"}, kinds
    with pytest.raises(Exception, match="ONE source"):
        be.part_body(h, "copy", bodies=[face, "obj:1:x"])
    # pass 72 (Пн1, A85): the sample's Панель copies the layout's faces AND its bodies Тело 3, Тело 4 - obj: of the
    # source's bodies (inspect_model there) go with the faces
    sol = [b for b in be.inspect_model(lh, ["bodies"])["bodies"] if b["kind"] == "solid" and b["name"] in
           ("Тело 3", "Тело 4")][:2]
    h2 = be.doc_create("part")["document"]["doc"]
    opened.append(h2)
    r2 = be.part_body(h2, "copy", bodies=[own, *[b["obj"] for b in sol]])
    assert r2["copy_source"]["picked"] == 3 and r2["copy_source"]["bodies"] == 2, r2
    kinds = sorted(b["kind"] for b in be.inspect_model(h2, ["bodies"])["bodies"])
    assert kinds == ["solid", "solid", "surface"], kinds
    # pass 72 (П1-П2, A67-A69; s299): a copied EDGE is a curve of the part with no face beside it - select dropped it
    # with the plane outlines and sketch lines (it was projected by obj only)
    lay_edge = be.select(lh, {"kind": "edge", "at": [191, 0, 38.5], "expect_count": 1})["candidates"][0]["topo"]
    h3 = be.doc_create("part")["document"]["doc"]
    opened.append(h3)
    be.part_body(h3, "copy", bodies=[lay_edge])
    be.sketch_create(h3, "XY", [{"type": "line", "x1": 0, "y1": 0, "x2": 10, "y2": 0}])
    got = be.select(h3, {"kind": "edge", "at": [191, 0, 38.5], "expect_count": 1})["candidates"][0]
    assert got["length_mm"] == pytest.approx(130.0, abs=1e-6), got
    assert be.select(h3, {"kind": "edge", "at": [5, 0, 0]})["count"] == 0          # the sketch line is no edge
    boxes = [b["bbox_mm"] for b in sol]
    want = sum((g[3] - g[0]) * (g[4] - g[1]) * (g[5] - g[2]) for g in boxes)          # the two bodies are boxes
    assert be.inspect_model(h2, ["mass"])["mass"]["volume_mm3"] == pytest.approx(want, rel=1e-6)
