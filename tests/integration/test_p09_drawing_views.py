"""Live, plan 09 (split from test_p09_frequent_drawing, 02.12.2026): views of a drawing - the main view and view
options (П.25), sections in the view, a view by an arrow, hidden lines, headings, centre marks and axis lines KOMPAS
puts, a view destroyed into plain geometry, edits in place (П.13), the snapshot size (П.17). Our own temporary
documents only."""
# ruff: noqa: F811  (the fixtures imported from p09_common are the tests' parameters)

import os

import pytest
from p09_common import _plate, _views, be, opened  # noqa: F401  (fixtures)

pytestmark = [pytest.mark.kompas,
              pytest.mark.skipif(os.environ.get("KOMPAS_INTEGRATION") != "1", reason="KOMPAS_INTEGRATION!=1")]


def test_wrong_dimension_leader_cut_line_and_view_are_removed_in_place(be, opened, tmp_path):
    """П.13 / gap Е1 (8 lessons): a wrong dimension, cutting line or view could not be removed — the sheet was
    made again. Now one call removes it, by the `ref` drw_read gives; one Ctrl+Z brings it back; an unknown ref
    changes nothing; the section left without its cutting line is named."""
    _, path = _plate(be, opened, tmp_path)
    dh = be.doc_create("drawing")["document"]["doc"]
    opened.append(dh)
    vs = be.drw_create_views(dh, path, ["front", "top"], scale=1.0, x=80, y=180)["views"]
    front, top = vs[0]["number"], vs[1]["number"]
    be.drw_add_dimension(dh, front, [{"kind": "linear", "p1": [-40, -20, 20], "p2": [40, -20, 20]},
                                      {"kind": "linear", "p1": [-40, -20, 20], "p2": [-40, 20, 20]}])
    sec = be.drw_add_section(dh, front, [-50, 0, 50, 0], "А", "section")["section_view"]["number"]
    v = _views(be, dh)[front]
    assert len(v["dimensions"]) == 2 and all("ref" in x for x in v["dimensions"]), v
    assert v["cut_lines"][0]["letter"] == "А" and "ref" in v["cut_lines"][0], v
    wrong = next(x for x in v["dimensions"] if abs(x["value"] - 40) < 1e-6)
    with pytest.raises(Exception) as e:
        be.drw_view_edit(dh, front, delete=[wrong["ref"], 12345])
    assert "12345" in str(e.value)
    assert len(_views(be, dh)[front]["dimensions"]) == 2            # all or nothing
    r = be.drw_view_edit(dh, front, delete=[wrong["ref"]])
    assert r["deleted"] == [{"kind": "dimension", "ref": wrong["ref"], "what": "40"}], r
    assert [x["value"] for x in _views(be, dh)[front]["dimensions"]] == [80.0]
    be._undo_once(be._resolve(dh)[0])                               # one Ctrl+Z
    assert sorted(x["value"] for x in _views(be, dh)[front]["dimensions"]) == [40.0, 80.0]
    r = be.drw_view_edit(dh, front, delete=[v["cut_lines"][0]["ref"]])
    assert r["deleted"][0]["kind"] == "cut_line" and "cut_lines" not in _views(be, dh)[front]
    assert any(str(sec) in w for w in r.get("warnings", [])), r     # the section stays: named
    r = be.drw_view_edit(dh, top, delete_view=True)
    assert r["view_deleted"] and top not in _views(be, dh)


def test_view_capture_gives_the_size_asked(be, opened, tmp_path):
    """П.17 / gap Е4 (6 lessons): size=1600 gave 3183 px on an A3 sheet. The longer side is the size asked."""
    _, path = _plate(be, opened, tmp_path)
    dh = be.doc_create("drawing")["document"]["doc"]
    opened.append(dh)
    be.drw_create_views(dh, path, ["front", "top", "left"], scale=2.0, x=60, y=150)
    for size in (800, 1600):
        r = be.view_capture(dh, size=size)
        assert abs(max(r["width"], r["height"]) - size) <= size * 0.03, (size, r["width"], r["height"])


def test_main_view_of_another_side_and_view_options(be, opened, tmp_path):
    """П.25 / gaps Е5, Е25 (4 lessons): the front view was mandatory, a view could not be taken out of the
    projection link and rotated, invisible lines not shown. The Держатель drawings want one main view «Снизу»."""
    _, path = _plate(be, opened, tmp_path)
    dh = be.doc_create("drawing")["document"]["doc"]
    opened.append(dh)
    vs = be.drw_create_views(dh, path, ["front"], scale=1.0, x=100, y=150, main="bottom")["views"]
    assert len(vs) == 1 and vs[0]["name"].startswith("Снизу"), vs
    assert _views(be, dh)[vs[0]["number"]]["projection"] == "Снизу"
    # views on their own (s57): no projection link, any side, in a row from x without overlapping
    al = be.drw_create_views(dh, path, ["top", "iso", "dimetric"], scale=0.5, alone=True)["views"]   # centred
    rows = _views(be, dh)
    assert [rows[v["number"]]["projection"] for v in al] == ["Сверху", "Изометрия", "Диметрия"], rows
    assert all(v["objects"] > 0 for v in al) and [v["name"] for v in al] == ["Сверху", "Изометрия", "Диметрия"], al
    assert al[0]["x"] < al[1]["x"] < al[2]["x"], al
    with pytest.raises(Exception, match="front"):                         # still: front is the main view
        be.drw_create_views(dh, path, ["left"], alone=False)
    dh2 = be.doc_create("drawing")["document"]["doc"]
    opened.append(dh2)
    vs = be.drw_create_views(dh2, path, ["front", "top"], scale=1.0, x=100, y=180)["views"]
    second = vs[1]["number"]
    r = be.drw_view_edit(dh2, second, hidden_lines=True, projection_link=False, angle=90.0)
    assert r["after"]["hidden_lines"] is True and r["after"]["projection_link"] is False, r
    assert abs(r["after"]["angle_deg"] - 90.0) < 1e-6, r


