"""Live, plan 09 (split from test_p09_frequent_drawing, 02.12.2026): dimensions of a drawing - by model objects, the
model's own dimensions, angular ones, texts and fits, numbers lying on each other, dimensions of hand-drawn geometry
and driving ones. Our own temporary documents only."""
# ruff: noqa: F811  (the fixtures imported from p09_common are the tests' parameters)

import os

import pytest
from p09_common import _plate, _views, be, opened  # noqa: F401  (fixtures)

pytestmark = [pytest.mark.kompas,
              pytest.mark.skipif(os.environ.get("KOMPAS_INTEGRATION") != "1", reason="KOMPAS_INTEGRATION!=1")]


def test_dimensions_by_model_objects(be, opened, tmp_path):
    """П.16 / gaps Е2, Е3, Е26 (6 lessons): every dimension was given by points the AI worked out by hand. Now
    «⌀ of this cylinder» (a circle where it is one, ⌀ across it on the side view) and «between these faces» — the
    server finds the points, the line goes `offset` beyond the view outline; all associative."""
    from kompas_mcp.backends.com_base import cast
    h, _ = _plate(be, opened, tmp_path, "p16")

    def top():
        return be.select(h, {"kind": "face", "surface_type": "plane", "extreme": "max_z", "expect_count": 1}
                         )["candidates"][0]["topo"]
    s = be.sketch_create(h, top(), [{"type": "circle", "xc": -15, "yc": 0, "r": 15}])
    be.part_extrude(h, s["created"][0], depth=15, name="Бобышка")
    be.part_hole(h, be.select(h, {"kind": "face", "surface_type": "plane", "at": [25, 0, 20], "expect_count": 1}
                              )["candidates"][0]["topo"], at=[25, 0], diameter=8, through=True)
    path = str(tmp_path / "p16b.m3d")
    h = be.doc_save(h, path)["document"]["doc"]
    opened[0] = h
    dh = be.doc_create("drawing")["document"]["doc"]
    opened.append(dh)
    vs = be.drw_create_views(dh, path, ["front", "left"], scale=1.0, x=80, y=200)["views"]
    front, left = vs[0]["number"], vs[1]["number"]

    def topo(q):
        return be.select(h, {"expect_count": 1, **q})["candidates"][0]["topo"]
    boss = topo({"kind": "face", "surface_type": "cylinder", "radius_mm": 15})
    hole = topo({"kind": "face", "surface_type": "cylinder", "radius_mm": 4})
    xmin, xmax = topo({"kind": "face", "extreme": "min_x"}), topo({"kind": "face", "extreme": "max_x"})
    ymax = topo({"kind": "face", "surface_type": "plane", "extreme": "max_y"})
    ymin = topo({"kind": "face", "surface_type": "plane", "extreme": "min_y"})
    r = be.drw_add_dimension(dh, front, [{"of": hole, "kind": "diameter"}, {"of": boss, "kind": "radius"},
                                         {"between": [xmin, xmax]}, {"between": [ymin, ymax]}])
    got = [(x["kind"], x["value"], x["associative"]) for x in r["dimensions"]]
    assert got == [("diameter", 8.0, True), ("radius", 15.0, True), ("linear", 80.0, True), ("linear", 40.0, True)
                   ], r
    assert all(x.get("from_model") for x in r["dimensions"]), r
    d, _ = be._drawing(dh)
    ld = cast(be._views(d).ViewByNumber(front), "ISymbols2DContainer").LineDimensions
    lin = {round(cast(x, "IDimensionText").NominalValue): x for x in (ld.LineDimension(j) for j in range(ld.Count))}
    assert abs(lin[80].Y3 - 30) < 0.5 and abs(lin[40].X3 - 50) < 0.5, (lin[80].Y3, lin[40].X3)   # 10 beyond
    r = be.drw_add_dimension(dh, left, [{"of": boss, "kind": "diameter"}])
    x = r["dimensions"][0]
    assert (x["kind"], x["value"], x["associative"], x["orientation"]) == ("linear", 30.0, True, "vertical"), r
    # an edge, two parallel rows 8 mm apart (the shorter nearer), vertices with the offset from the points
    zmin = topo({"kind": "face", "extreme": "min_z"})
    edge = topo({"kind": "edge", "direction": [1, 0, 0], "at": [0, 20, 20]})
    boss_top = topo({"kind": "face", "extreme": "max_z"})
    r = be.drw_add_dimension(dh, left, [{"between": [zmin, boss_top]}, {"between": [zmin, edge]}])
    assert [(x["value"], x["associative"]) for x in r["dimensions"]] == [(35.0, True), (20.0, True)], r
    ld = cast(be._views(d).ViewByNumber(left), "ISymbols2DContainer").LineDimensions
    ys = {round(cast(x, "IDimensionText").NominalValue): x.Y3 for x in (ld.LineDimension(j) for j in range(ld.Count))}
    assert abs(ys[20] - 30) < 0.5 and abs(ys[35] - 38) < 0.5, ys
    v1 = topo({"kind": "vertex", "at": [-40, -20, 20]})
    v2 = topo({"kind": "vertex", "at": [40, -20, 20]})
    r = be.drw_add_dimension(dh, front, [{"between": [v1, v2], "offset_from": "points", "offset": -10}])
    assert (r["dimensions"][0]["value"], r["dimensions"][0]["associative"]) == (80.0, True), r
    ld = cast(be._views(d).ViewByNumber(front), "ISymbols2DContainer").LineDimensions
    assert any(abs(ld.LineDimension(j).Y3 + 30) < 0.5 for j in range(ld.Count))
    with pytest.raises(Exception) as e:                     # the top and bottom faces are face-on in the front view
        be.drw_add_dimension(dh, front, [{"between": [topo({"kind": "face", "extreme": "min_z"}), top()]}])
    assert "edge-on" in str(e.value)
    with pytest.raises(Exception) as e:
        be.drw_add_dimension(dh, left, [{"of": boss, "kind": "radius"}])
    assert "edge-on" in str(e.value)
    with pytest.raises(Exception) as e:                     # П.16 / Е2: holes seen from the side
        be.drw_add_dimension(dh, left, [{"centres": [hole, hole, hole]}])
    assert "not seen as a circle" in str(e.value)


