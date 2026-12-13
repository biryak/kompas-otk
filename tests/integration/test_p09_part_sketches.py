"""Live, plan 09 (split from test_p09_frequent, 02.12.2026): sketches - one sketch state everywhere (П.14), redundant
sizes named (П.23), dimensions and constraints, a sketch bound to a model edge, a fragment in a sketch. Our own
temporary documents only."""
# ruff: noqa: F811  (the fixtures imported from p09_common are the tests' parameters)

import math
import os

import pytest
from p09_common import be, opened  # noqa: F401  (fixtures)

pytestmark = [pytest.mark.kompas,
              pytest.mark.skipif(os.environ.get("KOMPAS_INTEGRATION") != "1", reason="KOMPAS_INTEGRATION!=1")]


def test_sketch_state_is_the_same_in_every_answer(be, opened, tmp_path):
    """П.14 / gaps В1, В9 (7 lessons): sketch_create said fully_defined, inspect_model and the review
    under_defined — mostly cut sketches: the review's own cut-sketch walk opened them without re-binding their
    dimension variables (s-p14b). Unnamed sketches a pattern adds are not listed."""
    from kompas_mcp import review
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": -40, "y": -20, "w": 80, "h": 40}], name="Основа",
                          parametric=True, auto_dimensions=True)
    assert sk["sketch"]["constraints_state"] == "fully_defined"
    be.part_extrude(h, sk["created"][0], depth=20)
    top = be.select(h, {"kind": "face", "surface_type": "plane", "extreme": "max_z", "expect_count": 1}
                    )["candidates"][0]["topo"]
    cut = be.sketch_create(h, top, [{"type": "circle", "xc": -25, "yc": 0, "r": 4}], name="Отверстие",
                           parametric=True, auto_dimensions=True)
    assert cut["sketch"]["constraints_state"] == "fully_defined"
    c = be.part_extrude(h, cut["created"][0], depth=5, op="cut")["created"][0]
    be.part_pattern(h, kind="linear", features=[c], axis="X", count=3, step=25)
    for _ in range(2):                                              # the second read sees what the first left
        states = {s["name"]: s["constraints_state"] for s in be.inspect_model(h, ["sketches"])["sketches"]}
        assert states == {"Основа": "fully_defined", "Отверстие": "fully_defined"}, states
    rep = be.inspect_model(h, review.REVIEW_NEEDS)
    assert "SKETCHES_UNDER_DEFINED" not in [f["code"] for f in review.findings(rep)]


def test_a_redundant_size_is_named_not_left_non_driving(be, opened):
    """П.23 / gap В4 (4 lessons): an automatic radius KOMPAS refused stayed in the sketch as a non-driving
    dimension with «did not make the radius dimension driving». Now it is removed and the note names the
    constraint that already fixes the size; an explicit redundant one is refused with that reason."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    ents = [{"id": "a", "type": "circle", "xc": 0, "yc": 0, "r": 5}, {"id": "b", "type": "circle", "xc": 20,
                                                                         "yc": 0, "r": 5}]
    sk = be.sketch_create(h, "XY", ents, constraints=[{"type": "equal_radius", "a": "a", "b": "b"}],
                          dimensions=[{"type": "diameter", "of": "a"}], parametric=True, auto_dimensions=True)
    notes = " ".join(sk["sketch"].get("notes", []))
    assert "b: no automatic dimension" in notes and "equal_radius" in notes, sk
    dims = be.variables_list(h, sk["created"][0])["definition"]["sketch"]["dimensions"]
    assert len(dims) == 1 and dims[0]["driving"], dims                # no non-driving leftover
    with pytest.raises(Exception) as e:
        be.sketch_create(h, "XY", ents, constraints=[{"type": "equal_radius", "a": "a", "b": "b"}],
                         dimensions=[{"type": "diameter", "of": "a"}, {"type": "diameter", "of": "b"}],
                         parametric=True)
    assert "redundant" in str(e.value) and "equal_radius" in str(e.value), e.value


def test_sketch_point_on_the_origin(be, opened):
    """П.18 / gap В2 (5 lessons): the sketch origin could not be a reference of a constraint."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"id": "r", "type": "rect", "x": 0, "y": 0, "w": 50, "h": 30}],
                          constraints=[{"type": "coincident", "a": "r.0:start", "b": "origin"}], parametric=True,
                          auto_dimensions=True)
    assert sk["sketch"]["constraints_state"] == "fully_defined", sk
    with pytest.raises(Exception) as e:
        be.sketch_create(h, "XY", [{"id": "r", "type": "rect", "x": 5, "y": 0, "w": 50, "h": 30}],
                         constraints=[{"type": "coincident", "a": "r.0:start", "b": "origin"}], parametric=True)
    assert "not at the sketch origin" in str(e.value)


