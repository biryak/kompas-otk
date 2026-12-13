"""The geometry the drawing tools compute before they touch KOMPAS: dimension plans, shelves of position leaders,
gaps between views. Pure functions — no KOMPAS needed."""

import math

import pytest

from kompas_mcp.errors import Code, KompasMcpError


def _flat(p, _what):
    """A front view at scale 1: model (x, y, z) -> view (x, y)."""
    return float(p[0]), float(p[1])


@pytest.fixture(scope="module")
def drawing():
    return pytest.importorskip("kompas_mcp.backends.com_drawing", reason="needs pywin32 and a KOMPAS installation",
                               exc_type=ImportError)


@pytest.fixture(scope="module")
def layout():
    return pytest.importorskip("kompas_mcp.backends.com_layout", reason="needs pywin32 and a KOMPAS installation",
                               exc_type=ImportError)


def test_linear_auto_picks_the_longer_direction_and_offsets_outside(drawing):
    kind, _, g, expect = drawing.plan_dimension(0, {"p1": [0, 0, 0], "p2": [100, 20, 0]}, 1.0, _flat)
    assert kind == "linear" and expect == 100
    assert g == (0, 0, 100, 20, 50, 30, "horizontal")            # 10 mm above the higher point
    _, _, g, expect = drawing.plan_dimension(0, {"p1": [0, 0, 0], "p2": [5, 40, 0], "offset": -10}, 1.0, _flat)
    assert g[6] == "vertical" and expect == 40 and g[4:6] == (-10, 20)   # negative offset: left of the left point


def test_offset_is_sheet_mm_so_it_shrinks_with_the_view_scale(drawing):
    _, _, g, _ = drawing.plan_dimension(0, {"p1": [0, 0, 0], "p2": [100, 0, 0], "offset": 10}, 0.5, _flat)
    assert g[5] == 20                                             # 10 mm on the sheet = 20 mm in a 1:2 view


def test_aligned_dimension_goes_along_the_normal(drawing):
    _, _, g, expect = drawing.plan_dimension(
        0, {"p1": [0, 0, 0], "p2": [30, 40, 0], "orientation": "aligned", "offset": 10}, 1.0, _flat)
    assert expect == pytest.approx(50) and g[6] == "aligned"
    assert (g[4], g[5]) == pytest.approx((15 - 8, 20 + 6))        # the midpoint moved 10 mm along (-0.8, 0.6)


def test_angle_takes_the_smaller_angle_counter_clockwise(drawing):
    spec = {"kind": "angle", "vertex": [0, 0, 0], "p1": [0, 10, 0], "p2": [10, 0, 0]}
    kind, _, (vx, vy, a1, a2, rad), sweep = drawing.plan_dimension(0, spec, 2.0, _flat)
    assert kind == "angle" and (vx, vy) == (0, 0)
    assert (a1, a2, sweep) == pytest.approx((0, 90, 90))          # swapped so that a1 -> a2 is the 90° side
    assert rad == 10                                              # 20 mm on the sheet in a 2:1 view


def test_diameter_radius_and_thread_expected_values(drawing):
    assert drawing.plan_dimension(0, {"kind": "diameter", "center": [1, 2, 0], "radius": 8}, 1.0, _flat)[2:] == \
        ((1, 2, 8.0), 16.0)
    assert drawing.plan_dimension(0, {"kind": "radius", "center": [1, 2, 0], "radius": 8}, 1.0, _flat)[3] == 8.0
    kind, _, g, expect = drawing.plan_dimension(0, {"kind": "thread", "center": [0, 0, 0], "thread": "M10"}, 1.0,
                                                 _flat)
    assert kind == "thread" and g == (0, 0, 5.0) and expect == 10.0


@pytest.mark.parametrize("spec, text", [
    ({"p1": [0, 0, 0], "p2": [0, 0, 5]}, "zero length"),                       # the points coincide in this view
    ({"kind": "angle", "vertex": [0, 0, 0], "p1": [1, 0, 0], "p2": [-1, 0, 0]}, "parallel"),
    ({"kind": "angle", "vertex": [0, 0, 0], "p1": [0, 0, 0], "p2": [1, 0, 0]}, "coincide with the vertex"),
    ({"kind": "radius", "center": [0, 0, 0], "radius": 0}, "radius must be > 0"),
    ({"kind": "thread", "center": [0, 0, 0], "thread": "резьба"}, "metric designation"),
    ({"kind": "roughness", "p1": [0, 0, 0]}, "roughness needs text"),
    ({"kind": "chamfer"}, "kind:"),
])
def test_bad_dimension_specs_are_refused_before_anything_is_drawn(drawing, spec, text):
    with pytest.raises(KompasMcpError) as e:
        drawing.plan_dimension(3, spec, 1.0, _flat)
    assert e.value.code == Code.VALIDATION and text in e.value.message