def test_dimension_and_cut_line_are_changed_in_place(be, opened, tmp_path):
    """П.13 / gap Е1 (8 lessons): a misplaced dimension or a wrong letter meant delete and make again. Now
    drw_view_edit(edit=[…]) moves a linear dimension's line, turns a ⌀, sets a tolerance, moves a cutting line and
    changes its letter and look (the section view's name follows) — one call, one Ctrl+Z."""
    from kompas_mcp.backends.com_base import cast
    h, _ = _plate(be, opened, tmp_path, "p13e")
    be.part_hole(h, be.select(h, {"kind": "face", "surface_type": "plane", "extreme": "max_z", "expect_count": 1}
                              )["candidates"][0]["topo"], at=[25, 0], diameter=8, through=True)
    path = str(tmp_path / "p13e2.m3d")
    opened[0] = be.doc_save(h, path)["document"]["doc"]
    dh = be.doc_create("drawing")["document"]["doc"]
    opened.append(dh)
    vs = be.drw_create_views(dh, path, ["front", "top"], scale=1.0, x=80, y=200)["views"]
    top = vs[0]["number"]                       # the front view: the hole is a circle there
    be.drw_add_dimension(dh, top, [{"kind": "linear", "p1": [-40, -20, 20], "p2": [40, -20, 20], "offset": -10},
                                   {"kind": "diameter", "center": [25, 0, 20], "radius": 4}])
    be.drw_add_section(dh, top, [25, -30, 25, 30], letter="А", kind="section", x=250, y=200)
    v = _views(be, dh)[top]
    lin = next(x for x in v["dimensions"] if x["kind"] == "linear")
    dia = next(x for x in v["dimensions"] if x["kind"] == "diameter")
    cut = v["cut_lines"][0]
    d, _ = be._drawing(dh)

    def obj(ref):
        return be._view_objects(be._views(d).ViewByNumber(top))[ref][1]
    y3 = cast(obj(lin["ref"]), "ILineDimension").Y3
    pts = list(cast(obj(cut["ref"]), "ICutLine").Points)
    r = be.drw_view_edit(dh, top, edit=[{"ref": lin["ref"], "move": [0, -5], "tolerance": "h14"},
                                        {"ref": dia["ref"], "angle": 45},
                                        {"ref": cut["ref"], "move": [-5, 0], "letter": "Б", "look": "left"}])
    assert [x["kind"] for x in r["edited"]] == ["dimension", "dimension", "cut_line"], r
    assert r["edited"][0].get("tolerance") == "h14" and r["edited"][0].get("lower_mm", 0) < 0, r
    names = [v["name"] for v in be.drw_read(dh)["views"]]
    assert any("Б-Б" in n for n in names) and not any("А-А" in n for n in names), (names, r)
    assert abs(cast(obj(lin["ref"]), "ILineDimension").Y3 - (y3 - 5)) < 1e-6
    assert abs(cast(obj(dia["ref"]), "IDiametralDimension").Angle - 45) < 1e-6
    cl = cast(obj(cut["ref"]), "ICutLine")
    assert [round(a - b, 6) for a, b in zip(cl.Points, pts, strict=True)] == [-5, 0, -5, 0] and \
        bool(cl.ArrowPos) is False and cl.Text.Str == "Б"
    for bad, code in (([{"ref": dia["ref"], "move": [1, 1]}], "VALIDATION"), ([{"ref": 999999, "move": [1, 1]}],
                                                                             "NOT_FOUND"),
                      ([{"ref": cut["ref"], "look": "up"}], "VALIDATION")):
        with pytest.raises(Exception) as e:
            be.drw_view_edit(dh, top, edit=bad)
        assert code in str(e.value)


def test_model_dimensions_go_to_the_drawing_and_follow_the_model(be, opened, tmp_path):
    """Plan 09 п. 1.1, 1.2 (lesson 03 «Вал», research 06 № 12): the AI put every dimension by points worked out by hand.
    from_model puts the model's own sketch and operation dimensions (s66: CreateGenerativeDimensions on a copy of
    the file): each once on the sheet, the radius of a shaft step as its ⌀, bound to the view, and they follow a
    change of the model. The model itself is not touched."""
    from kompas_mcp.backends.com import cast
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "polyline", "id": "p", "closed": True, "points": [
        [0, 0], [100, 0], [100, 20], [40, 20], [40, 15], [0, 15]]}], parametric=True, dimensions=[
        {"type": "length", "of": "p.0", "var": "L"}, {"type": "length", "of": "p.4", "var": "L1"},
        {"type": "vertical", "a": "p.1:start", "b": "p.1:end", "var": "R2"},
        {"type": "vertical", "a": "p.5:start", "b": "p.5:end", "var": "R1"}])["created"][0]
    be.part_revolve(h, sk, axis="X")
    mp = str(tmp_path / "shaft.m3d")
    opened[-1] = h = be.doc_save(h, mp)["document"]["doc"]
    part = be._top_part(be._resolve(h)[0])[1]
    stamp = cast(part, "IFeature7").UpdateStamp
    dh = be.doc_create("drawing")["document"]["doc"]
    opened.append(dh)
    front, left = be.drw_create_views(dh, mp, ["front", "left"], scale=1, x=40, y=200)["views"]
    r = be.drw_add_dimension(dh, front["number"], from_model=True, variables=["L", "R2", "R1"])
    assert r["from_model"] == {"placed": 3, "skipped": []}
    lost = [f for f in be.doc_review(dh)["findings"] if f["code"] == "MODEL_SIZE_NOT_SHOWN"]   # п. 1.2
    assert [(f["severity"], f["variables"]) for f in lost] == [("info", ["L1"])], lost
    r = be.drw_add_dimension(dh, front["number"], from_model=True)
    assert r["from_model"]["placed"] == 1 and len(r["from_model"]["skipped"]) == 3
    got = sorted((d["value"], d["orientation"], d["associative"]) for v in be.drw_read(dh, geometry=True)["views"]
                 for d in v.get("dimensions") or [])
    assert got == [(30, "vertical", True), (40, "horizontal", True), (40, "vertical", True),
                   (100, "horizontal", True)], r
    r2 = be.drw_add_dimension(dh, left["number"], from_model=True)          # each size once on the sheet
    assert not r2["dimensions"] and {s["why"] for s in r2["from_model"]["skipped"]} == {"already dimensioned on view 1"}
    assert cast(part, "IFeature7").UpdateStamp == stamp and not be._resolve(h)[0].Changed   # the model untouched
    assert not [f for f in be.doc_review(dh)["findings"] if f["code"].startswith("DIM") or "SIZE" in f["code"]]
    # п. 1.5 (s68, s69): ⌀30k6 without a roughness sign on its step is named; the sign on the generatrix settles it
    ref30 = next(d["ref"] for v in be.drw_read(dh)["views"] for d in v.get("dimensions") or [] if d["value"] == 30)
    be.drw_view_edit(dh, front["number"], edit=[{"ref": ref30, "tolerance": "k6"}])
    fit = [f for f in be.doc_review(dh)["findings"] if f["code"] == "FIT_WITHOUT_ROUGHNESS"]
    assert [(f["value"], f["tolerance"]) for f in fit] == [(30, "k6")], fit
    be.drw_add_dimension(dh, front["number"], [{"kind": "roughness", "p1": [30, 15, 0], "text": "Ra 1,6"}])
    assert "FIT_WITHOUT_ROUGHNESS" not in {f["code"] for f in be.doc_review(dh)["findings"]}
    # п. 1.5 DIM_TOL_VS_MODEL: L carries h12 in the model, the sheet's 100 none, then h11, then the same h12
    dp = str(tmp_path / "shaft.cdw")
    opened[-1] = dh = be.doc_save(dh, dp)["document"]["doc"]
    be.variables_set(h, [{"name": "L", "obj": sk, "tolerance": "h12"}])
    be.doc_save(h, mp)
    opened[-1] = dh = be.drw_rebuild(dh)["document"]["doc"]   # the model changed: rebuilt before the review

    def tol_vs_model():
        return [(f["variable"], f["message"]) for f in be.doc_review(dh)["findings"] if f["code"] == "DIM_TOL_VS_MODEL"]
    got = tol_vs_model()
    assert len(got) == 1 and got[0][0] == "L" and "no tolerance" in got[0][1], got
    ref100 = next(d["ref"] for v in be.drw_read(dh)["views"] for d in v.get("dimensions") or [] if d["value"] == 100)
    be.drw_view_edit(dh, front["number"], edit=[{"ref": ref100, "tolerance": "h11"}])
    got = tol_vs_model()
    assert len(got) == 1 and "field differs" in got[0][1], got
    be.drw_view_edit(dh, front["number"], edit=[{"ref": ref100, "tolerance": "h12"}])
    assert not tol_vs_model()
    opened[-1] = dh = be.doc_save(dh, dp)["document"]["doc"]
    be.feature_set(h, sk, {"L1": 50})
    be.doc_save(h, mp)
    rb = be.drw_rebuild(dh)
    opened[-1] = rb["document"]["doc"]
    vals = sorted(d["value"] for v in be.drw_read(opened[-1])["views"] for d in v.get("dimensions") or [])
    assert vals == [30, 40, 50, 100], rb