def test_sketch_dimension_value_is_applied(be, opened):
    """П.22 / gap В12: a dimension's `value` was silently skipped — the size stayed as drawn."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"id": "r", "type": "rect", "x": 0, "y": 0, "w": 50, "h": 30}],
                          dimensions=[{"type": "length", "of": "r.0", "var": "W", "value": 60}], parametric=True,
                          auto_dimensions=True)
    vals = {v["name"]: v["value"] for v in be.variables_list(h, sk["created"][0])["variables"]}
    assert abs(vals["W"] - 60) < 1e-6, vals
    # П.22 / gaps В5, В7, В11 (s58): an axial circle, an ellipse, a hexagon, two holes symmetric about an axis and
    # aligned, an angle dimension between two lines — one sketch, read back
    sk2 = be.sketch_create(h, "ZX", [
        {"id": "ax", "type": "line", "x1": 0, "y1": -40, "x2": 0, "y2": 40, "axis": True},
        {"id": "pc", "type": "circle", "xc": 0, "yc": 0, "r": 30, "axis": True},
        {"id": "el", "type": "ellipse", "xc": 70, "yc": 0, "a": 15, "b": 8, "angle": 30},
        {"id": "hx", "type": "polygon", "xc": 0, "yc": 70, "r": 10, "count": 6},
        {"id": "c1", "type": "circle", "xc": -20, "yc": 10, "r": 3},
        {"id": "c2", "type": "circle", "xc": 25, "yc": 14, "r": 3},
        {"id": "l1", "type": "line", "x1": 60, "y1": 60, "x2": 100, "y2": 60},
        {"id": "l2", "type": "line", "x1": 60, "y1": 60, "x2": 90, "y2": 80}],
        constraints=[{"type": "symmetric", "a": "c1:center", "b": "c2:center", "axis": "ax"},
                     {"type": "h_align", "a": "c1:center", "b": "c2:center"},
                     {"type": "coincident", "a": "l1:start", "b": "l2:start"}],
        dimensions=[{"type": "angle", "a": "l1", "b": "l2", "var": "UG", "value": 40}], parametric=True)
    vl = be.variables_list(h, sk2["created"][0])
    vals = {v["name"]: v["value"] for v in vl["variables"]}
    assert abs(vals["UG"] - 40) < 1e-6, vals
    ents = vl["definition"]["sketch"]["entities"]
    kinds = sorted(e["type"] for e in ents)
    assert kinds.count("ellipse") == 1 and kinds.count("polygon") == 1, kinds
    assert next(e for e in ents if e["type"] == "polygon")["count"] == 6, ents
    assert any(e["type"] == "circle" and e.get("axis") and abs(e["r"] - 30) < 1e-6 for e in ents), ents
    small = [e for e in ents if e["type"] == "circle" and abs(e["r"] - 3) < 1e-6]
    sym = abs(small[0]["xc"] + small[1]["xc"]) < 1e-6 and abs(small[0]["yc"] - small[1]["yc"]) < 1e-6
    assert len(small) == 2 and sym, small                               # symmetric about x = 0, aligned
    assert any(d["type"] == "angle" and d.get("var") == "UG" for d in vl["definition"]["sketch"]["dimensions"]), vl
    # В8: `into` sees what is drawn (x0 … in the definition) and removes it
    refs = {e["ref"]: e for e in ents}
    slanted = [k for k, e in refs.items() if e["type"] == "line" and not e.get("axis")
               and abs(e["y1"] - e["y2"]) > 1e-3]
    assert len(slanted) == 1, refs                                                  # l2, turned to 40°
    l2 = slanted[0]
    pc = next(k for k, e in refs.items() if e["type"] == "circle" and e.get("axis"))
    be.sketch_create(h, "ZX", [{"id": "n", "type": "circle", "xc": 1, "yc": 1, "r": 5}], into=sk2["created"][0],
                     remove=[l2], constraints=[{"type": "concentric", "a": "n", "b": pc}])
    ents = be.variables_list(h, sk2["created"][0])["definition"]["sketch"]["entities"]
    assert not any(e["type"] == "line" and not e.get("axis") and abs(e["y1"] - e["y2"]) > 1e-3 for e in ents), ents
    new = next(e for e in ents if e["type"] == "circle" and abs(e["r"] - 5) < 1e-6)
    big = next(e for e in ents if e["type"] == "circle" and e.get("axis"))
    assert abs(new["xc"] - big["xc"]) < 1e-6 and abs(new["yc"] - big["yc"]) < 1e-6, ents   # concentric with it
    with pytest.raises(Exception, match="no drawn object"):
        be.sketch_create(h, "ZX", [], into=sk2["created"][0], remove=["x99"])
    # В8: a drawn object changed in place (its constraints stay); the ellipse and the hexagon by their refs,
    # read again — the removal and the new circle renumbered them
    refs = {e["ref"]: e for e in be.variables_list(h, sk2["created"][0])["definition"]["sketch"]["entities"]}
    el = next(k for k, e in refs.items() if e["type"] == "ellipse")
    hx = next(k for k, e in refs.items() if e["type"] == "polygon")
    be.sketch_create(h, "ZX", [], into=sk2["created"][0], edit=[{"ref": el, "a": 22}, {"ref": hx, "r": 12}])
    got = {e["type"]: e for e in be.variables_list(h, sk2["created"][0])["definition"]["sketch"]["entities"]
           if e["type"] in ("ellipse", "polygon")}
    assert abs(got["ellipse"]["a"] - 22) < 1e-6 and abs(got["polygon"]["r"] - 12) < 1e-6, got
    with pytest.raises(Exception, match="unknown"):
        be.sketch_create(h, "ZX", [], into=sk2["created"][0], edit=[{"ref": hx, "count": 8}])
    # the circle concentric with the free axial one moves, and the constraint takes the axial one along (KOMPAS's
    # solver); the answer reads the value back (set / got) — a held value would be named in the notes
    nref = next(k for k, e in refs.items() if e["type"] == "circle" and abs(e["r"] - 5) < 1e-6)
    x_new = refs[nref]["xc"] + 20
    r = be.sketch_create(h, "ZX", [], into=sk2["created"][0], edit=[{"ref": nref, "xc": x_new}])
    assert abs(r["sketch"]["edited"][0]["got"]["xc"] - x_new) < 1e-6 and not r["sketch"].get("notes"), r["sketch"]
    after = be.variables_list(h, sk2["created"][0])["definition"]["sketch"]["entities"]
    big = next(e for e in after if e["type"] == "circle" and e.get("axis"))
    assert abs(big["xc"] - x_new) < 1e-6, after                                     # still concentric
    # a size held by a driving dimension comes back and the answer says so: the rect side of W = 60
    side = next(e["ref"] for e in be.variables_list(h, sk["created"][0])["definition"]["sketch"]["entities"]
                if e["type"] == "line" and abs(e["y1"]) < 1e-6 and abs(e["y2"]) < 1e-6)
    r = be.sketch_create(h, "XY", [], into=sk["created"][0], edit=[{"ref": side, "x2": 90}])
    assert "kept the old value" in " ".join(r["sketch"].get("notes", [])), r["sketch"]
    # one constraint taken off by its ref (c…): the concentric one; the dimensions stay driving (s59)
    df = be.variables_list(h, sk2["created"][0], constraints=True)["definition"]["sketch"]
    conc = [c["ref"] for c in df["constraints"] if c["type"] == "concentric"]
    assert len(conc) == 1 and not any(c["type"].startswith("constraint 1") for c in df["constraints"]), df
    be.sketch_create(h, "ZX", [], into=sk2["created"][0], remove=conc)
    df2 = be.variables_list(h, sk2["created"][0], constraints=True)["definition"]["sketch"]
    assert not any(c["type"] == "concentric" for c in df2.get("constraints", [])), df2
    assert "constraints" not in be.variables_list(h, sk2["created"][0])["definition"]["sketch"]   # only when asked
    assert [d["driving"] for d in df2["dimensions"]] == [d["driving"] for d in df["dimensions"]], df2
    with pytest.raises(Exception, match="removed and referenced"):
        be.sketch_create(h, "ZX", [{"id": "m", "type": "circle", "xc": 5, "yc": 5, "r": 2}], into=sk2["created"][0],
                         remove=["x0"], constraints=[{"type": "concentric", "a": "m", "b": "x0"}])
    with pytest.raises(Exception, match="already"):
        be.sketch_create(h, "ZX", [{"id": "x1", "type": "circle", "xc": 5, "yc": 5, "r": 2}], into=sk2["created"][0])
    with pytest.raises(Exception, match="axis"):
        be.sketch_create(h, "XY", [{"type": "circle", "xc": 1, "yc": 0, "r": 1},
                                   {"type": "circle", "xc": -1, "yc": 0, "r": 1}],
                         constraints=[{"type": "symmetric", "a": "e0:center", "b": "e1:center"}])
    # П.22 rest (s61): a rect with rounded corners comes out fully defined (width, height, R), is extruded, and a new
    # R moves all four corners; a point at the middle of a segment stays there; an open polyline rounded
    sk3 = be.sketch_create(h, "ZY", [{"id": "b", "type": "rect", "x": 100, "y": 0, "w": 60, "h": 40, "fillet": 5}],
                           parametric=True, auto_dimensions=True)
    assert sk3["sketch"]["constraints_state"] == "fully_defined", sk3["sketch"]
    v3 = {v["name"]: v["value"] for v in be.variables_list(h, sk3["created"][0])["variables"]}
    rname = next(n for n in sk3["sketch"]["auto_dimension_vars"] if n.startswith("R"))
    sizes = sorted(round(v3[k]) for k in sk3["sketch"]["auto_dimension_vars"] if k != rname)
    assert abs(v3[rname] - 5) < 1e-6 and sizes == [40, 60], v3
    ex = be.part_extrude(h, sk3["created"][0], depth=10)
    vol = ex["receipt"]["volume_delta_mm3"]
    assert abs(vol - (60 * 40 - (4 - math.pi) * 25) * 10) < 1e-3 * vol, ex["receipt"]
    vs = be.variables_set(h, [{"obj": sk3["created"][0], "name": rname, "expr": "8"}])
    vol8 = vs["receipt"]["metrics_after"]["volume_mm3"] - ex["receipt"]["metrics_before"]["volume_mm3"]
    assert abs(vol8 - (60 * 40 - (4 - math.pi) * 64) * 10) < 1e-3 * vol8, vs["receipt"]
    arcs = [e for e in be.variables_list(h, sk3["created"][0])["definition"]["sketch"]["entities"]
            if e["type"] == "arc"]
    assert len(arcs) == 4 and all(abs(a["r"] - 8) < 1e-6 for a in arcs), arcs
    sk4 = be.sketch_create(h, "XY", [
        {"id": "m", "type": "line", "x1": 200, "y1": 0, "x2": 240, "y2": 0},
        {"id": "p", "type": "circle", "xc": 215, "yc": 3, "r": 1},
        {"id": "z", "type": "polyline", "points": [[200, 50], [250, 50], [250, 80], [280, 80]], "closed": False,
         "fillet": 4}],
        constraints=[{"type": "midpoint", "a": "p:center", "b": "m"}], parametric=True)
    ents = be.variables_list(h, sk4["created"][0])["definition"]["sketch"]["entities"]
    ln = next(e for e in ents if e["type"] == "line" and abs(e["y1"] - e["y2"]) < 1 and e["y1"] < 20)
    pt = next(e for e in ents if e["type"] == "circle")
    assert abs(pt["xc"] - (ln["x1"] + ln["x2"]) / 2) < 1e-6 and abs(pt["yc"] - (ln["y1"] + ln["y2"]) / 2) < 1e-6, ents
    assert sum(e["type"] == "arc" and abs(e["r"] - 4) < 1e-6 for e in ents) == 2, ents
    with pytest.raises(Exception, match="does not fit"):
        be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 8, "h": 40, "fillet": 5}])
    with pytest.raises(Exception, match="as a curve only"):
        be.sketch_create(h, "XY", [{"id": "q", "type": "rect", "x": 0, "y": 0, "w": 30, "h": 20, "fillet": 2}],
                         constraints=[{"type": "fix", "a": "q.4:center"}])


def test_sketch_bound_to_a_model_edge_follows_it(be, opened):
    """П.18 / gaps В2, В3 (5 lessons): a sketch could not reference the model, so the lug of «Вилка» was placed by
    numbers and stayed behind when the part changed. Now {type: 'projection', of: topo} brings a model edge or vertex
    into the sketch; a circle tied to it moves with the model."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": -40, "y": -20, "w": 80, "h": 40}], name="Эск",
                          parametric=True, auto_dimensions=True)
    be.part_extrude(h, sk["created"][0], depth=20, name="Плита")

    def topo(q):
        return be.select(h, {"expect_count": 1, **q})["candidates"][0]["topo"]
    edge = topo({"kind": "edge", "direction": [0, 1, 0], "at": [40, 0, 20]})
    vert = topo({"kind": "vertex", "at": [-40, -20, 20]})
    r = be.sketch_create(h, topo({"kind": "face", "surface_type": "plane", "extreme": "max_z"}), [
        {"id": "kr", "type": "projection", "of": edge}, {"id": "ug", "type": "projection", "of": vert},
        {"id": "o", "type": "circle", "xc": 30, "yc": -20, "r": 5}],
        constraints=[{"type": "coincident", "a": "o:center", "b": "kr:start"}], name="Проушина", parametric=True)
    s2 = r["created"][0]
    lug = be.part_extrude(h, s2, depth=10, name="Проушина")
    assert lug["receipt"]["volume_delta_mm3"] > 700, lug          # the circle only: projections are not contour
    var = next(v for v in sk["sketch"]["dimension_vars"] if v.startswith("L"))
    be.variables_set(h, [{"name": var, "value": 100, "obj": sk["created"][0]}])
    d3, ref = be._resolve(h)
    geo = be._sketch_definition(d3, ref, be._find_obj(d3, s2))
    circles = [e for e in geo["sketch"]["entities"] if e.get("type") == "circle"]
    assert circles and abs(circles[0]["xc"] - 60) < 1e-3 and abs(circles[0]["yc"] + 20) < 1e-3, geo
    with pytest.raises(Exception) as e:
        be.sketch_create(h, "XY", [{"type": "projection", "of": "e0"}])
    assert "projection needs" in str(e.value)


