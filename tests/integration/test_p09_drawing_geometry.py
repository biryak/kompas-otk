"""Live, plan 09 (split from test_p09_frequent_drawing, 02.12.2026): geometry drawn by hand on a sheet or in a view
- lines, hatchings, centre marks, axis lines; move, turn, mirror, trim, copy; layers; reading it back. Our own
temporary documents only."""
# ruff: noqa: F811  (the fixtures imported from p09_common are the tests' parameters)

import os
import shutil

import pytest
from p09_common import _plate, be, opened  # noqa: F401  (fixtures)

pytestmark = [pytest.mark.kompas,
              pytest.mark.skipif(os.environ.get("KOMPAS_INTEGRATION") != "1", reason="KOMPAS_INTEGRATION!=1")]


def test_geometry_and_text_are_drawn_on_the_sheet_and_a_hatching_is_changed(be, opened, tmp_path):
    """П.29 / gap Е7 (4 lessons, s103): lines, circles, arcs and texts could not be put on a sheet, a hatching's step
    and angle could not be changed. drw_draw draws in SHEET mm (view 0 = the sheet), refuses what lies outside the
    frame, and the refs delete what was drawn; drw_view_edit(edit=[{ref, angle, step}]) changes a hatching."""
    from p09_common import TUT
    sheet = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(sheet)
    r = be.drw_draw(sheet, 0, [{"type": "line", "x1": 50, "y1": 50, "x2": 150, "y2": 50, "style": "axis"},
                               {"type": "circle", "xc": 100, "yc": 100, "r": 20},
                               {"type": "arc", "xc": 200, "yc": 100, "r": 15, "a1": 0, "a2": 90},
                               {"type": "rect", "x": 60, "y": 120, "w": 40, "h": 20},
                               {"type": "text", "x": 60, "y": 150, "text": "Тест"}])
    kinds = [x["type"] for x in r["drawn"]]
    assert kinds == ["line", "circle", "arc", "rect", "rect", "rect", "rect", "text"], kinds   # a rect = 4 sides
    sys_view = next(v for v in be.drw_read(sheet)["views"] if v.get("system"))
    assert sys_view["texts"][0]["text"] == "Тест", sys_view
    with pytest.raises(Exception) as e:
        be.drw_draw(sheet, 0, [{"type": "line", "x1": 5, "y1": 50, "x2": 60, "y2": 50}])
    assert "left of the frame" in str(e.value)
    be.drw_view_edit(sheet, 0, delete=[x["ref"] for x in r["drawn"] if x["type"] == "text"])
    assert "texts" not in next(v for v in be.drw_read(sheet)["views"] if v.get("system"))
    # ASCON's hatching: step and angle read and changed
    d = tmp_path / "o"
    d.mkdir()
    src = TUT / "Азбука_КОМПАС-График" / "2.Опора_вала"
    for name in ("Опора_вала.m3d", "Опора_вала_по_модели_результат.cdw"):
        shutil.copy2(src / name, d / name)                    # kompas-closed: copies of ASCON's files, not open
    be.doc_open(str(d / "Опора_вала.m3d"))
    dh = be.doc_open(str(d / "Опора_вала_по_модели_результат.cdw"), read_only=False)["document"]["doc"]
    opened.append(dh)
    cut = next(v for v in be.drw_read(dh)["views"] if v["name"] == "Разрез Б-Б")
    hatch = cut["hatches"][0]
    assert hatch["angle"] == 45.0 and hatch["step"] == 1.0, hatch
    be.drw_view_edit(dh, cut["number"], edit=[{"ref": hatch["ref"], "angle": 135, "step": 2}])
    cut = next(v for v in be.drw_read(dh)["views"] if v["name"] == "Разрез Б-Б")
    assert (cut["hatches"][0]["angle"], cut["hatches"][0]["step"]) == (135.0, 2.0), cut["hatches"]


