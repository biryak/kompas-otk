"""Live, plan 09 (split from test_p09_frequent_drawing, 02.12.2026): fragments - drawn, saved, inserted into a
drawing, read back, their variables and formulas. Our own temporary documents only."""
# ruff: noqa: F811  (the fixtures imported from p09_common are the tests' parameters)

import os

import pytest
from p09_common import be, opened  # noqa: F401  (fixtures)

pytestmark = [pytest.mark.kompas,
              pytest.mark.skipif(os.environ.get("KOMPAS_INTEGRATION") != "1", reason="KOMPAS_INTEGRATION!=1")]


def test_a_fragment_is_drawn_saved_and_inserted_into_a_drawing(be, opened, tmp_path):
    """backlog-next В9 (recipes 18, 20): drw_draw works in a fragment (no frame, a driving ⌀); drw_draw(type=insert)
    puts the saved .frw on a sheet by reference."""
    from kompas_mcp.backends.com import as_list, cast
    frag = be.doc_create("fragment")["document"]["doc"]
    opened.append(frag)
    r = be.drw_draw(frag, 0, [{"type": "circle", "xc": 0, "yc": 0, "r": 20}])
    ref = r["drawn"][0]["ref"]
    r = be.drw_draw(frag, 0, [{"type": "constraint", "kind": "fix", "of": [ref], "index": 0},
                              {"type": "dim_diameter", "of": ref, "variable": "d", "value": 50}])
    assert r["drawn"][1]["value"] == 50.0, r
    path = str(tmp_path / "krug.frw")
    # the handle after «Save As» is a new one: left untracked, the fragment stayed open for the rest of the worker's
    # run and the next specification test ended with a box it could not name (found by the split of 02.12.2026)
    opened[-1] = be.doc_save(frag, path)["document"]["doc"]
    sheet = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(sheet)
    ins = be.drw_draw(sheet, 0, [{"type": "insert", "file": path, "x": 150, "y": 150, "scale": 1.0}])["drawn"][0]
    d, _ = be._resolve(sheet)
    dc = cast(be._views(d).ViewByNumber(0), "IDrawingContainer")
    objs = [o for t in range(60) for o in as_list(dc.Objects(t))
            if int(cast(o, "IDrawingObject").Reference) == ins["ref"]]
    assert objs, ins
    with pytest.raises(Exception, match="frw"):
        be.drw_draw(sheet, 0, [{"type": "insert", "file": str(tmp_path / "none.frw"), "x": 150, "y": 150}])


def test_an_insertion_takes_its_external_variables_and_is_exploded(be, opened, tmp_path):
    """R3 blocker 8 (lessons 22/7 Ф14–Ф15, 32/13, 33): the values of a fragment insertion's external variables could
    not be given (protocol 51: «variables» was refused) and «Разрушить» had no tool. Now drw_draw(insert,
    variables={d: 44}) reads back 44, an unknown name is refused; drw_view_edit(op=explode) turns the insertion into
    its circle and dimension (new_refs), the insertion is gone."""
    frag = be.doc_create("fragment")["document"]["doc"]
    opened.append(frag)
    ref = be.drw_draw(frag, 0, [{"type": "circle", "xc": 0, "yc": 0, "r": 20}])["drawn"][0]["ref"]
    be.drw_draw(frag, 0, [{"type": "constraint", "kind": "fix", "of": [ref], "index": 0},
                          {"type": "dim_diameter", "of": ref, "variable": "d", "value": 50}])
    # a dimension's own variable takes no «external» flag (pass 33, Ф11): an external user variable drives it
    be.variables_set(frag, [{"name": "diameter", "value": 50, "external": True}, {"name": "d", "expr": "diameter"}])
    path = str(tmp_path / "krug_ext.frw")
    opened[-1] = be.doc_save(frag, path)["document"]["doc"]
    sheet = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(sheet)
    ins = be.drw_draw(sheet, 0, [{"type": "insert", "file": path, "x": 150, "y": 150,
                                  "variables": {"diameter": 44}}])["drawn"][0]
    assert ins["variables"]["diameter"] == 44, ins
    with pytest.raises(Exception, match="no external variable"):
        be.drw_draw(sheet, 0, [{"type": "insert", "file": path, "x": 250, "y": 150, "variables": {"D": 1}}])
    # protocol 61 (lesson 33, B81 [4]): its variables changed later — «view has no object with ref»
    e = be.drw_view_edit(sheet, 0, edit=[{"ref": ins["ref"], "variables": {"diameter": 48}}])
    assert e["edited"][0]["variables"] == {"diameter": 48.0}, e
    with pytest.raises(Exception, match="no external variable"):
        be.drw_view_edit(sheet, 0, edit=[{"ref": ins["ref"], "variables": {"D": 1}}])
    r = be.drw_view_edit(sheet, 0, edit=[{"op": "explode", "refs": [ins["ref"]]}])
    assert r["done"][0]["new_refs"], r


