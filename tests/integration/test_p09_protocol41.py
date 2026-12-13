"""Live, re-pass of lessons 23-25 and 33 (protocol 41): calls that answered ok and kept nothing / did something other
than asked. Only our own temporary documents."""
# ruff: noqa: F811  (the fixtures imported from p09_common are the tests' parameters)

import os

import pytest
from p09_common import _plate, be, opened  # noqa: F401  (fixtures)

pytestmark = [pytest.mark.kompas,
              pytest.mark.skipif(os.environ.get("KOMPAS_INTEGRATION") != "1", reason="KOMPAS_INTEGRATION!=1")]


def test_a_variable_of_a_fragment_keeps_all_its_digits(be, opened, tmp_path):
    """variables_set wrote an existing variable with «:g»: 142.367656 became 142.368."""
    fh = be.doc_create("fragment")["document"]["doc"]
    fh = be.doc_save(fh, str(tmp_path / "digits_p41.frw"))["document"]["doc"]
    opened.append(fh)
    be.variables_set(fh, [{"name": "zz", "value": 1.0}])
    r = be.variables_set(fh, [{"name": "zz", "value": 142.367656}])
    assert float(r["variables"][0]["expression"].replace(",", ".")) == 142.367656, r
    r = be.variables_set(fh, [{"name": "zz", "value": 99.1234567}])
    assert float(r["variables"][0]["expression"].replace(",", ".")) == 99.1234567, r


def test_drawing_on_a_read_only_document_is_refused(be, opened, tmp_path):
    """drw_draw said ok in a document opened read-only, and doc_save then refused: nothing could be kept."""
    dh = be.doc_create("drawing")["document"]["doc"]
    path = str(tmp_path / "ro_p41.cdw")
    dh = be.doc_save(dh, path)["document"]["doc"]
    be.doc_close(dh)
    dh = be.doc_open(path, read_only=True)["document"]["doc"]
    opened.append(dh)
    with pytest.raises(Exception, match="read-only"):
        be.drw_draw(dh, 0, [{"type": "line", "x1": 60, "y1": 100, "x2": 200, "y2": 100}])


def test_attaching_the_same_file_twice_does_not_double_the_row(be, opened, tmp_path):
    """spec_edit(attach) on a drawing put the same model in again: the row came twice."""
    ph = be.doc_create("part")["document"]["doc"]
    sk = be.sketch_create(ph, "XY", [{"type": "rect", "x": -10, "y": -10, "w": 20, "h": 20}])["created"][0]
    be.part_extrude(ph, sk, depth=5)
    model = str(tmp_path / "model_p41.m3d")
    ph = be.doc_save(ph, model)["document"]["doc"]
    opened.append(ph)
    dh = be.doc_create("drawing")["document"]["doc"]
    dh = be.doc_save(dh, str(tmp_path / "sheet_p41.cdw"))["document"]["doc"]
    opened.append(dh)
    r1 = be.spec_edit(dh, attach=[model])
    r2 = be.spec_edit(dh, attach=[model])
    assert len(r2["rows"]) == len(r1["rows"]), (r1, r2)
    assert any("already attached" in w for w in r2.get("warnings", [])), r2


def test_projecting_a_plane_into_a_sketch_is_refused(be, opened):
    """A plane has no outline: the call said ok and the sketch stayed empty."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    pl = be.aux_plane(h, base="XY", offset=20)["created"][0]
    with pytest.raises(Exception, match="no outline"):
        be.sketch_create(h, "ZX", [{"type": "projection", "of": pl}])


def test_thickening_a_shell_through_two_bodies_warns(be, opened):
    """A shell crossing two solids is added to them (they fuse): ok and a quiet answer before."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    a = be.sketch_create(h, "XY", [{"type": "circle", "xc": 0, "yc": 0, "r": 10.5}])["created"][0]
    be.part_extrude(h, a, depth=10, new_body=True)
    pl = be.aux_plane(h, base="XY", offset=20)["created"][0]
    b = be.sketch_create(h, pl, [{"type": "circle", "xc": 0, "yc": 0, "r": 10.5}])["created"][0]
    be.part_extrude(h, b, depth=10, new_body=True)
    c = be.sketch_create(h, "XY", [{"type": "circle", "xc": 0, "yc": 0, "r": 10}])["created"][0]
    s = be.part_sweep_loft(h, "surface", surface={"op": "extrude", "sketch": c, "depth": 30})["created"][0]
    r = be.part_sweep_loft(h, "surface", surface={"op": "thicken", "surfaces": [s], "thickness": 2})
    assert any("joined the solids" in w for w in r.get("warnings", [])), r


