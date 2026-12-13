"""Plan 09, protocol 42 (second pass of lessons 1-3) and later passes, split from test_p09_protocol42 on 03.12.2026:
live tests of the gaps they proved in drawings and specifications - mirror and rotate on a sheet, the title block,
lines of tangent edges, the parametric mode, rows and numbers of a specification."""
# ruff: noqa: F811  (the fixtures imported from p09_common are the tests' parameters)
import pytest
from p09_common import _plate, be, opened  # noqa: F401  (fixtures)


def test_spec_create_keeps_the_attached_assembly_in_the_file(be, opened, tmp_path):
    """Protocol 44: the assembly attached before the first save was gone from the reopened file (attached: [])."""
    from pathlib import Path
    ph = be.doc_create("part")["document"]["doc"]
    sk = be.sketch_create(ph, "XY", [{"type": "rect", "x": -40, "y": -20, "w": 80, "h": 40}], name="Эск",
                          parametric=True, auto_dimensions=True)
    be.part_extrude(ph, sk["created"][0], depth=20, name="Плита")
    pp = str(tmp_path / "plate_s_p44.m3d")
    ph = be.doc_save(ph, pp)["document"]["doc"]
    be.doc_close(ph)
    ah = be.doc_create("assembly")["document"]["doc"]
    opened.append(ah)
    be.asm_add_component(ah, pp, fixed=True)
    ap = str(tmp_path / "asm_s_p44.a3d")
    ah = be.doc_save(ah, ap)["document"]["doc"]
    opened.append(ah)
    sp = str(tmp_path / "spec_s_p44.spw")
    for _ in range(2):                                   # created, then replaced
        r = be.spec_create(ah, sp)
        be.doc_close(r["document"]["doc"])
        h = be.doc_open(sp, read_only=True)["document"]["doc"]
        d, _ = be._resolve(h)
        from kompas_mcp.backends.com_base import cast
        n = cast(d, "ISpecificationDocument").AttachedDocuments.Count
        be.doc_close(h)
        assert n >= 1, "the assembly is not attached in the saved file"
    assert Path(sp).exists()


def _sheet_with_hatch(be, opened, tmp_path, name):
    h = be.doc_create("drawing")["document"]["doc"]
    h = be.doc_save(h, str(tmp_path / name))["document"]["doc"]
    opened.append(h)
    be.drw_blank_view(h, x=100, y=190, scale=1)             # the active view sits away from the sheet's origin
    dr = be.drw_draw(h, 0, [
        {"type": "line", "x1": 60, "y1": 200, "x2": 60, "y2": 220, "style": "main"},
        {"type": "line", "x1": 60, "y1": 220, "x2": 80, "y2": 220, "style": "main"},
        {"type": "hatch", "points": [[60, 200], [70, 200], [70, 210], [60, 210]], "angle": 45, "step": 3,
         "outline": False}])
    return h, [x["ref"] for x in dr["drawn"]]


def _lines_x(be, h):
    from kompas_mcp.backends.com_base import try_cast
    d, _ = be._resolve(h)
    return sorted(round(float(ln.X1), 3) for o in be._geometry_by_ref(be._views(d).ViewByNumber(0)).values()
                  if (ln := try_cast(o, "ILineSegment")) is not None)


def test_mirror_and_rotate_of_sheet_objects_with_a_hatch_use_sheet_coordinates(be, opened, tmp_path):
    """Protocol 44 (lesson 9): with a hatch in the group the axis was read in the active view's frame — the copies of a
    mirror about x = 100 landed at x = 340, off the sheet, and the answer was ok."""
    h, refs = _sheet_with_hatch(be, opened, tmp_path, "mir_p44.cdw")
    be.drw_view_edit(h, 0, edit=[{"op": "mirror", "refs": refs, "x1": 100, "y1": 187, "x2": 100, "y2": 233,
                                  "copy": True}])
    xs = _lines_x(be, h)
    assert xs == [60.0, 60.0, 140.0, 140.0], xs
    h2, refs2 = _sheet_with_hatch(be, opened, tmp_path, "rot_p44.cdw")
    be.drw_view_edit(h2, 0, edit=[{"op": "rotate", "refs": refs2, "x": 100, "y": 210, "angle": 180}])
    assert _lines_x(be, h2) == [140.0, 140.0], _lines_x(be, h2)         # both lines turn about (100, 210)


