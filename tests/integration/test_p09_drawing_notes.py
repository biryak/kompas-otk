"""Live, plan 09 (split from test_p09_frequent_drawing, 02.12.2026): what is written on a drawing - the title block
(П.26 «… СБ»), technical requirements, leaders and position shelves, datums and tolerance frames, signs, the
drawing's own specification. Our own temporary documents only."""
# ruff: noqa: F811  (the fixtures imported from p09_common are the tests' parameters)

import os
import shutil

import pytest
from p09_common import HOLDER, _plate, be, opened  # noqa: F401  (fixtures)

pytestmark = [pytest.mark.kompas,
              pytest.mark.skipif(os.environ.get("KOMPAS_INTEGRATION") != "1", reason="KOMPAS_INTEGRATION!=1")]


def test_document_code_and_name_in_the_title_block(be, opened, tmp_path):
    """П.26 / gap Е9 (4 lessons): «ОМТ-02.000 СБ» and «Сборочный чертеж» could not be put in the title block of
    an associative assembly drawing. The code and the name go into the drawing's own properties; the review
    takes them for right; drw_rebuild puts them on the model's new designation."""
    if not HOLDER.is_dir():
        pytest.skip("ASCON sample not installed")
    d = tmp_path / "holder"
    shutil.copytree(HOLDER, d)                     # kompas-closed: a new folder
    asm = str(d / "Держатель_ОМТ-02.000.a3d")
    a = be.doc_open(asm, read_only=False)["document"]["doc"]
    opened.append(a)
    dh = be.doc_create("drawing")["document"]["doc"]
    be.drw_create_views(dh, asm, ["front"], scale=1.0, x=100, y=150)
    r = be.drw_set_stamp(dh, {"doc_code": "СБ", "doc_name": "Сборочный чертеж"})
    assert r["after"] == {"name": "Держатель\nСборочный чертеж", "designation": "ОМТ-02.000 СБ"}, r
    # a group drawing: «См. табл.» in the mass cell is taken over the model's mass, another value is not
    r = be.drw_set_stamp(dh, {"mass": "См. табл."}, refresh=False)
    assert r["after"]["mass"] == "См. табл." and "note" in r, r
    with pytest.raises(Exception) as e:
        be.drw_set_stamp(dh, {"mass": "1,5"}, refresh=False)
    assert "come from the model" in str(e.value)
    # protocol 54 (lesson 11 step 61): «масса без галочки» — the cell left empty over the model's mass
    r = be.drw_set_stamp(dh, {"mass": ""}, refresh=False)
    assert r["after"]["mass"] == "" and "empty" in r["note"], r
    r = be.drw_set_stamp(dh, {"mass": "См. табл."}, refresh=False)
    dh = be.doc_save(dh, str(d / "sb.cdw"))["document"]["doc"]
    opened.append(dh)
    assert "STAMP_VS_MODEL" not in [f["code"] for f in be.doc_review(dh)["findings"]]
    be.part_set_properties(a, marking="ОМТ-02.100")
    be.doc_save(a)
    r = be.drw_rebuild(dh)
    opened.append(r["document"]["doc"])
    _, kd = be._drawing(r["document"]["doc"])
    from kompas_mcp.backends.com_base import clean
    st = kd.LayoutSheets.Item(0).Stamp
    assert clean(st.Text(2).Str) == "ОМТ-02.100 СБ", clean(st.Text(2).Str)
    assert clean(st.Text(1).Str) == "Держатель\nСборочный чертеж"
    assert clean(st.Text(5).Str) == "См. табл."                       # kept through the rebuild
    # recheck E: a name long enough to wrap in the cell, then the document name on the next line — still the model's
    be.part_set_properties(a, name="Крепёжное соединение болтовое с шайбой и гайкой")
    be.doc_save(a)
    r = be.drw_rebuild(r["document"]["doc"])
    opened.append(r["document"]["doc"])
    be.drw_set_stamp(r["document"]["doc"], {"doc_name": "Сборочный чертеж"})
    got = [f["message"] for f in be.doc_review(r["document"]["doc"])["findings"] if f["code"] == "STAMP_VS_MODEL"]
    assert not got, got


def test_sheet_messages_name_what_sticks_out(be, opened, tmp_path):
    """П.27 / gap Е10 (5 lessons): «view … sticks out of the frame» did not say that it was the letter of a
    cutting line; drw_add_section did not check the base view its line was drawn on (04 #21)."""
    _, path = _plate(be, opened, tmp_path)
    dh = be.doc_create("drawing")["document"]["doc"]
    opened.append(dh)
    front = be.drw_create_views(dh, path, ["front"], scale=1.0, x=75, y=200)["views"][0]["number"]
    r = be.drw_add_section(dh, front, [-70, 0, 70, 0], "А", "section", x=120, y=100)
    off = [w for w in r.get("warnings", []) if "sticks out" in w]
    assert off and "cutting line А" in off[0], r.get("warnings")
    # gap Е3: the heading «Б-Б» of a section laid on a dimension of the front view is named (s54)
    be.drw_add_dimension(dh, front, [{"kind": "linear", "p1": [-40, 20, 20], "p2": [40, 20, 20], "offset": 10}])
    r = be.drw_add_section(dh, front, [0, -30, 0, 30], "Б", "section", x=75, y=212)
    over = [w for w in r.get("warnings", []) if "overlap" in w]
    assert over and "heading «Разрез Б-Б»" in over[0] and "dimension 80" in over[0], r.get("warnings")