def test_a_hatching_of_a_new_area_is_drawn_and_its_angle_changed(be, opened):
    """П.29 / gap Е7 (s118): drw_draw type=hatch — a closed polygon on the sheet is hatched (API5 ksHatch, step and
    angle given); drw_read shows it with ref, angle and step; a hatch on a view is refused; an open polygon too."""
    sheet = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(sheet)
    r = be.drw_draw(sheet, 0, [{"type": "hatch", "points": [[100, 100], [160, 100], [160, 140], [100, 140]],
                                "angle": 135, "step": 4}])
    ref = r["drawn"][0]["ref"]
    sys_view = next(v for v in be.drw_read(sheet)["views"] if v.get("system"))
    hatch = next(x for x in sys_view["hatches"] if x["ref"] == ref)
    assert (hatch["angle"], hatch["step"]) == (135.0, 4.0), hatch
    with pytest.raises(Exception, match=r"3\+ corners"):
        be.drw_draw(sheet, 0, [{"type": "hatch", "points": [[100, 100], [160, 100]]}])
    be.drw_view_edit(sheet, 0, edit=[{"ref": ref, "angle": 45, "step": 2}])
    sys_view = next(v for v in be.drw_read(sheet)["views"] if v.get("system"))
    assert [(x["angle"], x["step"]) for x in sys_view["hatches"]] == [(45.0, 2.0)], sys_view["hatches"]


def test_a_hatching_on_a_sheet_with_views_goes_to_the_sheet_and_keeps_the_active_view(be, opened, tmp_path):
    """perf 514b26a P2: with a view on the sheet the API5 hatching used to go into the CURRENT view; drw_draw opens the
    sheet's view for it and gives the previous one back. The outline is drawn as 4 lines of its own (s119: the
    hatching has none)."""
    from kompas_mcp.backends.com import cast
    from kompas_mcp.backends.com_base import as_list
    _, path = _plate(be, opened, tmp_path)
    dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(dh)
    vs = be.drw_create_views(dh, path, ["front"], scale=1.0, x=100, y=200)["views"]
    d, _ = be._drawing(dh)
    coll = be._views(d)
    active_before = int(cast(coll.ActiveView, "IView").Number)
    sys_v = coll.ViewByNumber(0)
    lines0 = len(as_list(cast(sys_v, "IDrawingContainer").Objects(1)))
    r = be.drw_draw(dh, 0, [{"type": "hatch", "points": [[250, 120], [300, 120], [300, 150], [250, 150]]}])
    r["drawn"] = [x for x in r["drawn"] if x["type"] == "hatch"]
    assert int(cast(coll.ActiveView, "IView").Number) == active_before
    assert len(as_list(cast(sys_v, "IDrawingContainer").Objects(1))) - lines0 == 4        # the outline (s119)
    sys_view = next(v for v in be.drw_read(dh)["views"] if v.get("system"))
    assert any(x["ref"] == r["drawn"][0]["ref"] for x in sys_view["hatches"]), sys_view
    assert vs and not [h for v in be.drw_read(dh)["views"] if not v.get("system") for h in v.get("hatches", [])]


def test_a_hatching_gives_the_active_document_back(be, opened, tmp_path):
    """backlog-next A6 (perf 514b26a): the API5 hatching works in the active document, so the drawing is made active
    for it; the document the user had in front is active again afterwards."""
    from kompas_mcp.backends.com import cast
    ph, _ = _plate(be, opened, tmp_path)
    dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(dh)
    pd, _ = be._resolve(ph)
    cast(pd, "IKompasDocument").Active = True
    assert be.app().ActiveDocument.Reference == pd.Reference
    be.drw_draw(dh, 0, [{"type": "hatch", "points": [[250, 120], [300, 120], [300, 150], [250, 150]]}])
    assert be.app().ActiveDocument.Reference == pd.Reference, "the user's document is not in front again"


def test_a_polygon_and_a_point_are_drawn_on_the_sheet(be, opened):
    """backlog-next 2D.3 (а): drw_draw takes `polygon` (xc, yc, r, count, angle?, outside?) and `point`; both are
    read back as drawn objects of the sheet's system view."""
    from kompas_mcp.backends.com import cast
    sheet = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(sheet)
    r = be.drw_draw(sheet, 0, [{"type": "polygon", "xc": 100, "yc": 100, "r": 20, "count": 6},
                               {"type": "point", "x": 150, "y": 100}])
    assert [x["type"] for x in r["drawn"]] == ["polygon", "point"], r
    d, _ = be._resolve(sheet)
    dc = cast(be._views(d).ViewByNumber(0), "IDrawingContainer")
    pg = cast(dc.Objects(36)[0] if not hasattr(dc.Objects(36), "Item") else dc.Objects(36).Item(0), "IRegularPolygon")
    assert (pg.Count, round(pg.Radius, 6)) == (6, 20.0)
    with pytest.raises(Exception, match="left of the frame"):
        be.drw_draw(sheet, 0, [{"type": "polygon", "xc": 10, "yc": 100, "r": 20, "count": 6}])