def test_two_local_cuts_in_one_view(be, opened, tmp_path):
    """Cause 16 (lesson 12 steps 56-57, pass 64 A49): a second local section in the same view was refused with no
    reason - every cut went in numbered 0 (s287; ASCON's own view holds «Местный разрез 1» and «… 2»)."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    be.batch(h, [{"op": "sketch", "plane": "XY", "name": "Профиль", "entities": [
        {"type": "polyline", "points": [[0, 10], [60, 10], [60, 20], [0, 20], [0, 10]]}]},
        {"op": "revolve", "sketch": "$0", "axis": "X", "angle": 360, "name": "Втулка"}])
    path = str(tmp_path / "two_cuts.m3d")
    opened[-1] = be.doc_save(h, path)["document"]["doc"]
    dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(dh)
    front = be.drw_create_views(dh, path, ["front", "top"], scale=2.0, x=110, y=210)["views"][0]["number"]
    be.drw_add_local_cut(dh, front, "local", through=[15, 0, 0], center=[15, 15], radius=6)
    r = be.drw_add_local_cut(dh, front, "local", through=[45, 0, 0], center=[45, 15], radius=6)
    assert r["cut"]["cuts_in_view"] == 2 and r["cut"]["hatches"] >= 1, r
    # s287: a drawing opened by doc_open of an own KOMPAS has no window, and KOMPAS cut nothing in it («did not make
    # the section in the view», no reason). The saved drawing is reopened with a window
    dp = str(tmp_path / "two_cuts.cdw")
    dh = be.doc_save(dh, dp)["document"]["doc"]
    be._resolve(dh)[0].Close(0)
    opened.remove(dh) if dh in opened else None
    dh = be.doc_open(dp, read_only=False)["document"]["doc"]
    opened.append(dh)
    r = be.drw_add_local_cut(dh, front, "local", through=[30, 0, 0], center=[30, 15], radius=4)
    assert r["cut"]["cuts_in_view"] == 3, r
    if os.environ.get("KOMPAS_MCP_LAUNCH") == "own":
        assert "without a window" in r.get("note", ""), r


def test_sections_in_the_view_stepped_and_look(be, opened, tmp_path):
    """П.21 / gaps Е6, Е15 (5 lessons): no local section, no half view + half section, no stepped section, the look
    direction only by the order of the points. Now kind local / half / in_place cut the base view itself by a
    plane through a model point (its depth read in another view), a cutting line takes more points, `look` is
    explicit."""
    from kompas_mcp.backends.com_base import cast
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    be.batch(h, [{"op": "sketch", "plane": "XY", "name": "Профиль", "entities": [
        {"type": "polyline", "points": [[0, 10], [60, 10], [60, 20], [0, 20], [0, 10]]}]},
        {"op": "revolve", "sketch": "$0", "axis": "X", "angle": 360, "name": "Втулка"}])
    cyl = be.select(h, {"kind": "face", "surface_type": "cylinder", "radius_mm": 20, "expect_count": 1}
                    )["candidates"][0]["topo"]
    be.part_hole(h, cyl, at=[15, 20, 0], diameter=6, through=True)
    path = str(tmp_path / "p21.m3d")
    opened[-1] = be.doc_save(h, path)["document"]["doc"]
    dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(dh)
    vs = be.drw_create_views(dh, path, ["front", "top", "left"], scale=2.0, x=110, y=210)["views"]
    front, top, left = (v["number"] for v in vs)
    r = be.drw_add_local_cut(dh, front, "local", through=[15, 0, 0], center=[15, 15], radius=9)
    c = r["cut"]
    assert (c["mode"], c["cuts_in_view"], c["depth_from_view"]) == ("local", 1, top) and c["hatches"] >= 1, r
    assert "warnings" not in r, r
    r = be.drw_add_local_cut(dh, left, "half", through=[30, 0, 0], line=[0, -25, 0, 25])
    assert (r["cut"]["side"], r["cut"]["hatches"] >= 1, r["cut"]["depth_from_view"]) == ("right", True, front), r
    r = be.drw_add_local_cut(dh, top, "in_place", axes=[[-4, 0, 64, 0]])
    assert r["cut"]["axes_drawn"] == 1 and r["cut"]["hatches"] >= 1 and "warnings" not in r, r
    d, _ = be._drawing(dh)
    assert cast(be._views(d).ViewByNumber(top), "ISymbols2DContainer").AxisLines.Count >= 1
    # protocol 54 (lesson 11, A14–A17): a contour of 4 corners was a Bézier spline bulging ~20 mm out — a polyline now
    d2 = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(d2)
    f2 = be.drw_create_views(d2, path, ["front", "top"], scale=2.0, x=110, y=210)["views"][0]["number"]
    r = be.drw_add_local_cut(d2, f2, "local", through=[15, 0, 0], contour=[[5, 5], [25, 5], [25, 25], [5, 25]])
    assert r["cut"]["hatches"] >= 1, r
    v2 = be._views(be._drawing(d2)[0]).ViewByNumber(f2)
    from kompas_mcp.backends.com_base import as_list, try_cast
    poly = [p for p in (try_cast(o, "IPolyLine2D") for o in as_list(cast(v2, "IDrawingContainer").Objects(0)))
            if p is not None]
    assert any(int(p.PointsCount) == 4 and p.Closed for p in poly), [int(p.PointsCount) for p in poly]
    for bad, msg in (({"mode": "half", "line": [0, 0, 10, 10]}, "horizontal or vertical"),
                     ({"mode": "local"}, "contour")):
        with pytest.raises(Exception) as e:
            be.drw_add_local_cut(dh, front, **bad)
        assert msg in str(e.value)
    # a stepped section looking up; the arrows follow `look`, not the order of the points
    r = be.drw_add_section(dh, front, [-10, 5, 30, 5, 30, -5, 70, -5], letter="Б", kind="section", x=330, y=120,
                           look="up")
    sv = r["section_view"]
    assert (sv["stepped"], sv["look"]) == (4, "up") and sv["objects"] > 0, r
    cl = cast(be._views(d).ViewByNumber(front), "ISymbols2DContainer").CutLines
    line = cast(cl.CutLine(cl.Count - 1), "ICutLine")
    assert len(list(line.Points)) == 8 and bool(line.ArrowPos) is False      # left-to-right looking up



def test_a_cut_line_is_read_as_it_was_given_and_as_kompas_drew_it(be, opened, tmp_path):
    """s372 (backlog open item of pass 54: `cut_lines.line_in_view` differed from the given line): KOMPAS keeps the
    requested polyline in ICutLine.Points and draws a longer arrow line past the outline (X1…Y2, ГОСТ 2.305).
    drw_read now gives line_in_view = the given model-mm polyline and line_drawn = what KOMPAS put on the view."""
    _, path = _plate(be, opened, tmp_path)
    dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(dh)
    front = be.drw_create_views(dh, path, ["front"], scale=2.0, x=150, y=150)["views"][0]["number"]
    be.drw_add_section(dh, front, [-30, 0, 30, 0], letter="А", kind="section")
    cut = _views(be, dh)[front]["cut_lines"][0]
    assert cut["line_in_view"] == [-30.0, 0.0, 30.0, 0.0], cut
    drawn = cut["line_drawn"]
    assert len(drawn) == 4 and (drawn[0] < -30 or drawn[2] > 30), cut     # the arrows run past the outline


def test_a_section_made_without_x_y_does_not_lie_on_its_base_view(be, opened, tmp_path):
    """Wave 0 «sections land on the base view» / П.29 (s92): a vertical cutting line put the section at the base's own
    x and y, over the part. Now it stands clear of the base (right of it, or below when the link keeps x)."""
    _, path = _plate(be, opened, tmp_path)
    dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(dh)
    front = be.drw_create_views(dh, path, ["front"], scale=1.0, x=150, y=150)["views"][0]["number"]
    r = be.drw_add_section(dh, front, [10, -30, 10, 30], "А", "cut")
    assert not any("overlap" in w for w in r.get("warnings", [])), r.get("warnings")
    sv = r["section_view"]
    assert (sv["x"], sv["y"]) != (150.0, 150.0), sv
    codes = [f["code"] for f in be.doc_review(dh)["findings"]]
    assert "VIEW_OVERLAP" not in codes, codes


def test_false_successes_of_lesson_8_are_named_or_fixed(be, opened, tmp_path):
    """backlog-next В0 (live recheck of 07–10, Л2, Л4, Л6): drw_view_edit(name) keeps the view's angle; a text takes
    `angle` and an unknown key is refused; a detail view's x, y are said to be its origin."""
    from kompas_mcp.backends.com import cast
    _, path = _plate(be, opened, tmp_path)
    dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(dh)
    v = be.drw_create_views(dh, path, ["front"], scale=1.0, x=150, y=200)["views"][0]["number"]
    be.drw_view_edit(dh, v, angle=90)
    r = be.drw_view_edit(dh, v, name="Рис.1")
    assert abs(r["after"]["angle_deg"] - 90) < 1e-3 and r["after"]["name"] == "Рис.1", r
    t = be.drw_draw(dh, 0, [{"type": "text", "x": 60, "y": 150, "text": "Тест", "angle": 90}])
    d, _ = be._resolve(dh)
    sysv = cast(be._views(d).ViewByNumber(0), "IDrawingContainer")
    assert abs(cast(sysv.Objects(4).Item(0) if hasattr(sysv.Objects(4), "Item") else list(sysv.Objects(4))[0],
                    "IDrawingText").Angle - 90) < 1e-6, t
    with pytest.raises(Exception, match="unknown"):
        be.drw_draw(dh, 0, [{"type": "text", "x": 60, "y": 150, "text": "Тест", "rotate": 90}])
    # pass 66 C-6 (s264c): «height» set the frame only, the letters stayed 5 mm; now the font of every line
    r = be.drw_draw(dh, 0, [{"type": "text", "x": 60, "y": 100, "text": "Ab\nCd", "height": 3.5}])["drawn"][0]
    tx = next(o for o in list(sysv.Objects(4)) if int(cast(o, "IDrawingObject").Reference) == r["ref"])
    for ln in cast(tx, "IText").TextLines:
        for it in cast(ln, "ITextLine").TextItems:
            assert abs(float(cast(it, "ITextFont").Height) - 3.5) < 1e-6