def test_position_shelves_stay_inside_the_frame_and_the_review_names_a_leader_outside(be, opened, tmp_path):
    """«Выноски за рамкой» В.1–В.3 (the customer, 26.11.2026: leaders often land on the margins): a view at the
    right edge gets its shelves on another side, all inside the frame; a shelf asked for outside is refused; a
    view moved to the edge afterwards makes the review name the leader and say by how many mm."""
    _, path = _plate(be, opened, tmp_path)
    dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(dh)
    front = be.drw_create_views(dh, path, ["front"], scale=1.0, x=370, y=150)["views"][0]["number"]
    items = [{"position": "1", "point": [0, 0, 20]}, {"position": "2", "point": [-30, 10, 20]}]
    with pytest.raises(Exception) as e:
        be.drw_add_positions(dh, front, [{**items[0], "shelf": [418, 150]}])
    assert "right of the frame" in str(e.value), e.value
    r = be.drw_add_positions(dh, front, items, side="right")
    assert any("did not fit" in w for w in r.get("warnings", [])), r
    assert not any("of the frame" in w for w in r.get("warnings", [])), "; ".join(r.get("warnings"))
    codes = [f["code"] for f in be.doc_review(dh)["findings"]]
    assert "LEADER_OFF_SHEET" not in codes, codes
    be.drw_view_edit(dh, front, x=62)                         # the view fits the frame, its left shelves do not
    fs = [f for f in be.doc_review(dh)["findings"] if f["code"] == "LEADER_OFF_SHEET"]
    assert fs and any("position" in f["message"] and "mm left of the frame" in f["message"] for f in fs), fs


def test_auto_side_puts_each_shelf_beside_its_arrow(be, opened, tmp_path):
    """Pass 68 F68-C3: side="auto" — the leader of a point at the left end of the plate gets its shelf left of the
    view, the one at the right end right of it; KOMPAS draws the left shelf pointing left (no line across the view)."""
    _, path = _plate(be, opened, tmp_path)
    dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(dh)
    front = be.drw_create_views(dh, path, ["front"], scale=1.0, x=200, y=150)["views"][0]["number"]
    r = be.drw_add_positions(dh, front, [{"position": "1", "point": [-35, 0, 20]},
                                         {"position": "2", "point": [35, 10, 20]}], side="auto")
    by = {o["position"]: o for o in r["leaders"]}
    assert by["1"]["shelf"][0] < 160 and by["2"]["shelf"][0] > 240, r["leaders"]
    assert not any("cross" in w or "of the frame" in w for w in r.get("warnings", [])), r.get("warnings")


def test_tech_requirements_can_be_numbered_by_kompas(be, opened):
    """П.29 / gap Е20 (s114): drw_tech_requirements(numbered=true) sets ITextLine.Numbering = 1 — KOMPAS numbers the
    lines itself (the text read back has no numbers); lines that already carry a number are refused."""
    dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(dh)
    r = be.drw_tech_requirements(dh, ["Твёрдость 42 HRC", "Острые кромки притупить"], numbered=True)
    assert r["after"] == ["Твёрдость 42 HRC", "Острые кромки притупить"], r
    d, _ = be._drawing(dh)
    from kompas_mcp.backends.com import cast
    td = cast(d, "IDrawingDocument").TechnicalDemand
    assert [td.Text.TextLine(i).Numbering for i in range(td.Text.Count)] == [1, 1], "KOMPAS did not number"
    with pytest.raises(Exception, match="already has a number"):
        be.drw_tech_requirements(dh, ["1. Острые кромки притупить"], numbered=True)


def test_a_leader_with_a_text_is_drawn_read_and_deleted(be, opened):
    """П.29 / gap Е8 (s116): drw_draw type=leader — an arrow point, a shelf and its text (ILeader, Leaders.Add(20));
    refused when its shelf lies off the field; drw_view_edit(delete=[ref]) removes it."""
    sheet = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(sheet)
    r = be.drw_draw(sheet, 0, [{"type": "circle", "xc": 100, "yc": 100, "r": 20},
                               {"type": "leader", "x1": 112, "y1": 112, "x2": 160, "y2": 140,
                                "text": "4 отв. ⌀6"}])
    lead = next(x for x in r["drawn"] if x["type"] == "leader")
    d, _ = be._drawing(sheet)
    from kompas_mcp.backends.com import cast
    sysv = be._views(d).ViewByNumber(0)
    from kompas_mcp.backends.com_base import as_list
    found = as_list(cast(sysv, "IDrawingContainer").Objects(20))
    assert len(found) == 1 and cast(found[0], "ILeader").TextOnShelf.Str.strip() == "4 отв. ⌀6"
    with pytest.raises(Exception, match="frame|off|left"):
        be.drw_draw(sheet, 0, [{"type": "leader", "x1": 100, "y1": 100, "x2": 410, "y2": 140, "text": "вне листа"}])
    out = be.drw_view_edit(sheet, 0, delete=[lead["ref"]])
    assert out["deleted"][0]["kind"] == "leader" and out["deleted"][0]["what"].startswith("4 отв"), out
    # perf c2814c9 P3.3: a shelf to the LEFT near the left edge of the field is judged by its own box
    with pytest.raises(Exception, match="frame|left|off"):
        be.drw_draw(sheet, 0, [{"type": "leader", "x1": 60, "y1": 100, "x2": 40, "y2": 120, "text": "слева за рамкой",
                                "left": True}])
    ok_left = be.drw_draw(sheet, 0, [{"type": "leader", "x1": 200, "y1": 100, "x2": 150, "y2": 120,
                                      "text": "влево", "left": True}])
    assert ok_left["drawn"][0]["type"] == "leader"