def test_drawn_geometry_is_moved_turned_and_mirrored(be, opened):
    """backlog-next 2D.3 (б): drw_view_edit(view=0, edit=[{op, refs, …}]) — move, rotate (about a point) and mirror
    (with a copy) of what drw_draw put on the sheet, by ref."""
    from kompas_mcp.backends.com import cast
    sheet = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(sheet)
    r = be.drw_draw(sheet, 0, [{"type": "line", "x1": 100, "y1": 100, "x2": 140, "y2": 100}])
    ref = r["drawn"][0]["ref"]
    d, _ = be._resolve(sheet)
    sysv = be._views(d).ViewByNumber(0)

    def seg(rf):
        o = be._geometry_by_ref(sysv)[rf]
        s = cast(o, "ILineSegment")
        return [round(s.X1, 3), round(s.Y1, 3), round(s.X2, 3), round(s.Y2, 3)]
    be.drw_view_edit(sheet, 0, edit=[{"op": "move", "refs": [ref], "dx": 10, "dy": 20}])
    assert seg(ref) == [110.0, 120.0, 150.0, 120.0]
    be.drw_view_edit(sheet, 0, edit=[{"op": "rotate", "refs": [ref], "x": 110, "y": 120, "angle": 90}])
    assert seg(ref) == [110.0, 120.0, 110.0, 160.0]
    m = be.drw_view_edit(sheet, 0, edit=[{"op": "mirror", "refs": [ref], "x1": 200, "y1": 100, "x2": 200, "y2": 200,
                                          "copy": True}])
    new = m["done"][0]["new_refs"]
    assert len(new) == 1 and seg(new[0]) == [290.0, 120.0, 290.0, 160.0] and seg(ref) == [110.0, 120.0, 110.0, 160.0]
    with pytest.raises(Exception, match="has no object"):
        be.drw_view_edit(sheet, 0, edit=[{"op": "move", "refs": [999999], "dx": 1, "dy": 1}])


def test_an_axis_line_and_a_centre_marker_are_drawn_on_the_sheet(be, opened):
    """backlog-next 2D.3 (г, s143): drw_draw takes `axis` (a centre line by two points) and `centre` (the mark of a
    centre); both come back with refs and are deleted by them."""
    from kompas_mcp.backends.com import cast
    sheet = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(sheet)
    r = be.drw_draw(sheet, 0, [{"type": "axis", "x1": 100, "y1": 100, "x2": 180, "y2": 100},
                               {"type": "centre", "x": 140, "y": 150}])
    assert [x["type"] for x in r["drawn"]] == ["axis", "centre"], r
    d, _ = be._resolve(sheet)
    sym = cast(be._views(d).ViewByNumber(0), "ISymbols2DContainer")
    assert sym.AxisLines.Count == 1 and sym.CentreMarkers.Count == 1
    assert abs(cast(sym.AxisLines.AxisLine(0), "IAxisLine").Length - 80) < 1e-6


def test_a_centre_mark_bound_to_a_circle_follows_it(be, opened):
    """R3 blocker 12 (lessons 33 Ф3 / С8 / Д9, 11 §3.39; s182): «Обозначение центра» could only be put by numbers.
    centre of=<ref of a circle> sits at its centre and follows the circle when it moves; a ref that is not a circle is
    refused."""
    from kompas_mcp.backends.com import cast
    sheet = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(sheet)
    c = be.drw_draw(sheet, 0, [{"type": "circle", "xc": 150, "yc": 150, "r": 20},
                               {"type": "line", "x1": 100, "y1": 100, "x2": 120, "y2": 100}])["drawn"]
    r = be.drw_draw(sheet, 0, [{"type": "centre", "of": c[0]["ref"]}])["drawn"][0]
    assert r["at"] == [150, 150] and r["of"] == c[0]["ref"], r
    d, _ = be._resolve(sheet)
    circ = cast(be._geometry_by_ref(be._views(d).ViewByNumber(0))[c[0]["ref"]], "ICircle")
    circ.Xc, circ.Yc = 180.0, 130.0                 # the circle moves (s182: a bound mark goes with it)
    circ.Update()
    r2 = be.drw_draw(sheet, 0, [{"type": "centre", "of": c[0]["ref"]}])["drawn"][0]
    assert r2["at"] == [180, 130], r2
    with pytest.raises(Exception, match="not a circle"):
        be.drw_draw(sheet, 0, [{"type": "centre", "of": c[1]["ref"]}])