def test_detail_radius_is_model_mm_and_delete_view_takes_its_circle(be, opened, tmp_path):
    """ЮЗГУ 29 re-pass (16.13): `radius` of a detail was taken as SHEET mm (22 on a 1:4 view drew a 22 mm circle,
    the description said model mm), and drw_view_edit(delete_view) left the circle + letter on the base view."""
    from kompas_mcp.backends.com import cast
    _, path = _plate(be, opened, tmp_path)               # 80 x 40
    dh = be.doc_create("drawing")["document"]["doc"]
    opened.append(dh)
    base = be.drw_create_views(dh, path, ["front"], scale=0.5, x=100, y=200)["views"][0]["number"]
    d, _ = be._resolve(dh)
    top_right = [40, 20]                                  # the plate's corner in the view (centred on the origin)
    r = be.drw_add_detail(dh, base, top_right, 10, 2, x=300, y=200)
    dv = r["detail_view"]
    cont = cast(be._views(d).ViewByNumber(base), "ISymbols2DContainer")
    rem = cast(cont.RemoteElements.RemoteElement(0), "IRemoteElement")
    assert (rem.Xc, rem.Yc) == (40.0, 20.0) and abs(rem.Radius - 5.0) < 1e-6, (rem.Xc, rem.Yc, rem.Radius, r)  # sheet

    def circles():
        return cast(be._views(d).ViewByNumber(base), "ISymbols2DContainer").RemoteElements.Count
    assert circles() == 1
    out = be.drw_view_edit(dh, dv["number"], delete_view=True)
    assert out["view_deleted"] and any(x["kind"] == "detail_circle" for x in out["deleted"]), out
    assert circles() == 0


