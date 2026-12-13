"""Live, plan 09 (split from test_p09_frequent, 02.12.2026): the part as a document - picking geometry, the bounding
box, document information, display settings and orientations, the tree pointer, parents and children, variables
and their table, a part from a prototype, export. Our own temporary documents only; ASCON's samples are COPIED to
tmp_path."""
# ruff: noqa: F811  (the fixtures imported from p09_common are the tests' parameters)

import os

import pytest
from p09_common import _plate, be, opened  # noqa: F401  (fixtures)

pytestmark = [pytest.mark.kompas,
              pytest.mark.skipif(os.environ.get("KOMPAS_INTEGRATION") != "1", reason="KOMPAS_INTEGRATION!=1")]


def test_geometry_is_picked_by_position_direction_length_and_neighbour(be, opened, tmp_path):
    """П.24 / gaps Г3, Г8 (4 lessons): edges were picked by index — no filter by point, direction, length or
    neighbour face, no vertices; sketch lines came as edges and radius_mm alone matched planes."""
    h, _ = _plate(be, opened, tmp_path)

    def n(**sel):
        return be.select(h, {"kind": "edge", **sel})["count"]
    assert n() == 12                                                  # the box only, not the sketch's 4 lines
    assert n(direction=[0, 0, 1]) == 4
    assert n(length_mm=80) == 4
    assert n(at=[40, 20, 10]) == 1
    top = be.select(h, {"kind": "face", "surface_type": "plane", "extreme": "max_z", "expect_count": 1}
                    )["candidates"][0]["topo"]
    assert n(adjacent_to=top) == 4
    assert be.select(h, {"kind": "face", "adjacent_to": top})["count"] == 4
    assert be.select(h, {"kind": "vertex"})["count"] == 8
    assert be.select(h, {"kind": "vertex", "at": [-40, -20, 20]})["count"] == 1
    assert be.select(h, {"kind": "face", "radius_mm": 5})["count"] == 0  # planes have no radius


def test_adjacent_to_reads_the_face_alone_and_answers_as_before(be, opened, tmp_path):
    """perf 36ce582 P2: select(adjacent_to) described every edge of the part, then kept the neighbours (6–7 s a call on
    a sheet metal part). Now it reads the face's edges / the faces across them — the answer must be the set the old
    filter (_adjacent over all the part's objects) keeps, holes and a cylinder's seam included."""
    h, _ = _plate(be, opened, tmp_path)
    top = be.select(h, {"kind": "face", "surface_type": "plane", "extreme": "max_z", "expect_count": 1}
                    )["candidates"][0]["topo"]
    hole = be.sketch_create(h, top, [{"type": "circle", "xc": 10, "yc": 0, "r": 5}])["created"][0]
    be.part_extrude(h, hole, op="cut", through=True)
    top = be.select(h, {"kind": "face", "surface_type": "plane", "extreme": "max_z", "expect_count": 1}
                    )["candidates"][0]["topo"]

    def sig(c):
        return tuple(round(x, 4) for k in ("start", "end", "point", "normal") for x in c.get(k, []))
    for kind in ("edge", "face"):
        fast = {sig(c) for c in be.select(h, {"kind": kind, "adjacent_to": top})["candidates"]}
        every = be.select(h, {"kind": kind})["candidates"]
        face = be.resolve_topo(h, top)
        old = {sig(c) for c in every if be._adjacent(be.resolve_topo(h, c["topo"]), kind, face)}
        assert fast == old and fast, (kind, fast ^ old)
    assert be.select(h, {"kind": "edge", "adjacent_to": top, "curve_type": "line"})["count"] == 4
    assert be.select(h, {"kind": "face", "adjacent_to": top, "surface_type": "cylinder"})["count"] >= 1
    # the handles of the face's own edges drive an operation like any other
    e0 = be.select(h, {"kind": "edge", "adjacent_to": top, "curve_type": "line", "length_mm": 80})["candidates"][0]
    assert be.part_fillet_chamfer(h, "fillet", [e0["topo"]], 2.0)["receipt"]["volume_delta_mm3"] < 0