def test_angular_dimension_has_its_number_and_the_review_does_not_call_it_hand_typed(be, opened, tmp_path):
    """П.29 / gap Е19 (2 lessons, s92/s93): the API5 angle kept its value but drew no number (AutoNominalValue off, the
    text empty) and the review called it DIM_TEXT_OVERRIDDEN. The number is now the text, in degrees and minutes."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "polyline", "closed": True,
                                     "points": [[0, 0], [60, 0], [60, 20], [20, 40], [0, 40]]}])["created"][0]
    be.part_extrude(h, sk, depth=30)
    mp = str(tmp_path / "wedge.m3d")
    h = be.doc_save(h, mp)["document"]["doc"]
    dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(dh)
    v = be.drw_create_views(dh, mp, ["front"], scale=1.0, x=150, y=150)["views"][0]["number"]
    be.drw_add_dimension(dh, v, [{"kind": "angle", "vertex": [60, 20, 30], "p1": [60, 0, 30], "p2": [20, 40, 30]}])
    d, _ = be._drawing(dh)
    from kompas_mcp.backends.com_base import as_list, cast
    o = as_list(cast(be._views(d).ViewByNumber(v), "IDrawingContainer").Objects(10))[0]
    assert cast(o, "IDimensionText").NominalText.Str == "116°34'"
    dim = _views(be, dh)[v]["dimensions"][0]
    assert "typed_by_hand" not in dim and dim["value"] == pytest.approx(116.57, abs=0.01), dim
    assert "DIM_TEXT_OVERRIDDEN" not in [f["code"] for f in be.doc_review(dh)["findings"]]


def test_rebuild_names_an_angular_dimension_the_model_change_moved(be, opened, tmp_path):
    """perf de37715 P2 (s98): an API5 angle does not follow the model — after a change and drw_rebuild it read the
    complement with an empty text, and nothing said so. Now the rebuild warns, naming the old and the new reading."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "polyline", "id": "p", "closed": True,
                                     "points": [[0, 0], [60, 0], [60, 20], [20, 40], [0, 40]]}], parametric=True,
                          dimensions=[{"type": "vertical", "a": "p.1:start", "b": "p.1:end", "var": "H"}]
                          )["created"][0]
    be.part_extrude(h, sk, depth=30)
    mp = str(tmp_path / "wedge.m3d")
    h = be.doc_save(h, mp)["document"]["doc"]
    dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(dh)
    v = be.drw_create_views(dh, mp, ["front"], scale=1.0, x=150, y=150)["views"][0]["number"]
    r = be.drw_add_dimension(dh, v, [{"kind": "angle", "vertex": [60, 20, 30], "p1": [60, 0, 30],
                                      "p2": [20, 40, 30]}])
    assert any("angular dimension is not kept in step" in w for w in r["warnings"]), r
    dh = be.doc_save(dh, str(tmp_path / "wedge.cdw"))["document"]["doc"]
    opened[-1] = dh
    be.feature_set(h, sk, {"H": 10})
    h = be.doc_save(h)["document"]["doc"]
    opened[0] = h
    rb = be.drw_rebuild(dh, save=True)
    assert any("did not follow the model" in w and "116.565" in w for w in rb.get("warnings", [])), rb


def test_a_dimension_takes_a_text_under_its_line(be, opened, tmp_path):
    """backlog-next ПК5 (lessons 9, 11; s132): `text_under` — «4 отв.» under the dimension line (IDimensionText
    .TextUnder) next to prefix / suffix."""
    from kompas_mcp.backends.com import cast
    _, path = _plate(be, opened, tmp_path)
    dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(dh)
    v = be.drw_create_views(dh, path, ["front"], scale=1.0, x=150, y=200)["views"][0]["number"]
    r = be.drw_add_dimension(dh, v, [{"kind": "linear", "p1": [-40, -20, 0], "p2": [40, -20, 0], "offset": -15,
                                      "text_under": "4 отв.", "suffix": "h7"}])
    assert r["dimensions"][0]["value"] == 80.0, r
    d, _ = be._resolve(dh)
    views = cast(cast(d, "IKompasDocument2D").ViewsAndLayersManager, "IViewsAndLayersManager").Views
    ld = cast(views.ViewByNumber(v), "ISymbols2DContainer").LineDimensions.Item(0)
    t = cast(ld, "IDimensionText")
    assert t.TextUnder.Str == "4 отв." and t.Suffix.Str == "h7"


def test_dimension_texts_do_not_lie_on_each_other(be, opened, tmp_path):
    """User report 27.11.2026 (a drawing of «Корпус»: ⌀60, ⌀54, ⌀37,04 and M42×2 on top of each other): the
    dimensions a call makes are checked against the others of the view; a clash moves a linear line outward or turns a
    ⌀ to another angle, and the receipt says so. Three ⌀ of concentric circles at the same default angle, and two
    linear dimensions with the same offset, end up clear of each other."""
    from kompas_mcp import dim_clutter
    from kompas_mcp.backends.com import cast
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "polyline", "closed": True, "points": [
        [0, 0], [30, 0], [30, 30], [20, 30], [20, 27], [10, 27], [10, 18.5], [0, 18.5]]}])["created"][0]
    be.part_revolve(h, sk, axis="X")
    path = str(tmp_path / "Втулка.m3d")
    h = be.doc_save(h, path)["document"]["doc"]
    opened.append(h)
    dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(dh)
    vs = be.drw_create_views(dh, path, ["front", "left"], scale=1.0, x=120, y=200)["views"]
    left = vs[1]["number"]
    r = be.drw_add_dimension(dh, left, [{"kind": "diameter", "center": [0, 0, 0], "radius": 30},
                                        {"kind": "diameter", "center": [0, 0, 0], "radius": 27},
                                        {"kind": "diameter", "center": [0, 0, 0], "radius": 18.5}])
    assert not [w for w in r.get("warnings", []) if "lies on" in w], r.get("warnings")
    d, _ = be._resolve(dh)
    iv = cast(be._views(d).ViewByNumber(left), "IView")
    dc = cast(be._views(d).ViewByNumber(left), "IDrawingContainer")
    k5 = be._k5()
    cast(d, "IKompasDocument").Active = True
    doc2d = k5.ActiveDocument2D()
    rp = k5.GetParamStruct(15)
    items = [be._dim_item(o, 13, iv, doc2d, rp) for o in dc.Objects(13)]
    assert len(items) == 3 and all(items), items
    for i, a in enumerate(items):
        assert not dim_clutter.clashes(a, items[:i] + items[i + 1:]), (i, [x["boxes"] for x in items])
    front = vs[0]["number"]
    # plan 11 G-3: a contour offset puts the two lines in rows of their own, so the declutter is asked with
    # offset_from="points" — the case of two SAME lines still gets moved 7 mm
    r = be.drw_add_dimension(dh, front, [{"kind": "linear", "p1": [0, -30, 0], "p2": [30, -30, 0], "offset": -12,
                                          "offset_from": "points"},
                                         {"kind": "linear", "p1": [0, -30, 0], "p2": [30, -30, 0], "offset": -12,
                                          "offset_from": "points"}])
    assert any("moved" in w for w in r.get("warnings", [])), r.get("warnings")