def test_a_section_of_an_assembly_keeps_the_covered_components(be, opened, tmp_path):
    """Protocols 51, 54 (lesson 31, ЛУ-4; s199): a section of an assembly view without hidden lines left out the
    plate covered by the other one (2 hatchings of 3), ok with a general warning. The base view's hidden lines are
    on while the cut is made and off again: all three are cut, the base view is as it was."""
    from kompas_mcp.backends.com_base import cast
    files = {}
    for nm, ents, depth in (("Plate", [{"type": "rect", "x": -30, "y": -20, "w": 60, "h": 40}], 10),
                            ("Pin", [{"type": "circle", "xc": 0, "yc": 0, "r": 4}], 30)):
        h = be.doc_create("part")["document"]["doc"]
        opened.append(h)
        sk = be.sketch_create(h, "XY", ents)["created"][0]
        be.part_extrude(h, sk, depth=depth)
        files[nm] = str(tmp_path / f"{nm}_ls4.m3d")
        opened[-1] = be.doc_save(h, files[nm])["document"]["doc"]
    a = be.doc_create("assembly")["document"]["doc"]
    opened.append(a)
    be.asm_add_component(a, files["Plate"], fixed=True)
    c2 = be.asm_add_component(a, files["Plate"])["created"][0]
    be.asm_edit(a, "move", c2, origin=[0, 0, 10])
    c3 = be.asm_add_component(a, files["Pin"])["created"][0]
    be.asm_edit(a, "move", c3, origin=[0, 0, -5])
    ap = str(tmp_path / "unit_ls4.a3d")
    opened[-1] = be.doc_save(a, ap)["document"]["doc"]
    dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(dh)
    front = be.drw_create_views(dh, ap, ["front"], x=120, y=180)["views"][0]["number"]

    def caption():
        des = cast(be._views(be._resolve(dh)[0]).ViewByNumber(front), "IViewDesignation")
        return bool(des.ShowName), bool(des.ShowScale), bool(des.ShowAngle)
    cap0 = caption()
    r = be.drw_add_section(dh, front, line=[0, -30, 0, 30], letter="А", x=280, y=180)
    assert not any("hidden lines" in w for w in r.get("warnings", [])), r
    assert caption() == cap0
    views = be._views(be._resolve(dh)[0])
    assert int(cast(views.ViewByNumber(r["section_view"]["number"]), "IDrawingContainer").Hatches.Count) == 3
    assert not cast(views.ViewByNumber(front), "IAssociationView").HiddenLinesVisible
    # lessons 31 step 28, 12 «Не разрезать» (s200): the pin instance is not cut — 2 hatchings, the plates only
    opened.remove(dh)              # closed before the assembly changes: it would ask «Перестроить чертеж?»
    be._resolve(dh)[0].Close(0)
    a = opened[-1]                                                       # the saved assembly's handle
    r2 = be.asm_edit(a, "no_cut", c3)
    assert r2["cut_in_sections"] is False and r2["before"] is True, r2
    opened[-1] = be.doc_save(a)["document"]["doc"]
    d2 = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(d2)
    f2 = be.drw_create_views(d2, ap, ["front"], x=120, y=180)["views"][0]["number"]
    r3 = be.drw_add_section(d2, f2, line=[0, -30, 0, 30], letter="А", x=280, y=180)
    hv = cast(be._views(be._resolve(d2)[0]).ViewByNumber(r3["section_view"]["number"]), "IDrawingContainer")
    assert int(hv.Hatches.Count) == 2
    # protocol 59 (lesson 25, B52): a cut IN a view hatches the marked pin anyway — the answer names it
    r4 = be.drw_add_local_cut(d2, f2, "local", through=[0, 0, 0], center=[0, 0], radius=8)
    assert any("Не разрезать" in w for w in r4.get("warnings", [])), r4


def test_an_api5_edit_of_an_invisibly_opened_drawing_lands_in_it(be, opened, tmp_path):
    """Perf b7cc761 P2 (s207): an own KOMPAS opens a drawing invisibly; the edits through API5 take the ACTIVE
    document — with another drawing open and visible, a copy (ksCopyObj) lands in the invisible one, not the other."""
    from kompas_mcp.backends.com_base import as_list, cast
    dh = be.doc_create("drawing")["document"]["doc"]
    opened.append(dh)
    be.drw_draw(dh, 0, [{"type": "line", "x1": 60, "y1": 150, "x2": 120, "y2": 150}])
    p = str(tmp_path / "inv_p.cdw")
    dh = be.doc_save(dh, p)["document"]["doc"]
    be._resolve(dh)[0].Close(0)
    opened.remove(opened[-1])
    other = be.doc_create("drawing")["document"]["doc"]
    opened.append(other)
    inv = be.doc_open(p, read_only=False)["document"]["doc"]
    opened.append(inv)

    def lines(h):
        return len(as_list(cast(be._views(be._resolve(h)[0]).ViewByNumber(0), "IDrawingContainer").Objects(1)))
    ln = next(o["ref"] for v in be.drw_read(inv)["views"] for o in v.get("drawn") or [])   # refs change on reopen
    be.drw_view_edit(inv, 0, edit=[{"op": "copy", "refs": [ln], "dx": 0, "dy": 20}])
    assert (lines(inv), lines(other)) == (2, 0)


def test_drw_rebuild_of_a_model_says_it_wants_a_drawing(be, opened):
    """Protocol 59 (A103): drw_rebuild on an assembly answered «assembly has no title block» with a drw_set_stamp
    hint — the rebuild was asked, the answer is about the document kind."""
    h = be.doc_create("assembly")["document"]["doc"]
    opened.append(h)
    with pytest.raises(Exception, match=r"drw_rebuild works on drawings \(\.cdw\); the document is of type assembly"):
        be.drw_rebuild(h)


def test_drawing_on_a_turned_view_lands_where_the_sheet_says(be, opened, tmp_path):
    """Protocol 60 (lesson 8, A53 / A54): drw_draw(view=N) on a view turned 180° mirrored the SHEET mm about the
    view's origin — a text meant above the view lay under it, ok. A circle drawn at the same sheet point on view 0
    and on the turned view gives the same picture."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 40, "h": 20}])["created"][0]
    be.part_extrude(h, sk, depth=10)
    mp = str(tmp_path / "turn_p.m3d")
    opened[-1] = be.doc_save(h, mp)["document"]["doc"]
    dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(dh)
    v = be.drw_create_views(dh, mp, ["front"], x=150, y=150)["views"][0]["number"]
    be.drw_view_edit(dh, v, angle=180)
    from kompas_mcp.backends.com_base import cast
    # checked on a picture (02.12): the circle drawn on the turned view sits on the one drawn on the sheet —
    # KOMPAS's view frame turns with the view, so a sheet point is turned back about the view's origin
    iv = cast(be._views(be._resolve(dh)[0]).ViewByNumber(v), "IView")
    vx, vy, k = float(iv.X), float(iv.Y), float(iv.Scale)
    ref = be.drw_draw(dh, v, [{"type": "circle", "xc": 100, "yc": 250, "r": 6}])["drawn"][0]["ref"]
    c = cast(be._geometry_one(be._views(be._resolve(dh)[0]).ViewByNumber(v), ref, (2,)), "ICircle")
    assert (round(c.Xc, 6), round(c.Yc, 6)) == (round((vx - 100) / k, 6), round((vy - 250) / k, 6))


def test_a_view_by_an_arrow(be, opened, tmp_path):
    """Protocol 54 (lesson 11 step 13, ТУСУР): «Стрелка взгляда» and the view by it — no such kind (s213:
    IViewPointer + ksCreateSheetArrowView). The arrow looks at the block from the right: the view shows its side."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 60, "h": 40}])["created"][0]
    be.part_extrude(h, sk, depth=20)
    mp = str(tmp_path / "arrow_p.m3d")
    opened[-1] = be.doc_save(h, mp)["document"]["doc"]
    dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(dh)
    v = be.drw_create_views(dh, mp, ["front"], x=120, y=180)["views"][0]["number"]
    r = be.drw_add_arrow_view(dh, v, [80, 20, 65, 20], letter="А", x=320, y=180)
    av = r["arrow_view"]
    assert av["objects"] > 0 and "А" in av["name"] and av["kind"] == "вид по стрелке", r
    views = {x["number"]: x for x in be.inspect_model(dh, [])["views"]}
    assert av["number"] in views, views
    with pytest.raises(Exception, match="two different points"):
        be.drw_add_arrow_view(dh, v, [1, 1, 1, 1])
    # pass 64 (group A, A06 / A59): deleting the view left its arrow with the letter on the base view
    from kompas_mcp.backends.com_base import cast
    d, _ = be._drawing(dh)

    def arrows():
        return int(cast(cast(be._views(d).ViewByNumber(v), "ISymbols2DContainer").ViewPointers, "IViewPointers").Count)
    assert arrows() == 1
    r = be.drw_view_edit(dh, av["number"], delete_view=True)
    assert any(x.get("kind") == "view_arrow" for x in r["deleted"]), r
    assert arrows() == 0