def test_shelves_form_a_column_ordered_like_the_arrows(drawing):
    arrows = [(10.0, 0.0), (20.0, 30.0), (15.0, 60.0)]
    s = drawing.shelf_layout(arrows, [0, 1, 2], (0.0, 0.0, 40.0, 60.0), "right", 15.0, 10.0)
    assert {x for x, _ in s.values()} == {55.0}                   # one column, 15 mm right of the view box
    ys = [s[i][1] for i in (0, 1, 2)]
    assert ys == sorted(ys)                                       # same order as the arrows: no crossing leaders
    assert ys[1] - ys[0] == pytest.approx(10) and ys[2] - ys[1] == pytest.approx(10)
    # no leader lies in line with its shelf (it would read as one long shelf)
    assert all(not math.isclose(s[i][1], arrows[i][1], abs_tol=1e-6) for i in s)


def test_shelves_in_a_row_and_only_for_the_items_without_their_own(drawing):
    arrows = [(30.0, 5.0), (10.0, 5.0), (20.0, 5.0)]
    s = drawing.shelf_layout(arrows, [0, 1], (0.0, 0.0, 40.0, 10.0), "top", 5.0, 10.0)
    assert set(s) == {0, 1} and {y for _, y in s.values()} == {15.0}
    assert s[1][0] < s[0][0]                                      # left arrow -> left shelf
    assert drawing.shelf_layout(arrows, [], (0, 0, 1, 1), "left", 5.0, 10.0) == {}


def test_view_gap_findings(layout):
    rects = {1: (0.0, 0.0, 50.0, 50.0, "Спереди"), 2: (40.0, 40.0, 90.0, 90.0, "Сверху"),
             3: (55.0, 0.0, 100.0, 30.0, "Слева"), 4: (300.0, 300.0, 350.0, 350.0, "Изометрия")}
    found = layout.view_gap_findings(rects, {1}, 10.0)
    assert [(f["code"], f["view"], f["other"]) for f in found] == [("VIEW_OVERLAP", 1, 2), ("VIEWS_TOO_CLOSE", 1, 3)]
    assert "5 mm apart" in found[1]["message"]
    # pairs without a given view are someone else's business; far views are fine
    assert layout.view_gap_findings(rects, {4}, 10.0) == []
    # views 2 and 3 are exactly 10 mm apart: enough, so only their pairs with view 1 are reported
    assert [(f["view"], f["other"]) for f in layout.view_gap_findings(rects, {2, 3}, 10.0)] == [(1, 2), (1, 3)]


# ---- plan 09 «Выноски за рамкой» В.1 / В.2: nothing of a leader outside the frame or on the title block
W, H = 297.0, 210.0
TITLE = [("VIEW_ON_TITLE_BLOCK", "the title block", (W - 5 - 185, 5.0, W - 5, 60.0))]


def test_box_problem_names_the_margin_and_the_title_block(layout):
    assert layout.box_problem((100, 100, 120, 110), W, H, TITLE) is None
    assert "11 mm right of the frame" in layout.box_problem((280, 100, 303, 110), W, H, TITLE)
    assert "10 mm left of the frame" in layout.box_problem((10, 100, 30, 110), W, H, TITLE)
    assert "title block" in layout.box_problem((150, 20, 170, 30), W, H, TITLE)
    assert layout.box_problem((291.8, 100, 292.4, 110), W, H, TITLE) is None       # inside the 0.5 mm tolerance


def _place(drawing, view_x, side="right", n=2, shelf=None, view_w=80.0):
    arrows = [(40.0, 20.0 + 10 * k) for k in range(n)]
    labels = [str(k + 1) for k in range(n)]
    return drawing.place_shelves(arrows, labels, shelf or {}, (0.0, 0.0, view_w, 40.0), side, 15.0, 10.0,
                                 (view_x, 120.0), 1.0, W, H, TITLE)


def test_shelves_stay_asked_side_when_they_fit(drawing):
    side, shelves, note = _place(drawing, 100.0)
    assert side == "right" and note is None and {x for x, _ in shelves.values()} == {95.0}


def test_shelves_move_to_the_left_when_the_view_is_at_the_right_edge(drawing):
    side, shelves, note = _place(drawing, 200.0)            # the right side would end at 295 + 12 > 292
    assert side != "right" and note and "did not fit" in note
    for i, (x, y) in shelves.items():
        assert not drawing.box_problem(drawing.shelf_box(200 + x, 120 + y, str(i + 1), side == "left"), W, H, TITLE)