def test_a_mirror_in_a_scaled_view_is_checked_in_sheet_mm(be, opened, tmp_path):
    """Protocol 49 (lesson 33): a mirror in a view put its copies at x = 702 mm, off the sheet, and answered ok. The
    check reads where the copies lie (API5 box, SHEET mm also in a 1:2 view): an axis on the sheet gives no word, an
    axis far to the right does."""
    h = be.doc_create("drawing")["document"]["doc"]
    h = be.doc_save(h, str(tmp_path / "mir_p49.cdw"))["document"]["doc"]
    opened.append(h)
    n = be.drw_blank_view(h, x=100, y=190, scale=0.5)["view"]
    dr = be.drw_draw(h, n, [{"type": "line", "x1": 110, "y1": 200, "x2": 150, "y2": 200, "style": "main"},
                            {"type": "line", "x1": 110, "y1": 200, "x2": 110, "y2": 230, "style": "main"}])
    refs = [x["ref"] for x in dr["drawn"]]
    ok = be.drw_view_edit(h, n, edit=[{"op": "mirror", "refs": refs, "x1": 100, "y1": 190, "x2": 100, "y2": 250,
                                       "copy": True}])
    assert not any("outside the sheet" in w for w in ok.get("warnings", [])), ok.get("warnings")
    far = be.drw_view_edit(h, n, edit=[{"op": "mirror", "refs": refs, "x1": 1000, "y1": 190, "x2": 1000, "y2": 250,
                                        "copy": True}])
    assert any("outside the sheet frame" in w for w in far.get("warnings", [])), far.get("warnings")


def test_stamp_code_is_not_doubled_and_read_only_variables_and_insert_keys_are_refused(be, opened, tmp_path):
    """Protocol 51 (lessons 31, 32): doc_code «СБ» on a designation already ending with «СБ» went ok as «…СБ СБ»;
    variables_set on a document open read-only changed it in memory, ok; an insert's unknown key was dropped, ok (now
    `variables` is a key of its own)."""
    from kompas_mcp.errors import Code, KompasMcpError
    ph, path = _plate(be, opened, tmp_path, name="stamp_p51")
    be.part_set_properties(ph, marking="ТСТ.303456.001СБ", name="Узел")
    ph = be.doc_save(ph)["document"]["doc"]
    opened[-1] = ph
    dh = be.doc_create("drawing")["document"]["doc"]
    opened.append(dh)
    dh = be.doc_save(dh, str(tmp_path / "stamp_p51.cdw"))["document"]["doc"]
    opened[-1] = dh
    be.drw_create_views(dh, path, ["front"], scale=1.0, x=100, y=150)
    with pytest.raises(KompasMcpError) as e:
        be.drw_set_stamp(dh, {"doc_code": "СБ"})
    assert e.value.code == Code.VALIDATION and "doubled" in e.value.message, e.value.message
    # a part open read-only: variables_set is refused
    be.doc_close(ph)
    opened.remove(ph)
    ro = be.doc_open(path, read_only=True)["document"]["doc"]
    opened.append(ro)
    with pytest.raises(KompasMcpError) as e2:
        be.variables_set(ro, [{"name": "zz", "value": 1}])
    assert e2.value.code == Code.VALIDATION and "read-only" in e2.value.message
    # an insert key the call does not know
    fr = tmp_path / "x.frw"
    fr.write_bytes(b"x")  # kompas-closed: a dummy file, only its name is checked before anything is drawn
    with pytest.raises(KompasMcpError) as e3:
        be.drw_draw(dh, 0, [{"type": "insert", "file": str(fr), "x": 100, "y": 100, "rename": "y"}])
    assert e3.value.code == Code.VALIDATION and "rename" in e3.value.message
    # a file that is no fragment: an error, not a modal box («Ошибка открытия файла» hung a live run, 01.12)
    with pytest.raises(KompasMcpError) as e4:
        be.drw_draw(dh, 0, [{"type": "insert", "file": str(fr), "x": 100, "y": 100}])
    assert e4.value.code != Code.VALIDATION, e4.value
    assert not be.modal_dialog(), be.modal_dialog()