def test_a_distance_is_measured_between_drawn_objects(be, opened):
    """R3 blocker 14 (lessons 22/1, 32/10 Ч1.22: «измерить расстояние между объектами», 1,845299): inspect_check
    (measure) answered «needs a part or assembly». On a drawing it takes 'view:ref' of drawn objects: a line and an arc
    (the arc's ends, not its full circle, are nearest), two circles."""
    import math
    sheet = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(sheet)
    x = 100 + 3 - 2 / math.tan(math.radians(60))
    r = be.drw_draw(sheet, 0, [{"type": "line", "x1": 100, "y1": 100, "x2": 100, "y2": 200},
                               {"type": "point", "x": x, "y": 150},
                               {"type": "arc", "xc": 200, "yc": 150, "r": 10, "a1": 0, "a2": 180},
                               {"type": "line", "x1": 180, "y1": 147, "x2": 220, "y2": 147},
                               {"type": "circle", "xc": 300, "yc": 150, "r": 10},
                               {"type": "circle", "xc": 330, "yc": 150, "r": 5}])["drawn"]
    refs = [f"0:{o['ref']}" for o in r]
    assert be.measure(sheet, refs[0], refs[1])["min_distance_mm"] == pytest.approx(1.845299, abs=1e-6)
    assert be.measure(sheet, refs[2], refs[3])["min_distance_mm"] == pytest.approx(3, abs=1e-6)
    assert be.measure(sheet, refs[4], refs[5])["min_distance_mm"] == pytest.approx(15, abs=1e-6)
    with pytest.raises(Exception, match="view:ref"):
        be.measure(sheet, "XY", refs[0])


def test_a_view_without_a_model_takes_hand_drawn_geometry(be, opened):
    """backlog-next 2D.3 (д, lesson 10 pass recipe 1): drw_create_views(blank=true) adds a view with no model
    (IViews.Add(1)) at x, y and scale; drw_draw(view=N) draws into it in sheet mm — a 24 x 28.5 rectangle at 2:1 from
    (60, 200) takes (60, 200)-(108, 257) of the sheet."""
    from kompas_mcp.backends.com import cast
    sheet = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(sheet)
    v = be.drw_blank_view(sheet, x=60, y=200, scale=2.0, name="Вид 1")
    assert v["view"] >= 1 and v["scale"] == 2.0, v
    be.drw_draw(sheet, v["view"], [{"type": "rect", "x": 60, "y": 200, "w": 48, "h": 57}])
    d, _ = be._resolve(sheet)
    iv = be._views(d).ViewByNumber(v["view"])
    segs = [cast(o, "ILineSegment") for o in cast(iv, "IDrawingContainer").LineSegments]
    xs = sorted({round(60 + 2 * s.X1, 3) for s in segs} | {round(60 + 2 * s.X2, 3) for s in segs})
    assert xs == [60.0, 108.0], xs
    assert next(x for x in be.inspect_model(sheet, [])["views"] if x["number"] == v["view"])["kind"] == "normal"
    # protocol 61 (lesson 33): positions on it — «could not project point», the reason not said; since r3 cause 3 a
    # view with no model takes them through the drawing's own specification — which this drawing has none of
    with pytest.raises(Exception, match="no specification of its own"):
        be.drw_add_positions(sheet, v["view"], [{"position": "1", "point": [0, 0, 0]}])