def test_shelves_slide_along_the_view_off_the_title_block(drawing):
    # the right column would stand on the title block (its top is y = 60) unless it slides up or goes elsewhere
    arrows = [(40.0, 5.0), (40.0, 15.0)]
    side, shelves, note = drawing.place_shelves(arrows, ["1", "2"], {}, (0.0, 0.0, 80.0, 40.0), "right", 15.0, 10.0,
                                                (130.0, 50.0), 1.0, W, H, TITLE)
    assert note
    for i, (x, y) in shelves.items():
        assert not drawing.box_problem(drawing.shelf_box(130 + x, 50 + y, str(i + 1), side == "left"), W, H, TITLE)


def test_auto_side_puts_each_shelf_beside_its_arrow(drawing):
    """Pass 68 F68-C3: a harness — the connector at the left end and two wires at the right; side="auto" sends the
    left one's shelf to the left of the view (not along the trunk to the right), the others to the right."""
    arrows = [(5.0, 20.0), (70.0, 30.0), (75.0, 10.0)]
    shelves, left, note = drawing.place_shelves_sides(arrows, ["4", "1", "2"], {}, (0.0, 0.0, 80.0, 40.0), "auto",
                                                      15.0, 10.0, (100.0, 120.0), 1.0, W, H, TITLE)
    assert left == {0} and note is None
    assert shelves[0][0] < 0 and shelves[1][0] > 80 and shelves[2][0] > 80
    assert shelves[1][1] > shelves[2][1]                       # the right column keeps the arrows' order
    # one side asked: as place_shelves, all to the right
    shelves, left, _ = drawing.place_shelves_sides(arrows, ["4", "1", "2"], {}, (0.0, 0.0, 80.0, 40.0), "right",
                                                   15.0, 10.0, (100.0, 120.0), 1.0, W, H, TITLE)
    assert left == set() and all(x > 80 for x, _ in shelves.values())


def test_shelves_do_not_stand_on_a_neighbour_view_nor_on_each_other(drawing):
    other = ("VIEW_OVERLAP", "view «Сверху»", (190.0, 100.0, 270.0, 140.0))
    arrows = [(40.0, 10.0 * k) for k in range(4)]
    side, shelves, _ = drawing.place_shelves(arrows, ["1", "2", "3", "4"], {}, (0.0, 0.0, 80.0, 40.0), "right", 15.0,
                                             10.0, (100.0, 100.0), 1.0, W, H, [*TITLE, other])
    boxes = [drawing.shelf_box(100 + x, 100 + y, str(i + 1), side == "left") for i, (x, y) in shelves.items()]
    for k, a in enumerate(boxes):
        assert not drawing.box_problem(a, W, H, [*TITLE, other])
        for b in boxes[k + 1:]:
            assert not (a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3])


def test_shelves_refused_when_nothing_fits(drawing):
    with pytest.raises(ValueError, match="frame|title block"):
        drawing.place_shelves([(40.0, 20.0)], ["1"], {}, (0.0, 0.0, 400.0, 400.0), "right", 15.0, 10.0,
                              (-100.0, -100.0), 1.0, W, H, TITLE)


def test_a_shelf_given_by_hand_outside_the_frame_is_refused(drawing):
    with pytest.raises(ValueError, match="position 1.*right of the frame"):
        _place(drawing, 100.0, n=1, shelf={0: (200.0, 20.0)})        # sheet x = 300


def test_shelf_box_grows_with_the_label(drawing):
    widths = [drawing.shelf_box(100, 100, "1" * n, False)[2] - 100 for n in (1, 2, 3, 7)]
    # s90 measured 9.5 / 14 / 18 / 35.3 mm beyond the shelf point: the box must hold them
    assert all(w >= m for w, m in zip(widths, (9.5, 14, 18, 35.3), strict=True)), widths
    left = drawing.shelf_box(100, 100, "12", True)
    assert left[2] == 100 and left[0] < 100 - 14


def test_shelves_keep_off_the_place_reserved_for_a_tt(drawing):
    reserve = ("VIEW_ON_TECH_REQUIREMENTS", "the place kept for the technical requirements",
               (W - 5 - 185, 60.0, W - 5, 100.0))
    arrows = [(40.0, 5.0), (40.0, 15.0)]
    side, shelves, _ = drawing.place_shelves(arrows, ["1", "2"], {}, (0.0, 0.0, 80.0, 40.0), "right", 15.0, 10.0,
                                             (30.0, 62.0), 1.0, W, H, [*TITLE, reserve])
    for i, (x, y) in shelves.items():
        assert not drawing.box_problem(drawing.shelf_box(30 + x, 62 + y, str(i + 1), side == "left"), W, H,
                                       [*TITLE, reserve])


def test_angle_text_is_degrees_and_minutes(drawing):
    assert drawing.deg_text(116.565051) == "116°34'"
    assert drawing.deg_text(30.0) == "30°"
    assert drawing.deg_text(12.0917) == "12°6'"
    assert drawing.deg_text(59.9999) == "60°"