def test_the_review_names_dimension_numbers_lying_on_each_other(be, opened, tmp_path):
    """User report 27.11.2026: a drawing whose dimensions lie on each other (made elsewhere, or moved there) is named
    DIM_TEXT_OVERLAP by the review, and a clean drawing is not."""
    from kompas_mcp.backends.com import cast
    _, path = _plate(be, opened, tmp_path)
    dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(dh)
    v = be.drw_create_views(dh, path, ["front"], scale=1.0, x=150, y=200)["views"][0]["number"]
    be.drw_add_dimension(dh, v, [{"kind": "linear", "p1": [-40, -20, 0], "p2": [40, -20, 0], "offset": -15},
                                 {"kind": "linear", "p1": [-40, -20, 0], "p2": [-40, 20, 0], "offset": -15}])
    assert not [f for f in be.doc_review(dh)["findings"] if f["code"] == "DIM_TEXT_OVERLAP"]
    d, _ = be._resolve(dh)
    dc = cast(be._views(d).ViewByNumber(v), "IDrawingContainer")
    dims = list(dc.Objects(9))
    a, b = cast(dims[0], "ILineDimension"), cast(dims[1], "ILineDimension")
    # the vertical one is turned into a second horizontal one on the same line, as a hand-made drawing could have
    # (an associative dimension snaps back to its geometry: the binding goes first)
    cast(b, "IDrawingObject1").DeleteConstraints()
    b.X1, b.Y1, b.X2, b.Y2, b.X3, b.Y3 = a.X1, a.Y1, a.X2, a.Y2, a.X3, a.Y3
    b.Orientation = 1
    b.Update()
    found = [f for f in be.doc_review(dh)["findings"] if f["code"] == "DIM_TEXT_OVERLAP"]
    assert found and found[0]["view"] == v and "lies on" in found[0]["message"], found


def test_a_dimension_shows_the_typed_number(be, opened):
    """R3 blocker 29 (lesson 32/12 С10: «размер 97±1», measured 97,5, the text 97): value_text types the number over
    the measured one — the answer keeps both, the measured value stays 97.5."""
    sheet = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(sheet)
    r = be.drw_draw(sheet, 0, [{"type": "dim_linear", "x1": 100, "y1": 100, "x2": 197.5, "y2": 100, "x3": 150,
                                "y3": 90, "orientation": "horizontal", "value_text": "97"}])["drawn"][0]
    assert r["value"] == 97.5 and r["typed_text"] == "97", r


def test_a_dimension_goes_onto_a_layer(be, opened):
    """R3 blocker 28 (lessons 11 §2.4–2.6, 32/12, 33 Ф8: «размеры — на слой «Размеры»»): drw_view_edit(op=layer)
    took only drawn geometry — a dimension's ref was «no drawn object». Any object of the view now."""
    sheet = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(sheet)
    dim = be.drw_draw(sheet, 0, [{"type": "dim_linear", "x1": 100, "y1": 100, "x2": 150, "y2": 100, "x3": 125,
                                  "y3": 90, "orientation": "horizontal"}])["drawn"][0]
    r = be.drw_view_edit(sheet, 0, edit=[{"op": "layer", "name": "Размеры", "refs": [dim["ref"]]}])
    assert r["done"][0]["name"] == "Размеры" and r["done"][0]["refs"] == [dim["ref"]], r


def test_dimensions_of_hand_drawn_geometry_read_the_true_values(be, opened):
    """backlog-next В9 (recipes 7, 8): drw_draw takes dim_linear (points), dim_diameter / dim_radius (by ref) and
    dim_angle (two segments, the order picks the sector); the numbers are the geometry's own."""
    sheet = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(sheet)
    g = be.drw_draw(sheet, 0, [
        {"type": "line", "x1": 100, "y1": 100, "x2": 160, "y2": 100},
        {"type": "circle", "xc": 250, "yc": 120, "r": 15},
        {"type": "arc", "xc": 250, "yc": 200, "r": 20, "a1": 0, "a2": 90},
        {"type": "line", "x1": 100, "y1": 180, "x2": 140, "y2": 180},
        {"type": "line", "x1": 100, "y1": 180, "x2": 100, "y2": 220},
    ])["drawn"]
    ln, circ, arc, la, lb = (x["ref"] for x in g)
    r = be.drw_draw(sheet, 0, [
        {"type": "dim_linear", "x1": 100, "y1": 100, "x2": 160, "y2": 100, "x3": 130, "y3": 85,
         "orientation": "horizontal"},
        {"type": "dim_diameter", "of": circ, "angle": 30},
        {"type": "dim_radius", "of": arc, "angle": 45, "text_under": "2 отв."},
        {"type": "dim_angle", "of": [la, lb], "radius": 25},
    ])["drawn"]
    vals = {x["type"]: x["value"] for x in r}
    assert vals["dim_linear"] == 60.0 and vals["dim_diameter"] == 30.0 and vals["dim_radius"] == 20.0, r
    assert abs(vals["dim_angle"] - 90.0) < 0.01 or abs(vals["dim_angle"] - 270.0) < 0.01, r
    with pytest.raises(Exception, match="not a drawn object"):
        be.drw_draw(sheet, 0, [{"type": "dim_diameter", "of": 99999}])