@pytest.mark.parametrize("alone", [False, True])
def test_views_made_with_hidden_lines_draw_them(be, opened, tmp_path, alone):
    """s214 (protocol 54, lesson 11 step 14, ТУСУР «невидимые линии»): HiddenLinesVisible written on a made view reads
    back True and KOMPAS draws nothing (4 objects); a view MADE with hiddenLinesShow draws them (10). A blind hole from
    the top shows as hidden lines on the left view."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": -30, "y": -20, "w": 60, "h": 40}])["created"][0]
    be.part_extrude(h, sk, depth=20)
    top = be.select(h, {"kind": "face", "surface_type": "plane", "extreme": "max_z", "expect_count": 1}
                    )["candidates"][0]["topo"]
    be.part_hole(h, top, at=[0, 0, 20], diameter=10, depth=12)
    mp = str(tmp_path / "hid.m3d")
    opened[-1] = be.doc_save(h, mp)["document"]["doc"]

    def left_objects(hidden):
        dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
        opened.append(dh)
        vs = be.drw_create_views(dh, mp, ["left"] if alone else ["front", "left"], x=150, y=180, alone=alone,
                                 hidden_lines=hidden)["views"]
        return next(v for v in be.inspect_model(dh, [])["views"] if v["number"] == vs[-1]["number"])["objects"]
    assert left_objects(True) > left_objects(False)


def test_the_centre_marks_kompas_puts_on_holes_are_listed_and_deleted(be, opened, tmp_path):
    """s215 (protocol 54, lesson 11 step 5.10, ТУСУР «удалить маркеры центра на отверстиях»): the automatic marks of
    a view (type 42, two holes = two marks) were not in drw_read, so nothing named the one to delete. Now they are
    listed with a ref; drw_view_edit(delete=[ref]) removes it and it does not come back after a rebuild."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": -30, "y": -20, "w": 60, "h": 40}])["created"][0]
    be.part_extrude(h, sk, depth=20)
    for x in (-15, 15):
        top = be.select(h, {"kind": "face", "surface_type": "plane", "extreme": "max_z", "expect_count": 1}
                        )["candidates"][0]["topo"]
        be.part_hole(h, top, at=[x, 0, 20], diameter=8, depth=12)
    mp = str(tmp_path / "cm.m3d")
    opened[-1] = be.doc_save(h, mp)["document"]["doc"]
    dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(dh)
    vs = be.drw_create_views(dh, mp, ["front"], x=150, y=180)["views"]
    number = vs[0]["number"]

    def marks():
        return next(v for v in be.drw_read(dh)["views"] if v["number"] == number).get("centre_marks") or []
    first = marks()
    assert len(first) == 2, first
    assert {m["ref"] for m in first} and all("x" in m and "y" in m for m in first)
    be.drw_view_edit(dh, number, delete=[first[0]["ref"]])
    left = marks()
    assert [m["ref"] for m in left] == [first[1]["ref"]], left
    dh = opened[-1] = be.doc_save(dh, str(tmp_path / "cm.cdw"))["document"]["doc"]
    be.drw_rebuild(dh)
    assert len(marks()) == 1


def test_the_lines_of_a_view_in_a_frame_go_to_a_hidden_layer(be, opened, tmp_path):
    """s216 (protocol 54, lesson 19 ЛР 3 step 8, «Пружины»): after a local section the lines behind the cutting plane
    go to a hidden layer. The lines of a view of a model have refs (10 after the cut) but drw_read lists none, so
    «refs» could not be named: layer takes a frame `box` (sheet mm) and picks the whole objects inside it."""
    from kompas_mcp.backends.com_base import as_list, cast
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    be.batch(h, [{"op": "sketch", "plane": "XY", "name": "Профиль", "entities": [
        {"type": "polyline", "points": [[0, 10], [60, 10], [60, 20], [0, 20], [0, 10]]}]},
        {"op": "revolve", "sketch": "$0", "axis": "X", "angle": 360, "name": "Втулка"}])
    cyl = be.select(h, {"kind": "face", "surface_type": "cylinder", "radius_mm": 20, "expect_count": 1}
                    )["candidates"][0]["topo"]
    be.part_hole(h, cyl, at=[15, 20, 0], diameter=6, through=True)
    path = str(tmp_path / "lay.m3d")
    opened[-1] = be.doc_save(h, path)["document"]["doc"]
    dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(dh)
    front = be.drw_create_views(dh, path, ["front", "top"], scale=2.0, x=110, y=210)["views"][0]["number"]
    be.drw_add_local_cut(dh, front, "local", through=[15, 0, 0], center=[15, 15], radius=9)
    d, _ = be._drawing(dh)

    def on_layer():
        v = be._views(d).ViewByNumber(front)
        return sum(1 for o in as_list(cast(v, "IDrawingContainer").Objects(1))
                   if cast(o, "IDrawingObject").LayerNumber != 0)
    assert on_layer() == 0
    # a frame round ONE line (its own box, a little wider): that line goes, the others stay
    cast(d, "IKompasDocument").Active = True
    k5 = be._k5()
    doc2d = k5.ActiveDocument2D()
    first = as_list(cast(be._views(d).ViewByNumber(front), "IDrawingContainer").Objects(1))[0]
    rp = k5.GetParamStruct(15)
    assert doc2d.ksGetObjGabaritRect(int(cast(first, "IDrawingObject").Reference), rp)
    b, t = rp.GetpBot(), rp.GetpTop()
    r = be.drw_view_edit(dh, front, edit=[{"op": "layer", "name": "Скрытые", "box": [b.x - 0.01, b.y - 0.01,
                                                                                  t.x + 0.01, t.y + 0.01],
                                           "kinds": ["line"], "visible": False}])
    moved = len(r["done"][0]["refs"])
    assert 1 <= moved < 10 and on_layer() == moved, (r, on_layer())
    r = be.drw_view_edit(dh, front, edit=[{"op": "layer", "name": "Прочие", "box": [0, 0, 420, 297],
                                           "kinds": ["line"]}])
    assert len(r["done"][0]["refs"]) >= 10 - moved
    # s232 (advisor check): the lines of the hidden layer leave the picture, and the assignment survives drw_rebuild,
    # which regenerates the associative view's lines
    be.drw_view_edit(dh, front, edit=[{"op": "layer", "name": "Скрытые", "visible": False}])
    shot = be.view_capture(dh, size=700)["png_base64"]
    total = on_layer()
    dh = opened[-1] = be.doc_save(dh, str(tmp_path / "lay.cdw"))["document"]["doc"]
    be.drw_rebuild(dh, save=True)
    d, _ = be._drawing(dh)
    assert on_layer() == total >= 10
    assert be.view_capture(dh, size=700)["png_base64"] == shot
    for bad, msg in (({"box": [0, 0, 1, 1]}, "lies wholly inside"), ({"box": [0, 0, 1]}, "box ="),
                     ({"box": [0, 0, 9, 9], "kinds": ["wall"]}, "kinds"), ({"kinds": ["line"]}, "goes with box")):
        with pytest.raises(Exception) as e:
            be.drw_view_edit(dh, front, edit=[{"op": "layer", "name": "X", **bad}])
        assert msg in str(e.value), (bad, str(e.value))