def test_helix_input_is_checked_before_kompas():
    com = pytest.importorskip("kompas_mcp.backends.com", reason="needs pywin32 and a KOMPAS installation",
                              exc_type=ImportError)
    be = object.__new__(com.ComBackend)
    for spec, text in (({"pitch": 5, "turns": 6}, "diameter"), ({"diameter": 20, "pitch": 5}, "exactly two"),
                       ({"diameter": 20, "pitch": 5, "turns": 6, "height": 30}, "exactly two"),
                       ({"diameter": -1, "pitch": 5, "turns": 6}, "> 0"),
                       ({"diameter": 20, "pitch": 5, "turns": 6, "plane": "AB"}, "XY | ZX | ZY"),
                       ({"diameter": 20, "pitch": 5, "turns": 6, "colour": 1}, "unknown"),
                       ({"diameter": 20, "pitch": 5, "turns": 6, "anchor": [10, 20, 0]}, "two numbers"),
                       ({"diameter": 20, "pitch": 5, "turns": 6, "anchor": 10}, "two numbers"),
                       ({"diameter": 20, "pitch": 5, "turns": 6, "anchor": ["a", 20]}, "two numbers"),
                       ({"diameter": 20, "pitch": 5, "turns": 6, "anchor": [float("nan"), 0]}, "finite"),
                       ({"diameter": float("nan"), "pitch": 5, "turns": 6}, "finite"),
                       ({"diameter": 20, "pitch": float("inf"), "turns": 6}, "finite"),
                       ({"diameter": "abc", "pitch": 5, "turns": 6}, "must be numbers"),
                       ({"diameter": 10 ** 400, "pitch": 5, "turns": 6}, "must be numbers")):
        with pytest.raises(KompasMcpError) as e:
            be._op_helix({}, spec)
        assert e.value.code == Code.VALIDATION and text in str(e.value), (spec, e.value)
    with pytest.raises(KompasMcpError) as e:                     # the echo is what the caller sent, nothing else
        be._op_helix({}, {"diameter": "abc", "pitch": 5, "turns": 6})
    assert e.value.details == {"given": {"diameter": "abc", "pitch": "5", "turns": "6"}}, e.value.details


def test_a_free_dict_flag_takes_true_false_and_0_1_only():
    """perf be320c3: `bool("false")` is True, so a string once flipped a switch silently (closed a net, mirrored an
    arc, made a variable external, hid a group). flag() takes true/false and 0/1 (what the pydantic bool arguments
    take) and refuses the rest."""
    pytest.importorskip("kompas_mcp.backends.com", reason="needs pywin32 and a KOMPAS installation",
                        exc_type=ImportError)
    from kompas_mcp.backends.com_base import flag
    assert flag({"a": True}, "a") is True and flag({"a": False}, "a") is False
    assert flag({"a": 1}, "a") is True and flag({"a": 0}, "a") is False
    assert flag({"a": 1.0}, "a") is True and flag({"a": 0.0}, "a") is False   # perf ff2ef5e: a computed flag
    assert flag({}, "a", True) is True and flag({"a": None}, "a", True) is True
    for bad in ("false", "no", 2, [1]):
        with pytest.raises(KompasMcpError) as e:
            flag({"a": bad}, "a")
        assert e.value.code == Code.VALIDATION and "not true/false" in str(e.value), (bad, e.value)


def test_surface_keys_are_checked_before_kompas():
    """perf 2742f70 P3 (second case after helix.anchor): the key check of _op_surface runs before ctx["part"], so a
    refusal costs no stage — keep it offline instead of paying a live one."""
    com = pytest.importorskip("kompas_mcp.backends.com", reason="needs pywin32 and a KOMPAS installation",
                              exc_type=ImportError)
    be = object.__new__(com.ComBackend)
    for spec, text in (({"op": "ruled", "curves1": ["a"], "curves2": ["b"], "split": True}, "unknown"),
                       ({"op": "ruled", "curves1": ["a"]}, "missing"),
                       ({"op": "ruled", "curves1": ["a"], "curves2": ["b"], "split_edges": "false"}, "true/false"),
                       ({"op": "stitch", "surfaces": ["a"], "solid": "true"}, "true/false"),
                       ({"op": "remove_faces", "faces": ["a"], "keep_body": 2}, "true/false"),
                       ({"op": "points", "rows": [[[0, 0, 0], [1, 0, 0]], [[0, 1, 0], [1, 1, 0]]],
                         "closed_v": "false"}, "true/false"),
                       ({"op": "extrude", "sketch": "a", "depth": 5, "reverse": "no"}, "true/false"),
                       ({"op": "nope"}, "surface.op")):
        with pytest.raises(KompasMcpError) as e:
            be._op_surface({}, spec)
        assert e.value.code == Code.VALIDATION and text in str(e.value), (spec, e.value)


