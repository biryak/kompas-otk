"""Live, ESKD practices plan 08 wave 1: the shaft hint of drw_create_views, a view on the title block, a scale out
of the ГОСТ 2.302 series, view names in the drawing review. Only our own temporary documents."""

import os

import pytest

pytestmark = [pytest.mark.kompas,
              pytest.mark.skipif(os.environ.get("KOMPAS_INTEGRATION") != "1", reason="KOMPAS_INTEGRATION!=1")]


@pytest.fixture(scope="module")
def be():
    from kompas_mcp.backends.com import ComBackend
    return ComBackend(gen=119)


def _close(be, handles):
    """Drawings first, then models: closing a model while another unsaved drawing stays open sometimes left KOMPAS
    asking «Изменена модель … Перестроить чертеж?» (live, in this module's teardown), which blocked the rest of
    the run."""
    import os
    import sys

    from kompas_mcp.backends.com import cast
    conf = next(m for m in list(sys.modules.values())       # tests/ is no package: the loaded live conftest
                if (getattr(m, "__file__", None) or "").endswith(os.path.join("integration", "conftest.py")))
    _notes = conf._notes
    docs = []
    for h in handles:
        try:
            docs.append(be._resolve(h)[0])
        except Exception as e:  # noqa: BLE001
            _notes.append(f"[live-test hygiene] test_v19_eskd: {h} not found to close: {e}")
    for d in sorted(docs, key=lambda d: cast(d, "IKompasDocument").DocumentType not in (1, 3)):
        try:                                   # perf ad70dda: a failed close is said, not swallowed
            if d.Close(0) is False:
                _notes.append(f"[live-test hygiene] test_v19_eskd: KOMPAS did not close {d.Name}")
        except Exception as e:  # noqa: BLE001
            _notes.append(f"[live-test hygiene] test_v19_eskd: closing {d.Name} failed: {e}")


def _model(be, path, plane, entities, depth, marking, name):
    h = be.doc_create("part")["document"]["doc"]
    sk = be.sketch_create(h, plane, entities)
    be.part_extrude(h, sk["created"][0], depth=depth)
    be.part_set_properties(h, marking=marking, name=name)
    return be.doc_save(h, path)["document"]["doc"]


def test_shaft_hint_only_for_a_shaft(be, tmp_path):
    handles = []
    try:
        # a plain shaft along X: Ø40 x 200 (circle on ZY extruded along X)
        handles.append(_model(be, str(tmp_path / "shaft.m3d"), "ZY",
                              [{"type": "circle", "xc": 0, "yc": 0, "r": 20}], 200, "ВЛДР.711141.031", "Вал"))
        dh = be.doc_create("drawing")["document"]["doc"]
        handles.append(dh)
        r = be.drw_create_views(dh, str(tmp_path / "shaft.m3d"), ["front", "top", "left"], scale=0.5, x=80, y=200)
        assert any("shaft" in w for w in r.get("warnings", [])), r
        # a plate in three views gets no hint
        handles.append(_model(be, str(tmp_path / "plate.m3d"), "XY",
                              [{"type": "rect", "x": 0, "y": 0, "w": 100, "h": 60}], 10, "ВЛДР.711141.032", "Плита"))
        dh2 = be.doc_create("drawing")["document"]["doc"]
        handles.append(dh2)
        r = be.drw_create_views(dh2, str(tmp_path / "plate.m3d"), ["front", "top", "left"], scale=0.5, x=80, y=200)
        assert not any("shaft" in w for w in r.get("warnings", [])), r
    finally:
        _close(be, handles)


def test_view_on_title_block_and_scale(be, tmp_path):
    handles = []
    try:
        handles.append(_model(be, str(tmp_path / "disc.m3d"), "XY",
                              [{"type": "circle", "xc": 0, "yc": 0, "r": 70}], 18, "ВЛДР.711141.033", "Диск"))
        dh = be.doc_create("drawing")["document"]["doc"]
        handles.append(dh)
        v = be.drw_create_views(dh, str(tmp_path / "disc.m3d"), ["front"], scale=0.25, x=150, y=200)["views"][0]
        r = be.doc_review(dh)
        codes = {f["code"] for f in r["findings"]}
        assert not codes & {"VIEW_ON_TITLE_BLOCK", "VIEW_OFF_SHEET", "VIEW_SCALE_NONSTANDARD"}, codes
        be.drw_view_edit(dh, v["number"], y=40.0)               # onto the title block (form 1, A4: y 5..60)
        r = be.doc_review(dh)
        hit = [f for f in r["findings"] if f["code"] == "VIEW_ON_TITLE_BLOCK"]
        assert len(hit) == 1 and hit[0]["view"] == v["number"] and hit[0]["view_name"], r["findings"]
        be.drw_tech_requirements(dh, ["1. Острые кромки притупить.", "2. Покрытие Хим.Окс.прм."])
        be.drw_view_edit(dh, v["number"], y=88.0)               # above the title block, on the TT (≈60..100)
        r = be.doc_review(dh)
        codes = {f["code"] for f in r["findings"]}
        assert "VIEW_ON_TECH_REQUIREMENTS" in codes and "VIEW_ON_TITLE_BLOCK" not in codes, codes
        be.drw_view_edit(dh, v["number"], y=200.0)
        assert not {f["code"] for f in be.doc_review(dh)["findings"]} & {"VIEW_ON_TECH_REQUIREMENTS"}
        be.drw_view_edit(dh, v["number"], y=200.0, scale=1 / 3)  # 1:3 is not in ГОСТ 2.302
        r = be.doc_review(dh)
        assert "VIEW_SCALE_NONSTANDARD" in {f["code"] for f in r["findings"]}
    finally:
        _close(be, handles)