def test_part_from_a_prototype_leaves_the_prototype_untouched(be, opened, tmp_path):
    """Plan 09 п. 4.2: the from_prototype workflow — the prototype opened read-only, Save As a copy, the user's new
    designation and a size changed in the copy; the prototype's file and its variables stay as they were, and
    the copy's variables say what is still the prototype's (the «what remained» check of the prompt)."""
    import os
    proto = str(tmp_path / "proto.m3d")
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 60, "h": 30}])["created"][0]
    be.part_extrude(h, sk, depth=10)
    be.part_set_properties(h, marking="АБВГ.711141.001", name="Планка")
    be.variables_set(h, [{"name": "L", "value": 60, "note": "длина (АБВГ.711141.001)"},
                         {"name": "B", "value": 30, "note": "ширина"}])
    h = be.doc_save(h, proto)["document"]["doc"]
    be._resolve(h)[0].Close(0)
    opened.pop()
    mtime = os.path.getmtime(proto)
    p = be.doc_open(proto, read_only=True)["document"]["doc"]          # step 1
    opened.append(p)
    copy = str(tmp_path / "copy.m3d")
    c = be.doc_save(p, copy)["document"]["doc"]                         # step 2: Save As
    opened[-1] = c
    be.part_set_properties(c, marking="АБВГ.711141.002", name="Планка удлинённая")   # step 3: the user's words
    be.variables_set(c, [{"name": "L", "value": 80}])                   # step 4
    be.doc_save(c)
    assert os.path.getmtime(proto) == mtime                            # the prototype's file untouched
    pv = be.doc_open(proto, read_only=True)["document"]["doc"]
    opened.append(pv)
    old = {v["name"]: v for v in be.inspect_model(pv, ["variables"])["variables"]}
    new = {v["name"]: v for v in be.inspect_model(c, ["variables"])["variables"]}
    assert old["L"]["value"] == 60 and new["L"]["value"] == 80
    same = sorted(n for n in new if n in old and new[n]["value"] == old[n]["value"])         # step 5
    still = [n for n, v in new.items() if "АБВГ.711141.001" in (v.get("note") or "")]
    assert same == ["B"] and still == ["L"], (same, still)
    assert be.inspect_model(c, ["properties"])["properties"]["marking"].startswith("АБВГ.711141.002")


def test_part_bbox_is_the_bodies_not_the_sketches_and_planes(be, opened):
    """П.34 / gap Г11 (3 lessons): bbox_mm took sketches and auxiliary geometry in — a hammer read 165 x 102 mm for a
    157 x 50 body, a part without bodies ±250 mm. Now the bodies; the whole geometry only when no body gives a size."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    empty = be.inspect_model(h, ["bbox"])["bbox_mm"]
    assert empty is None or empty["scope"].startswith("all geometry"), empty     # nothing to measure yet
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": -20, "y": -10, "w": 40, "h": 20}], parametric=True,
                          auto_dimensions=True)
    be.part_extrude(h, sk["created"][0], depth=10)
    pl = be.aux_plane(h, base="XY", offset=300, name="Пл_далеко")
    far = pl["created"][0] if "created" in pl else pl["obj"]
    be.sketch_create(h, far, [{"type": "circle", "xc": 90, "yc": 90, "r": 5}])
    bb = be.inspect_model(h, ["bbox"])["bbox_mm"]
    assert bb["scope"] == "bodies" and bb["size"] == pytest.approx([40, 20, 10], abs=1e-6), bb


def test_features_without_editable_parameters_are_named_not_null(be, opened):
    """П.34 / gap Д1 (3 lessons): a plane at an angle, a mirror … read `kind: null`; now they have a name and read
    as read-only (the change tool says so instead of «not exposed»)."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 40, "h": 20}], parametric=True,
                          auto_dimensions=True)
    be.part_extrude(h, sk["created"][0], depth=10)
    pl = be.aux_plane(h, kind="angle", base="XY", line="X", angle=30, name="Пл30")["created"][0]
    d = be.variables_list(h, pl)["definition"]
    assert d["kind"] == "plane_angle" and d["editable"] == [] and d["read_only"] is True, d
    with pytest.raises(Exception) as e:
        be.feature_set(h, pl, {"angle": 40})
    assert "not exposed" in str(e.value)