def test_the_heading_of_a_section_view_is_hidden_and_stays_hidden(be, opened, tmp_path):
    """s217 (protocol 54, lesson 11 «отключить обозначение разреза»): deleting the text of «А-А» brought it back at
    the next move. caption=false turns the view's heading off and it stays off after a move and a rebuild."""
    from kompas_mcp.backends.com_base import cast
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": -30, "y": -20, "w": 60, "h": 40}])["created"][0]
    be.part_extrude(h, sk, depth=20)
    mp = str(tmp_path / "cap.m3d")
    opened[-1] = be.doc_save(h, mp)["document"]["doc"]
    dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(dh)
    front = be.drw_create_views(dh, mp, ["front", "top"], x=150, y=180)["views"][0]["number"]
    sn = be.drw_add_section(dh, front, [-40, 0, 40, 0], letter="А", kind="section", x=150, y=60
                            )["section_view"]["number"]
    r = be.drw_view_edit(dh, sn, caption=False)
    assert r["before"]["name"] is True and r["after"] == {"name": False, "scale": False}, r
    be.drw_view_edit(dh, sn, x=160)
    dh = opened[-1] = be.doc_save(dh, str(tmp_path / "cap.cdw"))["document"]["doc"]
    be.drw_rebuild(dh)
    d, _ = be._drawing(dh)
    assert not cast(cast(be._views(d).ViewByNumber(sn), "IViewDesignation"), "IViewDesignation").ShowName
    assert be.drw_view_edit(dh, sn, caption=True)["after"]["name"] is True
    with pytest.raises(Exception, match="alone"):
        be.drw_view_edit(dh, sn, caption=False, x=170)
    with pytest.raises(Exception, match="no heading"):
        be.drw_view_edit(dh, 0, caption=False)


def test_an_axis_line_of_a_view_is_listed_and_lengthened(be, opened, tmp_path):
    """s239 (r3 cause 8; lessons 10 Ч2.7, КГ-1 «удлинить осевую»): the automatic axis line of a view (type 48) was not
    listed and its length could not be changed. drw_read lists axis_lines with refs and ends; edit=[{ref, extend:
    [start, end]}] (sheet mm) lengthens it, and it stays so after drw_rebuild."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    be.batch(h, [{"op": "sketch", "plane": "XY", "name": "Профиль", "entities": [
        {"type": "polyline", "points": [[0, 10], [60, 10], [60, 20], [0, 20], [0, 10]]}]},
        {"op": "revolve", "sketch": "$0", "axis": "X", "angle": 360, "name": "Втулка"}])
    mp = str(tmp_path / "ax.m3d")
    opened[-1] = be.doc_save(h, mp)["document"]["doc"]
    dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(dh)
    front = be.drw_create_views(dh, mp, ["front"], scale=2.0, x=150, y=150)["views"][0]["number"]

    def axis():
        row = next(v for v in be.drw_read(dh)["views"] if v["number"] == front)
        return row["axis_lines"][0]
    a0 = axis()
    length0 = abs(a0["x2"] - a0["x1"]) + abs(a0["y2"] - a0["y1"])
    r = be.drw_view_edit(dh, front, edit=[{"ref": a0["ref"], "extend": [0, 10]}])
    assert r["edited"][0]["kind"] == "axis" and r["edited"][0]["length_mm"] == pytest.approx(length0 * 2 + 10, abs=0.01)
    a1 = axis()
    assert abs(a1["x2"] - a1["x1"]) + abs(a1["y2"] - a1["y1"]) == pytest.approx(length0 + 5, abs=0.01), (a0, a1)
    dh = opened[-1] = be.doc_save(dh, str(tmp_path / "ax.cdw"))["document"]["doc"]
    be.drw_rebuild(dh, save=True)
    a2 = axis()
    assert abs(a2["x2"] - a2["x1"]) + abs(a2["y2"] - a2["y1"]) == pytest.approx(length0 + 5, abs=0.01), a2
    for bad, msg in (({"extend": [1]}, "extend ="), ({"extend": [-1000, 0]}, "no length"), ({"move": [1, 1]}, "takes")):
        with pytest.raises(Exception, match=msg):
            be.drw_view_edit(dh, front, edit=[{"ref": a2["ref"], **bad}])


def test_the_sign_of_a_turned_view_is_hidden(be, opened, tmp_path):
    """s244 (r3 cause 10; lesson 8 step 36 «Выключить Повернуто»): a view turned by 180° carries «⟲180°»; rotated_sign=
    false hides the arrow and the angle, true brings them back."""
    from kompas_mcp.backends.com_base import cast
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 30, "h": 10}])["created"][0]
    be.part_extrude(h, sk, depth=5)
    mp = str(tmp_path / "turn.m3d")
    opened[-1] = be.doc_save(h, mp)["document"]["doc"]
    dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(dh)
    n = be.drw_create_views(dh, mp, ["top"], x=150, y=150, alone=True)["views"][0]["number"]
    be.drw_view_edit(dh, n, angle=180)
    r = be.drw_view_edit(dh, n, rotated_sign=False)
    assert r["before"] == {"arrow": True, "angle": True} and r["after"] == {"arrow": False, "angle": False}, r
    d, _ = be._drawing(dh)
    des = cast(be._views(d).ViewByNumber(n), "IViewDesignation")
    assert not (des.ShowTurn or des.ShowAngle)
    assert be.drw_view_edit(dh, n, rotated_sign=True)["after"] == {"arrow": True, "angle": True}
    with pytest.raises(Exception, match="alone"):
        be.drw_view_edit(dh, n, rotated_sign=False, caption=False)


def test_a_view_of_a_model_is_destroyed_into_plain_geometry(be, opened, tmp_path):
    """s249 (pass 64 group A; lesson 11 «Разрушить» Втулка / Гайка): drw_view_edit(destroy=true) turns the associative
    view into a plain one: its lines stay, it no longer has a model."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 30, "h": 20}])["created"][0]
    be.part_extrude(h, sk, depth=5)
    mp = str(tmp_path / "destroy.m3d")
    opened[-1] = be.doc_save(h, mp)["document"]["doc"]
    dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(dh)
    n = be.drw_create_views(dh, mp, ["front"], x=150, y=150)["views"][0]["number"]
    r = be.drw_view_edit(dh, n, destroy=True)
    assert r["destroyed"] is True and r["after"]["objects"] >= r["before"]["objects"], r
    row = next(v for v in be.drw_read(dh)["views"] if v["number"] == n)
    assert not row.get("model") and row["objects"] >= 4, row
    with pytest.raises(Exception, match="already a plain view"):
        be.drw_view_edit(dh, n, destroy=True)
    with pytest.raises(Exception, match="not a view of a model"):
        be.drw_view_edit(dh, 0, destroy=True)