def test_spec_attach_of_a_drawing_makes_its_documentation_row(be, opened, tmp_path):
    """Protocols 49-51 and 44 (lesson 7 steps 8, 33, 37): spec_edit(attach=[assembly drawing]) was ok and the
    specification had no «Документация» row; now a «Документация» object with the drawing attached is made, and it
    fills itself from the drawing's title block (s195). Attached again — no second row. The title block of the .spw
    is written (it answered COM 0x80004002)."""
    _, pp = _plate(be, opened, tmp_path, name="plate_a_p52")
    ah = be.doc_create("assembly")["document"]["doc"]
    opened.append(ah)
    be.asm_add_component(ah, pp, fixed=True)
    be.part_set_properties(ah, marking="АБВГ.301261.052", name="Узел")
    ap = str(tmp_path / "asm_a_p52.a3d")
    ah = be.doc_save(ah, ap)["document"]["doc"]
    opened[-1] = ah
    dh = be.doc_create("drawing")["document"]["doc"]
    opened.append(dh)
    be.drw_create_views(dh, ap, ["front"], x=100, y=180)
    be.drw_set_stamp(dh, {"doc_code": "СБ", "doc_name": "Сборочный чертеж"})
    cp = str(tmp_path / "asm_a_p52.cdw")
    dh = be.doc_save(dh, cp)["document"]["doc"]
    opened[-1] = dh
    sp = str(tmp_path / "spec_a_p52.spw")
    sh = be.spec_create(ah, sp)["document"]["doc"]
    opened.append(sh)
    r = be.spec_edit(sh, attach=[cp])
    row = r["documentation_rows"][0]
    assert row["designation"] == "АБВГ.301261.052 СБ" and "Сборочный чертеж" in row["name"], r
    assert row["id"] in r["added"] and not r.get("warnings"), r
    docs = [x for x in be.spec_read(sh).get("free_rows", []) if x.get("section") == "Документация"]
    assert [x["designation"] for x in docs] == ["АБВГ.301261.052 СБ"], docs
    r = be.spec_edit(sh, attach=[cp])
    assert "documentation_rows" not in r and any("already has" in w for w in r.get("warnings", [])), r
    st = be.drw_set_stamp(sh, {"name": "Узел-тест"})
    assert st["after"]["name"] == "Узел-тест" and not st["associative_drawing"], st
    # s195c: a specification closed while a drawing of its assembly is open makes KOMPAS ask «Перестроить чертеж?»
    # a moment later — doc_close says so, and the next call answers the box «Да» (the user's decision 26.11)
    c = be.doc_close(sh, discard_changes=True)
    opened.remove(sh)
    assert c.get("rebuilt_in_memory") or any("Перестроить чертеж" in w for w in c.get("warnings", [])), c
    import time
    t0 = time.monotonic()
    while not be.modal_dialog() and time.monotonic() - t0 < 3:   # the box comes 0.5–1 s after the close
        time.sleep(0.1)  # perf-ok: polls for KOMPAS's asynchronous box, up to 3 s
    be.doc_close(dh, discard_changes=True)                       # its modal guard answers the box «Да»
    opened.remove(dh)