def test_a_driving_dimension_of_hand_drawn_lines_moves_the_geometry(be, opened):
    """backlog-next В9 (recipes 11, 12): constraints between drawn objects and a dimension that drives them by a
    variable; a changed value moves the geometry (a rectangle 60 wide becomes 100)."""
    from kompas_mcp.backends.com import as_list, cast
    sheet = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(sheet)
    pts = [(100, 100), (160, 100), (160, 140), (100, 140)]
    g = be.drw_draw(sheet, 0, [{"type": "line", "x1": a[0], "y1": a[1], "x2": b[0], "y2": b[1]}
                               for a, b in zip(pts, pts[1:] + pts[:1], strict=True)])["drawn"]
    s = [x["ref"] for x in g]
    cons = [{"type": "constraint", "kind": "fix", "of": [s[0]], "index": 0}]
    cons += [{"type": "constraint", "kind": k, "of": [s[i]]} for i, k in ((0, "horizontal"), (1, "vertical"),
                                                                           (2, "horizontal"), (3, "vertical"))]
    cons += [{"type": "constraint", "kind": "coincident", "of": [s[i], s[(i + 1) % 4]], "index": [1, 0]}
             for i in range(4)]
    r = be.drw_draw(sheet, 0, cons)
    assert len(r["drawn"]) == 9, r
    r = be.drw_draw(sheet, 0, [{"type": "dim_linear", "x1": 100, "y1": 100, "x2": 160, "y2": 100, "x3": 130,
                                "y3": 85, "orientation": "horizontal", "variable": "w", "value": 100}])
    assert r["drawn"][0]["value"] == 100.0, r
    d, _ = be._resolve(sheet)
    dc = cast(be._views(d).ViewByNumber(0), "IDrawingContainer")
    seg = next(o for o in as_list(dc.Objects(1)) if cast(o, "IDrawingObject").Reference == s[0])
    assert round(cast(seg, "ILineSegment").X2, 3) == 200.0 and round(cast(seg, "ILineSegment").X1, 3) == 100.0
    with pytest.raises(Exception, match="not a drawn object"):
        be.drw_draw(sheet, 0, [{"type": "constraint", "kind": "horizontal", "of": [99999]}])


def test_a_fit_as_a_fraction_in_a_dimension_suffix_is_a_fraction(be, opened):
    """Recheck E: suffix «{{H7|g6}}» was printed literally; now it is a stacked fraction (items numerator /
    denominator / end), for a dimension drawn by hand (the same text path as drw_add_dimension)."""
    from kompas_mcp.backends.com import as_list, cast
    sheet = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(sheet)
    ref = be.drw_draw(sheet, 0, [{"type": "circle", "xc": 150, "yc": 150, "r": 20}])["drawn"][0]["ref"]
    r = be.drw_draw(sheet, 0, [{"type": "dim_diameter", "of": ref, "angle": 30, "suffix": "{{H7|g6}}"}])["drawn"][0]
    d, _ = be._resolve(sheet)
    v = be._views(d).ViewByNumber(0)
    dm = next(o for o in as_list(cast(v, "IDrawingContainer").Objects(13))
              if cast(o, "IDrawingObject").Reference == r["ref"])
    sf = cast(dm, "IDimensionText").Suffix
    assert [sf.TextItem(k).ItemType for k in range(sf.Count)] == [1, 2, 3]
    # s198 (protocol 54, B49): «{{m6|M6}}» drew «6/M6» — a lowercase letter after «$d» is KOMPAS's code
    r = be.drw_draw(sheet, 0, [{"type": "dim_diameter", "of": ref, "angle": 120, "suffix": "{{m6|M6}}"}])["drawn"][0]
    dm = next(o for o in as_list(cast(v, "IDrawingContainer").Objects(13))
              if cast(o, "IDrawingObject").Reference == r["ref"])
    sf = cast(dm, "IDimensionText").Suffix
    items = [sf.TextItem(k).Str for k in range(sf.Count)]
    assert items[0].strip() == "m6" and items[1] == "M6", items


