"""User report 27.11.2026: dimension numbers lying on each other — the pure boxes and clash tests (dim_clutter)."""
from kompas_mcp import dim_clutter as dc


def test_a_horizontal_number_sits_above_its_line_and_a_vertical_one_left_of_it():
    b = dc.linear_text_box("horizontal", -4.1, -35.0, 8.17, 150, 200)
    assert b[0] == 145.9 and abs(b[2] - 154.07) < 1e-9 and 165.5 < b[1] < 166 and b[3] - b[1] == dc.TEXT_H
    v = dc.linear_text_box("vertical", -55.0, -4.0, 8.04, 150, 200)
    assert v[2] < 95.0 and v[0] > 90.0 and v[1] == 196.0 and abs(v[3] - 204.04) < 1e-9


def test_two_numbers_on_one_line_clash_and_a_moved_line_clears():
    a = {"label": "a", "boxes": [dc.linear_text_box("horizontal", -4, -35, 8, 0, 0)],
         "segs": dc.linear_segments("horizontal", -40, -20, 40, -20, -4, -35)}
    b = {"label": "b", "boxes": [dc.linear_text_box("horizontal", -4, -35, 8, 0, 0)],
         "segs": dc.linear_segments("horizontal", -40, -20, 40, -20, -4, -35)}
    assert dc.clashes(b, [a]) == ["a"]
    x3, y3 = dc.moved_anchor("horizontal", -40, -20, 40, -20, -4, -35, 1)     # below the part: further down
    assert y3 == -35 - dc.STEP
    b2 = {"label": "b", "boxes": [dc.linear_text_box("horizontal", x3, y3, 8, 0, 0)],
          "segs": dc.linear_segments("horizontal", -40, -20, 40, -20, x3, y3)}
    assert dc.clashes(b2, [a]) == []


def test_a_line_through_a_number_is_a_clash_and_a_far_one_is_not():
    t = {"label": "t", "boxes": [(0, 0, 10, 3.5)], "segs": []}
    through = {"label": "l", "boxes": [(50, 50, 51, 51)], "segs": [(-5, 1.7, 15, 1.7)]}
    away = {"label": "l", "boxes": [(50, 50, 51, 51)], "segs": [(-5, 20, 15, 20)]}
    assert dc.clashes(t, [through]) == ["l"] and dc.clashes(t, [away]) == []


def test_numbers_of_diameters_at_different_angles_do_not_clash():
    def item(angle, r):
        seg, box = dc.round_item_parts(0, 0, r, angle, 11.6)
        return {"label": f"{angle}", "boxes": [box], "segs": [seg]}
    same = [item(45, 30), item(45, 27)]
    assert dc.clashes(same[1], same[:1])
    spread = [item(45, 30), item(225, 27), item(315, 18.5)]
    for i, it in enumerate(spread):
        assert not dc.clashes(it, spread[:i] + spread[i + 1:])
    assert dc.nearest_distance(spread[1], [spread[0]]) > dc.nearest_distance(item(135, 27), [spread[0]])


def test_the_origin_helper_does_not_shift_the_default_ids_of_the_user():
    """Lesson 32 pass: `origin` in a constraint put the helper point FIRST and e0 became `_origin` — every default id
    of the user moved by one, silently."""
    from kompas_mcp.backends.com_sketch import expand_origin
    ents = [{"type": "line", "x1": 0, "y1": 0, "x2": 10, "y2": 0},
            {"type": "line", "x1": 10, "y1": 0, "x2": 10, "y2": 5}]
    out, cons, dims = expand_origin(ents, [{"type": "h_align", "a": "e0:start", "b": "origin"}], [])
    assert out[:2] == ents and out[-1]["id"] == "_origin"
    assert cons[0] == {"type": "fix", "a": "_origin:center"} and cons[1]["b"] == "_origin:center"