def test_technical_requirements_off_the_sheet_are_moved_into_the_frame(be, opened, tmp_path):
    """backlog-next В9 (3 lessons, recipe 9): on a sheet with views KOMPAS put the TT 180 mm left of the frame and the
    call failed; now the block is placed by hand (BlocksGabarits) beside / above the title block, and the answer says
    so."""
    _, path = _plate(be, opened, tmp_path)
    dh = be.doc_create("drawing")["document"]["doc"]        # A4, the default: the free strip is narrow
    opened.append(dh)
    be.drw_create_views(dh, path, ["front", "top", "left"], scale=2.0, x=60, y=150)
    r = be.drw_tech_requirements(dh, ["Неуказанные предельные отклонения размеров по ГОСТ 30893.2-mK."])
    assert "off the sheet" not in str(r.get("warnings", "")), r
    from kompas_mcp.backends.com import cast
    d, _ = be._resolve(dh)
    assert be._tt_off_sheet(d, cast(d, "IDrawingDocument").TechnicalDemand) is None


def test_a_drawing_of_hand_drawn_views_takes_the_title_block_by_hand(be, opened):
    """backlog-next В9 (recipe 17): a view without a model is no source of the name, designation and material —
    drw_set_stamp writes them (before: «come from the model in an associative drawing»)."""
    sheet = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(sheet)
    be.drw_blank_view(sheet, x=60, y=200, scale=2.0, name="Вид 1")
    r = be.drw_set_stamp(sheet, {"name": "Опора", "designation": "АБВ.001", "material": "Сталь 45"})
    assert r["after"] == {"name": "Опора", "designation": "АБВ.001", "material": "Сталь 45"}, r
    assert r["associative_drawing"] is False


def test_a_fraction_in_the_technical_requirements_is_written_as_a_fraction(be, opened):
    """Г6 (s155): drw_tech_requirements takes {{числитель|знаменатель}} as KOMPAS fraction items (numerator,
    denominator, end) and the read-back returns the same words."""
    from kompas_mcp.backends.com import cast
    sheet = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(sheet)
    r = be.drw_tech_requirements(sheet, ["Допуск {{+0,1|-0,2}} на размер."])
    assert r["after"] == ["Допуск {{+0,1|-0,2}} на размер."], r
    d, _ = be._resolve(sheet)
    td = cast(d, "IDrawingDocument").TechnicalDemand
    ln = td.Text.TextLine(0)
    assert [ln.TextItem(k).ItemType for k in range(ln.Count)][:4] == [0, 1, 2, 3]     # the tail joins the end item


def test_the_review_names_position_leaders_that_cross_on_a_standing_drawing(be, opened, tmp_path):
    """Г5: two leaders placed with their shelves swapped cross; drw_add_positions says so for its own call, and the
    review (doc_review) now finds the same on a drawing that is only read: ANNOTATION_OVERLAP."""
    _, path = _plate(be, opened, tmp_path)
    dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(dh)
    front = be.drw_create_views(dh, path, ["front"], scale=1.0, x=210, y=150)["views"][0]["number"]
    be.drw_add_positions(dh, front, [{"position": "1", "point": [0, 0, 20], "shelf": [300, 230]},
                                     {"position": "2", "point": [-30, 10, 20], "shelf": [300, 180]}])
    fs = [f for f in be.doc_review(dh)["findings"] if f["code"] == "ANNOTATION_OVERLAP"]
    assert fs and "cross" in fs[0]["message"], [f["code"] for f in be.doc_review(dh)["findings"]]