def test_a_destroyed_view_is_not_a_view_of_a_model(be, opened, tmp_path):
    """perf be908e5 / 16093a8: a destroyed view keeps the path of its model as a stale label (s249), and the tools
    that ask «is this a view of a model?» each asked in their own way: a dimension by model points answered «could
    not project», positions looked for model objects, the drawing was still listed as a drawing of the model and its
    title block as filled from the model, the rebuild named the model as a source. One helper answers no. A drawing
    of hand-drawn views is rebuilt as before (it has no model either, and its positions are renumbered so)."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 30, "h": 20}])["created"][0]
    be.part_extrude(h, sk, depth=5)
    mp = str(tmp_path / "destroyed_view.m3d")
    opened[-1] = be.doc_save(h, mp)["document"]["doc"]
    dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(dh)
    n = be.drw_create_views(dh, mp, ["front"], x=150, y=150)["views"][0]["number"]
    be.drw_add_dimension(dh, n, [{"kind": "linear", "p1": [0, 0, 5], "p2": [30, 0, 5]}])
    d = be._resolve(dh)[0]
    assert [x["doc"] for x in be._drawings_of(mp)] == [dh] and be._associative(d)
    be.drw_view_edit(dh, n, destroy=True)
    assert be._drawings_of(mp) == [] and not be._associative(d) and be._model_views(d) == []
    with pytest.raises(Exception, match="not an associative view"):
        be.drw_add_dimension(dh, n, [{"kind": "linear", "p1": [0, 0, 5], "p2": [0, 20, 5]}])
    with pytest.raises(Exception, match="no specification of its own"):      # by sheet points, as on a hand-drawn view
        be.drw_add_positions(dh, n, [{"position": "1", "point": [150, 150]}])
    opened[-1] = dh = be.doc_save(dh, str(tmp_path / "destroyed_view.cdw"))["document"]["doc"]
    r = be.drw_rebuild(dh)
    opened[-1] = r["document"]["doc"]
    assert r["models"] == [], r                                           # was: the model the view once showed
    hd = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(hd)
    bv = be.drw_blank_view(hd, x=150, y=150)["view"]
    be.drw_draw(hd, bv, [{"type": "circle", "xc": 150, "yc": 150, "r": 20}])
    opened[-1] = hd = be.doc_save(hd, str(tmp_path / "hand_drawn.cdw"))["document"]["doc"]
    r = be.drw_rebuild(hd)
    opened[-1] = r["document"]["doc"]
    assert r["models"] == [] and [v["number"] for v in be.drw_read(r["document"]["doc"])["views"]
                                  if not v.get("system")] == [bv], r


def test_the_arrowhead_of_a_view_by_an_arrow_is_at_the_tip(be, opened, tmp_path):
    """s250 (pass 65 group A, F8): line = [tail, tip] drew the arrowhead at the TAIL — the arrow looked the wrong way
    and the view built was the other side's. The head is at the tip now: x = 90 -> 70 looks left."""
    from kompas_mcp.backends.com_base import cast
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 60, "h": 40}])["created"][0]
    be.part_extrude(h, sk, depth=20)
    mp = str(tmp_path / "arrow_dir.m3d")
    opened[-1] = be.doc_save(h, mp)["document"]["doc"]
    dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(dh)
    v = be.drw_create_views(dh, mp, ["front"], x=150, y=180)["views"][0]["number"]
    be.drw_add_arrow_view(dh, v, [90, 20, 70, 20], letter="А", x=320, y=180)
    d, _ = be._drawing(dh)
    pointers = cast(cast(be._views(d).ViewByNumber(v), "ISymbols2DContainer").ViewPointers, "IViewPointers")
    ptr = cast(pointers.ViewPointer(0), "IViewPointer")
    assert ptr.X1 == 70.0 and ptr.X2 > ptr.X1, (ptr.X1, ptr.X2)     # X1 = the tip: where KOMPAS draws the head


def test_a_plain_view_has_no_heading_to_show_or_name_to_draw(be, opened):
    """Pass 65 group B (B15 / B90): caption=true and name on a view with no model answered ok, and nothing was on the
    sheet. caption=true is refused with the way (a text), a name carries a word."""
    dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(dh)
    v = be.drw_blank_view(dh, x=100, y=150, scale=1.0)["view"]
    with pytest.raises(Exception, match="no heading object"):
        be.drw_view_edit(dh, v, caption=True)
    r = be.drw_view_edit(dh, v, name="Вид А")
    assert any("no heading is drawn" in w for w in r.get("warnings", [])), r



def test_a_standard_view_has_no_heading_letter_to_show(be, opened, tmp_path):
    """Pass 66 C-9 (s266): caption=true on the standard view «Сзади» answered «after name: true» and the sheet showed
    no heading — a standard projection has no letter. Refused with the way (a text above the view)."""
    _, path = _plate(be, opened, tmp_path)
    dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(dh)
    vs = be.drw_create_views(dh, path, ["front", "rear"], scale=1.0)["views"]
    with pytest.raises(Exception, match="standard projection"):
        be.drw_view_edit(dh, int(vs[-1]["number"]), caption=True)