def test_drawn_geometry_is_trimmed_and_copied(be, opened):
    """backlog-next 2D.3 (б, lesson 10 pass recipes 2–3): trim cuts the part of a line between two points (two pieces
    stay); copy (API5 ksCopyObj) copies a group by a shift, a turn and a scale."""
    from kompas_mcp.backends.com import cast
    sheet = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(sheet)
    r = be.drw_draw(sheet, 0, [{"type": "line", "x1": 50, "y1": 100, "x2": 150, "y2": 100}])
    ref = r["drawn"][0]["ref"]
    d, _ = be._resolve(sheet)
    sysv = be._views(d).ViewByNumber(0)

    def segs():
        lines = [cast(o, "ILineSegment") for o in be._geometry_by_ref(sysv).values()
                 if int(cast(o, "IDrawingObject").DrawingObjectType) == 1]
        return sorted((round(x.X1, 3), round(x.X2, 3)) for x in lines)
    be.drw_view_edit(sheet, 0, edit=[{"op": "trim", "refs": [ref], "x1": 80, "y1": 100, "x2": 110, "y2": 100}])
    assert segs() == [(50.0, 80.0), (110.0, 150.0)], segs()
    keep = next(rf for rf, o in be._geometry_by_ref(sysv).items() if round(cast(o, "ILineSegment").X1) == 50)
    c = be.drw_view_edit(sheet, 0, edit=[{"op": "copy", "refs": [keep], "dx": 0, "dy": 30}])
    assert c["done"][0].get("new_refs"), c
    assert len(segs()) == 3


def test_an_infinite_line_and_a_spline_by_poles_are_drawn_on_the_sheet(be, opened):
    """backlog-next В9 (recipes 4, 5 of tutorials/22): drw_draw takes `xline` (x, y, angle) and `spline` (poles,
    degree?, weights?); both are read back from the sheet's view with their own numbers."""
    from kompas_mcp.backends.com import as_list, cast
    sheet = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(sheet)
    r = be.drw_draw(sheet, 0, [{"type": "xline", "x": 100, "y": 100, "angle": 30},
                               {"type": "spline", "points": [[50, 50], [80, 120], [120, 60], [160, 130]],
                                "degree": 3}])
    assert [x["type"] for x in r["drawn"]] == ["xline", "spline"], r
    d, _ = be._resolve(sheet)
    dc = cast(be._views(d).ViewByNumber(0), "IDrawingContainer")
    refs = {x["type"]: x["ref"] for x in r["drawn"]}
    by_ref = {int(cast(o, "IDrawingObject").Reference): o for t in range(60) for o in as_list(dc.Objects(t))}
    ln = cast(by_ref[refs["xline"]], "ILine")
    assert (round(ln.X1, 3), round(ln.Y1, 3), round(ln.Angle, 3)) == (100.0, 100.0, 30.0)
    nb = cast(by_ref[refs["spline"]], "INurbs")
    assert nb.Degree == 3
    with pytest.raises(Exception, match="spline"):
        be.drw_draw(sheet, 0, [{"type": "spline", "points": [[50, 50], [80, 120]]}])


def test_hand_drawn_objects_go_to_a_layer_that_can_be_hidden(be, opened):
    """backlog-next В9 recipe 6 / Г1: drw_draw(layer=name) makes the layer and puts the object on it; drw_view_edit
    (op layer) moves refs to a layer and shows / hides it."""
    sheet = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(sheet)
    r = be.drw_draw(sheet, 0, [{"type": "line", "x1": 100, "y1": 100, "x2": 160, "y2": 100, "layer": "Вспомогательный"},
                               {"type": "circle", "xc": 250, "yc": 120, "r": 15}])
    assert r["drawn"][0]["layer"] == "Вспомогательный" and "layer" not in r["drawn"][1], r
    d, _ = be._resolve(sheet)
    v = be._views(d).ViewByNumber(0)
    la = be._layer(v, "Вспомогательный", make=False)
    assert la is not None and la.ObjectCount == 1
    done = be.drw_view_edit(sheet, 0, edit=[{"op": "layer", "name": "Вспомогательный",
                                              "refs": [r["drawn"][1]["ref"]], "visible": False}])
    assert done["done"][0]["visible"] is False, done
    la = be._layer(v, "Вспомогательный", make=False)
    assert la.ObjectCount == 2 and la.Visible is False
    with pytest.raises(Exception, match="no layer"):
        be.drw_view_edit(sheet, 0, edit=[{"op": "layer", "name": "Нет такого", "visible": True}])