def test_a_datum_and_a_tolerance_frame_are_drawn(be, opened, tmp_path):
    """R3 blocker 11 (lessons 9, 32/11, 6, 11; s196): «База» and «Допуск формы» were not made at all (s143 wrote the
    letter as a string and took the frame for a leader). On a view of a model: the datum's triangle on the bottom edge,
    a frame «∥ 0,05 А» with its arrow on the right edge — read back, kept through save and reopen, with no empty
    4th cell. On a drawn line: the datum stands on it (of=ref)."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 60, "h": 40}])["created"][0]
    be.part_extrude(h, sk, depth=20)
    pp = str(tmp_path / "gdt.m3d")
    opened[-1] = be.doc_save(h, pp)["document"]["doc"]
    dh = be.doc_create("drawing")["document"]["doc"]
    opened.append(dh)
    front = be.drw_create_views(dh, pp, ["front"], x=120, y=150)["views"][0]["number"]
    r = be.drw_draw(dh, front, [{"type": "base", "x1": 150, "y1": 150, "x2": 150, "y2": 140, "letter": "А"},
                                {"type": "tolerance", "cells": ["\u2225", "0,05", "А"], "x": 150, "y": 210,
                                 "x1": 180, "y1": 170}])
    assert [x["type"] for x in r["drawn"]] == ["base", "tolerance"], r
    assert r["drawn"][0]["letter"] == "А" and r["drawn"][1]["cells"] == ["\u2225", "0,05", "А"], r
    path = str(tmp_path / "gdt.cdw")
    opened[-1] = dh = be.doc_save(dh, path)["document"]["doc"]
    be._resolve(dh)[0].Close(0)
    opened.remove(dh)
    dh = be.doc_open(path)["document"]["doc"]
    opened.append(dh)
    v = next(x for x in be.drw_read(dh)["views"] if x["number"] == front)
    assert v.get("datums") == ["А"], v
    from kompas_mcp.backends.com_base import cast, clean
    sym = cast(be._views(be._resolve(dh)[0]).ViewByNumber(front), "ISymbols2DContainer")
    tb = cast(sym.Tolerances.Item(0), "IToleranceParam").Table
    assert [clean(cast(tb.Cell(0, c).Text, "ITextLine").Str) for c in range(int(tb.ColumnsCount))] == \
        ["\u2225", "0,05", "А"]
    d2 = be.doc_create("drawing")["document"]["doc"]
    opened.append(d2)
    ln = be.drw_draw(d2, 0, [{"type": "line", "x1": 100, "y1": 100, "x2": 160, "y2": 100}])["drawn"][0]["ref"]
    r = be.drw_draw(d2, 0, [{"type": "base", "x1": 130, "y1": 100, "letter": "Б", "of": ln}])
    assert r["drawn"][0]["letter"] == "Б", r
    # s372 (backlog: «base of=<осевая>» was «not a line»): a datum may stand on an axis line too — a human puts it
    # on a centre line, and IBase.BaseObject takes it; the letter reads back
    ax = be.drw_draw(d2, 0, [{"type": "axis", "x1": 100, "y1": 150, "x2": 160, "y2": 150}])["drawn"][0]["ref"]
    r = be.drw_draw(d2, 0, [{"type": "base", "x1": 130, "y1": 150, "letter": "В", "of": ax}])
    assert r["drawn"][0]["letter"] == "В", r
    base = cast(be._geometry_one(be._views(be._resolve(d2)[0]).ViewByNumber(0), r["drawn"][0]["ref"], (17,)),
                "IBase")
    assert base.BaseObject is not None
    # lesson 9 step 30: the mark of a detail on a hand-drawn sheet (KOMPAS makes no detail VIEW there)
    r = be.drw_draw(d2, 0, [{"type": "detail", "xc": 120, "yc": 150, "r": 8, "letter": "В"}])
    assert r["drawn"][0]["type"] == "detail" and r["drawn"][0]["letter"] == "В", r


def test_positions_on_a_turned_view_keep_the_side_of_the_sheet(be, opened, tmp_path):
    """Protocol 60 (lesson 8, A62 / A63): on a view turned 180° side=left put the shelves on the RIGHT (the answer's
    coordinates mirrored too), ok. The shelf is left of the view on the sheet, its line runs away from the view."""
    import math

    from kompas_mcp.backends.com_base import as_list, cast
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 40, "h": 20}])["created"][0]
    be.part_extrude(h, sk, depth=10)
    mp = str(tmp_path / "turn_pos.m3d")
    opened[-1] = be.doc_save(h, mp)["document"]["doc"]
    dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(dh)
    v = be.drw_create_views(dh, mp, ["front"], x=200, y=150)["views"][0]["number"]
    be.drw_view_edit(dh, v, angle=180)
    r = be.drw_add_positions(dh, v, [{"position": "1", "point": [10, 10, 10]}], side="left")
    vw = be._views(be._resolve(dh)[0]).ViewByNumber(v)
    iv = cast(vw, "IView")
    vx, k, a = float(iv.X), float(iv.Scale), math.radians(float(iv.Angle))
    ld = next(x for x in as_list(cast(vw, "IDrawingContainer").Objects(21)))
    br = cast(ld, "IBranchs")
    sx = vx + k * (br.X0 * math.cos(a) - br.Y0 * math.sin(a))
    ax = vx + k * (br.BranchX(0) * math.cos(a) - br.BranchY(0) * math.sin(a))
    assert sx < ax, (sx, ax, r)                                            # the shelf is left of the arrow
    assert r["leaders"][0]["shelf"][0] == pytest.approx(sx, abs=0.01), r
    # its line runs to the left on the sheet: the view's own right (the default), not ksLSLeft
    assert int(cast(ld, "IPositionLeader").ShelfDirection) != -1


def test_a_designation_and_its_code_go_in_one_call(be, opened):
    """Protocols 49, 61 (lesson 33, С55): drw_set_stamp(designation + doc_code) in one call — CAPABILITY_MISSING
    «no document-code part»; one after the other it went. The cells go first, then the code."""
    dh = be.doc_create("drawing")["document"]["doc"]
    opened.append(dh)
    r = be.drw_set_stamp(dh, {"designation": "АБВ.040", "doc_code": "СБ"})
    assert r["after"]["designation"].replace(" ", "").endswith("АБВ.040СБ"), r


def test_a_second_block_of_the_requirements_off_the_sheet_is_seen(be, opened):
    """Protocol 62 (lesson 32, A22 / A26 / A82): three requirements on an A4 with a view — KOMPAS put item 3 in a
    second block left of the sheet, ok, `after` listed all three. Only the first block was checked."""
    from kompas_mcp.backends.com_base import cast
    dh = be.doc_create("drawing", {"format": "A4", "orientation": "portrait"})["document"]["doc"]
    opened.append(dh)
    v = be.drw_blank_view(dh, x=60, y=180, scale=2.0)["view"]
    g = be.drw_draw(dh, v, [{"type": "rect", "x": 60, "y": 123, "w": 48, "h": 57},
                            {"type": "circle", "xc": 84, "yc": 140, "r": 6.5},
                            {"type": "circle", "xc": 84, "yc": 140, "r": 10.5}])["drawn"]
    be.drw_draw(dh, v, [{"type": "dim_diameter", "of": g[-1]["ref"], "angle": 235},
                        {"type": "dim_diameter", "of": g[-2]["ref"], "angle": 285, "text_under": "2 отв."}])
    be.drw_tech_requirements(dh, general_roughness={"text": "Ra 6,3", "add_sign": False})
    try:
        r = be.drw_tech_requirements(dh, ["*Размеры для справок.", "Общие допуски по ГОСТ 30893.1–т.",
                                          "Покрытие Ц6.хр.бцв."], numbered=True)
    except Exception as e:                                     # said: the TT is off the sheet
        assert "off the sheet" in str(e), e
        return
    gx = [float(c) for c in cast(be._resolve(dh)[0], "IDrawingDocument").TechnicalDemand.BlocksGabarits]
    blocks = [gx[k:k + 4] for k in range(0, len(gx) - 3, 4)]
    assert all(min(b[0], b[2]) >= 19 and max(b[0], b[2]) <= 206 for b in blocks), (r, blocks)   # A4: 20…205


def test_requirements_moved_over_a_view_are_said(be, opened):
    """Protocols 51, 62 (lesson 32, A37 / A38): the TT KOMPAS put off the sheet was moved above the title block —
    over a view there; only a note said where it went."""
    dh = be.doc_create("drawing", {"format": "A4", "orientation": "portrait"})["document"]["doc"]
    opened.append(dh)
    v = be.drw_blank_view(dh, x=60, y=75, scale=1.0)["view"]
    be.drw_draw(dh, v, [{"type": "rect", "x": 60, "y": 75, "w": 100, "h": 100}])
    r = be.drw_tech_requirements(dh, ["*Размеры для справок.", "Общие допуски по ГОСТ 30893.1–т.",
                                      "Покрытие Ц6.хр.бцв."], numbered=True)
    assert any("lie over" in w for w in r.get("warnings", [])), r


def test_the_text_of_a_leader_and_of_a_text_change_in_place(be, opened):
    """Protocols 51, 62 (lesson 32, A92): drw_view_edit(edit=[{ref: leader, text}]) — INTERNAL KeyError 'leader' with
    a trace. The text of a leader and of a text change in place."""
    dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(dh)
    d = be.drw_draw(dh, 0, [{"type": "leader", "x1": 100, "y1": 100, "x2": 130, "y2": 120, "text": "1"},
                            {"type": "text", "x": 200, "y": 150, "text": "Старый"}])["drawn"]
    r = be.drw_view_edit(dh, 0, edit=[{"ref": d[0]["ref"], "text": "5"}, {"ref": d[1]["ref"], "text": "Новый"}])
    assert [x["text"] for x in r["edited"]] == ["5", "Новый"], r
    with pytest.raises(Exception, match="takes"):
        be.drw_view_edit(dh, 0, edit=[{"ref": d[0]["ref"], "move": [1, 1]}])


def test_a_drawings_own_spec_on_the_sheet_with_drawn_parts_and_linked_positions(be, opened, tmp_path):
    """s219 / s220 (r3 cause 3; lessons 12 Г, 22/5, 32/12, 33/5): «Спецификация на листе» (spec_edit on_sheet),
    «Показать состав» (rows[].composition), the drawn lines of a part included into its object (link), position
    leaders by a sheet point on a drawing with no model that hold their object's number (drw_add_positions object)."""
    files = []
    for nm, mk, w in (("Rib", "ABC.041", 40), ("Plate", "ABC.042", 60)):
        h = be.doc_create("part")["document"]["doc"]
        sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": w, "h": 20}])["created"][0]
        be.part_extrude(h, sk, depth=5)
        be.part_set_properties(h, marking=mk, name=nm)
        p = str(tmp_path / f"{nm}.m3d")
        h = be.doc_save(h, p)["document"]["doc"]
        be._resolve(h)[0].Close(0)
        files.append(p)
    dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(dh)
    refs = [o["ref"] for o in be.drw_draw(dh, 0, [{"type": "rect", "x": 50, "y": 100, "w": 80, "h": 40}])["drawn"]]
    rows = be.spec_edit(dh, attach=files)["rows"]
    assert [r["designation"] for r in rows] == ["ABC.041", "ABC.042"] and "position" not in rows[0], rows
    with pytest.raises(Exception, match="no position yet"):
        be.drw_add_positions(dh, 0, [{"object": "ABC.041", "point": [90, 140]}])
    r = be.spec_edit(dh, on_sheet=True)
    assert r["on_sheet"] is True and [x.get("position") for x in r["rows"]] == ["1", "2"], r
    r = be.spec_edit(dh, link=[{"object": "ABC.041", "refs": refs}])
    assert r["linked"][0]["composition"] == len(refs)
    assert sorted(next(x for x in r["rows"] if x["designation"] == "ABC.041")["composition"]) == sorted(refs), r
    r = be.drw_add_positions(dh, 0, [{"object": "ABC.042", "point": [90, 140], "shelf": [130, 170]}])
    assert r["leaders"][0]["position"] == "2" and r["leaders"][0]["linked"] is True, r
    # pass 64 (B55): with no shelf given the shelves stand in ONE column beside the figure, not at arrow + (25, 20)
    r2 = be.drw_add_positions(dh, 0, [{"object": "ABC.041", "point": [60, 105]}, {"object": "ABC.042",
                                                                                      "point": [120, 135]}])
    xs = {round(x["shelf"][0], 1) for x in r2["leaders"]}
    assert len(xs) == 1, r2["leaders"]
    assert all(x["shelf"][0] > 130 for x in r2["leaders"]), r2["leaders"]
    for bad, msg in (({"object": "ABC.999", "point": [90, 140]}, "no specification object"),
                     ({"object": "ABC.041", "position": "1", "point": [90, 140]}, None)):
        if msg is None:
            continue
        with pytest.raises(Exception, match=msg):
            be.drw_add_positions(dh, 0, [bad])
    with pytest.raises(Exception, match="no drawn objects"):
        be.spec_edit(dh, link=[{"object": "ABC.041", "refs": [99]}])
    assert be.spec_edit(dh, on_sheet=False)["on_sheet"] is False