def test_document_info_is_set_and_read_back(be, opened):
    """backlog-next ПК3 (lessons 1, 4, 10; s130): developer / checker / approver, litera, comment and «рассекать на
    разрезах» (property 50 — the «не рассекать» of Е27) are the document's own properties: written by name, read back
    in inspect_model(sections=['info']), the dates of the file only read."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    r = be.part_set_info(h, {"developer": "Иванов", "checker": "Петров", "approver": "Сидоров", "litera": "О1",
                             "comment": "учебная деталь", "cut_in_sections": False})
    assert r["info_after"]["developer"] == "Иванов" and r["info_after"]["cut_in_sections"] is False, r
    info = be.inspect_model(h, ["info"])["info"]
    assert (info["checker"], info["approver"], info["litera"]) == ("Петров", "Сидоров", "О1"), info
    with pytest.raises(Exception, match="unknown info key"):
        be.part_set_info(h, {"colour": "red"})


def test_display_settings_are_set_and_read_back_and_the_picture_follows(be, opened):
    """backlog-next ПК4 / Г8 (lessons 1, 2, 3, 4; s131): draw mode, axonometric scheme, hide-all flags, one hidden
    object and the part colour are written and read back; the snapshot changes with them."""
    import base64
    import hashlib

    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 40, "h": 20}], name="Эск")["created"][0]
    be.part_extrude(h, sk, depth=10)

    def shot():
        return hashlib.sha1(base64.b64decode(be.view_capture(h, 300)["png_base64"])).hexdigest()
    base = shot()
    r = be.doc_display(h, draw_mode="wireframe", scheme="z_axonometric", hide_all={"planes": True, "axes": True})
    assert r["display_after"]["draw_mode"] == "wireframe" and r["display_after"]["scheme"] == "z_axonometric", r
    assert r["display_after"]["hide_all"]["planes"] is True
    assert shot() != base
    wire = shot()
    be.doc_display(h, draw_mode="shaded", color="#FF0000")
    d = be.inspect_model(h, ["display"])["display"]
    assert d["draw_mode"] == "shaded" and d["color"] == "#FF0000", d
    assert shot() not in (base, wire)
    tree = be.inspect_model(h, ["tree"])["tree"]
    sketch_obj = next(t["obj"] for t in tree if t["name"] == "Эск")
    be.doc_display(h, hide=[sketch_obj])
    assert "Эск" in be.inspect_model(h, ["display"])["display"]["hidden_objects"]
    be.doc_display(h, show=[sketch_obj], color="default")
    d = be.inspect_model(h, ["display"])["display"]
    assert "Эск" not in d["hidden_objects"] and d["color"] == "#909090", d
    with pytest.raises(Exception, match="draw_mode"):
        be.doc_display(h, draw_mode="glossy")


def test_a_view_orientation_stays_and_can_be_saved_by_name(be, opened):
    """backlog-next (live recheck П1, lessons 1–3): display={orientation:'iso'} turns the document's view and leaves it
    there; save_orientation stores it under a name; the name brings it back."""
    from kompas_mcp.backends.com import cast
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 40, "h": 20}])["created"][0]
    be.part_extrude(h, sk, depth=10)
    d, _ = be._resolve(h)
    vpm = cast(d, "IKompasDocument3D1").ViewProjectionManager

    def rot():
        return [round(x, 3) for x in list(vpm.Matrix3D)[:11]]
    be.doc_display(h, orientation="iso", save_orientation="Проточка")
    iso = rot()
    assert "Проточка" in be.inspect_model(h, ["display"])["display"]["saved_orientations"]
    be.doc_display(h, orientation="front")
    assert rot() != iso
    be.doc_display(h, orientation="Проточка")
    assert rot() == iso
    with pytest.raises(Exception, match="no orientation"):
        be.doc_display(h, orientation="sideways")


def test_coplanar_overlap_of_faces_looking_the_same_way_is_named(be, opened):
    """Lesson 30 passes: flaps of a sheet part overlapped each other and nothing noticed (ok everywhere, the same
    volume). inspect_check names faces that look the same way, lie in one plane and cover each other — here two
    separate bodies with their tops in one plane; a single box and a plate with a bend have none."""
    part = be.doc_create("part")["document"]["doc"]
    opened.append(part)
    sk = be.sketch_create(part, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 40, "h": 40}])["created"][0]
    be.part_extrude(part, sk, depth=10)
    assert be.inspect_check(part, ["coplanar_overlap"])["ok"] is True
    sk2 = be.sketch_create(part, "XY", [{"type": "rect", "x": 20, "y": 20, "w": 40, "h": 40}])["created"][0]
    be.part_extrude(part, sk2, depth=10, new_body=True)
    r = be.inspect_check(part, ["coplanar_overlap"])
    assert r["ok"] is False and r["by_type"].get("coplanar_overlap", 0) >= 1, r


def test_stl_fineness_parameters_change_the_mesh(be, opened, tmp_path):
    """Lesson 32 pass: export(stl) had no fineness parameters (the lesson asks 5°, edge 3 mm). export_one(stl={…})
    sets angle / edge / deviation (StepType 7): the triangle count grows."""
    import struct
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "circle", "xc": 0, "yc": 0, "r": 30}])["created"][0]
    be.part_extrude(h, sk, depth=40)

    def triangles(name, **kw):
        path = str(tmp_path / name)
        be.export_one(h, "stl", path, verify=False, **kw)
        with open(path, "rb") as f:
            raw = f.read()
        if raw[:5] == b"solid" and b"facet normal" in raw[:400]:        # an ASCII STL
            return raw.count(b"facet normal")
        return struct.unpack("<I", raw[80:84])[0]
    coarse = triangles("a.stl")
    fine = triangles("b.stl", stl={"angle_deg": 2.0, "edge_mm": 3.0, "deviation_mm": 0.05})
    assert fine > 3 * coarse, (coarse, fine)
    # protocols 50, 61 (lesson 24, A91): a key left out took the PREVIOUS export's value — {angle 5} after a fine
    # edge came out fine; now the keys left out are KOMPAS's own defaults
    after_fine = triangles("c.stl", stl={"angle_deg": 5.0})
    triangles("d.stl", stl={"angle_deg": 5.0, "edge_mm": 1000.0, "deviation_mm": 0.5})
    after_coarse = triangles("e.stl", stl={"angle_deg": 5.0})
    assert after_fine == after_coarse < fine, (after_fine, after_coarse, fine)


def test_the_tree_pointer_rolls_back_and_returns_to_the_end(be, opened):
    """Protocol 52 (lesson 1 «Вилка», steps 26, 38; s178): «указатель дерева» could not be moved. feature_edit(obj,
    pointer=true) puts it after obj — the features below roll back (out of the volume), the answer names them and
    gives back_to_end; that handle puts the pointer back and the cut is there again."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 40, "h": 30}])["created"][0]
    boss = be.part_extrude(h, sk, depth=20)["created"][0]
    top = be.select(h, {"kind": "face", "normal": [0, 0, 1], "expect_count": 1})["candidates"][0]["topo"]
    be.part_extrude(h, be.sketch_create(h, top, [{"type": "circle", "xc": 20, "yc": 15, "r": 5}])["created"][0],
                    depth=5, op="cut")
    full = be.inspect_model(h, ["mass"])["mass"]["volume_mm3"]
    r = be.feature_pointer(h, boss)
    assert len(r["rolled_back"]) == 2 and r["back_to_end"], r
    assert be.inspect_model(h, ["mass"])["mass"]["volume_mm3"] == pytest.approx(24000, abs=1e-3)
    r2 = be.feature_pointer(h, r["back_to_end"])
    assert "rolled_back" not in r2, r2
    assert be.inspect_model(h, ["mass"])["mass"]["volume_mm3"] == pytest.approx(full, abs=1e-3)