def test_spec_create_numbers_in_row_order_are_not_called_provisional(be, opened, tmp_path):
    """Protocols 49, 50: spec_create's numbers were not those after the next change and save (13 = M8, 14 = M12, then
    the other way round). The answer is checked: numbers in the order of the rows say nothing, and what spec_create and
    a specification read after the file is closed and opened again give is the same."""
    files = []
    for i, name in enumerate(("Болт M12x40 DIN 933", "Болт M8x25 DIN 933", "Шайба 12 DIN 127", "Шайба 8 DIN 127")):
        d = be.doc_create("part")["document"]["doc"]
        sk = be.sketch_create(d, "XY", [{"type": "circle", "xc": 0, "yc": 0, "r": 4}])["created"][0]
        be.part_extrude(d, sk, depth=10)
        be.part_set_properties(d, name=name)
        be.part_spec_section(d, "standard")
        p = str(tmp_path / f"std{i}_p53.m3d")
        be._resolve(be.doc_save(d, p)["document"]["doc"])[0].Close(0)
        files.append(p)
    ah = be.doc_create("assembly")["document"]["doc"]
    opened.append(ah)
    for i, p in enumerate(files):
        be.asm_add_component(ah, p, fixed=i == 0)
    ah = be.doc_save(ah, str(tmp_path / "asm_p53.a3d"))["document"]["doc"]
    opened[-1] = ah
    sp = str(tmp_path / "spec_p53.spw")
    r = be.spec_create(ah, sp)
    sh = r["document"]["doc"]
    opened.append(sh)
    assert not any("position numbers" in w for w in r.get("warnings", [])), r.get("warnings")
    want = [(x["name"], x["position"]) for x in r["rows"]]
    assert len(want) == 4 and [int(p) for _, p in want] == sorted(int(p) for _, p in want), want
    assert not any("position numbers" in w for w in be.spec_read(sh).get("warnings", []))
    be.doc_close(sh)
    opened.remove(sh)
    again = be.doc_open(sp, read_only=True)["document"]["doc"]
    opened.append(again)
    assert [(x["name"], x["position"]) for x in be.spec_read(again)["rows"]] == want


def test_spec_create_rereads_after_one_more_save_when_the_numbers_are_out_of_order(be, opened, tmp_path, monkeypatch):
    """Protocols 49, 50: the stale numbering itself cannot be made on demand (it came with catalogue fasteners), so the
    first reading is made stale here (a row order the protocols recorded): spec_create rebuilds and saves once more and
    reads again — the settled rows are returned with no word; when the numbers stay out of order the answer says so."""
    _, pp = _plate(be, opened, tmp_path, name="plate_q_p53")
    ah = be.doc_create("assembly")["document"]["doc"]
    opened.append(ah)
    be.asm_add_component(ah, pp, fixed=True)
    ah = be.doc_save(ah, str(tmp_path / "asm_q_p53.a3d"))["document"]["doc"]
    opened[-1] = ah
    real = be._spec_rows
    stale = [{"section": "Стандартные изделия", "position": p, "name": n, "quantity": 1}
             for p, n in (("14", "Болт M12"), ("13", "Болт M8"))]
    calls = []

    def once(d):
        calls.append(1)
        return (stale, "xlsx") if len(calls) == 1 else real(d)
    monkeypatch.setattr(be, "_spec_rows", once)
    r = be.spec_create(ah, str(tmp_path / "spec_q_p53.spw"))
    opened.append(r["document"]["doc"])
    assert len(calls) == 2 and r["rows"][0]["name"] != "Болт M12" and not any(
        "position numbers" in w for w in r.get("warnings", [])), (calls, r)
    monkeypatch.setattr(be, "_spec_rows", lambda d: (stale, "xlsx"))
    r2 = be.spec_create(ah, str(tmp_path / "spec_q2_p53.spw"))
    opened.append(r2["document"]["doc"])
    assert any("position numbers are not in the order" in w and "Болт M8 (13 after 14)" in w
               for w in r2.get("warnings", [])), r2.get("warnings")