def test_thread_dimension_and_review(be, tmp_path):
    handles = []
    try:
        h = be.doc_create("part")["document"]["doc"]
        sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 80, "h": 40}])
        be.part_extrude(h, sk["created"][0], depth=20)
        top = be.select(h, {"kind": "face", "surface_type": "plane", "extreme": "max_z", "expect_count": 1}
                        )["candidates"][0]["topo"]
        be.part_hole(h, top, at=[40, 20], through=True, thread="M10", name="Отв_M10")
        be.part_set_properties(h, marking="ВЛДР.711141.034", name="Планка")
        h = be.doc_save(h, str(tmp_path / "bar.m3d"))["document"]["doc"]
        handles.append(h)
        dh = be.doc_create("drawing")["document"]["doc"]
        handles.append(dh)
        v = be.drw_create_views(dh, str(tmp_path / "bar.m3d"), ["front"], x=80, y=180)["views"][0]["number"]
        assert "THREAD_NOT_DIMENSIONED" in {f["code"] for f in be.doc_review(dh)["findings"]}
        from kompas_mcp.errors import KompasMcpError
        with pytest.raises(KompasMcpError) as e:                # M12 does not fit the M10 circle
            be.drw_add_dimension(dh, v, [{"kind": "thread", "center": [40, 20, 20], "thread": "M12"}])
        assert e.value.code == "VERIFY_FAILED"
        r = be.drw_add_dimension(dh, v, [{"kind": "thread", "center": [40, 20, 20], "thread": "M10",
                                          "thread_tolerance": "6H"}])
        item = r["dimensions"][0]
        assert item["associative"] and item["text"] == "M10-6H", r
        codes = {f["code"] for f in be.doc_review(dh)["findings"]}
        assert not codes & {"THREAD_NOT_DIMENSIONED", "THREAD_DIM_VS_MODEL", "THREAD_DIM_PITCH"}, codes
        # plan 09 П.4 / gap А11: a dimension with another pitch was taken as matching (only ⌀ was compared)
        be.drw_add_dimension(dh, v, [{"kind": "thread", "center": [40, 20, 20], "thread": "M10x1", "angle": 135}])
        hit = [f for f in be.doc_review(dh)["findings"] if f["code"] == "THREAD_DIM_PITCH"]
        assert len(hit) == 1 and hit[0]["pitch_on_drawing"] == 1.0, hit
    finally:
        _close(be, handles)


def test_views_overlap_and_tt_blank(be, tmp_path):
    handles = []
    try:
        handles.append(_model(be, str(tmp_path / "plate2.m3d"), "XY",
                              [{"type": "rect", "x": 0, "y": 0, "w": 100, "h": 60}], 10, "ВЛДР.711141.035", "Плита"))
        dh = be.doc_create("drawing")["document"]["doc"]
        handles.append(dh)
        be.drw_create_views(dh, str(tmp_path / "plate2.m3d"), ["front", "top"], scale=0.5, x=80, y=200, gap=2)
        r = be.doc_review(dh)
        assert "VIEWS_TOO_CLOSE" in {f["code"] for f in r["findings"]}, r["findings"]
        _, top = [v["number"] for v in be.drw_read(dh)["views"] if not v.get("system")][:2]
        be.drw_view_edit(dh, top, y=215.0)     # up onto the front view (200..230; projection link keeps x)
        assert "VIEW_OVERLAP" in {f["code"] for f in be.doc_review(dh)["findings"]}
        from kompas_mcp.errors import KompasMcpError
        with pytest.raises(KompasMcpError) as e:
            be.drw_tech_requirements(dh, ["1. Твёрдость ___ HRC."])
        assert e.value.code == "VALIDATION"
    finally:
        _close(be, handles)


