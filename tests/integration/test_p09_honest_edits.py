"""Live, plan 09 wave П1 (false success): an edit that breaks the model is refused and the model is really as before;
a refused call never removes an older feature; batch cuts are checked like single ones. Only our own temporary
documents. Cases come from the tutorial protocols 02, 06, 10 (docs/research/09-designer-quality/tutorials)."""

import os

import pytest

pytestmark = [pytest.mark.kompas,
              pytest.mark.skipif(os.environ.get("KOMPAS_INTEGRATION") != "1", reason="KOMPAS_INTEGRATION!=1")]


@pytest.fixture(scope="module")
def be():
    from kompas_mcp.backends.com import ComBackend
    return ComBackend(gen=109)


@pytest.fixture
def box(be):
    """50×30×10 plate from a parametric rectangle (L1, L2), open-top shell 4 mm."""
    h = be.doc_create("part")["document"]["doc"]
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 50, "h": 30}], parametric=True,
                          auto_dimensions=True)["created"][0]
    ex = be.part_extrude(h, sk, depth=10)["created"][0]
    top = be.select(h, {"kind": "face", "surface_type": "plane", "extreme": "max_z", "expect_count": 1})
    be.part_shell(h, [top["candidates"][0]["topo"]], 4)
    yield h, sk, ex
    try:
        be._resolve(h)[0].Close(0)
    except Exception:  # noqa: BLE001
        pass


def _state(be, h):
    d, _ = be._resolve(h)
    d3, part = be._top_part(d)
    return (be._snapshot_names(h), round(be._fresh_mass(d3, part)["volume_mm3"], 3), be._invalid_names(part),
            {v["name"]: v["expression"] for v in be.variables_list(h)["variables"]})


def test_sketch_value_that_breaks_the_shell_is_refused_and_restored(be, box):
    from kompas_mcp.errors import KompasMcpError
    h, sk, _ = box
    s0 = _state(be, h)
    with pytest.raises(KompasMcpError, match="breaks") as e:
        be.feature_set(h, sk, {"L2": 6})
    assert e.value.code == "VERIFY_FAILED"
    assert _state(be, h) == s0


def test_variable_that_breaks_the_shell_is_refused_and_restored(be, box):
    """Gaps А1/А5: variables_set answered ok on a broken feature; values are not in Undo."""
    from kompas_mcp.errors import KompasMcpError
    h, sk, _ = box
    be.variables_set(h, [{"name": "W", "value": 30}])
    be.variables_set(h, [{"name": "L2", "obj": sk, "expr": "W"}])
    s0 = _state(be, h)
    with pytest.raises(KompasMcpError, match="breaks") as e:
        be.variables_set(h, [{"name": "W", "value": 6}])
    assert e.value.code == "VERIFY_FAILED", e.value
    assert _state(be, h) == s0
    be.variables_set(h, [{"name": "W", "value": 40}])                    # a good value still goes through
    assert _state(be, h)[3]["W"] in ("40.0", "40")