def test_a_reference_dimension_shows_but_drives_nothing(be, opened):
    """П.35 / gap В13: dimensions=[{type, of, reference: true}] is a справочный размер — it reads back with
    driving false, and moving the geometry it measures is not held by it."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    r = be.sketch_create(h, "XY", [{"type": "line", "id": "a", "x1": 0, "y1": 0, "x2": 30, "y2": 0},
                                   {"type": "line", "id": "b", "x1": 30, "y1": 0, "x2": 30, "y2": 20}],
                         dimensions=[{"type": "length", "of": "a", "value": 30},
                                     {"type": "length", "of": "b", "reference": True}])
    dims = be.variables_list(h, r["created"][0])["definition"]["sketch"]["dimensions"]
    assert sorted(d["driving"] for d in dims) == [False, True], dims
    ref = next(d for d in dims if not d["driving"])
    assert ref["value"] == pytest.approx(20) and "var" not in ref, dims


def test_origin_is_an_operand_of_alignment_and_dimensions(be, opened):
    """backlog-next ПК1 (lessons 1–2): `origin` in h_align / v_align and in horizontal / vertical dimensions — a fixed
    auxiliary point at (0, 0) stands for it; a `point` entity is drawn (auxiliary)."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    r = be.sketch_create(h, "XY", [{"type": "circle", "id": "c", "xc": 30, "yc": 0, "r": 8},
                                   {"type": "point", "id": "p", "x": 60, "y": 25}],
                         constraints=[{"type": "h_align", "a": "c:center", "b": "origin"}],
                         dimensions=[{"type": "horizontal", "a": "origin", "b": "c:center", "value": 30},
                                     {"type": "diameter", "of": "c", "value": 16},
                                     {"type": "horizontal", "a": "origin", "b": "p:center", "value": 60},
                                     {"type": "vertical", "a": "origin", "b": "p:center", "value": 25}],
                         parametric=True)
    assert r["sketch"]["constraints_state"] == "fully_defined", r["sketch"]
    assert r["sketch"]["dimension_vars"] == ["X1", "D1", "X2", "Y1"], r["sketch"]