def test_an_operation_names_its_parents_and_children(be, opened):
    """Protocol 52 (lesson 1 «Вилка», steps 25, 38: «убедиться, что у операции нет производных»; s176b): only a refused
    delete told what is built on a feature. inspect_model(obj) / variables_list now gives relations — parents and
    children (IModelObject1.Parents / Childrens)."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 40, "h": 30}], name="Основа")["created"][0]
    boss = be.part_extrude(h, sk, depth=20, name="Плита")["created"][0]
    top = be.select(h, {"kind": "face", "normal": [0, 0, 1], "expect_count": 1})["candidates"][0]["topo"]
    sk2 = be.sketch_create(h, top, [{"type": "circle", "xc": 20, "yc": 15, "r": 5}], name="Гнездо")["created"][0]
    cut = be.part_extrude(h, sk2, depth=5, op="cut", name="Карман")["created"][0]
    rel = be.variables_list(h, boss)["relations"]
    assert [r["name"] for r in rel["parents"]] == ["Основа"] and "Гнездо" in [r["name"] for r in rel["children"]], rel
    assert be.variables_list(h, cut)["relations"]["children"] == []


def test_the_model_is_shown_cut_by_a_plane(be, opened):
    """R3 blocker 15 (lesson 2 «Вкладыш» К30; s180): «показать модель в сечении плоскостью XY, сменить отсечённую
    часть» had no tool. display={section: {plane, offset, reverse}} switches the section mode on (read back), the
    picture changes, reverse shows the other part (another picture), false switches it off; a repeated call reuses
    the server's section (one, not one more each time); the geometry is not touched."""
    import hashlib
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    be.part_extrude(h, be.sketch_create(h, "XY", [{"type": "rect", "x": -30, "y": -20, "w": 60, "h": 40}]
                                        )["created"][0], depth=20, direction="both")
    v = be.inspect_model(h, ["mass"])["mass"]["volume_mm3"]

    def pic():
        return hashlib.sha256(be.view_capture(h, size=300, view="iso")["png_base64"].encode()).hexdigest()
    p0 = pic()
    r = be.doc_display(h, section={"plane": "XY"})
    assert r["display_after"]["section"] == {"on": True, "count": 1}, r
    p1 = pic()
    be.doc_display(h, section={"plane": "XY", "reverse": True})
    assert be.inspect_model(h, ["display"])["display"]["section"] == {"on": True, "count": 1}
    p2 = pic()
    assert len({p0, p1, p2}) == 3
    be.doc_display(h, section=False)
    assert be.inspect_model(h, ["display"])["display"]["section"]["on"] is False
    assert be.inspect_model(h, ["mass"])["mass"]["volume_mm3"] == pytest.approx(v)