def _rounded_block(be, opened, tmp_path, name="blk_tan"):
    """40 x 30 x 20 with the vertical edges rounded R5: its side views have tangent lines, a face-on one has none."""
    h = be.doc_create("part")["document"]["doc"]
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 40, "h": 30, "fillet": 5}])["created"][0]
    be.part_extrude(h, sk, depth=20)
    path = str(tmp_path / f"{name}.m3d")
    h = be.doc_save(h, path)["document"]["doc"]
    opened.append(h)
    return path


def _drawing(be, opened):
    dh = be.doc_create("drawing")["document"]["doc"]
    opened.append(dh)
    return dh


def _view_facts(be, dh):
    """What the standard set looks like: name, place, scale, link, objects - per view number."""
    from kompas_mcp.backends.com_base import cast
    d = be._resolve(dh)[0]
    coll = be._views(d)
    out = {}
    for i in range(coll.Count):
        v = cast(coll.View(i), "IView")
        if v.ViewType == 0:
            continue
        a = cast(coll.View(i), "IAssociationView")
        out[int(v.Number)] = {"name": str(v.Name), "x": round(v.X, 3), "y": round(v.Y, 3), "scale": v.Scale,
                              "link": bool(a.ProjectionLink), "objects": int(v.ObjectCount)}
    return out


def test_protocol42_tangent_edges_at_creation_keep_the_layout_and_show_on_every_view(be, opened, tmp_path):
    """Protocol/R3 blocker 2 (s169c-d): drw_create_views(tangent_edges=true) makes the standard set by API5
    ksCreateSheetStandartViews - the same numbers, names, places and links as AddStandartViews for all seven sides and
    for a main view of another side, with the tangent lines read back True on EVERY view (the linked and iso ones
    refuse the flag later) and more lines on the views that see a rounded edge from the side."""
    path = _rounded_block(be, opened, tmp_path)
    cases = [(["front", "rear", "top", "bottom", "left", "right", "iso"], "front"),
             (["front", "left", "top", "iso"], "front"),                 # not in the canonical order of the bits
             (["front", "top", "left"], "bottom"), (["front", "left"], "right")]
    for views, main in cases:
        plain, tang = _drawing(be, opened), _drawing(be, opened)
        r0 = be.drw_create_views(plain, path, views, scale=1.0, x=60, y=160, main=main)
        r1 = be.drw_create_views(tang, path, views, scale=1.0, x=60, y=160, main=main, tangent_edges=True)
        f0, f1 = _view_facts(be, plain), _view_facts(be, tang)
        # the views of a set are numbered in the order of the sides (front, rear, top, bottom, left, right, iso) on
        # both paths; the names carry the number, so only the main one is compared
        for k, (m0, m1) in enumerate(zip(r0["views"], r1["views"], strict=True)):
            a, b = f0[m0["number"]], f1[m1["number"]]
            keys = ("x", "y", "scale", "link")
            assert {x: a[x] for x in keys} == {x: b[x] for x in keys}, (views, main, views[k], a, b)
            assert k or a["name"] == b["name"], (a, b)
        assert len(f0) == len(f1) == len(views)
        assert all(m["tangent_edges"] is True for m in r1["views"]), r1["views"]
        assert not [w for w in r1.get("warnings", []) if "NOT on" in w], r1
        assert "tangent_edges" not in r0["views"][0]
        assert sum(f["objects"] for f in f1.values()) > sum(f["objects"] for f in f0.values()), (views, main)
    # auto scale and the default placement go through the same path
    d3 = _drawing(be, opened)
    r = be.drw_create_views(d3, path, ["front", "top", "left"], scale="auto", tangent_edges=True)
    assert all(m["tangent_edges"] is True for m in r["views"]), r["views"]