def test_a_section_view_can_be_made_with_its_hidden_lines(be, opened, tmp_path):
    """Lesson 11 «невидимые линии на разрезе»: hidden lines appear only of a view MADE with them (s214). The section
    is created through API5, so drw_add_section now passes the flag into its own view param: the same section with
    hidden_lines=True has more objects than without."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 60, "h": 40}])["created"][0]
    be.part_extrude(h, sk, depth=20)
    pocket = be.sketch_create(h, "XY", [{"type": "rect", "x": 20, "y": 15, "w": 20, "h": 10}])["created"][0]
    be.part_extrude(h, pocket, depth=10, op="cut", direction="reverse")
    path = str(tmp_path / "cavity.m3d")
    opened[-1] = be.doc_save(h, path)["document"]["doc"]

    def section(hidden):
        dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
        opened.append(dh)
        front = be.drw_create_views(dh, path, ["front"], scale=1.0, x=110, y=180)["views"][0]["number"]
        r = be.drw_add_section(dh, front, [0, 0, 0, 25], "А", "section", hidden_lines=hidden)
        return r["section_view"]["objects"], r["section_view"].get("hidden_lines")
    plain, flag0 = section(False)
    hidden, flag1 = section(True)
    assert flag0 is False and flag1 is True, (flag0, flag1)
    assert hidden > plain, (plain, hidden)

def test_a_local_cut_takes_its_outline_in_model_points(be, opened, tmp_path):
    """F76-2 (pass 76): the view's own axes are not obvious — a contour given as the lesson's (x, z) hatched the plate
    («y≈55−z»). contour_model takes MODEL points and projects them through the view's own projection, so the outline
    lands where the caller means."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    be.batch(h, [{"op": "sketch", "plane": "XY", "name": "Профиль", "entities": [
        {"type": "polyline", "points": [[0, 10], [60, 10], [60, 20], [0, 20], [0, 10]]}]},
        {"op": "revolve", "sketch": "$0", "axis": "X", "angle": 360, "name": "Втулка"}])
    path = str(tmp_path / "contour_model.m3d")
    opened[-1] = be.doc_save(h, path)["document"]["doc"]
    dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(dh)
    front = be.drw_create_views(dh, path, ["front", "top"], scale=2.0, x=110, y=210)["views"][0]["number"]
    # a small window in the wall of the bushing, given in MODEL coordinates around the axis point x=30
    outline = [[22.0, -18.0, -5.0], [38.0, -18.0, -5.0], [38.0, -18.0, 5.0], [22.0, -18.0, 5.0]]
    r = be.drw_add_local_cut(dh, front, "local", through=[30, 0, 0], contour_model=outline)
    assert r["cut"]["contour_model"]["contour"] == "model -> view", r
    assert r["cut"]["contour_model"]["points"] == 4, r
    assert r["cut"]["cuts_in_view"] == 1, r

def test_a_leader_on_a_section_view_is_not_called_a_wrong_part(be, opened, tmp_path):
    """Spike s356: IAssociationView.FindFace on a SECTION view answers the part the projection direction hits in the
    3D model (the housing), not the cut face - a leader there was reported POSITION_WRONG_PART falsely. The
    part-under-arrow check is skipped on section views; the leader itself is placed with an explicit point."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 80, "h": 60}])["created"][0]
    be.part_extrude(h, sk, depth=40)
    be.part_set_properties(h, marking="АБВ.930", name="Корпус")
    h = be.doc_save(h, str(tmp_path / "b.m3d"))["document"]["doc"]
    opened[-1] = h
    pin = be.doc_create("part")["document"]["doc"]
    opened.append(pin)
    sk = be.sketch_create(pin, "XY", [{"type": "circle", "xc": 0, "yc": 0, "r": 4}])["created"][0]
    be.part_extrude(pin, sk, depth=60)
    be.part_set_properties(pin, marking="АБВ.931", name="Штифт")
    pin = be.doc_save(pin, str(tmp_path / "p.m3d"))["document"]["doc"]
    opened[-1] = pin
    asm = be.doc_create("assembly")["document"]["doc"]
    opened.append(asm)
    be.asm_add_component(asm, str(tmp_path / "b.m3d"), fixed=True)
    po = be.asm_add_component(asm, str(tmp_path / "p.m3d"))["created"][0]
    be.asm_edit(asm, "move", po, origin=[40, 30, 0])
    be.part_set_properties(asm, marking="АБВ.932", name="Узел")
    apath = str(tmp_path / "u.a3d")
    opened[-1] = asm = be.doc_save(asm, apath)["document"]["doc"]
    spw = be.spec_create(asm, path=str(tmp_path / "u.spw"))
    opened.append(spw["document"]["doc"])
    dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(dh)
    front = be.drw_create_views(dh, apath, ["front"], scale=1.0, x=120, y=200)["views"][0]["number"]
    sec = be.drw_add_section(dh, front, [40, -10, 40, 70], "А", "section")["section_view"]["number"]
    rows = [r for r in spw["rows"] if r.get("position")]
    pin_row = next(r for r in rows if "Штифт" in (r.get("name") or ""))
    be.drw_add_positions(dh, sec, [{"position": pin_row["position"], "point": [40, 30, 20]}])
    codes = [f["code"] for f in be.doc_review(dh)["findings"]]
    assert "POSITION_WRONG_PART" not in codes, codes

def test_a_section_along_a_bent_line_is_built(be, opened, tmp_path):
    """Plan 08 wave 3.1 (spike s365): a cutting line whose segments turn through a non-right angle makes a «ломаный»
    section — KOMPAS builds it from the same ICutLine polyline as a stepped one (no separate switch): the view comes
    back as a section with its hatching."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 100, "h": 80}])["created"][0]
    be.part_extrude(h, sk, depth=20)
    part = str(tmp_path / "bent.m3d")
    opened[-1] = be.doc_save(h, part)["document"]["doc"]
    drw = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(drw)
    front = be.drw_create_views(drw, part, ["front"], scale=1.0, x=150, y=200)["views"][0]["number"]
    r = be.drw_add_section(drw, front, [10, 20, 50, 20, 90, 60], "А", "section")
    sec = r["section_view"]["number"]
    rep = be.drw_read(drw)
    row = next(v for v in rep["views"] if v["number"] == sec)
    assert row.get("section") is True and row.get("kind") in ("разрез", "cut", "section"), row
    assert row.get("hatches"), row          # the cut material is hatched: the section really is drawn
    assert not [f for f in be.doc_review(drw)["findings"] if f["severity"] == "error"
                and f["code"] not in ("STAMP_MATERIAL_DEFAULT", "STAMP_EMPTY", "NOT_IN_MODEL")]