def test_auto_scale_and_centring(be, tmp_path):
    handles = []
    try:
        handles.append(_model(be, str(tmp_path / "big.m3d"), "XY",
                              [{"type": "rect", "x": 0, "y": 0, "w": 400, "h": 200}], 50, "ВЛДР.711141.036", "Плита"))
        dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
        handles.append(dh)
        d, _ = be._resolve(dh)
        f = d.LayoutSheets.Item(0).Format
        assert (f.FormatWidth, f.FormatHeight, bool(f.VerticalOrientation)) == (420.0, 297.0, False)
        r = be.drw_create_views(dh, str(tmp_path / "big.m3d"), ["front", "top", "left"], scale="auto")
        lay = r["layout"]
        assert lay["scale_chosen"] in ("1:2", "1:2,5", "1:4") and r["views"][0]["scale"] < 1, r
        codes = {f["code"] for f in be.doc_review(dh)["findings"]}
        assert not codes & {"VIEW_OFF_SHEET", "VIEW_ON_TITLE_BLOCK", "VIEW_OVERLAP", "VIEW_SCALE_NONSTANDARD"}, codes
        # a small part at 1:1, no x/y: centred in the free field
        handles.append(_model(be, str(tmp_path / "small.m3d"), "XY",
                              [{"type": "rect", "x": 0, "y": 0, "w": 60, "h": 40}], 10, "ВЛДР.711141.037", "Шайба"))
        dh2 = be.doc_create("drawing")["document"]["doc"]
        handles.append(dh2)
        r = be.drw_create_views(dh2, str(tmp_path / "small.m3d"), ["front", "top"])
        fx = r["layout"]["field_mm"]
        bx = r["layout"]["views_box_mm"]
        assert abs((fx[0] + fx[2]) / 2 - (bx[0] + bx[2]) / 2) <= 2
        assert abs((fx[1] + fx[3]) / 2 - (bx[1] + bx[3]) / 2) <= 2
        assert not {f["code"] for f in be.doc_review(dh2)["findings"]} & {"VIEW_OFF_SHEET", "VIEW_ON_TITLE_BLOCK",
                                                                         "VIEW_OVERLAP"}
        from kompas_mcp.errors import KompasMcpError
        with pytest.raises(KompasMcpError):
            be._set_sheet(be._resolve(dh2)[1], {"format": "A4", "orientation": "landscape"})
    finally:
        _close(be, handles)


def test_detail_view_and_breaks(be, tmp_path):
    """s48: a detail view of a groove at 4:1 and a break of a long shaft."""
    handles = []
    try:
        h = be.doc_create("part")["document"]["doc"]
        be.batch(h, [{"op": "sketch", "plane": "XY", "name": "Профиль", "entities": [
            {"type": "polyline", "points": [[0, 0], [300, 0], [300, 20], [64, 20], [64, 17], [60, 17], [60, 20],
                                            [0, 20], [0, 0]]}]},
            {"op": "revolve", "sketch": "$0", "axis": "X", "angle": 360, "name": "Вал"}])
        be.part_set_properties(h, marking="ВЛДР.711141.038", name="Вал")
        h = be.doc_save(h, str(tmp_path / "shaft2.m3d"))["document"]["doc"]
        handles.append(h)
        dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
        handles.append(dh)
        v = be.drw_create_views(dh, str(tmp_path / "shaft2.m3d"), ["front"], x=60, y=200)["views"][0]["number"]
        from kompas_mcp.errors import KompasMcpError
        with pytest.raises(KompasMcpError):                    # 3:1 is not a ГОСТ 2.302 scale
            be.drw_add_detail(dh, v, [62, 18], 8, 3)
        r = be.drw_add_detail(dh, v, [62, 18], 8, 4, letter="А", x=330, y=230)
        dv = r["detail_view"]
        assert dv["scale"] == 4 and dv["objects"] > 0 and "А" in dv["name"], r
        # protocols 52, 60 (B62): x, y of the answer are the view's origin; the centre is where it was asked
        assert dv["centre_on_sheet"] == [pytest.approx(330, abs=1e-3), pytest.approx(230, abs=1e-3)], dv
        assert not [w for w in r.get("warnings", []) if "sticks out" in w], r
        r = be.drw_view_edit(dh, v, breaks=[[120, 0, 240, 0]])
        assert r["breaks"] == 1, r
        assert be.drw_view_edit(dh, v, breaks=[])["breaks"] == 0
    finally:
        _close(be, handles)