def test_a_weld_sign_in_a_leader_and_a_roughness_sign_on_a_leader_line(be, opened):
    """s222–s226 (r3 cause 4; lessons 12 С15, 33/7, 32/13): a plain «⊿» in a text drew «□» — KOMPAS keeps the sign as
    its special sign «@34~» (ASCON's Опора СБ), items [text, sign 34, «4»]; the roughness sign stood on a contour
    edge only — now drw_draw(type=rough) puts it on a leader line from a point."""
    from kompas_mcp.backends.com_base import as_list, cast, clean
    dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(dh)
    r = be.drw_draw(dh, 0, [
        {"type": "leader", "x1": 100, "y1": 100, "x2": 160, "y2": 130, "text": "ГОСТ 5264-80-Т3-⊿4"},
        {"type": "rough", "x1": 140, "y1": 60, "x2": 170, "y2": 85, "text": "Ra 3,2"},
        {"type": "rough", "x1": 140, "y1": 40, "x2": 170, "y2": 55, "text": "Rz 20", "method": "no_removal"}])
    assert [o["type"] for o in r["drawn"]] == ["leader", "rough", "rough"], r
    d, _ = be._drawing(dh)
    v0 = be._views(d).ViewByNumber(0)
    ld = as_list(cast(v0, "IDrawingContainer").Objects(20))[0]
    tx = cast(ld, "ILeader").TextOnShelf
    items = [(int(tx.TextLine(0).TextItem(j).ItemType), int(tx.TextLine(0).TextItem(j).Number))
             for j in range(int(tx.TextLine(0).Count))]
    assert (17, 34) in items and "⊿" not in clean(tx.Str), items
    roughs = cast(v0, "ISymbols2DContainer").Roughs
    assert int(roughs.Count) == 2
    for k in range(2):
        assert int(cast(roughs.Rough(k), "IBranchs").BranchCount) == 1
    assert be.drw_read(dh)["views"][0]["objects"] >= 3
    be.drw_view_edit(dh, 0, edit=[{"op": "layer", "name": "Знаки", "refs": [r["drawn"][1]["ref"]]}])
    # r3 cause 9 (s240): the marking sign «п.3» (a circle on a leader line): listed by drw_read, deleted
    mk = be.drw_draw(dh, 0, [{"type": "marking", "x1": 120, "y1": 100, "x2": 135, "y2": 125,
                              "text": "п.3"}])["drawn"][0]
    assert mk["type"] == "marking"
    assert be.drw_read(dh)["views"][0]["marker_leaders"] == ["п.3"]
    be.drw_view_edit(dh, 0, delete=[mk["ref"]])
    assert "marker_leaders" not in be.drw_read(dh)["views"][0]
    with pytest.raises(Exception, match="needs text"):
        be.drw_draw(dh, 0, [{"type": "rough", "x1": 1, "y1": 1, "x2": 2, "y2": 2}])