def test_an_ellipse_is_sized_by_helper_points_and_its_centre_takes_constraints(be, opened):
    """backlog-next ПК1 (s127, s128; lesson 10): API7 makes no driving diameter / radius on an ellipse or a polygon,
    so the semi-axes are driven by auxiliary `point`s (point_on the ellipse + h_align / v_align with its centre +
    a horizontal / vertical dimension); the centre of an ellipse and of a polygon takes fix / h_align / concentric."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    r = be.sketch_create(h, "XY", [{"type": "ellipse", "id": "e", "xc": 40, "yc": 0, "a": 20, "b": 10},
                                   {"type": "point", "id": "pa", "x": 60, "y": 0},
                                   {"type": "point", "id": "pb", "x": 40, "y": 10}],
                         constraints=[{"type": "h_align", "a": "pa:center", "b": "e:center"},
                                      {"type": "point_on", "a": "pa:center", "b": "e"},
                                      {"type": "v_align", "a": "pb:center", "b": "e:center"},
                                      {"type": "point_on", "a": "pb:center", "b": "e"},
                                      {"type": "h_align", "a": "e:center", "b": "origin"}],
                         dimensions=[{"type": "horizontal", "a": "origin", "b": "e:center", "value": 40},
                                     {"type": "horizontal", "a": "e:center", "b": "pa:center", "value": 25},
                                     {"type": "vertical", "a": "e:center", "b": "pb:center", "value": 12}],
                         parametric=True)
    assert r["sketch"]["dimension_vars"] == ["X1", "X2", "Y1"], r["sketch"]
    d, ref = be._resolve(h)
    d3, _ = be._top_part(d)
    ents = be._sketch_definition(d3, ref, be._find_obj(d3, r["created"][0]))["sketch"]["entities"]
    e = next(x for x in ents if x["type"] == "ellipse")
    assert (e["a"], e["b"], e["xc"]) == (25.0, 12.0, 40.0), e


def test_sketch_create_and_inspect_name_the_same_state(be, opened):
    """Protocols 42, 53 (lesson 2, K27): a sketch of one projected edge — sketch_create said fully_defined,
    inspect_model of the same sketch under_defined. Both read it the same way now."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    be.part_extrude(h, be.sketch_create(h, "XY", [{"type": "circle", "xc": 0, "yc": 0, "r": 20}])["created"][0],
                    depth=10)
    top = be.select(h, {"kind": "face", "normal": [0, 0, 1], "expect_count": 1})["candidates"][0]["topo"]
    rim = be.select(h, {"kind": "edge", "curve_type": "circle", "adjacent_to": top, "expect_count": 1}
                    )["candidates"][0]["topo"]
    r = be.sketch_create(h, top, [{"type": "projection", "id": "pa", "of": rim}])
    said = r.get("sketch", {}).get("constraints_state")
    sk = be.inspect_model(h, ["sketches"])["sketches"]
    read = next(s["constraints_state"] for s in sk if s["name"] == sk[-1]["name"])
    assert said in (None, read), (said, read)
    axes = be.variables_list(h, r["created"][0])["definition"]["sketch"]["sketch_axes"]     # protocol 53 V29 / V65
    assert axes["normal"] == "+Z" and axes["origin_mm"] == [0, 0, 10], axes