def test_a_thread_seen_from_the_side_takes_its_designation_on_a_linear_dimension(be, opened, tmp_path):
    """r3 cause 12 (lesson 4 «M42×2»): a thread on a view where its hole / shaft is no circle was refused («not seen as
    a circle»). kind=linear + thread between the two silhouette lines writes «M42×2» (prefix M, suffix ×2) and says
    when the lines do not measure the major diameter."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    be.batch(h, [{"op": "sketch", "plane": "XY", "name": "Профиль", "entities": [
        {"type": "polyline", "points": [[0, 0], [30, 0], [30, 21], [0, 21], [0, 0]]}]},
        {"op": "revolve", "sketch": "$0", "axis": "X", "angle": 360, "name": "Вал"}])
    mp = str(tmp_path / "thr.m3d")
    opened[-1] = be.doc_save(h, mp)["document"]["doc"]
    dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(dh)
    front = be.drw_create_views(dh, mp, ["front"], scale=2.0, x=150, y=150)["views"][0]["number"]
    r = be.drw_add_dimension(dh, front, [{"kind": "linear", "p1": [10, 21, 0], "p2": [10, -21, 0],
                                          "thread": "M42x2", "orientation": "vertical"}])
    item = r["dimensions"][0]
    assert item["value"] == pytest.approx(42, abs=0.01) and item["text"].startswith("M42"), r
    assert item["text"].endswith("2") and not any("major" in w for w in r.get("warnings", [])), r
    r2 = be.drw_add_dimension(dh, front, [{"kind": "linear", "p1": [20, 15, 0], "p2": [20, -15, 0],
                                           "thread": "M42x2", "orientation": "vertical", "offset": 30}])
    assert any("major" in w for w in r2["warnings"]), r2
    with pytest.raises(Exception, match="metric designation"):
        be.drw_add_dimension(dh, front, [{"kind": "linear", "p1": [10, 21, 0], "p2": [10, -21, 0],
                                          "thread": "Tr42x2"}])


def test_a_constraint_that_bends_the_figure_is_named_and_a_refused_driving_size_leaves_nothing(be, opened, tmp_path):
    """Pass 64 group B (B91, B26 / B29): two arcs R10 joined by coincident with index [1, 1] (not their touching ends)
    came back ok and the solver bent one to R8,28 — now named; with [2, 1] nothing is said. A driving size KOMPAS
    refuses used to leave the plain dimension on the view — it goes with the refusal."""
    dh = be.doc_create("drawing", {"format": "A4"})["document"]["doc"]
    opened.append(dh)
    dh = opened[-1] = be.doc_save(dh, str(tmp_path / "b91.cdw"))["document"]["doc"]
    be.drw_view_edit(dh, 0, parametric=True)
    v = be.drw_blank_view(dh, x=100, y=150, scale=1.0)["view"]
    a = be.drw_draw(dh, v, [{"type": "arc", "xc": 100, "yc": 150, "r": 10, "a1": 0, "a2": 90},
                            {"type": "arc", "xc": 100, "yc": 170, "r": 10, "a1": 270, "a2": 360}])["drawn"]
    ref = [x["ref"] for x in a]
    ok = be.drw_draw(dh, v, [{"type": "constraint", "kind": "coincident", "of": ref, "index": [2, 1]}])
    assert "warnings" not in ok, ok
    a2 = be.drw_draw(dh, v, [{"type": "arc", "xc": 150, "yc": 150, "r": 10, "a1": 0, "a2": 90},
                             {"type": "arc", "xc": 150, "yc": 170, "r": 10, "a1": 270, "a2": 360}])["drawn"]
    bent = be.drw_draw(dh, v, [{"type": "constraint", "kind": "coincident", "of": [x["ref"] for x in a2],
                                "index": [1, 1]}])
    assert "radius" in str(bent.get("warnings")), bent
    # a driving size on points that are no vertices: refused, and no plain dimension is left behind
    before = len(be.drw_read(dh)["views"][-1].get("dimensions") or [])
    be.drw_draw(dh, v, [{"type": "line", "x1": 120, "y1": 100, "x2": 150, "y2": 100}])
    try:
        be.drw_draw(dh, v, [{"type": "dim_linear", "x1": 125, "y1": 100, "x2": 140, "y2": 100, "x3": 130, "y3": 110,
                             "variable": "dpt", "value": 15, "orientation": "horizontal"}])
    except Exception:  # noqa: BLE001
        pass
    after = len(be.drw_read(dh)["views"][-1].get("dimensions") or [])
    assert after == before, (before, after)

def test_a_dimension_takes_its_placement_per_gost_2307(be, opened, tmp_path):
    """Plan 11 G-2 (spike s321): IDimensionParams is reachable by casting the dimension and the writes hold — so the
    server now sets the text on the line / above it, the arrows inside / outside / auto and the text's base, and reads
    each value back from KOMPAS (a silent ignore is raised, not reported as done)."""
    h, _ = _plate(be, opened, tmp_path, "g2")
    path = str(tmp_path / "g2.m3d")
    h = be.doc_save(h, path)["document"]["doc"]
    opened[0] = h
    dh = be.doc_create("drawing")["document"]["doc"]
    opened.append(dh)
    front = be.drw_create_views(dh, path, ["front"], scale=1.0, x=120, y=180)["views"][0]["number"]
    xmin = be.select(h, {"kind": "face", "extreme": "min_x", "expect_count": 1})["candidates"][0]["topo"]
    xmax = be.select(h, {"kind": "face", "extreme": "max_x", "expect_count": 1})["candidates"][0]["topo"]
    r = be.drw_add_dimension(dh, front, [{"between": [xmin, xmax], "text_on_line": True, "arrow_pos": "outside",
                                          "text_base": "p1"}])
    assert r["dimensions"][0]["placement"] == {"TextOnLine": 1, "ArrowPos": 1, "TextBase": 1}, r["dimensions"][0]
    r2 = be.drw_add_dimension(dh, front, [{"between": [xmin, xmax], "arrow_pos": "inside", "text_pos": "on_line"}])
    assert r2["dimensions"][0]["placement"] == {"ArrowPos": 0, "TextPos": 0}, r2["dimensions"][0]

def test_an_existing_dimension_takes_a_new_placement(be, opened, tmp_path):
    """Plan 11 G-2, second part (spike s321): a dimension already on the drawing changes its ГОСТ 2.307 placement in
    place (drw_view_edit edit) — no delete and re-add, and KOMPAS reads the new values straight back."""
    h, _ = _plate(be, opened, tmp_path, "g2e")
    path = str(tmp_path / "g2e.m3d")
    h = be.doc_save(h, path)["document"]["doc"]
    opened[0] = h
    dh = be.doc_create("drawing")["document"]["doc"]
    opened.append(dh)
    front = be.drw_create_views(dh, path, ["front"], scale=1.0, x=120, y=180)["views"][0]["number"]
    xmin = be.select(h, {"kind": "face", "extreme": "min_x", "expect_count": 1})["candidates"][0]["topo"]
    xmax = be.select(h, {"kind": "face", "extreme": "max_x", "expect_count": 1})["candidates"][0]["topo"]
    be.drw_add_dimension(dh, front, [{"between": [xmin, xmax]}])
    dims = [d for v in be.drw_read(dh)["views"] if v["number"] == front for d in (v.get("dimensions") or [])]
    assert dims, "the dimension was not read back"
    r = be.drw_view_edit(dh, front, edit=[{"ref": dims[0]["ref"], "arrow_pos": "outside", "text_on_line": True}])
    row = r["edited"][0]
    assert row["placement"] == {"ArrowPos": 1, "TextOnLine": 1}, row
    again = [d for v in be.drw_read(dh)["views"] if v["number"] == front for d in (v.get("dimensions") or [])]
    assert again and again[0]["ref"] == dims[0]["ref"], "the dimension was lost by the edit"

def test_the_review_names_parallel_dimension_lines_closer_than_7_mm(be, opened, tmp_path):
    """Plan 11 G-1 / ГОСТ 2.307: two parallel dimension lines 4 mm apart are reported by the drawing review. Two
    different pairs (a boss splits the plate) keep their texts apart, so the declutter does not move the lines."""
    h, _ = _plate(be, opened, tmp_path, "g1")
    sk = be.sketch_create(h, be.select(h, {"kind": "face", "surface_type": "plane", "extreme": "max_z",
                                           "expect_count": 1})["candidates"][0]["topo"],
                          [{"type": "rect", "x": 0, "y": -10, "w": 20, "h": 20}])["created"][0]
    be.part_extrude(h, sk, depth=10, name="Бобышка")
    path = str(tmp_path / "g1.m3d")
    h = be.doc_save(h, path)["document"]["doc"]
    opened[0] = h
    dh = be.doc_create("drawing")["document"]["doc"]
    opened.append(dh)
    front = be.drw_create_views(dh, path, ["front"], scale=1.0, x=120, y=180)["views"][0]["number"]

    def face(q):
        return be.select(h, {"kind": "face", "surface_type": "plane", "expect_count": 1, **q}
                         )["candidates"][0]["topo"]
    xmin, xmax = face({"extreme": "min_x"}), face({"extreme": "max_x"})
    boss_left, boss_right = face({"at": [0, 0, 25]}), face({"at": [20, 0, 25]})
    be.drw_add_dimension(dh, front, [{"between": [xmin, boss_left], "offset": 24.0}])
    # 4 mm from the first line, its text far away along the sheet: the declutter has no reason to move it
    be.drw_add_dimension(dh, front, [{"between": [boss_right, xmax], "offset": 28.0}])
    rep = be.drw_read(dh, geometry=True)
    from kompas_mcp.review import dimension_layout_findings
    assert dimension_layout_findings(rep), [(d.get("line"), d.get("value")) for v in rep["views"]
                                            if v["number"] == front for d in (v.get("dimensions") or [])]
    codes = [f["code"] for f in be.doc_review(dh)["findings"]]
    assert "DIM_LINES_LT_7" in codes, codes

def test_the_review_names_a_dimension_line_closer_than_10_mm_to_the_contour(be, opened, tmp_path):
    """Plan 11 G-1 / ГОСТ 2.307: a dimension line only 5 mm off the contour is reported by the drawing review."""
    h, _ = _plate(be, opened, tmp_path, "g1c")
    path = str(tmp_path / "g1c.m3d")
    h = be.doc_save(h, path)["document"]["doc"]
    opened[0] = h
    dh = be.doc_create("drawing")["document"]["doc"]
    opened.append(dh)
    front = be.drw_create_views(dh, path, ["front"], scale=1.0, x=120, y=180)["views"][0]["number"]
    xmin = be.select(h, {"kind": "face", "extreme": "min_x", "expect_count": 1})["candidates"][0]["topo"]
    xmax = be.select(h, {"kind": "face", "extreme": "max_x", "expect_count": 1})["candidates"][0]["topo"]
    be.drw_add_dimension(dh, front, [{"between": [xmin, xmax], "offset": 5.0}])
    rep = be.drw_read(dh, geometry=True)
    from kompas_mcp.review import dimension_layout_findings
    codes = [f["code"] for f in dimension_layout_findings(rep)]
    assert "DIM_TO_CONTOUR_LT_10" in codes, [(d.get("line"), d.get("value")) for v in rep["views"]
                                             if v["number"] == front for d in (v.get("dimensions") or [])]
    assert "DIM_TO_CONTOUR_LT_10" in [f["code"] for f in be.doc_review(dh)["findings"]]

def test_a_plain_dimension_has_a_readable_text_box_and_no_text_layout_findings(be, opened, tmp_path):
    """Plan 11 G-1: drw_read(geometry=true) gives the number's point and its box (s323), and a dimension made in the
    middle of its line, clear of the contour, raises neither DIM_TEXT_OFF_MIDDLE nor DIM_TEXT_ON_LINE."""
    h, _ = _plate(be, opened, tmp_path, "g1t")
    path = str(tmp_path / "g1t.m3d")
    h = be.doc_save(h, path)["document"]["doc"]
    opened[0] = h
    dh = be.doc_create("drawing")["document"]["doc"]
    opened.append(dh)
    front = be.drw_create_views(dh, path, ["front"], scale=1.0, x=120, y=180)["views"][0]["number"]
    xmin = be.select(h, {"kind": "face", "extreme": "min_x", "expect_count": 1})["candidates"][0]["topo"]
    xmax = be.select(h, {"kind": "face", "extreme": "max_x", "expect_count": 1})["candidates"][0]["topo"]
    be.drw_add_dimension(dh, front, [{"between": [xmin, xmax], "offset": 24.0}])
    dims = [d for v in be.drw_read(dh, geometry=True)["views"] if v["number"] == front
            for d in (v.get("dimensions") or [])]
    assert dims and dims[0].get("text_pt") and dims[0].get("text_size"), dims
    codes = [f["code"] for f in be.doc_review(dh)["findings"]]
    assert "DIM_TEXT_ON_LINE" not in codes and "DIM_TEXT_OFF_MIDDLE" not in codes, codes

def test_the_review_names_a_repeated_datum_letter(be, opened, tmp_path):
    """Plan 11 G-4 / ГОСТ 2.308: two base marks with the same letter in one view are named; drw_read gives the
    letter and the draw type of a datum (IBase answers them; a tolerance frame's cells are not readable in API7)."""
    h, _ = _plate(be, opened, tmp_path, "g4")
    path = str(tmp_path / "g4.m3d")
    h = be.doc_save(h, path)["document"]["doc"]
    opened[0] = h
    dh = be.doc_create("drawing")["document"]["doc"]
    opened.append(dh)
    front = be.drw_create_views(dh, path, ["front"], scale=1.0, x=120, y=180)["views"][0]["number"]
    be.drw_draw(dh, front, [{"type": "base", "x1": 100, "y1": 190, "letter": "А", "x2": 100, "y2": 180},
                            {"type": "base", "x1": 140, "y1": 190, "letter": "А", "x2": 140, "y2": 180}])
    rows = [v for v in be.drw_read(dh)["views"] if v["number"] == front]
    assert rows and [b["letter"] for b in (rows[0].get("bases") or [])] == ["А", "А"], rows
    codes = [f["code"] for f in be.doc_review(dh)["findings"]]
    assert "GDT_BASE_DUP" in codes, codes

def test_a_tolerance_frame_is_read_with_its_sign_value_and_datums(be, opened, tmp_path):
    """Plan 11 G-4: a frame «⊥ 0,1 В» and the base «В» it names are read back (cells through IToleranceParam.Table)
    and the review is quiet about them — the lesson-11 sentence «инструментов нет» no longer holds for reading."""
    h, _ = _plate(be, opened, tmp_path, "g4t")
    path = str(tmp_path / "g4t.m3d")
    h = be.doc_save(h, path)["document"]["doc"]
    opened[0] = h
    dh = be.doc_create("drawing")["document"]["doc"]
    opened.append(dh)
    front = be.drw_create_views(dh, path, ["front"], scale=1.0, x=120, y=180)["views"][0]["number"]
    be.drw_draw(dh, front, [{"type": "base", "x1": 100, "y1": 190, "letter": "В", "x2": 100, "y2": 180},
                            {"type": "tolerance", "cells": ["⊥", "0,1", "В"], "x": 150, "y": 215,
                             "x1": 150, "y1": 200}])
    row = [v for v in be.drw_read(dh)["views"] if v["number"] == front][0]
    assert [b["letter"] for b in (row.get("bases") or [])] == ["В"], row
    cells = [t.get("cells") for t in (row.get("tolerances") or [])]
    assert ["⊥", "0,1", "В"] in cells, cells
    codes = [f["code"] for f in be.doc_review(dh)["findings"]]
    assert "GDT_BASE_MISSING" not in codes and "GDT_BASE_UNUSED" not in codes, codes


def test_a_frame_naming_an_unmarked_datum_is_named_live(be, opened, tmp_path):
    """Plan 11 G-4: a frame that names «Г» while only «А» is marked is a GDT_BASE_MISSING finding."""
    h, _ = _plate(be, opened, tmp_path, "g4m")
    path = str(tmp_path / "g4m.m3d")
    h = be.doc_save(h, path)["document"]["doc"]
    opened[0] = h
    dh = be.doc_create("drawing")["document"]["doc"]
    opened.append(dh)
    front = be.drw_create_views(dh, path, ["front"], scale=1.0, x=120, y=180)["views"][0]["number"]
    be.drw_draw(dh, front, [{"type": "base", "x1": 100, "y1": 190, "letter": "А", "x2": 100, "y2": 180},
                            {"type": "tolerance", "cells": ["⊥", "0,1", "Г"], "x": 150, "y": 215,
                             "x1": 150, "y1": 200}])
    codes = [f["code"] for f in be.doc_review(dh)["findings"]]
    assert "GDT_BASE_MISSING" in codes, codes

def test_the_semantic_datum_and_tolerance_tools_place_and_read_back(be, opened, tmp_path):
    """Plan 11 G-4: drw_add_base / drw_add_geom_tolerance take sign/value/bases instead of raw cells, place the
    objects on a view (sheet mm) and read them back — the letter, the triangle's point, the frame's cells."""
    h, _ = _plate(be, opened, tmp_path, "g4s")
    path = str(tmp_path / "g4s.m3d")
    h = be.doc_save(h, path)["document"]["doc"]
    opened[0] = h
    dh = be.doc_create("drawing")["document"]["doc"]
    opened.append(dh)
    front = be.drw_create_views(dh, path, ["front"], scale=1.0, x=120, y=180)["views"][0]["number"]
    b = be.drw_add_base(dh, front, "В", [100, 190], letter_at=[100, 180])
    assert b["created"][0]["letter"] == "В" and b["created"][0]["at"] == [100.0, 190.0], b
    t = be.drw_add_geom_tolerance(dh, front, "⊥", "0,1", ["В"], [150, 215], [150, 200])
    assert t["created"][0]["cells"] == ["⊥", "0,1", "В"], t
    row = [v for v in be.drw_read(dh)["views"] if v["number"] == front][0]
    assert [x["letter"] for x in (row.get("bases") or [])] == ["В"]
    assert ["⊥", "0,1", "В"] in [x.get("cells") for x in (row.get("tolerances") or [])]
    gdt = [f["code"] for f in be.doc_review(dh)["findings"] if f["code"].startswith("GDT")]
    assert gdt == [], gdt

def test_a_position_tolerance_without_a_datum_is_named_live(be, opened, tmp_path):
    """Plan 11 G-4: a frame «⊥ 0,1» with no datum letter is GDT_TOL_NO_BASE (a location tolerance needs a base)."""
    h, _ = _plate(be, opened, tmp_path, "g4nb")
    path = str(tmp_path / "g4nb.m3d")
    h = be.doc_save(h, path)["document"]["doc"]
    opened[0] = h
    dh = be.doc_create("drawing")["document"]["doc"]
    opened.append(dh)
    front = be.drw_create_views(dh, path, ["front"], scale=1.0, x=120, y=180)["views"][0]["number"]
    be.drw_add_geom_tolerance(dh, front, "⊥", "0,1", None, [150, 215], [150, 200])
    codes = [f["code"] for f in be.doc_review(dh)["findings"]]
    assert "GDT_TOL_NO_BASE" in codes, codes

def test_explicit_dimensions_stack_in_rows_beyond_the_outline(be, opened, tmp_path):
    """Plan 11 G-3 / ГОСТ 2.307 п. 5.26, 5.50: two explicit `between` dimensions with the default offset are put in
    rows beyond the OUTLINE of the view (10 mm), not beyond the measured points, 8 mm apart, the SHORTEST nearest."""
    h, _ = _plate(be, opened, tmp_path, "g3")
    sk = be.sketch_create(h, be.select(h, {"kind": "face", "surface_type": "plane", "extreme": "max_z",
                                           "expect_count": 1})["candidates"][0]["topo"],
                          [{"type": "rect", "x": 0, "y": -10, "w": 20, "h": 20}])["created"][0]
    be.part_extrude(h, sk, depth=10, name="Бобышка")
    path = str(tmp_path / "g3.m3d")
    h = be.doc_save(h, path)["document"]["doc"]
    opened[0] = h
    dh = be.doc_create("drawing")["document"]["doc"]
    opened.append(dh)
    front = be.drw_create_views(dh, path, ["front"], scale=1.0, x=120, y=180)["views"][0]["number"]

    def face(q):
        return be.select(h, {"kind": "face", "surface_type": "plane", "expect_count": 1, **q}
                         )["candidates"][0]["topo"]
    xmin, xmax = face({"extreme": "min_x"}), face({"extreme": "max_x"})
    boss_left, boss_right = face({"at": [0, 0, 25]}), face({"at": [20, 0, 25]})
    # one call: two `between` dimensions and two given by MODEL points — all of them take their rows beyond the
    # outline, so the way the points came does not matter (the single place in drw_add_dimension)
    be.drw_add_dimension(dh, front, [{"between": [xmin, boss_left]}, {"between": [boss_right, xmax]},
                                     {"p1": [-40, -20, 20], "p2": [-30, -20, 20]},
                                     {"p1": [0, -20, 20], "p2": [40, -20, 20]}])
    row = [v for v in be.drw_read(dh, geometry=True)["views"] if v["number"] == front][0]
    dims = [d for d in (row.get("dimensions") or []) if d.get("line")]
    assert len(dims) == 4, dims
    ys = sorted(d["line"][1] for d in dims)
    gaps = [round(b - a, 2) for a, b in zip(ys, ys[1:], strict=False)]
    assert all(abs(gp - 8.0) <= 0.5 for gp in gaps), (gaps, ys)  # rows 8 mm apart
    top = max(max(float(ln[1]), float(ln[3])) for ln in row.get("lines") or [])   # the outline's top line
    assert abs(ys[0] - top - 10.0) <= 0.5, (ys, top)            # the first row 10 mm beyond the outline
    by_val: dict[float, float] = {}
    for d in dims:
        by_val.setdefault(round(d["value"], 3), d["line"][1])
    assert min(by_val, key=by_val.get) == 10.0, by_val          # the shortest nearest the outline

def test_ordinate_dimensions_read_vertical_distances_from_one_base(be, opened, tmp_path):
    """Plan 11 G-3 / ГОСТ 2.307 п. 5.50 (coordinate method, spikes s327–s331): ordinate dimensions from a common base
    are made through API5 (the API7 object type 40 has no interface), the value is the VERTICAL distance from the
    base point (DPar.type 0), the base view is made current for the call and given back, and drw_read lists them as
    kind 'ordinate'."""
    h, _ = _plate(be, opened, tmp_path, "ord")
    path = str(tmp_path / "ord.m3d")
    h = be.doc_save(h, path)["document"]["doc"]
    opened[0] = h
    dh = be.doc_create("drawing")["document"]["doc"]
    opened.append(dh)
    front = be.drw_create_views(dh, path, ["front"], scale=1.0, x=120, y=180)["views"][0]["number"]
    r = be.drw_add_dimension(dh, front, [{"kind": "ordinate", "p2": [-40, -20, 0], "p1": [-40, 20, 0]},
                                         {"kind": "ordinate", "p2": [-40, -20, 0], "p1": [-40, 0, 0]}])
    made = [d for d in r.get("dimensions") or [] if d.get("kind") == "ordinate"]
    assert sorted(d["value"] for d in made) == [20.0, 40.0], made
    assert all(d["orientation"] == "vertical" for d in made), made
    row = [v for v in be.drw_read(dh, geometry=True)["views"] if v["number"] == front][0]
    read = [d["value"] for d in (row.get("dimensions") or []) if d.get("kind") == "ordinate"]
    assert sorted(read) == [20.0, 40.0], read
    assert all("text_pt" in d for d in (row.get("dimensions") or []) if d.get("kind") == "ordinate")

def test_roughness_signs_are_read_with_their_text_and_kind(be, opened, tmp_path):
    """Plan 11 G-6 (lesson 11: «вид знака и (√) не читаются»): drw_read now gives a roughness sign's text («Ra 6,3»),
    the sign type of ГОСТ 2.309 (removal / no_removal / any) and the shelf's place; the (√) brackets are reported."""
    h, _ = _plate(be, opened, tmp_path, "rgh")
    path = str(tmp_path / "rgh.m3d")
    h = be.doc_save(h, path)["document"]["doc"]
    opened[0] = h
    dh = be.doc_create("drawing")["document"]["doc"]
    opened.append(dh)
    front = be.drw_create_views(dh, path, ["front"], scale=1.0, x=120, y=180)["views"][0]["number"]
    be.drw_draw(dh, front, [{"type": "rough", "x1": 100, "y1": 200, "x2": 140, "y2": 210,
                             "text": "Ra 6,3", "method": "no_removal"},
                            {"type": "rough", "x1": 100, "y1": 160, "x2": 140, "y2": 170, "text": "Rz 20"}])
    row = [v for v in be.drw_read(dh)["views"] if v["number"] == front][0]
    signs = row.get("roughness_signs") or []
    by_text = {s["text"]: s for s in signs}
    assert set(by_text) == {"Ra 6,3", "Rz 20"}, signs
    assert by_text["Ra 6,3"]["method"] == "no_removal", by_text["Ra 6,3"]
    assert by_text["Rz 20"]["method"] == "removal", by_text["Rz 20"]
    assert all(len(s["shelf"]) == 2 for s in signs), signs