def test_embodiment_delete_and_renumber_inputs_are_checked_before_kompas():
    com = pytest.importorskip("kompas_mcp.backends.com", reason="needs pywin32 and a KOMPAS installation",
                              exc_type=ImportError)

    class Em:
        EmbodimentCount = 3
        CurrentEmbodimentIndex = 2

    be = object.__new__(com.ComBackend)
    be._emb = lambda doc: (None, None, Em())                                   # type: ignore[method-assign]
    be._emb_list = lambda em: [{"index": 0, "number": ""}, {"index": 1, "number": "-01"},   # type: ignore[method-assign]
                               {"index": 2, "number": "-02"}]
    for kw, text in (({"action": "delete"}, "index must be 0..2"), ({"action": "delete", "index": 9}, "index must be"),
                     ({"action": "delete", "index": 0}, "base part"),
                     ({"action": "renumber", "index": 0, "number": "05"}, "not the base part"),
                     ({"action": "renumber", "index": 1}, "like '02'"),
                     ({"action": "renumber", "index": 1, "number": "x"}, "like '02'"),
                     ({"action": "renumber", "index": 1, "number": "2"}, "already exists")):
        with pytest.raises(KompasMcpError) as e:
            be.embodiment("doc", **kw)
        assert e.value.code == Code.VALIDATION and text in str(e.value), (kw, e.value)


# ---- plan 09 П.29 / Е7: drw_draw — sheet mm -> view mm, the frame, the input checks (no KOMPAS)
def test_drw_draw_coordinates_follow_the_view_and_stay_in_the_frame(drawing):
    e = drawing.view_coords({"type": "line", "x1": 120, "y1": 80, "x2": 220, "y2": 80, "style": "axis"}, 0,
                            100.0, 60.0, 2.0, W, H)
    assert (e["x1"], e["y1"], e["x2"], e["y2"]) == (10.0, 10.0, 60.0, 10.0) and e["style"] == "axis"
    c = drawing.view_coords({"type": "circle", "xc": 150, "yc": 100, "r": 20}, 1, 100.0, 60.0, 2.0, W, H)
    assert (c["xc"], c["yc"], c["r"]) == (25.0, 20.0, 10.0)                      # a length is ÷ scale, not shifted
    p = drawing.view_coords({"type": "polyline", "points": [[30, 30], [50, 30], [50, 50]]}, 2, 0.0, 0.0, 1.0, W, H)
    assert p["points"] == [[30.0, 30.0], [50.0, 30.0], [50.0, 50.0]]
    # protocol 60 (lesson 8, A53 / A54): a view turned 180° — sheet points turned back about its origin, a text
    # stays level on the sheet, a rect becomes its four corners, a shelf keeps its side on the sheet
    t = drawing.view_coords({"type": "line", "x1": 120, "y1": 80, "x2": 140, "y2": 80}, 3, 100.0, 60.0, 2.0, W, H,
                            turn=180.0)
    assert [round(t[k], 9) for k in ("x1", "y1", "x2", "y2")] == [-10.0, -10.0, -20.0, -10.0]
    tx = drawing.view_coords({"type": "text", "x": 120, "y": 80, "text": "А"}, 4, 100.0, 60.0, 1.0, W, H, turn=180.0)
    assert tx["angle"] == 180.0
    r = drawing.view_coords({"type": "rect", "x": 110, "y": 70, "w": 10, "h": 5}, 5, 100.0, 60.0, 1.0, W, H,
                            turn=90.0)
    assert r["type"] == "polyline" and r["closed"] and [[round(c, 9) for c in p] for p in r["points"]] == [
        [10.0, -10.0], [10.0, -20.0], [15.0, -20.0], [15.0, -10.0]]
    ld = drawing.view_coords({"type": "leader", "x1": 120, "y1": 80, "x2": 140, "y2": 90, "text": "1"}, 6, 100.0,
                             60.0, 1.0, W, H, turn=180.0)
    assert ld["left"] is True
    for o, text in (({"type": "line", "x1": 10, "y1": 50, "x2": 60, "y2": 50}, "left of the frame"),
                    ({"type": "circle", "xc": 290, "yc": 100, "r": 10}, "right of the frame"),
                    ({"type": "text", "x": 30, "y": 205, "text": "Тест"}, "above the frame"),
                    ({"type": "text", "x": 30, "y": 100, "text": " "}, "needs text"),
                    ({"type": "banana"}, "line | rect"),
                    ({"type": "line", "x1": 30, "y1": 50}, "missing")):
        with pytest.raises(KompasMcpError) as ex:
            drawing.view_coords(o, 0, 0.0, 0.0, 1.0, W, H)
        assert ex.value.code == Code.VALIDATION and text in str(ex.value), (o, ex.value)