def test_protocol42_tangent_edges_on_an_existing_view(be, opened, tmp_path):
    """Protocol/R3 blocker 2: drw_view_edit(tangent_edges=...) - taken, read back and the objects counted on a view on
    its own and on the main view of a set (and put back off); refused with the way out on the projection-linked and
    iso views of a standard set (they read the old value back)."""
    path = _rounded_block(be, opened, tmp_path, "blk_tan2")
    dh = _drawing(be, opened)
    be.drw_create_views(dh, path, ["top"], scale=1.0, x=60, y=160, alone=True)
    n = next(iter(_view_facts(be, dh)))
    o0 = _view_facts(be, dh)[n]["objects"]
    r = be.drw_view_edit(dh, n, tangent_edges=True)
    assert r["tangent_edges"] == {"before": False, "after": True}, r
    assert r["objects"]["after"] > o0 == r["objects"]["before"], r
    assert all("put back" in w for w in r.get("warnings", [])), r      # the rewrite resets the centre lines: put back
    r = be.drw_view_edit(dh, n, tangent_edges=False)
    assert r["tangent_edges"] == {"before": True, "after": False} and r["objects"]["after"] == o0, r
    # the main view of a standard set takes it, the others of the set do not
    sd = _drawing(be, opened)
    vs = be.drw_create_views(sd, path, ["front", "top", "left", "iso"], scale=1.0, x=60, y=160)["views"]
    r = be.drw_view_edit(sd, vs[0]["number"], tangent_edges=True)
    assert r["tangent_edges"]["after"] is True and any("as many objects" in w for w in r["warnings"]), r   # face-on
    for v in vs[1:]:
        before = _view_facts(be, sd)[v["number"]]
        with pytest.raises(Exception, match="did not take tangent_edges") as e:
            be.drw_view_edit(sd, v["number"], tangent_edges=True)
        assert "drw_create_views" in e.value.hint
        assert _view_facts(be, sd)[v["number"]] == before
    with pytest.raises(Exception, match="go alone"):
        be.drw_view_edit(sd, vs[0]["number"], tangent_edges=True, scale=0.5)
    with pytest.raises(Exception, match="not a view of a model"):
        be.drw_view_edit(sd, 0, tangent_edges=True)


def test_protocol42_tangent_edges_write_leaves_the_rest_of_the_view_as_it_was(be, opened, tmp_path):
    """Protocol/R3 blocker 2: the API5 rewrite of the view parameters must not change the name, the heading, hidden
    lines, centre lines, the scale, the place or an associative dimension of the view."""
    from kompas_mcp.backends.com_base import cast, try_cast
    path = _rounded_block(be, opened, tmp_path, "blk_tan3")
    dh = _drawing(be, opened)
    be.drw_create_views(dh, path, ["top"], scale=2.0, x=100, y=160, alone=True)
    n = next(iter(_view_facts(be, dh)))
    be.drw_view_edit(dh, n, hidden_lines=True)
    be.drw_add_dimension(dh, n, [{"kind": "linear", "p1": [0, 0, 0], "p2": [40, 0, 0]}])

    def state():
        d = be._resolve(dh)[0]
        v = be._views(d).ViewByNumber(n)
        a, iv = cast(v, "IAssociationView"), cast(v, "IView")
        des = try_cast(v, "IViewDesignation")
        row = next(x for x in be.drw_read(dh)["views"] if x["number"] == n)
        return {"name": str(iv.Name), "scale": iv.Scale, "x": round(iv.X, 4), "y": round(iv.Y, 4), "angle": iv.Angle,
                "hidden": bool(a.HiddenLinesVisible), "centre": bool(a.CenterLinesVisible),
                "link": bool(a.ProjectionLink),
                "heading": None if des is None else (des.ShowName, des.ShowScale, des.ShowAngle),
                "dims": [(x["kind"], x["value"], x["associative"]) for x in row["dimensions"]]}
    before = state()
    assert before["dims"] and before["hidden"] and before["centre"], before
    r = be.drw_view_edit(dh, n, tangent_edges=True)
    assert state() == before, (before, state(), r)
    assert [w for w in r.get("warnings", []) if "reset" in w] == [
        "KOMPAS reset CenterLinesVisible when it rewrote the view parameters; put back"], r   # only this one is reset