def test_edit_that_leaves_a_cut_outside_the_material_is_refused(be):
    """Gap А2 (protocol 10, change 5): KOMPAS keeps the cut valid, the edit answered ok."""
    from kompas_mcp.errors import KompasMcpError
    h = be.doc_create("part")["document"]["doc"]
    try:
        sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 50, "h": 30}], parametric=True,
                              auto_dimensions=True)["created"][0]
        be.part_extrude(h, sk, depth=10)
        hole = be.sketch_create(h, "XY", [{"type": "circle", "xc": 42, "yc": 15, "r": 3}])["created"][0]
        be.part_extrude(h, hole, op="cut", through=True, direction="both")
        s0 = _state(be, h)
        with pytest.raises(KompasMcpError, match="no longer touches the material"):
            be.feature_set(h, sk, {"L1": 30})
        assert _state(be, h) == s0
        be.feature_set(h, sk, {"L1": 60})                                  # the hole stays inside: fine
        # plan 09 П.1 rest (lesson 10, s62): a blind cut as deep as the plate goes through it; a thicker plate gave
        # it a floor silently. A pocket that had a floor and a through-all cut are not named.
        plate = be.sketch_create(h, "XY", [{"type": "rect", "x": 100, "y": 0, "w": 60, "h": 40}])["created"][0]
        boss = be.part_extrude(h, plate, depth=10)["created"][0]
        for spec, kw in ((dict(xc=115, yc=20, r=4), {"depth": 10}), (dict(xc=145, yc=20, r=4), {"depth": 4}),
                         (dict(xc=130, yc=8, r=3), {"through": True}),
                         (dict(xc=130, yc=30, r=3), {"depth": 10})):
            c = be.sketch_create(h, "XY", [{"type": "circle", **spec}])["created"][0]
            try:
                be.part_extrude(h, c, op="cut", **kw)
            except KompasMcpError:
                be.part_extrude(h, c, op="cut", direction="reverse", **kw)
        s1 = _state(be, h)
        with pytest.raises(KompasMcpError, match="now has a floor") as e:
            be.feature_set(h, boss, {"depth": 12})
        assert str(e.value).count("now has a floor") == 2, e.value                   # the two 10 mm cuts only
        # protocol 52: through=true first cut a whole lug of the Вилка away — the depth from the size comes first
        assert "tie its depth to the changed size" in str(e.value) and "ALL material" in str(e.value), e.value
        assert _state(be, h) == s1
    finally:
        be._resolve(h)[0].Close(0)


def test_inner_thread_needs_the_tapping_drill_bore(be):
    """Plan 09 П.4 / gap А11 (protocol 11): an inner M50×1,5 was accepted on a Ø50 bore — no metal to cut in."""
    from kompas_mcp.errors import KompasMcpError
    h = be.doc_create("part")["document"]["doc"]
    try:
        sk = be.sketch_create(h, "XY", [{"type": "rect", "x": -50, "y": -50, "w": 100, "h": 100}])["created"][0]
        be.part_extrude(h, sk, depth=20)
        def top():
            return be.select(h, {"kind": "face", "surface_type": "plane", "extreme": "max_z", "expect_count": 1}
                             )["candidates"][0]["topo"]
        be.part_hole(h, top(), at=[-20, 0], diameter=20, through=True)                       # Ø20 = d of M20×1,5
        be.part_hole(h, top(), at=[25, 0], diameter=18.376, through=True)                  # d1 of M20×1,5
        def bore(radius):
            return next(c["topo"] for c in be.select(h, {"kind": "face", "surface_type": "cylinder"})["candidates"]
                        if abs(c["radius_mm"] - radius) < 1e-6)
        s0 = _state(be, h)
        with pytest.raises(KompasMcpError, match="needs a bore of Ø18.376"):
            be.part_thread_rib_draft(h, "thread", face=bore(10), thread="M20x1.5")
        assert _state(be, h) == s0
        r = be.part_thread_rib_draft(h, "thread", face=bore(9.188), thread="M20x1.5")
        assert r["created"]
    finally:
        be._resolve(h)[0].Close(0)