def test_drw_draw_refuses_the_title_block_a_wide_text_and_an_unknown_style(drawing, layout):
    for o, text in (({"type": "text", "x": 200, "y": 20, "text": "Тест"}, "title block"),
                    ({"type": "circle", "xc": 250, "yc": 40, "r": 10}, "title block"),
                    ({"type": "text", "x": 270, "y": 100, "text": "Двадцать знаков", "height": 7},
                     "right of the frame"),
                    ({"type": "line", "x1": 30, "y1": 50, "x2": 60, "y2": 50, "style": "wavy"}, "main | thin")):
        with pytest.raises(KompasMcpError) as ex:
            drawing.view_coords(o, 0, 0.0, 0.0, 1.0, W, H, TITLE)
        assert ex.value.code == Code.VALIDATION and text in str(ex.value), (o, ex.value)
    ok = drawing.view_coords({"type": "text", "x": 30, "y": 100, "text": "Тест", "height": 5}, 0, 0.0, 0.0, 1.0, W, H,
                             TITLE)
    assert ok["x"] == 30.0
    from kompas_mcp.backends.com_part import LINE_STYLES
    assert tuple(LINE_STYLES) == layout.LINE_STYLE_NAMES


def test_a_second_sheet_stands_one_sheet_width_to_the_right(drawing):
    """Pass E3–E5, F25-E4-1: a ВП's row number on sheet 2 sits at (N-1) x the sheet width + 25 mm, and the frame check
    knew only sheet 1 — it refused the text as «50 mm right of the frame» (6 of 7 BOMs could not be laid out)."""
    ok = drawing.view_coords({"type": "text", "x": W + 30, "y": 100, "text": "№ строки"}, 0, 0.0, 0.0, 1.0, W, H,
                             sheets=2)
    assert round(ok["x"], 6) == W + 30
    with pytest.raises(KompasMcpError) as ex:
        drawing.view_coords({"type": "text", "x": W + 5, "y": 100, "text": "№ строки"}, 0, 0.0, 0.0, 1.0, W, H,
                            sheets=2)
    assert "left of the frame" in str(ex.value) and "sheet 2" in str(ex.value), ex.value
    with pytest.raises(KompasMcpError, match="only 2"):
        drawing.view_coords({"type": "text", "x": 2 * W + 30, "y": 100, "text": "x"}, 0, 0.0, 0.0, 1.0, W, H,
                            sheets=2)


def test_auto_scale_enlarges_a_small_part_and_reduces_a_big_one():
    """П.29 / gap Е22: a part filling 8 % of the free field (a 3.5× linear margin) was left at 1:1."""
    from kompas_mcp.backends.com_layout import LayoutOps
    field = (0.0, 0.0, 400.0, 277.0)
    room = 2 * LayoutOps.DIM_ROOM
    fw, fh = 400 - room, 277 - room
    small = (0.0, 0.0, fw / 3.5, fh / 3.5)                    # fits 3.5 times: 2.5:1 (1.25 × 2.5 = 3.1 <= 3.5)
    assert LayoutOps._auto_scale(small, field, 1.0) == 2.5
    barely = (0.0, 0.0, fw / 1.2, fh / 1.2)                   # fits 1.2 times: stays 1:1
    assert LayoutOps._auto_scale(barely, field, 1.0) == 1.0
    big = (0.0, 0.0, fw * 1.8, fh * 1.8)                      # 1.8 times too big: 1:2
    assert LayoutOps._auto_scale(big, field, 1.0) == 0.5


def test_a_specification_open_with_unsaved_changes_is_not_closed_before_the_refusal(tmp_path, monkeypatch):
    """perf d41dc8b P1: `finally: Close(0)` closed the user's window WITHOUT saving after the refusal «open with
    unsaved changes». The refusal comes first, and nothing is closed."""
    import pytest

    from kompas_mcp.backends import com_spec
    from kompas_mcp.errors import KompasMcpError

    class FakeDoc:
        DocumentType = com_spec.ksDocumentSpecification
        Changed = True
        closed = 0

        def Close(self, mode):  # noqa: N802
            self.closed += 1

    path = tmp_path / "old.spw"
    path.write_text("x")
    doc = FakeDoc()
    ops = com_spec.SpecOps()
    ops._find_open = lambda p: doc                                  # type: ignore[method-assign]
    ops._close_tracked = lambda d: d.Close(0)                       # type: ignore[attr-defined]  (DocOps, via doc_close)
    monkeypatch.setattr(com_spec, "cast", lambda o, i: o)
    with pytest.raises(KompasMcpError, match="unsaved changes"):
        ops._spec_rows_to_keep(str(path))
    assert doc.closed == 0
    doc.Changed = False                                             # unchanged: its window may close, said so
    doc.SpecificationDescriptions = type("S", (), {"Active": None})()
    rows, closed = ops._spec_rows_to_keep(str(path))
    assert rows == [] and closed is True and doc.closed == 1