def test_a_fragment_is_read_and_its_geometry_edited(be, opened):
    """Lessons 11 / 12 re-pass: drw_read and drw_view_edit refused a fragment («fragment has no title block»)."""
    frag = be.doc_create("fragment")["document"]["doc"]
    opened.append(frag)
    r = be.drw_draw(frag, 0, [{"type": "circle", "xc": 0, "yc": 0, "r": 20},
                              {"type": "line", "x1": -30, "y1": 0, "x2": 30, "y2": 0}])["drawn"]
    rd = be.drw_read(frag)
    assert rd["type"] == "fragment"
    rows = {x["kind"]: x for x in rd["views"][0]["drawn"]}
    assert rows["circle"]["r"] == 20.0 and rows["line"]["x2"] == 30.0, rows
    be.drw_view_edit(frag, 0, delete=[r[1]["ref"]])
    assert [x["kind"] for x in be.drw_read(frag)["views"][0]["drawn"]] == ["circle"]


def test_fragment_variables_are_set_read_and_drive_the_geometry(be, opened):
    """Lesson 12 re-pass (recipe 19): variables_set on a fragment — a user variable created, a driving ⌀ (variable d)
    bound to it by a formula, `external` flag, read back after the rebuild."""
    from kompas_mcp.backends.com import as_list, cast
    frag = be.doc_create("fragment")["document"]["doc"]
    opened.append(frag)
    ref = be.drw_draw(frag, 0, [{"type": "circle", "xc": 0, "yc": 0, "r": 20}])["drawn"][0]["ref"]
    be.drw_draw(frag, 0, [{"type": "constraint", "kind": "fix", "of": [ref], "index": 0},
                          {"type": "dim_diameter", "of": ref, "variable": "d", "value": 40}])
    r = be.variables_set(frag, [{"name": "diameter", "value": 50.0, "note": "внешний", "external": True},
                                {"name": "d", "expr": "diameter"}])
    got = {x["name"]: x for x in r["variables"]}
    assert got["diameter"]["created"] is True and got["diameter"]["external"] is True, got
    assert got["d"]["value"] == 50.0, got
    d, _ = be._resolve(frag)
    c = next(o for o in as_list(cast(be._views(d).ViewByNumber(0), "IDrawingContainer").Objects(2)))
    assert cast(c, "ICircle").Radius == 25.0
    with pytest.raises(Exception, match="needs value or expr"):
        be.variables_set(frag, [{"name": "fresh"}])


def test_a_formula_with_an_unknown_name_is_refused_and_a_dimension_variable_cannot_be_external(be, opened):
    """Lesson 12 re-pass: variables_set(expr='a + b') with an unknown name was ok and read 2.0; `external` on a
    dimension's own variable was dropped without a word."""
    frag = be.doc_create("fragment")["document"]["doc"]
    opened.append(frag)
    ref = be.drw_draw(frag, 0, [{"type": "circle", "xc": 0, "yc": 0, "r": 20}])["drawn"][0]["ref"]
    be.drw_draw(frag, 0, [{"type": "constraint", "kind": "fix", "of": [ref], "index": 0},
                          {"type": "dim_diameter", "of": ref, "variable": "d", "value": 40}])
    with pytest.raises(Exception, match="unknown variable"):
        be.variables_set(frag, [{"name": "k", "expr": "d + nothere"}])
    assert be.variables_set(frag, [{"name": "k", "expr": "d / 2"}])["variables"][0]["value"] == 20.0
    r = be.variables_set(frag, [{"name": "d", "external": True}])
    assert any("external was not taken" in w for w in r.get("warnings", [])), r


def test_an_invisibly_opened_fragment_is_captured(be, opened, tmp_path):
    """Protocol 61 (B73, B79): view_capture(fit=true) of a fragment opened with doc_open (invisible in an own
    KOMPAS) — INTERNAL AttributeError: it has no window; a 2D raster is the whole sheet anyway."""
    fh = be.doc_create("fragment")["document"]["doc"]
    opened.append(fh)
    be.drw_draw(fh, 0, [{"type": "circle", "xc": 0, "yc": 0, "r": 20}])
    p = str(tmp_path / "cap_frag.frw")
    fh = be.doc_save(fh, p)["document"]["doc"]
    be._resolve(fh)[0].Close(0)
    opened.remove(opened[-1])
    h = be.doc_open(p, read_only=True)["document"]["doc"]
    opened.append(h)
    r = be.view_capture(h, fit=True)
    assert r["width"] > 0 and r["png_base64"], r.keys()

def test_a_fragment_is_read_by_inspect_model(be, opened, tmp_path):
    """Verification 83 (lessons 19/22, КГ-7): inspect_model on a .frw answered «needs a part or assembly document» —
    a fragment is a 2D document and is read now: its drawn geometry (views/lines) and the fragment block (line,
    circle and arc counts), plus the dimension written into it."""
    frag = be.doc_create("fragment")["document"]["doc"]
    opened.append(frag)
    be.drw_draw(frag, 0, [{"type": "circle", "xc": 0, "yc": 0, "r": 20},
                          {"type": "line", "x1": -30, "y1": 0, "x2": 30, "y2": 0}])
    r = be.inspect_model(frag, ["info"])
    assert r["type"] == "fragment", r
    assert r["fragment"]["circles"] == 1 and r["fragment"]["lines"] == 1, r["fragment"]
    assert r.get("views"), r                       # the 2D document's own view(s) come through drw_read
    geo = be.drw_read(frag, geometry=True)          # the geometry walk is drw_read's, as for a drawing
    assert [ln for row in geo["views"] for ln in (row.get("lines") or [])], geo["views"]