def test_protocol42_tangent_edges_on_a_flat_pattern(be, opened, tmp_path):
    """Protocol/R3 blocker 2 (protocol 34 said the rewrite drops the flat pattern): a flat pattern made with
    tangent_edges keeps Unfold and the bend lines; one edited afterwards is put back unfolded."""
    from kompas_mcp.backends.com_base import cast
    h = be.doc_create("part")["document"]["doc"]
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 100, "h": 60}])["created"][0]
    be.part_sheet_metal(h, "body", sketch=sk, thickness=2, radius=2, k_factor=0.4)
    edge = be.select(h, {"kind": "edge", "at": [50, 60, 2], "expect_count": 1})["candidates"][0]["topo"]
    be.part_sheet_metal(h, "bend", edges=[edge], length=20, angle=90)
    top = be.select(h, {"kind": "face", "at": [50, 30, 0], "expect_count": 1})["candidates"][0]["topo"]
    be.part_sheet_metal(h, "unfold", face=top)
    be.part_sheet_metal(h, "unfold", unfold=False)
    path = str(tmp_path / "flat_tan.m3d")
    h = be.doc_save(h, path)["document"]["doc"]
    opened.append(h)

    def flat_facts(dh, n):
        a = cast(be._views(be._resolve(dh)[0]).ViewByNumber(n), "IAssociationView")
        return bool(a.Unfold), bool(a.BendLinesVisible), int(cast(a, "IView").ObjectCount)
    d1, d2 = _drawing(be, opened), _drawing(be, opened)
    r1 = be.drw_create_views(d1, path, ["flat"], scale=1.0, x=60, y=150, alone=True)
    n1 = r1["views"][0]["number"]
    off = flat_facts(d1, n1)
    r2 = be.drw_create_views(d2, path, ["flat"], scale=1.0, x=60, y=150, alone=True, tangent_edges=True)
    n2 = r2["views"][0]["number"]
    assert r2["views"][0]["tangent_edges"] is True and r2["views"][0]["name"] == "Развертка", r2
    on = flat_facts(d2, n2)
    assert on[0] and on[1] and on[2] >= off[2], (off, on)
    r3 = be.drw_view_edit(d1, n1, tangent_edges=True)               # the other way: edited afterwards
    assert r3["tangent_edges"]["after"] is True, r3
    assert flat_facts(d1, n1)[:2] == (True, True), r3
    assert flat_facts(d1, n1)[2] >= off[2], (off, flat_facts(d1, n1), r3)