def test_position_leaders_that_cross_or_whose_shelves_overlap_are_named():
    """UX review M7 / ANNOTATION_OVERLAP: pure checks over the sheet-mm arrow and shelf of new position leaders."""
    from kompas_mcp.backends.com_drawing import leader_problems, segments_cross
    assert segments_cross((0, 0), (10, 10), (0, 10), (10, 0))
    assert not segments_cross((0, 0), (10, 0), (0, 5), (10, 5))
    assert not segments_cross((0, 0), (5, 5), (5, 5), (10, 0))            # a shared end point is not a crossing
    crossing = [{"position": "1", "arrow": [50, 50], "shelf": [100, 80]},
                {"position": "2", "arrow": [50, 80], "shelf": [100, 50]}]
    assert any("lines of positions 1 and 2 cross" in m for m in leader_problems(crossing))
    clear = [{"position": "1", "arrow": [50, 50], "shelf": [100, 50]},
             {"position": "2", "arrow": [50, 80], "shelf": [100, 80]}]
    assert leader_problems(clear) == []
    stacked = [{"position": "1", "arrow": [50, 50], "shelf": [100, 50]},
               {"position": "2", "arrow": [50, 60], "shelf": [100, 54]}]   # 4 mm apart: a 9.5 mm shelf box overlaps
    assert any("shelves of positions 1 and 2" in m for m in leader_problems(stacked))


def test_a_reference_dimension_takes_no_value_and_the_tree_slim_keeps_the_structured_rows():
    """perf 92e7c45 P3 / 6926781 P2: `reference` with value / var / expr is refused before KOMPAS; the text of an
    inspect_model answer drops the usual tree fields while structured_content keeps the whole rows."""
    import json

    import pytest

    from kompas_mcp.app import ok
    from kompas_mcp.backends.com_sketch import check_keys
    from kompas_mcp.errors import KompasMcpError
    from kompas_mcp.tools_core import _slim_tree

    with pytest.raises(KompasMcpError, match="holds nothing"):
        check_keys([], [], [{"type": "length", "of": "a", "reference": True, "value": 30}])
    check_keys([], [], [{"type": "length", "of": "a", "reference": True}])
    res = {"tree": [{"name": "Эскиз:1", "valid": True, "error": 0, "excluded": False, "index": 0},
                    {"name": "Вырез", "valid": False, "error": 3, "excluded": True, "index": 1}]}
    r = ok(res, slim_text=_slim_tree(res))
    text = json.loads(r.content[0].text)["tree"]
    assert text[0] == {"name": "Эскиз:1", "index": 0} and text[1]["valid"] is False and text[1]["error"] == 3
    assert r.structured_content["tree"][0]["valid"] is True            # the second channel is as it was


def test_a_tt_line_with_a_fraction_becomes_text_items():
    """Г6 (s155): «{{числитель|знаменатель}}» -> items string / numerator / denominator / end."""
    from kompas_mcp.backends.com_drawing_dims import DrawingDimOps
    assert DrawingDimOps._tt_parts("Покрытие {{10|20}} мм") == [(0, "Покрытие "), (1, "10"), (2, "20"), (3, ""),
                                                           (0, " мм")]
    assert DrawingDimOps._tt_parts("{{1|2}}") == [(0, ""), (1, "1"), (2, "2"), (3, "")]
    assert DrawingDimOps._tt_parts("Без дроби 1/2") == [(0, "Без дроби 1/2")]


def test_a_dimension_text_fraction_becomes_kompas_markup():
    from kompas_mcp.backends.com_drawing_dims import DrawingDimOps
    assert DrawingDimOps._fractions_markup("{{H7|g6}}") == "$dH7;g6$"
    assert DrawingDimOps._fractions_markup("2 отв. {{+0,1|-0,2}}") == "2 отв. $d+0,1;-0,2$"
    assert DrawingDimOps._fractions_markup("М6/m6") == "М6/m6"