def test_drawing_edits_are_all_or_nothing_and_say_what_moved(be, tmp_path):
    """Plan 09 П.5: drw_view_edit wrote y and refused x of a view in projection link (gap А12, protocols 08, 12);
    moving the front view moved the side view silently (А13); a long TT line wrapped by KOMPAS read back as a
    failure (А12, protocol 06)."""
    from kompas_mcp.errors import KompasMcpError
    hs = []
    try:
        h = be.doc_create("part")["document"]["doc"]
        sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 120, "h": 80}])["created"][0]
        be.part_extrude(h, sk, depth=40)
        h = be.doc_save(h, str(tmp_path / "plate.m3d"))["document"]["doc"]
        hs.append(h)
        dh = be.doc_create("drawing")["document"]["doc"]
        hs.append(dh)
        nums = [v["number"] for v in
                be.drw_create_views(dh, str(tmp_path / "plate.m3d"), ["front", "top", "left"])["views"]]
        front, top = nums[0], nums[1]
        r = be.drw_view_edit(dh, front, y=be.drw_view_edit(dh, front, name="Главный")["after"]["y"] + 10)
        assert r.get("also_moved"), r                                     # the views in projection link follow
        before = be.drw_view_edit(dh, top, name="Сверху")["after"]
        with pytest.raises(KompasMcpError) as e:                         # x of a view under the front one: refused
            be.drw_view_edit(dh, top, x=before["x"] + 30, y=before["y"] - 5)
        assert e.value.code == "VERIFY_FAILED" and e.value.changed == "no", e.value
        assert "x" in e.value.details["wanted_vs_read"]
        now = e.value.details["now"]
        assert abs(now["x"] - before["x"]) < 1e-6 and abs(now["y"] - before["y"]) < 1e-6, now
        long = ("1. Неуказанные предельные отклонения размеров: валов h14, отверстий H14, остальных ±IT14/2 "
                "по ГОСТ 30893.1-2002.")
        r = be.drw_tech_requirements(dh, [long, "2. Острые кромки притупить."])
        assert r["after"][0] == long and "wrapped" in r.get("note", ""), r
        # plan 09 Х.5: lines=[] removes the TT (it was taken for «nothing given»)
        r = be.drw_tech_requirements(dh, [])
        assert r["after"] == [] and r["before"], r
        from kompas_mcp.backends.com import cast
        assert not cast(be._resolve(dh)[0], "IDrawingDocument").TechnicalDemand.IsCreated
    finally:
        from kompas_mcp.backends.com import cast
        for d in sorted((be._resolve(x)[0] for x in hs), key=lambda d: cast(d, "IKompasDocument").DocumentType
                        not in (1, 3)):
            try:
                d.Close(0)
            except Exception:  # noqa: BLE001
                pass


def test_rebuild_prompt_is_not_provoked_and_is_answered_on_open(be, tmp_path):
    """Plan 09 П.8 (protocols 06, 07): reading a model with its drawing open changed the model for KOMPAS (the МЦХ
    refresh) — «Перестроить чертеж?» stopped the work (Б1); doc_open of a drawing whose model changed hung for
    120 s (Б2); drw_rebuild then refused it for «unsaved changes» (Б3)."""
    from kompas_mcp.backends.com import cast
    hs = []
    try:
        m = be.doc_create("part")["document"]["doc"]
        sk = be.sketch_create(m, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 60, "h": 40}])["created"][0]
        ex = be.part_extrude(m, sk, depth=10)["created"][0]
        mp = str(tmp_path / "block.m3d")
        m = be.doc_save(m, mp)["document"]["doc"]
        hs.append(m)
        dh = be.doc_create("drawing")["document"]["doc"]
        be.drw_create_views(dh, mp, ["front", "top"])
        dp = str(tmp_path / "block.cdw")
        dh = be.doc_save(dh, dp)["document"]["doc"]
        hs.append(dh)
        d3, part = be._top_part(be._resolve(m)[0])
        stamp = cast(part, "IFeature7").UpdateStamp
        for _ in range(2):                                             # Б1: reads leave the model as it is
            v = be.inspect_model(m, ["mass"])["mass"]["volume_mm3"]
            assert v == pytest.approx(60 * 40 * 10, rel=1e-9)
        assert cast(part, "IFeature7").UpdateStamp == stamp
        be.feature_set(m, be.inspect_model(m, ["tree"])["tree"][-1]["obj"], {"depth": 20})   # a real change
        assert be.inspect_model(m, ["mass"])["mass"]["volume_mm3"] == pytest.approx(60 * 40 * 20, rel=1e-9)
        be.doc_save(m, mp)
        be._resolve(dh)[0].Close(0)                                    # the drawing still shows depth 10
        hs.remove(dh)
        r = be.doc_open(dp, read_only=False)                           # Б2: no 120 s wait on «Перестроить?»
        dh = r["document"]["doc"]
        hs.append(dh)
        assert be.modal_dialog() is None
        rb = be.drw_rebuild(dh)                                        # Б3: no «unsaved changes» refusal
        assert rb["document"]["doc"]
        hs[-1] = dh = rb["document"]["doc"]
        assert ex
        # Т.6 (lesson 7, gap 9): an assembly's drawing open, a part of it changed, saved and CLOSED while active —
        # KOMPAS made the drawing active after Close returned and asked «Перестроить чертеж?» with nobody to answer
        # (a bare Close(0) leaves the box, probe 24.11); doc_close answers «Да», in memory (the user, 24.11.2026)
        a = be.doc_create("assembly")["document"]["doc"]
        hs.append(a)
        be.asm_add_component(a, mp)
        ap = str(tmp_path / "asm.a3d")
        hs[-1] = a = be.doc_save(a, ap)["document"]["doc"]
        ad = be.doc_create("drawing")["document"]["doc"]
        hs.append(ad)
        be.drw_create_views(ad, ap, ["front"])
        hs[-1] = be.doc_save(ad, str(tmp_path / "asm.cdw"))["document"]["doc"]
        be.feature_set(m, be.inspect_model(m, ["tree"])["tree"][-1]["obj"], {"depth": 30})
        be.doc_save(m, mp)
        cast(be._resolve(m)[0], "IKompasDocument").Active = True
        r = be.doc_close(m)
        hs.remove(m)
        assert be.modal_dialog() is None, be.modal_dialog()
        # the drawing KOMPAS made active next asked (block.cdw or asm.cdw, both show the changed part) and was
        # answered «Да» through UI Automation (com_uia, the user's decision 26.11.2026)
        assert len(r.get("rebuilt_in_memory", [])) == 1 and set(r["rebuilt_in_memory"]) <= {"block.cdw", "asm.cdw"}, r
    finally:
        for h in reversed(hs):            # doc_close: a bare Close(0) here would leave the box itself
            try:
                be.doc_close(h, discard_changes=True)
            except Exception:  # noqa: BLE001
                pass