def test_a_sketch_whose_constraints_collapse_lines_is_refused(be, opened):
    """Protocol 53 (lesson 1, V70 [18]–[21]): h_align (origin ↔ the arc's centre) with a horizontal size 54 where the
    arc's centre is BELOW the origin collapsed two lines to points and made the R20 arc R34 — ok, fully_defined. A
    line solved to no length is refused now and nothing stays."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    ents = [{"id": "l1", "type": "line", "x1": 20, "y1": 0, "x2": -20, "y2": 0},
            {"id": "l2", "type": "line", "x1": -20, "y1": 0, "x2": -20, "y2": -54},
            {"id": "a", "type": "arc", "xc": 0, "yc": -54, "r": 20, "a1": 180, "a2": 0, "ccw": True},
            {"id": "l3", "type": "line", "x1": 20, "y1": -54, "x2": 20, "y2": 0}]
    cons = [{"type": "coincident", "a": a, "b": b} for a, b in (("l1:end", "l2:start"), ("l2:end", "a:start"),
                                                                 ("a:end", "l3:start"), ("l3:end", "l1:start"))]
    cons += [{"type": "tangent", "a": "l2", "b": "a"}, {"type": "tangent", "a": "l3", "b": "a"}]
    with pytest.raises(Exception, match="collapsed"):
        be.sketch_create(h, "XY", ents, constraints=[*cons, {"type": "h_align", "a": "origin", "b": "a:center"}],
                         dimensions=[{"type": "horizontal", "a": "origin", "b": "a:center", "value": 54}])
    assert not [t for t in be.inspect_model(h, ["tree"])["tree"] if "Эскиз" in t["name"] or "Lug" in t["name"]]
    ok = be.sketch_create(h, "XY", ents, constraints=[*cons, {"type": "v_align", "a": "origin", "b": "a:center"}],
                          dimensions=[{"type": "vertical", "a": "origin", "b": "a:center", "value": 54}])
    assert ok["sketch"]["constraints_state"] in ("fully_defined", "under_defined"), ok["sketch"]


def test_parallel_to_a_polygon_side_that_reshapes_it_is_refused(be, opened):
    """Protocol 57 (lesson 10 step 33, B17 / B21): «parallel» to a side of a regular polygon shrank it (r 9 → 4.5)
    and moved its centre 6.75 mm, ok — the sketch is refused now and the part is as before."""
    from kompas_mcp.errors import KompasMcpError
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    with pytest.raises(KompasMcpError) as e:
        be.sketch_create(h, "ZX", [{"type": "polygon", "id": "q", "xc": 65, "yc": 40, "r": 9, "count": 6, "angle": 0},
                                   {"type": "line", "id": "l", "x1": 40, "y1": 60, "x2": 120, "y2": 60}],
                         constraints=[{"type": "parallel", "a": "q.0", "b": "l"}])
    assert "regular polygon" in e.value.message and e.value.changed == "no", e.value


def test_a_fillet_with_two_radii_is_an_ellipse_arc(be, opened):
    """Protocol 59 (lesson 20, Кр6; A94 / A95): size2 of a fillet was ignored — a plain R1 (−4.292 mm³ on a 40 mm
    edge). «Дугой эллипса» is ksFilletEllipseArc with Radius2: R1 × 6 removes more than R1 alone."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 40, "h": 20}])["created"][0]
    be.part_extrude(h, sk, depth=20)
    e = be.select(h, {"kind": "edge", "at": [20, 0, 20], "expect_count": 1})["candidates"][0]["topo"]
    r = be.part_fillet_chamfer(h, "fillet", [e], size=1, size2=6)
    assert r["receipt"]["volume_delta_mm3"] < -4.5, r["receipt"]