def test_a_table_of_variables_switches_the_part(be, opened):
    """R3 blocker 6 (lessons 19 P-3, 20 Н8, 22/7, 32/13, 33; s185): «Таблица переменных» had no tool. variables_set
    (table) writes the rows; apply puts a row into the variables and the part follows. A part's table takes only
    EXTERNAL variables (s185: ApplyVars answered false and changed nothing) — refused with the way out; the key
    external of a part variable was taken and dropped — now it is set."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "id": "r", "x": 0, "y": 0, "w": 40, "h": 30}], parametric=True,
                          dimensions=[{"type": "length", "of": "r.0", "var": "a", "value": 40},
                                      {"type": "length", "of": "r.1", "var": "b", "value": 30}])["created"][0]
    be.part_extrude(h, sk, depth=10)
    be.variables_set(h, [{"name": "L", "value": 40}, {"name": "W", "value": 30}])
    be.variables_set(h, [{"name": "a", "obj": sk, "expr": "L"}, {"name": "b", "obj": sk, "expr": "W"}])
    table = {"columns": ["L", "W"], "rows": [[40, 30], [50, 20]], "comments": ["Вариант 1", "Вариант 2"], "apply": 1}
    with pytest.raises(Exception, match="only external"):
        be.variables_table(h, table)
    be.variables_set(h, [{"name": "L", "external": True}, {"name": "W", "external": True}])
    r = be.variables_table(h, table)
    assert r["table"]["rows"] == [[40, 30], [50, 20]] and r["applied"]["variables"] == {"L": 50, "W": 20}, r
    assert be.inspect_model(h, ["mass"])["mass"]["volume_mm3"] == pytest.approx(50 * 20 * 10)


def test_setting_the_expression_a_variable_already_has_is_not_a_change(be, opened):
    """Protocols 44, 60 (lesson 8, A24 [5]): variables_set with the expression the variable already had answered
    changed: [H]; it is named «unchanged» now."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 20, "h": 20}])["created"][0]
    be.part_extrude(h, sk, depth=4)
    be.variables_set(h, items=[{"name": "A", "value": 4}, {"name": "H", "expr": "A*2"}])
    r = be.variables_set(h, items=[{"name": "H", "expr": "A * 2"}])
    assert r["changed"] == [] and r["unchanged"] == ["H"], r
    r2 = be.variables_set(h, items=[{"name": "H", "expr": "A*3"}])
    assert r2["changed"] == ["H"] and "unchanged" not in r2, r2