def test_deleting_a_sketch_under_an_operation_is_refused(be, box):
    """Gap А3: the extrusion and the body went with the sketch, the receipt looked ordinary."""
    from kompas_mcp.errors import KompasMcpError
    h, sk, _ = box
    s0 = _state(be, h)
    with pytest.raises(KompasMcpError, match="also delete") as e:
        be.feature_delete(h, sk)
    assert "Элемент выдавливания:1" in e.value.details["also_deleted"]
    assert _state(be, h) == s0


def test_sketch_swap_that_kompas_ignores_is_an_error(be, box):
    from kompas_mcp.errors import KompasMcpError
    h, _, ex = box
    other = be.sketch_create(h, "XY", [{"type": "circle", "xc": 100, "yc": 0, "r": 10}])["created"][0]
    s0 = _state(be, h)
    with pytest.raises(KompasMcpError, match="kept the old sketch"):
        be.feature_set(h, ex, {"sketch": other})
    assert _state(be, h) == s0


def test_refused_sketch_never_removes_the_feature_before_it(be, box):
    """Gap А4: an unknown constraint kind left an empty sketch and Ctrl+Z took the extrusion before it."""
    from kompas_mcp.errors import KompasMcpError
    h, _, _ = box
    s0 = _state(be, h)
    for kw in ({"constraints": [{"type": "align_horizontal", "a": "e0"}]},
               {"dimensions": [{"type": "angle", "of": "e0"}]},
               {"dimensions": [{"type": "diameter", "of": "e0", "var": "L1"}]}):     # L1 is the rectangle's
        with pytest.raises(KompasMcpError) as e:
            be.sketch_create(h, "ZY", [{"type": "circle", "xc": 0, "yc": 0, "r": 3}], parametric=True, **kw)
        assert e.value.code == "VALIDATION", e.value
        assert _state(be, h) == s0
    with pytest.raises(KompasMcpError):                                   # fails after the sketch is added
        be.sketch_create(h, "ZY", [{"type": "spline??"}])
    assert _state(be, h) == s0


def test_batch_cut_beside_the_part_is_refused(be, box):
    """Gap А2: part_extrude checks that a cut removes material, batch did not."""
    from kompas_mcp.errors import KompasMcpError
    h, _, _ = box
    s0 = _state(be, h)
    with pytest.raises(KompasMcpError, match=r"ops\[1\].*shrink"):
        be.batch(h, [{"op": "sketch", "plane": "XY", "entities": [{"type": "circle", "xc": 300, "yc": 300, "r": 5}]},
                     {"op": "extrude", "sketch": "$0", "operation": "cut", "depth": 5}])
    assert _state(be, h) == s0
    r = be.batch(h, [{"op": "sketch", "plane": "XY", "entities": [{"type": "circle", "xc": 25, "yc": 15, "r": 3}]},
                     {"op": "extrude", "sketch": "$0", "operation": "cut", "depth": 5, "direction": "reverse"}])
    assert r["receipt"]["volume_delta_mm3"] < 0