def test_the_mass_cell_of_the_stamp_shows_grams(be, opened, tmp_path):
    """s247 (r3 cause 11; lesson 6: «25,44 г», not «0,03»): the unit and the decimals of the stamp's mass are settings
    of the drawing, not a cell: drw_set_stamp(cells={}, mass_unit='g', mass_digits=1) turns 0,02 into 23,6 г."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 30, "h": 20}])["created"][0]
    be.part_extrude(h, sk, depth=5)
    mp = str(tmp_path / "mass.m3d")
    opened[-1] = be.doc_save(h, mp)["document"]["doc"]
    dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(dh)
    be.drw_create_views(dh, mp, ["front"], x=150, y=150)

    def mass_cell():
        r = be.stamp_get(dh)
        cells = r.get("cells") or r.get("stamp", {}).get("cells") or {}
        return next((v for k, v in cells.items() if str(k) in ("mass", "5")), None)
    before = mass_cell()
    r = be.drw_set_stamp(dh, {}, mass_unit="g", mass_digits=1)
    assert r["mass_format"]["after"] == {"unit": "g", "digits": 1}, r
    now = mass_cell()
    assert now != before and "23,6" in str(now) or "23.6" in str(now), (before, now)
    be.drw_set_stamp(dh, {}, mass_unit="kg", mass_digits=2)
    with pytest.raises(Exception, match="mass_unit"):
        be.drw_set_stamp(dh, {}, mass_unit="lb")

def test_a_drawings_own_spec_refuses_reserve_rows_and_names_the_cure(be, opened, tmp_path):
    """Pass 80 (lesson 12): the reserve rows change the position numbers of a specification DOCUMENT (the .spw
    recounts them on save — the sample's bolt 8 → 6), but NOT of a drawing's own table: KOMPAS took 2 blank rows
    there and kept the standard product at position 3 after save and reopen. The tool says so instead of appearing
    to work."""
    files = []
    for nm, mk, w in (("Rib", "ABC.041", 40), ("Plate", "ABC.042", 60)):
        h = be.doc_create("part")["document"]["doc"]
        sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": w, "h": 20}])["created"][0]
        be.part_extrude(h, sk, depth=5)
        be.part_set_properties(h, marking=mk, name=nm)
        p = str(tmp_path / f"{nm}.m3d")
        h = be.doc_save(h, p)["document"]["doc"]
        be._resolve(h)[0].Close(0)
        files.append(p)
    dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(dh)
    be.spec_edit(dh, attach=files)
    r = be.spec_edit(dh, on_sheet=True)
    assert {row["designation"]: row.get("position") for row in r["rows"]} == {"ABC.041": "1", "ABC.042": "2"}, \
        r["rows"]
    with pytest.raises(Exception, match="position numbers"):
        be.spec_edit(dh, reserve={"Детали": 2})

def test_placed_positions_can_be_cleared_and_placed_again(be, opened, tmp_path):
    """Verification 88 gap: a placed position leader could not be re-placed — the only way was to close the drawing
    and start over. drw_add_positions(clear=true) deletes the leaders of the view; alone it only clears."""
    parts = []
    for nm, mk in (("Плита", "АБВ.030"), ("Палец", "АБВ.031")):
        h = be.doc_create("part")["document"]["doc"]
        opened.append(h)
        sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 40, "h": 30}])["created"][0]
        be.part_extrude(h, sk, depth=10)
        be.part_set_properties(h, marking=mk, name=nm)
        path = str(tmp_path / f"{nm}.m3d")
        opened[-1] = be.doc_save(h, path)["document"]["doc"]
        parts.append(path)
    dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(dh)
    be.drw_draw(dh, 0, [{"type": "rect", "x": 100, "y": 150, "w": 60, "h": 40}])
    be.spec_edit(dh, attach=parts)
    rows = [r for r in be.spec_edit(dh, on_sheet=True)["rows"] if r.get("position")]
    be.drw_add_positions(dh, 0, [{"object": r["designation"], "point": [120.0 + 10 * k, 160.0]}
                                 for k, r in enumerate(rows)])
    placed = [p for v in be.drw_read(dh)["views"] for p in v.get("positions") or []]
    assert len(placed) == len(rows), placed
    assert all("shelf" in p and "arrow" in p for p in placed), placed     # the layout can be measured
    r = be.drw_add_positions(dh, 0, clear=True)
    assert len(r["cleared"]) == len(rows), r
    left = [p for v in be.drw_read(dh)["views"] for p in v.get("positions") or []]
    assert not left, left
    be.drw_add_positions(dh, 0, [{"object": rows[0]["designation"], "point": [120.0, 160.0]}])
    again = [p for v in be.drw_read(dh)["views"] for p in v.get("positions") or []]
    assert len(again) == 1, again

def test_a_leader_on_the_wrong_part_is_named_at_placement(be, opened, tmp_path):
    """Pass 88/89: 24 leaders were placed and the wrong-part mismatch surfaced only in a later review. The placement
    now compares every new leader's part with its specification row and names the mismatch in `warnings`."""
    def part(name, marking, body, depth):
        h = be.doc_create("part")["document"]["doc"]
        opened.append(h)
        sk = be.sketch_create(h, "XY", [body])["created"][0]
        be.part_extrude(h, sk, depth=depth)
        be.part_set_properties(h, marking=marking, name=name)
        be.material_apply(h, "Сталь 20 ГОСТ 1050-2013", 7.85)
        path = str(tmp_path / f"{name}.m3d")
        opened[-1] = be.doc_save(h, path)["document"]["doc"]
        return path
    plate = part("Плита", "АБВ.050", {"type": "rect", "x": 0, "y": 0, "w": 120, "h": 80}, 10)
    pin = part("Палец", "АБВ.051", {"type": "circle", "xc": 0, "yc": 0, "r": 4}, 20)
    asm = be.doc_create("assembly")["document"]["doc"]
    opened.append(asm)
    be.asm_add_component(asm, plate, fixed=True)
    p_obj = be.asm_add_component(asm, pin)["created"][0]
    be.asm_edit(asm, "move", p_obj, origin=[60, 40, 10])
    be.part_set_properties(asm, marking="АБВ.100", name="Узел")
    asm_path = str(tmp_path / "Узел7.a3d")
    opened[-1] = asm = be.doc_save(asm, asm_path)["document"]["doc"]
    spw = be.spec_create(asm, path=str(tmp_path / "Узел7.spw"))
    opened.append(spw["document"]["doc"])
    dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(dh)
    top = be.drw_create_views(dh, asm_path, ["front", "top"], scale=1.0, x=120, y=180)["views"][1]["number"]
    rows = [r for r in spw["rows"] if r.get("position")]
    plate_row = next(r for r in rows if "Плита" in (r.get("name") or ""))
    r = be.drw_add_positions(dh, top, [{"position": plate_row["position"], "point": [60, 40, 30]}])
    msgs = " ".join(r.get("warnings") or [])
    assert "points at" in msgs and "Плита" in msgs, r

def test_a_position_can_be_placed_by_component_and_lands_on_it(be, opened, tmp_path):
    """Pass 88/89: arrows placed on a bbox centre landed on other parts (18 POSITION_WRONG_PART). An item may now
    name the component (its obj: handle) instead of a point: the server finds a point of THAT part that the view
    shows, so the leader lands on it and the part-under-arrow check has nothing to report."""
    def part(name, marking, body, depth):
        h = be.doc_create("part")["document"]["doc"]
        opened.append(h)
        sk = be.sketch_create(h, "XY", [body])["created"][0]
        be.part_extrude(h, sk, depth=depth)
        be.part_set_properties(h, marking=marking, name=name)
        be.material_apply(h, "Сталь 20 ГОСТ 1050-2013", 7.85)
        path = str(tmp_path / f"{name}.m3d")
        opened[-1] = be.doc_save(h, path)["document"]["doc"]
        return path
    plate = part("Плита", "АБВ.060", {"type": "rect", "x": 0, "y": 0, "w": 120, "h": 80}, 10)
    pin = part("Палец", "АБВ.061", {"type": "circle", "xc": 0, "yc": 0, "r": 6}, 20)
    asm = be.doc_create("assembly")["document"]["doc"]
    opened.append(asm)
    be.asm_add_component(asm, plate, fixed=True)
    p_obj = be.asm_add_component(asm, pin)["created"][0]
    be.asm_edit(asm, "move", p_obj, origin=[60, 40, 10])
    be.part_set_properties(asm, marking="АБВ.110", name="Узел")
    asm_path = str(tmp_path / "Узел8.a3d")
    opened[-1] = asm = be.doc_save(asm, asm_path)["document"]["doc"]
    spw = be.spec_create(asm, path=str(tmp_path / "Узел8.spw"))
    opened.append(spw["document"]["doc"])
    dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(dh)
    top = be.drw_create_views(dh, asm_path, ["front", "top"], scale=1.0, x=120, y=180)["views"][1]["number"]
    rows = [r for r in spw["rows"] if r.get("position")]
    pin_row = next(r for r in rows if "Палец" in (r.get("name") or ""))
    r = be.drw_add_positions(dh, top, [{"position": pin_row["position"], "component": p_obj}])
    assert not [w for w in r.get("warnings") or [] if "points at" in w], r
    fs = be.doc_review(dh)["findings"]
    assert not [f for f in fs if f["code"] == "POSITION_WRONG_PART"], fs

def test_across_views_places_each_leader_on_a_view_that_shows_it(be, opened, tmp_path):
    """Pass 88/89: one view does not show the inside parts. across_views sends each item to the first view whose
    FindFace answers its component — a pin sunk in a plate's hole is hidden in the front view and visible in the top
    one, so the two leaders land on two views."""
    plate = be.doc_create("part")["document"]["doc"]
    opened.append(plate)
    sk = be.sketch_create(plate, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 120, "h": 80},
                                        {"type": "circle", "xc": 60, "yc": 40, "r": 4.5}])["created"][0]
    be.part_extrude(plate, sk, depth=10)
    be.part_set_properties(plate, marking="АБВ.070", name="Плита")
    be.material_apply(plate, "Сталь 20 ГОСТ 1050-2013", 7.85)
    plate_path = str(tmp_path / "Плита9.m3d")
    opened[-1] = be.doc_save(plate, plate_path)["document"]["doc"]
    pin = be.doc_create("part")["document"]["doc"]
    opened.append(pin)
    sk = be.sketch_create(pin, "XY", [{"type": "circle", "xc": 0, "yc": 0, "r": 4}])["created"][0]
    be.part_extrude(pin, sk, depth=8)
    be.part_set_properties(pin, marking="АБВ.071", name="Палец")
    be.material_apply(pin, "Сталь 20 ГОСТ 1050-2013", 7.85)
    pin_path = str(tmp_path / "Палец9.m3d")
    opened[-1] = be.doc_save(pin, pin_path)["document"]["doc"]
    asm = be.doc_create("assembly")["document"]["doc"]
    opened.append(asm)
    be.asm_add_component(asm, plate_path, fixed=True)
    p_obj = be.asm_add_component(asm, pin_path)["created"][0]
    be.asm_edit(asm, "move", p_obj, origin=[60, 40, 1])
    be.part_set_properties(asm, marking="АБВ.120", name="Узел")
    asm_path = str(tmp_path / "Узел9.a3d")
    opened[-1] = asm = be.doc_save(asm, asm_path)["document"]["doc"]
    spw = be.spec_create(asm, path=str(tmp_path / "Узел9.spw"))
    opened.append(spw["document"]["doc"])
    dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(dh)
    be.drw_create_views(dh, asm_path, ["front", "top"], scale=1.0, x=120, y=180)
    rows = [r for r in spw["rows"] if r.get("position")]
    items = [{"position": r["position"], "component": c}
             for r, c in zip(rows, [o for o in (be.asm_components(asm)["components"])], strict=False)]
    by_des = {c["marking"]: c["obj"] for c in be.asm_components(asm)["components"] if c.get("marking")}
    items = [{"position": r["position"], "component": by_des[r["designation"]]}
             for r in rows if r.get("designation") in by_des]
    r = be.drw_add_positions(dh, 0, items, across_views=True)
    assert len(r["leaders"]) == len(items), r
    assert not [w for w in r.get("warnings") or [] if "no view" in w], r
    assert sum(r["across_views"].values()) == len(items), r