def test_an_export_leaves_its_saved_source_unchanged(be, opened, tmp_path):
    """Protocol 63 (lesson 30): after export the source read changed: true while the answer said source_unchanged —
    a close then asked «Сохранить изменения?»."""
    from kompas_mcp.backends.com_base import cast
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 20, "h": 20}])["created"][0]
    be.part_extrude(h, sk, depth=10)
    opened[-1] = h = be.doc_save(h, str(tmp_path / "src_unch.m3d"))["document"]["doc"]
    for fmt, ext in (("step214", "stp"), ("stl", "stl"), ("png", "png")):
        r = be.export_one(h, fmt, str(tmp_path / f"o.{ext}"), verify=False)
        assert r["source_unchanged"] and not cast(be._resolve(h)[0], "IKompasDocument").Changed, fmt

def test_inspect_model_lists_the_edges_with_their_geometry(be, opened, tmp_path):
    """Gap F77-8 (pass 77): the edges were only reachable through select's error list. inspect_model(sections=['edges'])
    gives every body edge with its curve type, length, ends and (for a circle/arc) its radius."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 60, "h": 40},
                                    {"type": "circle", "xc": 30, "yc": 20, "r": 6}])["created"][0]
    be.part_extrude(h, sk, depth=10)
    path = str(tmp_path / "edges.m3d")
    opened[-1] = h = be.doc_save(h, path)["document"]["doc"]
    rep = be.inspect_model(h, ["edges"])
    e = rep["edges"]
    assert e["total"] >= 12 and e["shown"] == len(e["edges"]), e
    assert e["by_type"].get("line", 0) >= 12 and e["by_type"].get("circle", 0) == 2, e["by_type"]
    line = next(r for r in e["edges"] if r["curve_type"] == "line")
    assert line["length_mm"] > 0 and len(line["start"]) == 3 and len(line["end"]) == 3, line
    circ = next(r for r in e["edges"] if r["curve_type"] == "circle")
    assert abs(circ["radius_mm"] - 6.0) < 1e-6, circ