def test_lesson_1_3_repass_false_successes(be, box):
    """Re-pass of lessons 1-3 (35): a formula with a name nobody knows was ok (the value stayed), a sketch among a
    pattern's features was ok and copied nothing of it, and a refused sketch_create(into) left its new objects and
    constraints in the sketch while the answer said «changed: no»."""
    h, sk, ex = box
    be.variables_set(h, [{"name": "kk", "value": 5.0}])
    be.variables_set(h, [{"name": "kk2", "expr": "kk * 2"}])             # known names: taken
    with pytest.raises(Exception, match="unknown variable") as e:
        be.variables_set(h, [{"name": "kk3", "expr": "vNOPE99 + 1"}])
    assert "vNOPE99" in str(e.value)
    assert "kk3" not in {v["name"] for v in be.variables_list(h)["variables"]}      # nothing was made
    # a formula may use a variable of a feature (a sketch's own L1), a function and a number with an exponent
    be.variables_set(h, [{"name": "kk4", "expr": "L1 + sqrt(4) + 1e1"}])
    with pytest.raises(Exception, match="not one") as e:
        be.part_pattern(h, "linear", [sk, ex], axis="X", count=2, step=60)
    assert "not_operations" in str(e.value) or "operations" in str(e.value)
    def n_entities():
        return be.variables_list(h, sk)["definition"]["sketch"]["entity_count"]
    n0 = n_entities()
    with pytest.raises(Exception, match="not at the sketch origin"):
        be.sketch_create(h, "XY", [{"type": "point", "id": "c", "x": 22, "y": 42}],
                         constraints=[{"type": "coincident", "a": "c:center", "b": "origin"}], into=sk)
    assert n_entities() == n0


def test_a_refused_sketch_leaves_the_handles_taken_before_it_good(be):
    """Pass 72 (lesson 20, A08 -> A09, A12 -> A13): a sketch_create refused for a wrong reference answered changed "no"
    - its sketch was deleted again, the tree as it was - yet the revision had moved twice and the face picked before
    it was STALE_REF in the next call. The tree back as it was keeps the revision and the handles."""
    h = be.doc_create("part")["document"]["doc"]
    try:
        _refused_sketch_keeps_handles(be, h)
    finally:
        be._resolve(h)[0].Close(0)


def _refused_sketch_keeps_handles(be, h):
    from kompas_mcp.errors import KompasMcpError
    be.part_extrude(h, be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 40, "h": 20}])["created"][0],
                    depth=10)
    top = be.select(h, {"kind": "face", "at": [20, 10, 10], "expect_count": 1})
    edge = be.select(h, {"kind": "edge", "at": [20, 0, 10], "expect_count": 1})["candidates"][0]["topo"]
    names = [x["name"] for x in be.inspect_model(h, ["tree"])["tree"]]
    with pytest.raises(KompasMcpError, match="unknown sketch reference"):
        be.sketch_create(h, top["candidates"][0]["topo"], name="Эскиз 2", model_points=True,
                         entities=[{"type": "polyline", "id": "p", "closed": True,
                                    "points": [[5, 5, 10], [15, 5, 10], [15, 15, 10], [5, 15, 10]]},
                                   {"type": "projection", "id": "q", "of": edge}],
                         constraints=[{"type": "collinear", "a": "p.0", "b": "q"},
                                      {"type": "h_align", "a": "p:0", "b": "origin"}])
    assert [x["name"] for x in be.inspect_model(h, ["tree"])["tree"]] == names      # nothing left of it
    r = be.sketch_create(h, top["candidates"][0]["topo"], [{"type": "rect", "x": 5, "y": 5, "w": 5, "h": 5}])
    assert r["created"], r
    assert be.select(h, {"kind": "face", "at": [20, 10, 10]})["revision"] > top["revision"]