def test_a_drawing_table_is_drawn_with_its_rows_and_cells(be, opened, tmp_path):
    """Lesson 8 «Исполнения» (C-marks, 13.12): the sample's таблица исполнений (ГОСТ 2.113) was drawn with lines,
    because drw_draw had no table. type=table makes a drawing table on the sheet: the grid of 1 mm cells is combined
    into the asked columns, the texts read back, x/y are the top-left corner and the rows go down."""
    from kompas_mcp.backends.com import cast
    dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(dh)
    rows = [["Исполнение", "А", "Б"], ["Масса, кг", "1,2", "1,4"], ["", "2,5", "3,0"]]
    r = be.drw_draw(dh, 0, [{"type": "table", "x": 40, "y": 250, "rows": rows, "widths": [40, 30, 30],
                             "row_h": 10}])
    tab = r["drawn"][0]
    assert tab["type"] == "table" and tab["rows"] == 3 and tab["cols"] == 3, tab
    assert tab["x"] == 40 and tab["y"] == 250, tab
    d, _ = be._resolve(dh)
    tabs = cast(be._views(d).ViewByNumber(0), "ISymbols2DContainer").DrawingTables
    assert int(tabs.Count) == 1
    dt = cast(tabs.Item(0), "IDrawingTable")
    assert (round(float(dt.X), 1), round(float(dt.Y), 1)) == (40.0, 250.0)
    tb = cast(dt, "ITable")
    assert (int(tb.RowsCount), int(tb.ColumnsCount)) == (3, 3), (tb.RowsCount, tb.ColumnsCount)
    for r_i, row in enumerate(rows):
        for c_i, want in enumerate(row):
            if want:
                tx = cast(cast(tb.Cell(r_i, c_i), "ITableCell").Text, "IText")
                assert tx.Str == want, (r_i, c_i, tx.Str)
    # widths are rounded to whole millimetres; a row with fewer cells is refused before KOMPAS is touched
    with pytest.raises(Exception, match="as many cells"):
        be.drw_draw(dh, 0, [{"type": "table", "x": 40, "y": 150, "rows": [["а", "б"]], "widths": [40, 30, 30]}])
    # a table is placed only on the sheet, not inside a view
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 30, "h": 20}])["created"][0]
    be.part_extrude(h, sk, depth=5)
    mp = str(tmp_path / "tbl.m3d")
    h = be.doc_save(h, mp)["document"]["doc"]
    opened[-1] = h
    be.drw_create_views(dh, mp, ["front"], x=150, y=150)
    with pytest.raises(Exception, match="SHEET"):
        be.drw_draw(dh, 1, [{"type": "table", "x": 40, "y": 120, "rows": [["а"]], "widths": [20]}])