def test_protocol42_parametric_mode_is_a_switch_read_back_and_kept_in_the_file(be, opened, tmp_path):
    """Protocol/R3 blocker 3 (s170): drw_view_edit(view=0, parametric=...) writes IKompasDocument2D1.ParametricMode and
    reads it back; inspect_model (drw_read) reports it; it is kept in the saved file; a fragment takes it too; it
    gates nothing for the API - a driving size works with it off (what the description says, no more)."""
    from kompas_mcp.backends.com_base import as_list, cast
    dh = _drawing(be, opened)
    assert be.drw_read(dh)["parametric_mode"] is False                  # a new sheet: off
    r = be.drw_view_edit(dh, 0, parametric=True)
    assert r["parametric"] == {"before": False, "after": True}, r
    assert be.drw_read(dh)["parametric_mode"] is True
    with pytest.raises(Exception, match="view=0"):
        be.drw_view_edit(dh, 1, parametric=True)
    with pytest.raises(Exception, match="go alone"):
        be.drw_view_edit(dh, 0, parametric=True, tangent_edges=True)
    dh2 = be.doc_save(dh, str(tmp_path / "pm_on.cdw"))["document"]["doc"]
    opened.append(dh2)
    be.doc_close(dh2)
    dh3 = be.doc_open(str(tmp_path / "pm_on.cdw"), read_only=False)["document"]["doc"]
    opened.append(dh3)
    assert be.drw_read(dh3)["parametric_mode"] is True, "the switch is not kept in the file"
    r = be.drw_view_edit(dh3, 0, parametric=False)
    assert r["parametric"] == {"before": True, "after": False}, r
    # a driving size with the switch off: a changed variable still moves the geometry
    sheet = _drawing(be, opened)
    pts = [(100, 100), (160, 100), (160, 140), (100, 140)]
    g = be.drw_draw(sheet, 0, [{"type": "line", "x1": a[0], "y1": a[1], "x2": b[0], "y2": b[1]}
                               for a, b in zip(pts, pts[1:] + pts[:1], strict=True)])["drawn"]
    s = [x["ref"] for x in g]
    cons = [{"type": "constraint", "kind": "fix", "of": [s[0]], "index": 0}]
    cons += [{"type": "constraint", "kind": k, "of": [s[i]]} for i, k in ((0, "horizontal"), (1, "vertical"),
                                                                           (2, "horizontal"), (3, "vertical"))]
    cons += [{"type": "constraint", "kind": "coincident", "of": [s[i], s[(i + 1) % 4]], "index": [1, 0]}
             for i in range(4)]
    be.drw_draw(sheet, 0, cons)
    be.drw_draw(sheet, 0, [{"type": "dim_linear", "x1": 100, "y1": 100, "x2": 160, "y2": 100, "x3": 130, "y3": 85,
                            "orientation": "horizontal", "variable": "w", "value": 100}])
    be.drw_view_edit(sheet, 0, parametric=False)
    d = be._resolve(sheet)[0]
    k1 = cast(d, "IKompasDocument2D1")
    cast(k1.Variable(False, "w"), "IVariable7").Expression = "150"
    k1.UpdateVariables()
    k1.RebuildDocument()
    seg = next(o for o in as_list(cast(be._views(d).ViewByNumber(0), "IDrawingContainer").Objects(1))
               if cast(o, "IDrawingObject").Reference == s[0])
    assert round(cast(seg, "ILineSegment").X2 - cast(seg, "ILineSegment").X1, 3) == 150.0
    # a fragment
    fh = be.doc_create("fragment")["document"]["doc"]
    opened.append(fh)
    assert be.drw_read(fh)["parametric_mode"] is False
    assert be.drw_view_edit(fh, 0, parametric=True)["parametric"]["after"] is True


# ---- R3 blocker 46 (lessons 13, 34/7 «Корпус листовой»; spike s171) ---------------------------------------------


def test_a_drawing_operation_switches_the_window_once_with_another_document_in_front(be, opened, tmp_path,
                                                                                    monkeypatch):
    """Perf 53344e7 P2: every helper switched the window itself (two switches per call; drw_add_positions over six
    views made twelve). The operation now takes the drawing once and puts the user's document back at its end."""
    from kompas_mcp.backends.com import ComBackend
    from kompas_mcp.backends.com_base import cast
    ph, path = _plate(be, opened, tmp_path, name="front_p52")
    dh = be.doc_create("drawing")["document"]["doc"]
    dh = be.doc_save(dh, str(tmp_path / "front_p52.cdw"))["document"]["doc"]
    opened.append(dh)
    be.drw_create_views(dh, path, ["front", "top", "left"], scale=1.0, x=100, y=170)
    d, _ = be._resolve(dh)
    part, _ = be._resolve(ph)
    cast(part, "IKompasDocument").Active = True                     # the user works in the part
    real = ComBackend._reactivate
    switches: list[int] = []

    def counting(prev, dd):
        if prev is not None and prev.Reference != dd.Reference:
            switches.append(1)
        return real(prev, dd)
    monkeypatch.setattr(ComBackend, "_reactivate", staticmethod(counting))
    be.drw_view_edit(dh, 1, x=105.0)
    assert len(switches) == 1, switches                             # once for the whole operation
    assert be.app().ActiveDocument.Reference == part.Reference      # and the part is in front again