def test_a_mate_says_which_component_moved(be, opened, tmp_path):
    """obj1 fixed, obj2 free: the free one slid to it and the answer did not say so."""
    _, path = _plate(be, opened, tmp_path)
    a = be.doc_create("assembly")["document"]["doc"]
    opened.append(a)
    ca = be.asm_add_component(a, path, fixed=True)["created"][0]
    cb = be.asm_add_component(a, path)["created"][0]
    be.asm_edit(a, "move", cb, origin=[0, 0, 50])
    r = be.asm_mate(a, "coincident", f"{ca}/XY", f"{cb}/XY", alignment="same")
    assert r["moved"] == [cb], r
    assert any("moved the component of obj2" in w for w in r.get("warnings", [])), r


def test_flaps_bent_over_each_other_on_the_second_end_are_named(be, opened, tmp_path):
    """Three flaps on each end of a sheet bent over: on the second end they lay on the first end's — ok, same volume."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"id": "p", "type": "polyline", "closed": False,
                                     "points": [[-50, 0], [-25, 0], [-25, 50], [25, 50], [25, 0], [50, 0]]}],
                          parametric=False)["created"][0]
    be.part_sheet_metal(h, "shell", sketch=sk, thickness=1, radius=2, k_factor=0.4, depth=100)
    warned = []
    for z in (0, 100):
        for x, y, pl in ((-25, 25, {"slope_left": 45}), (25, 25, {"slope_right": 45}),
                         (0, 50, {"slope_left": 45, "slope_right": 45})):
            e = be.select(h, {"kind": "edge", "at": [x, y, z], "expect_count": 1})["candidates"][0]["topo"]
            r = be.part_sheet_metal(h, "bend", edges=[e], length=22.5, angle=90, radius=2, place=pl)
            warned += [w for w in r.get("warnings", []) if "lies on another flap" in w]
    assert warned, "no overlap named"


def test_a_copied_assembly_with_its_own_parts_is_not_accused(be, opened, tmp_path):
    """A copy of an assembly with a copy of its part resolves to the copy (the check for a stranger's file stays quiet;
    the substitution itself appeared only after ~10 h of KOMPAS uptime and is not reproducible on demand)."""
    import shutil
    a_dir, b_dir = tmp_path / "A", tmp_path / "B"
    a_dir.mkdir()
    b_dir.mkdir()
    _, part = _plate(be, opened, a_dir, name="plate_p41")
    ah = be.doc_create("assembly")["document"]["doc"]
    be.asm_add_component(ah, part, fixed=True)
    asm = str(a_dir / "asm_p41.a3d")
    ah = be.doc_save(ah, asm)["document"]["doc"]
    be.doc_close(ah)
    shutil.copy(part, b_dir / os.path.basename(part))  # kompas-closed: only READS the saved part
    shutil.copy(asm, b_dir / "asm_p41.a3d")  # kompas-closed: only READS the assembly closed above
    r = be.doc_open(str(b_dir / "asm_p41.a3d"), read_only=True)
    opened.append(r["document"]["doc"])
    assert not any("another folder" in w for w in r.get("warnings", [])), r


def test_between_two_vertices_of_components_is_checked_against_the_model(be, opened, tmp_path):
    """Vertices of two components came in the components' own frames: 71.6 for 208.6, ok. Now measured and refused."""
    _, part = _plate(be, opened, tmp_path, name="plate_v_p41")
    ah = be.doc_create("assembly")["document"]["doc"]
    opened.append(ah)
    ca = be.asm_add_component(ah, part, fixed=True)["created"][0]
    cb = be.asm_add_component(ah, part)["created"][0]
    be.asm_edit(ah, "move", cb, origin=[0, 0, 60])
    ap = str(tmp_path / "asm_v_p41.a3d")
    ah = be.doc_save(ah, ap)["document"]["doc"]
    opened[-1] = ah
    v1 = be.select(ah, {"kind": "vertex", "created_by": ca, "extreme": "min_z"})["candidates"][0]["topo"]
    v2 = be.select(ah, {"kind": "vertex", "created_by": cb, "extreme": "max_z"})["candidates"][0]["topo"]
    dh = be.doc_create("drawing")["document"]["doc"]
    opened.append(dh)
    front = be.drw_create_views(dh, ap, ["front"], scale=1.0)["views"][0]["number"]
    with pytest.raises(Exception, match="KOMPAS measures"):
        be.drw_add_dimension(dh, front, [{"between": [v1, v2]}])