# ---- plan 11 G-4: the arguments of drw_add_base / drw_add_geom_tolerance are checked before KOMPAS
def test_gdt_arguments_are_checked_before_kompas():
    from kompas_mcp.errors import Code, KompasMcpError
    dd = pytest.importorskip("kompas_mcp.backends.com_drawing_draw", reason="needs pywin32",
                             exc_type=ImportError)
    assert dd._gdt_point([10, 20], "at") == (10.0, 20.0)
    for bad in ([1], [1, 2, 3], ["a", 2], [float("nan"), 1]):
        with pytest.raises(KompasMcpError) as ex:
            dd._gdt_point(bad, "at")
        assert ex.value.code == Code.VALIDATION
    assert dd._gdt_letter("Ж") == "Ж" and dd._gdt_letter(" B ") == "B"
    for bad in ("", "ab", "1"):
        with pytest.raises(KompasMcpError) as ex:
            dd._gdt_letter(bad)
        assert ex.value.code == Code.VALIDATION
    assert dd._gdt_cells("⊥", "0,1", ["В", "Б"]) == ["⊥", "0,1", "В", "Б"]
    for args in (("", "0,1", None), ("⊥⊥⊥⊥", "0,1", None), ("⊥", "abc", None), ("⊥", "0,1", ["ab"])):
        with pytest.raises(KompasMcpError) as ex:
            dd._gdt_cells(*args)
        assert ex.value.code == Code.VALIDATION, args

# ---- verification 88 / s344: the Редуктор's 24 leaders crossed 13 times in one row; the local search removes it
RED_ARROWS = [(64.0, 268.25), (209.86, 241.7), (64.0, 253.5), (210.0, 335.5), (360.31, 292.5), (210.0, 301.25),
              (230.75, 331.0), (210.0, 389.0), (230.75, 248.5), (210.0, 338.0), (359.72, 269.5), (210.0, 390.5),
              (360.0, 324.0), (210.0, 387.1), (322.5, 247.0), (397.5, 257.0), (360.0, 315.0), (210.0, 258.5),
              (210.0, 364.0), (210.0, 396.3), (375.6, 295.0), (236.5, 300.08), (300.0, 278.0), (360.0, 228.0)]


def _crossings(arrows, shelves):
    from kompas_mcp.backends.com_drawing import segments_cross
    ids = sorted(shelves)
    return sum(1 for a in range(len(ids)) for b in range(a + 1, len(ids))
               if segments_cross(arrows[ids[a]], shelves[ids[a]], arrows[ids[b]], shelves[ids[b]]))


def test_the_reductor_leader_row_is_re_ordered_so_the_lines_do_not_cross():
    from kompas_mcp.backends.com_drawing import reduce_leader_crossings, shelf_layout
    xs, ys = [p[0] for p in RED_ARROWS], [p[1] for p in RED_ARROWS]
    box = (min(xs), min(ys), max(xs), max(ys))
    top = shelf_layout(RED_ARROWS, list(range(len(RED_ARROWS))), box, "top", 25.0, 10.0)
    assert _crossings(RED_ARROWS, top) >= 10, "the saved row must reproduce the many crossings"
    better = reduce_leader_crossings(RED_ARROWS, top)
    assert _crossings(RED_ARROWS, better) == 0
    assert sorted(better.values()) == sorted(top.values())     # the shelf points themselves stay


def test_a_locked_shelf_is_never_moved():
    from kompas_mcp.backends.com_drawing import reduce_leader_crossings, shelf_layout
    xs, ys = [p[0] for p in RED_ARROWS], [p[1] for p in RED_ARROWS]
    top = shelf_layout(RED_ARROWS, list(range(len(RED_ARROWS))), (min(xs), min(ys), max(xs), max(ys)), "top", 25.0,
                       10.0)
    locked = {0: (10.0, 500.0)}
    got = reduce_leader_crossings(RED_ARROWS, {**top, **locked}, locked={0})
    assert got[0] == (10.0, 500.0)

def test_auto_side_picks_the_layout_with_the_fewest_leader_problems():
    """Pass 89: side="auto" gave 96 ANNOTATION_OVERLAP while side="right" gave 1 - it split the arrows by the nearest
    side without looking at the result. It now places the layout five ways (a column/row on each side plus the old
    split) and keeps the cleanest."""
    from kompas_mcp.backends.com_drawing import leader_issues_count, place_shelves, place_shelves_sides
    labels = [str(i + 1) for i in range(len(RED_ARROWS))]
    xs, ys = [p[0] for p in RED_ARROWS], [p[1] for p in RED_ARROWS]
    box = (min(xs), min(ys), max(xs), max(ys))
    singles = {}
    for side in ("right", "left", "top", "bottom"):
        used, shelves, _note = place_shelves(RED_ARROWS, labels, {}, box, side, 25.0, 10.0, (0.0, 0.0), 1.0,
                                             841.0, 594.0, [])
        singles[side] = leader_issues_count(RED_ARROWS, labels, shelves,
                                            set(shelves) if used == "left" else set())
    shelves, left, note = place_shelves_sides(RED_ARROWS, labels, {}, box, "auto", 25.0, 10.0, (0.0, 0.0), 1.0,
                                              841.0, 594.0, [])
    got = leader_issues_count(RED_ARROWS, labels, shelves, left)
    assert got == min(singles.values()) == 0, (got, singles, note)
    assert note and "shelves put bottom" in note, note