def test_a_clockwise_arc_by_three_points_keeps_its_start(be, opened):
    """Protocol 60 (lesson 15, B53 / B55): a three-point arc given clockwise was turned round — A:start was the
    point given as x2; a coincidence of A:start with a line's start collapsed the arc (a1 = a2), ok. The start is the
    point given first now."""
    import math
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    y0 = 91.0
    x1 = 20 - math.sqrt(16 - 1.8 ** 2)
    r = be.sketch_create(h, "XY", [
        {"id": "A", "type": "arc", "x1": x1, "y1": y0 + 1.8, "z1": 0, "xm": 24, "ym": y0, "zm": 0, "x2": x1,
         "y2": y0 - 1.8, "z2": 0},
        {"id": "u", "type": "line", "x1": x1, "y1": y0 + 1.8, "z1": 0, "x2": 12, "y2": y0 + 1.8, "z2": 0}],
        model_points=True, constraints=[{"type": "coincident", "a": "A:start", "b": "u:start"}])
    ents = be.variables_list(h, obj=r["created"][0])["definition"]["sketch"]["entities"]
    arc = next(e for e in ents if e["type"] == "arc")
    sweep = (arc["a2"] - arc["a1"]) % 360 if arc["ccw"] else (arc["a1"] - arc["a2"]) % 360
    assert sweep == pytest.approx(360 - 2 * math.degrees(math.asin(1.8 / 4)), abs=1e-3), arc     # the big arc
    sx = arc["xc"] + arc["r"] * math.cos(math.radians(arc["a1"]))
    sy = arc["yc"] + arc["r"] * math.sin(math.radians(arc["a1"]))
    assert (sx, sy) == (pytest.approx(x1, abs=1e-6), pytest.approx(y0 + 1.8, abs=1e-6)), arc