def test_review_does_not_make_kompas_ask_to_rebuild(be, tmp_path):
    """The drawing review compares the title-block mass with the model: re-applying the material to refresh the
    mass cache changed the model for KOMPAS, and the drawing asked «Изменена модель … Перестроить чертеж?» the next
    time it became active (live). The review must leave the model untouched."""
    handles = []
    try:
        handles.append(_model(be, str(tmp_path / "m1.m3d"), "XY",
                              [{"type": "rect", "x": 0, "y": 0, "w": 80, "h": 40}], 10, "ВЛДР.711141.039", "Плита"))
        dh = be.doc_create("drawing")["document"]["doc"]
        handles.append(dh)
        be.drw_create_views(dh, str(tmp_path / "m1.m3d"), ["front"])
        other = be.doc_create("drawing")["document"]["doc"]          # active now; dh in the background
        be.doc_review(dh)
        be._resolve(other)[0].Close(0)                                # dh becomes active again
        import time
        time.sleep(1)  # perf-ok: KOMPAS raises the rebuild prompt later; there is no event to wait for
        be._guard_modal()                                             # raises MODAL_DIALOG on the prompt
    finally:
        _close(be, handles)


def test_review_of_a_stale_drawing_does_not_make_kompas_ask_to_rebuild(be, tmp_path):
    """perf 95c31d5 P2: the model saved after its drawing, no drw_rebuild; the review names DRAWING_STALE and opens
    no copy of the model (closing a visible copy made the drawing active, and KOMPAS asked «Перестроить чертеж?»)."""
    import time
    handles = []
    try:
        mp = str(tmp_path / "m1.m3d")
        handles.append(_model(be, mp, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 80, "h": 40}], 10,
                              "ВЛДР.711141.040", "Плита"))
        dh = be.doc_create("drawing")["document"]["doc"]
        handles.append(dh)
        be.drw_create_views(dh, mp, ["front"])
        handles[-1] = dh = be.doc_save(dh, str(tmp_path / "m1.cdw"))["document"]["doc"]
        time.sleep(1.5)  # perf-ok: the stale test compares file times with a 1 s margin
        sk = be.sketch_create(handles[0], "XY", [{"type": "circle", "xc": 20, "yc": 20, "r": 5}])
        be.part_extrude(handles[0], sk["created"][0], depth=5, direction="reverse")
        be.doc_save(handles[0], mp)
        codes = {f["code"] for f in be.doc_review(dh)["findings"]}
        assert "DRAWING_STALE" in codes and "MODEL_SIZE_NOT_SHOWN" not in codes, codes
        time.sleep(1)  # perf-ok: KOMPAS raises the rebuild prompt later; there is no event to wait for
        be._guard_modal()                                             # raises MODAL_DIALOG on the prompt
    finally:
        _close(be, handles)


def test_part_edit_volume_checks_after_undo(be, tmp_path):
    """perf d700e05 P2 / spike s50: a plain mass read is stale after Ctrl+Z (and read 0 after a revolve in the live
    run), so _stage keeps the refresh; the volume checks work, also when Ctrl+Z came before the operation."""
    from kompas_mcp.errors import KompasMcpError
    h = be.doc_create("part")["document"]["doc"]
    try:
        sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 100, "h": 50}])
        r = be.part_extrude(h, sk["created"][0], depth=10)
        assert abs(r["receipt"]["metrics_after"]["volume_mm3"] - 50000) < 1e-3
        top = be.select(h, {"kind": "face", "surface_type": "plane", "extreme": "max_z", "expect_count": 1}
                        )["candidates"][0]["topo"]
        r = be.part_hole(h, top, at=[20, 20], diameter=8, through=True)
        v_hole = r["receipt"]["metrics_after"]["volume_mm3"]
        assert v_hole < 50000
        be._resolve(h)[0].DocumentFrames(0).ExecuteKompasCommand(57643, False)   # Ctrl+Z: plain read now stale
        sk2 = be.sketch_create(h, "XY", [{"type": "circle", "xc": 70, "yc": 25, "r": 10}])
        r = be.part_extrude(h, sk2["created"][0], depth=5, direction="reverse")
        rc = r["receipt"]
        assert rc["metrics_after"]["volume_mm3"] > rc["metrics_before"]["volume_mm3"]
        assert abs(rc["metrics_before"]["volume_mm3"] - 50000) < 1e-3          # `before` refreshed after the undo
        sk3 = be.sketch_create(h, "XY", [{"type": "circle", "xc": 30, "yc": 25, "r": 5}])
        with pytest.raises(KompasMcpError) as e:                                 # a cut into the air
            be.part_extrude(h, sk3["created"][0], depth=5, op="cut")
        assert e.value.code == "VERIFY_FAILED"
    finally:
        be._resolve(h)[0].Close(0)