def test_a_circle_is_trimmed_on_the_sheet_and_in_a_view_without_a_false_error(be, opened):
    """Lessons 10 / 12 / 13 re-pass: TrimCurve returns None whether it worked or not; the circle WAS trimmed and the
    answer was KOMPAS_ERROR. Success is now a change of the drawn geometry; trim also works in a view with no model."""
    from kompas_mcp.backends.com import cast
    sheet = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(sheet)
    ref = be.drw_draw(sheet, 0, [{"type": "circle", "xc": 150, "yc": 150, "r": 20}])["drawn"][0]["ref"]
    r = be.drw_view_edit(sheet, 0, edit=[{"op": "trim", "refs": [ref], "x1": 170, "y1": 150, "x2": 150, "y2": 170}])
    assert r["done"][0]["op"] == "trim", r
    d, _ = be._resolve(sheet)
    arcs = [o for o in be._geometry_by_ref(be._views(d).ViewByNumber(0)).values()
            if int(cast(o, "IDrawingObject").DrawingObjectType) == 3]
    assert len(arcs) == 1 and (round(cast(arcs[0], "IArc").Angle1), round(cast(arcs[0], "IArc").Angle2)) == (90, 0)
    be.drw_blank_view(sheet, x=60, y=100, scale=2.0, name="Вид")
    n = [v["number"] for v in be.drw_read(sheet)["views"] if v.get("name") == "Вид"][0] if False else 1
    ref2 = be.drw_draw(sheet, n, [{"type": "circle", "xc": 100, "yc": 120, "r": 10}])["drawn"][0]["ref"]
    r2 = be.drw_view_edit(sheet, n, edit=[{"op": "trim", "refs": [ref2], "x1": 110, "y1": 120, "x2": 100, "y2": 130}])
    assert r2["done"][0]["op"] == "trim", r2
    with pytest.raises(Exception, match="copy is for"):
        be.drw_view_edit(sheet, n, edit=[{"op": "copy", "refs": [ref2], "dx": 1, "dy": 1}])
    # move in a view: sheet mm, the view's own units (scale 2): a line moved 20 mm on the sheet moves 10 view units
    ln = be.drw_draw(sheet, n, [{"type": "line", "x1": 70, "y1": 150, "x2": 90, "y2": 150}])["drawn"][0]["ref"]
    d, _ = be._resolve(sheet)
    view = be._views(d).ViewByNumber(n)
    before = [round(v, 3) for v in be._geometry_sig(view)[ln]]
    be.drw_view_edit(sheet, n, edit=[{"op": "move", "refs": [ln], "dx": 20, "dy": 0}])
    after = [round(v, 3) for v in be._geometry_sig(view)[ln]]
    assert after[0] - before[0] == pytest.approx(10.0, abs=1e-3), (before, after)


def test_an_infinite_line_can_be_deleted_and_moved_to_a_layer(be, opened):
    """Lessons 10 / 11 re-pass: an `xline` was found by neither delete nor layer (type 28 was not looked at) — it
    stayed in the saved drawing."""
    sheet = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(sheet)
    r = be.drw_draw(sheet, 0, [{"type": "xline", "x": 100, "y": 100, "angle": 30},
                               {"type": "xline", "x": 100, "y": 120, "angle": 30}])["drawn"]
    be.drw_view_edit(sheet, 0, edit=[{"op": "layer", "name": "Вспомогательные", "refs": [r[0]["ref"]],
                                      "visible": False}])
    done = be.drw_view_edit(sheet, 0, delete=[r[1]["ref"]])
    assert done["deleted"] if "deleted" in done else done
    with pytest.raises(Exception, match="no objects with ref"):
        be.drw_view_edit(sheet, 0, delete=[r[1]["ref"]])


def test_hand_drawn_geometry_is_read_back_with_its_numbers(be, opened):
    """Lessons 10 / 12 / 13 re-pass: «verified by numbers» was the numbers typed in — drw_read could not read what was
    drawn. A view with no model (the sheet's own too) lists `drawn`: ref, kind, coordinates."""
    sheet = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(sheet)
    be.drw_draw(sheet, 0, [{"type": "line", "x1": 100, "y1": 100, "x2": 160, "y2": 100},
                           {"type": "circle", "xc": 150, "yc": 150, "r": 20},
                           {"type": "xline", "x": 50, "y": 60, "angle": 30}])
    rows = {x["kind"]: x for x in next(v for v in be.drw_read(sheet)["views"] if v["number"] == 0)["drawn"]}
    assert (rows["line"]["x1"], rows["line"]["x2"], rows["line"]["y2"]) == (100.0, 160.0, 100.0), rows
    assert (rows["circle"]["xc"], rows["circle"]["yc"], rows["circle"]["r"]) == (150.0, 150.0, 20.0), rows
    assert (rows["xline"]["x"], rows["xline"]["angle"]) == (50.0, 30.0), rows