def test_a_layout_component_stays_out_of_the_assembly_volume(be, opened, tmp_path):
    """A layout (skeleton) file inserted as a component was counted as a body: +76 954 mm3 in the lesson."""
    _, part = _plate(be, opened, tmp_path, name="plate_l_p41")
    ah = be.doc_create("assembly")["document"]["doc"]
    opened.append(ah)
    be.asm_add_component(ah, part, fixed=True)
    r = be.asm_add_component(ah, part, layout=True)
    assert r["component"]["layout"] is True, r
    m0, m1 = r["receipt"]["metrics_before"], r["receipt"]["metrics_after"]
    assert m1["volume_mm3"] == pytest.approx(m0["volume_mm3"], rel=1e-9), (m0, m1)


def test_a_copy_of_an_assembly_without_its_parts_says_where_they_came_from(be, opened, tmp_path):
    """Protocol 50 (lesson 30): the assembly copied alone to another folder opened with the parts of the original,
    ok and no word (the earlier check needed a same-named file next to the copy)."""
    import shutil
    a_dir, b_dir = tmp_path / "A", tmp_path / "B"
    a_dir.mkdir()
    b_dir.mkdir()
    _, part = _plate(be, opened, a_dir, name="plate_p50")
    ah = be.doc_create("assembly")["document"]["doc"]
    be.asm_add_component(ah, part, fixed=True)
    asm = str(a_dir / "asm_p50.a3d")
    ah = be.doc_save(ah, asm)["document"]["doc"]
    be.doc_close(ah)
    shutil.copy(asm, b_dir / "asm_p50.a3d")  # kompas-closed: only READS the assembly closed above
    r = be.doc_open(str(b_dir / "asm_p50.a3d"), read_only=True)
    opened.append(r["document"]["doc"])
    assert any("is a copy of" in w for w in r.get("warnings", [])), r


def test_assembly_and_parts_in_sibling_folders_is_not_accused(be, opened, tmp_path):
    """Perf e11cbc1 P2: the usual layout Project\Assemblies + Project\Parts opens without a word about the parts
    lying in another folder."""
    asm_dir, parts_dir = tmp_path / "asm", tmp_path / "parts"
    asm_dir.mkdir()
    parts_dir.mkdir()
    _, part = _plate(be, opened, parts_dir, name="plate_p50b")
    ah = be.doc_create("assembly")["document"]["doc"]
    be.asm_add_component(ah, part, fixed=True)
    asm = str(asm_dir / "node_p50b.a3d")
    ah = be.doc_save(ah, asm)["document"]["doc"]
    be.doc_close(ah)
    r = be.doc_open(asm, read_only=True)
    opened.append(r["document"]["doc"])
    assert not r.get("warnings"), r.get("warnings")