def test_removed_entities_give_their_dimension_names_back(be, opened):
    """Protocol 60 (lesson 15, B56 [4]): sketch_create(into, remove=[…]) took a slot out and drew it again with the
    same dimension names — «dimension variable 'paz_10' is already used»; the names went with the removed entities."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"id": "a", "type": "circle", "xc": 0, "yc": 0, "r": 5}],
                          dimensions=[{"type": "diameter", "of": "a", "value": 10, "var": "paz_d"}])["created"][0]
    r = be.sketch_create(h, "XY", [{"id": "b", "type": "circle", "xc": 20, "yc": 0, "r": 6}], into=sk,
                         remove=["x0"], dimensions=[{"type": "diameter", "of": "b", "value": 12, "var": "paz_d"}])
    assert "paz_d" in r["sketch"]["dimension_vars"], r["sketch"]
    with pytest.raises(Exception, match="still used after the removal|already used"):
        be.sketch_create(h, "XY", [{"id": "c", "type": "circle", "xc": 40, "yc": 0, "r": 6}], into=sk,
                         dimensions=[{"type": "diameter", "of": "c", "value": 12, "var": "paz_d"}])


def test_a_fragment_is_inserted_into_a_sketch_with_its_variables_and_exploded(be, opened, tmp_path):
    """s237 / s238 (r3 cause 7; lessons 22/7 Ф34-Ф36, 32/13, 33): «Вставка - Фрагмент…» into a part's sketch — the
    external variable of the insertion takes a value, «Разрушить» turns the fragment into the sketch's own circle,
    dimension and variable (vN_d), and the sketch extrudes (π·22²·5)."""
    import math
    frag = be.doc_create("fragment")["document"]["doc"]
    opened.append(frag)
    ref = be.drw_draw(frag, 0, [{"type": "circle", "xc": 0, "yc": 0, "r": 20}])["drawn"][0]["ref"]
    be.drw_draw(frag, 0, [{"type": "constraint", "kind": "fix", "of": [ref], "index": 0},
                          {"type": "dim_diameter", "of": ref, "variable": "d", "value": 50}])
    be.variables_set(frag, [{"name": "diameter", "value": 50, "external": True}, {"name": "d", "expr": "diameter"}])
    fp = str(tmp_path / "krug_sk.frw")
    opened[-1] = be.doc_save(frag, fp)["document"]["doc"]
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    r = be.sketch_create(h, "XY", fragments=[{"file": fp, "x": 30, "y": 10, "variables": {"diameter": 44},
                                              "explode": True}])
    row = r["fragments"][0]
    assert row["variables"] == {"diameter": 44.0} and row["exploded"] is True, r
    assert any(k.endswith("_d") and v == 44.0 for k, v in row["sketch_variables_added"].items()), row
    sk = r["created"][0]
    ex = be.part_extrude(h, sk, depth=5)
    assert ex["receipt"]["volume_delta_mm3"] == pytest.approx(math.pi * 22 ** 2 * 5, rel=1e-4), ex["receipt"]
    # not exploded: the insertion stays a reference; its variables are listed
    r2 = be.sketch_create(h, "XY", fragments=[{"file": fp, "x": 0, "y": 0}])
    assert r2["fragments"][0]["external_variables"] == {"diameter": 50.0} and "exploded" not in r2["fragments"][0]
    for bad, msg in (({"file": fp, "x": 0, "y": 0, "variables": {"D": 1}}, "no external variable"),
                     ({"file": str(tmp_path / "none.frw"), "x": 0, "y": 0}, "no existing .frw"),
                     ({"file": fp, "x": 0}, "fragments\[0\]")):
        with pytest.raises(Exception, match=msg):
            be.sketch_create(h, "XY", fragments=[bad])


def test_a_sketch_with_dimensions_keeps_its_state_when_a_fragment_is_added(be, opened, tmp_path):
    """perf 977ad9a P2: the sketch is opened a second time for the fragments and closed without reading its dimensions'
    variables (П.14: such a sketch is saved under_defined). A sketch with a driving dimension, then fragments into it:
    its constraints_state does not get worse."""
    frag = be.doc_create("fragment")["document"]["doc"]
    opened.append(frag)
    ref = be.drw_draw(frag, 0, [{"type": "circle", "xc": 0, "yc": 0, "r": 5}])["drawn"][0]["ref"]
    be.drw_draw(frag, 0, [{"type": "constraint", "kind": "fix", "of": [ref], "index": 0}])
    fp = str(tmp_path / "dot.frw")
    opened[-1] = be.doc_save(frag, fp)["document"]["doc"]
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    r = be.sketch_create(h, "XY", [{"id": "c", "type": "circle", "xc": 0, "yc": 0, "r": 20}],
                         dimensions=[{"type": "diameter", "of": "c"}], parametric=True)
    sk = r["created"][0]

    def state():
        rows = be.inspect_model(h, ["sketches"])["sketches"]
        return rows[-1]["constraints_state"]
    before = state()
    be.sketch_create(h, "XY", into=sk, fragments=[{"file": fp, "x": 40, "y": 0}])
    assert state() == before, (before, state())