def test_a_centre_mark_drawn_is_moved_by_its_ref(be, opened):
    """Protocol 54 (lesson 11, A25): drw_draw gave the centre mark a ref and drw_view_edit(move / mirror) answered
    «no drawn object» — the edits took drawn geometry only. Any object of the view is taken now (as by op=layer)."""
    dh = be.doc_create("drawing")["document"]["doc"]
    opened.append(dh)
    ref = be.drw_draw(dh, 0, [{"type": "centre", "x": 100, "y": 100}])["drawn"][0]["ref"]
    be.drw_view_edit(dh, 0, edit=[{"op": "move", "refs": [ref], "dx": 10, "dy": 0}])
    from kompas_mcp.backends.com_base import as_list, cast
    v = be._views(be._resolve(dh)[0]).ViewByNumber(0)
    marks = [cast(o, "ICentreMarker") for o in as_list(cast(v, "IDrawingContainer").Objects(0))
             if int(cast(o, "IDrawingObject").Reference) == ref]
    assert marks and abs(float(marks[0].X) - 110) < 1e-6, [float(m.X) for m in marks]
    # protocol 57 (lesson 9 step 21, A04 / A05): a circle and its centre mark in a hand view, mirrored with a copy
    vn = be.drw_blank_view(dh, x=100, y=150)["view"]
    vn = vn["number"] if isinstance(vn, dict) else vn
    drawn = be.drw_draw(dh, vn, [{"type": "circle", "xc": 100, "yc": 160, "r": 5}])["drawn"]
    cm = be.drw_draw(dh, vn, [{"type": "centre", "of": drawn[0]["ref"]}])["drawn"][0]["ref"]
    r = be.drw_view_edit(dh, vn, edit=[{"op": "mirror", "refs": [drawn[0]["ref"], cm], "x1": 80, "y1": 150,
                                         "x2": 120, "y2": 150, "copy": True}])
    assert r["done"][0].get("new_refs"), r
    # the datum's triangle at x1, y1 and its frame at x2, y2 (A13 / A90); it and an open polyline go by delete
    b = be.drw_draw(dh, 0, [{"type": "base", "x1": 150, "y1": 100, "x2": 160, "y2": 90, "letter": "А"}])["drawn"][0]
    assert b["at"] == [150.0, 100.0] and b["letter_at"] == [160.0, 90.0], b
    pl = be.drw_draw(dh, 0, [{"type": "polyline", "points": [[60, 60], [80, 60], [80, 80]]}])["drawn"]
    assert len(pl) == 2, pl                                                       # open: 2 segments, not 3
    be.drw_view_edit(dh, 0, delete=[b["ref"]])


def test_an_axis_line_is_shortened_from_its_end(be, opened):
    """Protocols 51, 54 (lesson 9 step 27): «укоротить осевую, пересекающую размерную» — trim by the axis line's ref
    was NOT_FOUND (an axis line is no drawn curve). The end moves to the second point; a piece from the middle is
    refused (it would leave two lines)."""
    dh = be.doc_create("drawing")["document"]["doc"]
    opened.append(dh)
    ref = be.drw_draw(dh, 0, [{"type": "axis", "x1": 60, "y1": 100, "x2": 160, "y2": 100}])["drawn"][0]["ref"]
    r = be.drw_view_edit(dh, 0, edit=[{"op": "trim", "refs": [ref], "x1": 160, "y1": 100, "x2": 140, "y2": 100}])
    assert r["done"][0]["axis"] == [60.0, 100.0, 140.0, 100.0], r
    with pytest.raises(Exception, match="from an END"):
        be.drw_view_edit(dh, 0, edit=[{"op": "trim", "refs": [ref], "x1": 80, "y1": 100, "x2": 100, "y2": 100}])


def test_a_move_on_the_sheet_takes_sheet_mm_whatever_view_is_current(be, opened):
    """Protocol 62 (lesson 32, A29–A32): with a 2:1 view made last, drw_view_edit(view=0, move dy=10) moved a line of
    the sheet by 20 — KOMPAS took the offset in the CURRENT view's units."""
    dh = be.doc_create("drawing")["document"]["doc"]
    opened.append(dh)
    be.drw_blank_view(dh, x=60, y=150, scale=2.0)
    ref = be.drw_draw(dh, 0, [{"type": "line", "x1": 100, "y1": 100, "x2": 150, "y2": 100}])["drawn"][0]["ref"]
    be.drw_view_edit(dh, 0, edit=[{"op": "move", "refs": [ref], "dx": 0, "dy": 10}])
    line = next(o for v in be.drw_read(dh)["views"] if v["number"] == 0 for o in v.get("drawn") or []
                if o["ref"] == ref)
    assert (line["y1"], line["y2"]) == (pytest.approx(110), pytest.approx(110)), line


def test_a_copy_counts_its_dimensions_and_says_they_have_no_variables(be, opened):
    """Pass 62 (lesson 32/13 Ф18): a copy of lines and their dimensions answered only the lines (13 of 25 new) and
    the copy's variables were looked for; s282: KOMPAS makes none through its API — the answer says so."""
    from kompas_mcp.backends.com import cast
    sheet = be.doc_create("fragment")["document"]["doc"]
    opened.append(sheet)
    ln = be.drw_draw(sheet, 0, [{"type": "line", "x1": 10, "y1": 10, "x2": 60, "y2": 10}])["drawn"][0]["ref"]
    d, _ = be._resolve(sheet)
    view = cast(d, "IKompasDocument2D").ViewsAndLayersManager.Views.View(0)
    dim = cast(cast(view, "ISymbols2DContainer").LineDimensions.Add(), "ILineDimension")
    dim.X1, dim.Y1, dim.X2, dim.Y2, dim.X3, dim.Y3 = 10.0, 10.0, 60.0, 10.0, 35.0, 20.0
    assert cast(dim, "IDrawingObject").Update()
    dref = int(cast(dim, "IDrawingObject").Reference)
    r = be.drw_view_edit(sheet, 0, edit=[{"op": "copy", "refs": [ln, dref], "dx": 0, "dy": 40}])
    row = r["done"][0]
    assert len(row["new_refs"]) == 2, row
    assert "no variables of their own" in row.get("note", ""), row
    r = be.drw_view_edit(sheet, 0, edit=[{"op": "copy", "refs": [ln], "dx": 0, "dy": 80}])
    assert "note" not in r["done"][0], r["done"][0]


def test_a_mirror_with_a_copy_says_which_objects_were_not_copied(be, opened):
    """Pass 64 group A (A17 / A59): a circle, its centre mark and a line mirrored with a copy gave two copies and no
    word about the third."""
    sheet = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(sheet)
    v = be.drw_blank_view(sheet, x=100, y=150, scale=1.0)["view"]
    drawn = be.drw_draw(sheet, v, [{"type": "circle", "xc": 100, "yc": 150, "r": 10},
                                   {"type": "line", "x1": 90, "y1": 130, "x2": 110, "y2": 130},
                                   {"type": "centre", "x": 100, "y": 150}])["drawn"]
    r = be.drw_view_edit(sheet, v, edit=[{"op": "mirror", "refs": [x["ref"] for x in drawn], "x1": 160, "y1": 100,
                                          "x2": 160, "y2": 200, "copy": True}])
    row = r["done"][0]
    if row.get("warning"):
        assert "copies appeared" in row["warning"] and row["warning"] in r["warnings"], r
    else:
        assert len(row["new_refs"]) >= 3, row     # KOMPAS did copy all three: nothing to say

def test_the_direction_of_drawn_arcs_is_read_back(be, opened):
    """Verification 87 (lesson 33): a fragment's arcs drawn counter-clockwise and clockwise are different geometry;
    drw_read(geometry=true) now tells a drawing's / fragment's arcs with their direction and angles."""
    dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(dh)
    be.drw_draw(dh, 0, [{"type": "arc", "xc": 100, "yc": 200, "r": 20, "a1": 0, "a2": 90, "ccw": True},
                        {"type": "arc", "xc": 160, "yc": 200, "r": 20, "a1": 0, "a2": 90, "ccw": False}])
    rep = be.drw_read(dh, geometry=True)
    sheet = next(v for v in rep["views"] if v["number"] == 0)
    arcs = sheet.get("arcs") or []
    assert [a["ccw"] for a in arcs] == [True, False], arcs
    assert {a["r"] for a in arcs} == {20.0}, arcs
