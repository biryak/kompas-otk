"""Plan 09 п. 1.3: DIM_DUPLICATE, DIM_CHAIN_CLOSED, HOLE_COUNT_MISMATCH (pure checks over drw_read's report)."""
from kompas_mcp.findings_ru import FIX, TEXTS
from kompas_mcp.review import dimension_findings, hole_count_findings, tol_vs_model_findings


def h(x1, x2, value=None, y=0.0, **kw):
    return {"kind": "linear", "orientation": "horizontal", "value": value if value is not None else abs(x2 - x1),
            "points": [x1, y, x2, y], **kw}


def v(y1, y2, x=0.0, **kw):
    return {"kind": "linear", "orientation": "vertical", "value": abs(y2 - y1), "points": [x, y1, x, y2], **kw}


AXES = {"front": [["X", 1, 0.0], ["Y", 1, 0.0]], "top": [["X", 1, 0.0], ["Z", -1, 0.0]],
        "left": [["Z", 1, 0.0], ["Y", 1, 0.0]], "rear": [["X", -1, 0.0], ["Y", 1, 0.0]], "iso": [None, None]}


def view(n, dims, projection="front", model="C:/a.m3d", **kw):
    return {"number": n, "axes": AXES[projection], "model": model, "dimensions": dims, **kw}


def codes(fs):
    return [(f["code"], f["severity"]) for f in fs]


def test_closed_chain_on_one_view_is_named_with_its_links():
    fs = dimension_findings({"views": [view(1, [h(0, 20, ref=1), h(20, 50, ref=2), h(0, 50, y=-10, ref=3)])]})
    assert codes(fs) == [("DIM_CHAIN_CLOSED", "warning")]
    assert fs[0]["value"] == 50 and fs[0]["links"] == [20, 30] and set(fs[0]["refs"]) == {1, 2, 3}


def test_open_chain_and_a_reference_link_are_not_findings():
    assert dimension_findings({"views": [view(1, [h(0, 20), h(20, 50), v(0, 10)])]}) == []
    starred = h(20, 50, suffix="*")
    assert dimension_findings({"views": [view(1, [h(0, 20), starred, h(0, 50)])]}) == []


def test_vertical_and_horizontal_do_not_mix_and_aligned_are_skipped():
    dims = [h(0, 10), v(0, 10), {"kind": "linear", "orientation": "aligned", "value": 10, "points": [0, 0, 10, 0]}]
    assert dimension_findings({"views": [view(1, dims)]}) == []


def test_the_same_size_twice_on_one_view():
    fs = dimension_findings({"views": [view(1, [h(0, 30, ref=5), h(30.004, 0, y=8, ref=6)])]})
    assert codes(fs) == [("DIM_DUPLICATE", "warning")] and fs[0]["refs"] == [5, 6]


def test_the_same_size_on_two_views_along_one_model_axis():
    rep = {"views": [view(1, [h(-30, 30)]), view(2, [h(-30, 30)], projection="top"),
                     view(3, [v(-30, 30)], projection="left")]}
    fs = dimension_findings(rep)
    assert codes(fs) == [("DIM_DUPLICATE", "info")] and fs[0]["views"] == [1, 2] and fs[0]["axis"] == "X"


def test_two_views_mirrored_axis_counts_other_points_and_views_do_not():
    rep = {"views": [view(1, [h(0, 30)]), view(2, [h(-30, 0)], projection="rear")]}
    assert codes(dimension_findings(rep)) == [("DIM_DUPLICATE", "info")]
    rep = {"views": [view(1, [h(0, 30)]), view(2, [h(0, 30)], projection="rear")]}
    assert dimension_findings(rep) == []                        # X 0..30 and X -30..0: other points
    rep = {"views": [view(1, [v(0, 30)]), view(2, [v(-30, 0)], projection="top")]}
    assert dimension_findings(rep) == []                        # Y and Z
    rep = {"views": [view(1, [h(0, 30)]), view(2, [h(0, 30)], projection="top", model="C:/b.m3d")]}
    assert dimension_findings(rep) == []
    rep = {"views": [view(1, [h(0, 30)]), view(2, [h(0, 30)], projection="iso")]}
    assert dimension_findings(rep) == []


def test_hole_count_against_the_model():
    dims = [{"kind": "diameter", "value": 10, "prefix": "6 отв. ", "ref": 9},
            {"kind": "diameter", "value": 8, "prefix": "4 отв."},
            {"kind": "diameter", "value": 6, "prefix": "4 отв.", "thread_sign": True},
            {"kind": "diameter", "value": 12, "prefix": "2 отв."}]
    fs = hole_count_findings({"views": [view(1, dims)]}, {10.0: 4, 8.0: 4, 6.0: 1})
    assert codes(fs) == [("HOLE_COUNT_MISMATCH", "warning")]
    assert (fs[0]["on_drawing"], fs[0]["in_model"], fs[0]["ref"]) == (6, 4, 9)


def test_codes_have_russian_text_and_a_fix():
    for c in ("DIM_DUPLICATE", "DIM_CHAIN_CLOSED", "HOLE_COUNT_MISMATCH"):
        assert TEXTS[c][0] and c in FIX


def test_tolerance_of_the_drawing_against_the_model_variable():
    """п. 1.5 DIM_TOL_VS_MODEL: a field or deviations that differ, or none on the sheet, are named; a tolerance only
    on the sheet, or the same one, is not."""
    k6 = {"field": "k6", "upper_mm": 0.015, "lower_mm": 0.002}
    row = {"variable": "D", "value": 30.0, "tol": k6}
    same = {"ref": 1, "value": 30.0, "tolerance": "k6", "upper_mm": 0.015, "lower_mm": 0.002}
    other = {"ref": 2, "value": 30.0, "tolerance": "h6", "upper_mm": 0.0, "lower_mm": -0.013}
    devs = {"ref": 3, "value": 30.0, "upper_mm": 0.02, "lower_mm": 0.0}
    bare = {"ref": 4, "value": 30.0}
    fs = tol_vs_model_findings([(1, same, row), (1, other, row), (1, devs, row), (2, bare, row),
                                (2, bare, {"variable": "L", "value": 30.0})])
    assert [(f["ref"], f["view"], f["variable"]) for f in fs] == [(2, 1, "D"), (3, 1, "D"), (4, 2, "D")]
    assert "field differs" in fs[0]["message"] and "deviations differ" in fs[1]["message"]
    assert "no tolerance" in fs[2]["message"] and all(f["severity"] == "warning" for f in fs)
    assert "DIM_TOL_VS_MODEL" in TEXTS and "DIM_TOL_VS_MODEL" in FIX


def test_overlapping_coplanar_faces_make_a_model_review_finding():
    """Lesson 30 passes: the model review carries COPLANAR_FACES_OVERLAP from inspect_check's coplanar_overlap issues
    (read by the tool layer); none without them."""
    from kompas_mcp import review
    base = {"type": "part", "errors": [], "tree": [], "properties": {"marking": "А.1", "name": "Деталь"}}
    assert "COPLANAR_FACES_OVERLAP" not in [f["code"] for f in review.findings(base)]
    f = review.findings({**base, "coplanar": [{"type": "coplanar_overlap", "at_mm": [1.0, 2.0, 3.0]}]})
    hit = [x for x in f if x["code"] == "COPLANAR_FACES_OVERLAP"]
    assert hit and hit[0]["severity"] == "warning" and hit[0]["at_mm"] == [1.0, 2.0, 3.0]

# ---- plan 11 G-1 / ГОСТ 2.307: the dimension lines' own spacing
def _lin(x1, x2, y=0.0, line=None, orient="horizontal", ref=1):
    dm = {"kind": "linear", "orientation": orient, "value": abs(x2 - x1), "points": [x1, y, x2, y], "ref": ref}
    if line is not None:
        dm["line"] = list(line)
    return dm


def test_parallel_dimension_lines_closer_than_seven_mm_are_named():
    from kompas_mcp.review import dimension_layout_findings
    row = view(1, [_lin(0, 50, y=100, line=(25, 100), ref=1), _lin(0, 30, y=104, line=(15, 104), ref=2)])
    fs = dimension_layout_findings({"views": [row]})
    assert codes(fs) == [("DIM_LINES_LT_7", "warning")], fs
    assert fs[0]["gap_mm"] == 4 and fs[0]["refs"] == [1, 2]


def test_seven_mm_and_the_same_line_are_not_named():
    from kompas_mcp.review import dimension_layout_findings
    ok = view(1, [_lin(0, 50, line=(25, 100), ref=1), _lin(0, 30, line=(15, 107.5), ref=2)])
    assert dimension_layout_findings({"views": [ok]}) == []
    same = view(1, [_lin(0, 50, line=(25, 100), ref=1), _lin(0, 30, line=(15, 100.2), ref=2)])
    assert dimension_layout_findings({"views": [same]}) == []          # one line: a duplicate, told elsewhere


def test_only_parallel_dimension_lines_are_compared_and_old_reports_do_not_crash():
    from kompas_mcp.review import dimension_layout_findings
    mixed = view(1, [_lin(0, 50, line=(25, 100), ref=1),
                     _lin(0, 30, line=(30, 104), orient="vertical", ref=2)])
    assert dimension_layout_findings({"views": [mixed]}) == []
    old = view(1, [{"kind": "linear", "orientation": "horizontal", "value": 10, "points": [0, 0, 10, 0]}])
    assert dimension_layout_findings({"views": [old]}) == []

# ---- plan 11 G-1 / ГОСТ 2.307: the dimension line against the view's contour
def test_a_dimension_line_closer_than_ten_mm_to_a_parallel_contour_line_is_named():
    from kompas_mcp.review import dimension_layout_findings
    row = view(1, [_lin(0, 80, y=20, line=(40, 24), ref=7)])
    row["lines"] = [[0, 14, 100, 14]]
    assert dimension_layout_findings({"views": [row]}) == []            # exactly 10 mm is allowed
    row["lines"] = [[0, 16, 100, 16]]
    fs = dimension_layout_findings({"views": [row]})
    assert codes(fs) == [("DIM_TO_CONTOUR_LT_10", "warning")], fs
    assert fs[0]["gap_mm"] == 8 and fs[0]["refs"] == [7]


def test_a_dimension_line_crossing_a_drawing_line_is_named():
    from kompas_mcp.review import dimension_layout_findings
    row = view(1, [_lin(0, 80, y=20, line=(40, 40), ref=7)])
    row["lines"] = [[40, 0, 40, 50], [0, 60, 100, 60]]
    fs = dimension_layout_findings({"views": [row]})
    assert ("DIM_LINE_CROSSES_LINE", "warning") in codes(fs), fs


def test_a_parallel_line_and_a_touching_one_are_not_crossings():
    from kompas_mcp.review import dimension_layout_findings
    row = view(1, [_lin(0, 80, y=20, line=(40, 40), ref=7)])
    row["lines"] = [[0, 40, 100, 40], [0, 0, 0, 40]]
    assert ("DIM_LINE_CROSSES_LINE", "warning") not in codes(dimension_layout_findings({"views": [row]}))


def test_a_report_without_lines_is_left_alone():
    from kompas_mcp.review import dimension_layout_findings
    row = view(1, [_lin(0, 50, line=(25, 100), ref=1), _lin(0, 30, line=(15, 104), ref=2)])
    assert codes(dimension_layout_findings({"views": [row]})) == [("DIM_LINES_LT_7", "warning")]

# ---- plan 11 G-1 / ГОСТ 2.307: dimension lines against other dimensions
def _lin_full(x1, y1, x2, y2, line, orient, ref, value=None):
    return {"kind": "linear", "orientation": orient, "ref": ref, "line": list(line),
            "value": value if value is not None else abs((x2 - x1) or (y2 - y1)),
            "points": [x1, y1, x2, y2]}


def test_a_dimension_line_crossing_another_dimension_is_named():
    from kompas_mcp.review import dimension_layout_findings
    a = _lin_full(0, 20, 80, 20, (40, 40), "horizontal", 1)          # its line: y = 40, x 0…80
    b = _lin_full(100, 20, 100, 90, (60, 55), "vertical", 2)         # its line: x = 60, y 20…90
    fs = dimension_layout_findings({"views": [view(1, [a, b])]})
    assert ("DIM_CROSSES_OTHER_DIM", "warning") in codes(fs), fs
    assert set(fs[0]["refs"]) == {1, 2}


def test_parallel_and_nested_dimensions_are_not_crossings():
    from kompas_mcp.review import dimension_layout_findings
    a = _lin_full(0, 20, 80, 20, (40, 40), "horizontal", 1)
    b = _lin_full(0, 20, 80, 20, (40, 55), "horizontal", 2)
    c = _lin_full(140, 20, 140, 90, (180, 55), "vertical", 3)        # far away, nothing crosses
    fs = dimension_layout_findings({"views": [view(1, [a, b, c])]})
    assert ("DIM_CROSSES_OTHER_DIM", "warning") not in codes(fs), fs

# ---- plan 11 G-1 / ГОСТ 2.307 п. 5.24, 5.31: the number's place
def _lin_text(x1, x2, line, text_pt, size, ref=1, orient="horizontal"):
    dm = _lin_full(x1, 20, x2, 20, line, orient, ref)
    dm["text_pt"], dm["text_size"] = list(text_pt), list(size)
    return dm


def test_a_number_off_the_middle_of_its_line_is_info():
    from kompas_mcp.review import dimension_layout_findings
    mid = _lin_text(0, 80, (40, 44), (40, 44), (10, 7))
    assert dimension_layout_findings({"views": [view(1, [mid])]}) == []
    off = _lin_text(0, 80, (40, 44), (10, 44), (10, 7))
    fs = dimension_layout_findings({"views": [view(1, [off])]})
    assert codes(fs) == [("DIM_TEXT_OFF_MIDDLE", "info")], fs
    assert fs[0]["offset_mm"] == 30


def test_a_number_lying_on_a_line_is_named():
    from kompas_mcp.review import dimension_layout_findings
    row = view(1, [_lin_text(0, 80, (40, 44), (40, 44), (10, 7))])
    row["lines"] = [[0, 44, 100, 44]]                  # a line through the number's box (40 ± 5, 44 ± 3.5)
    fs = dimension_layout_findings({"views": [row]})
    assert ("DIM_TEXT_ON_LINE", "warning") in codes(fs), fs
    row["lines"] = [[0, 60, 100, 60]]                  # a line well above: nothing
    assert "DIM_TEXT_ON_LINE" not in [c for c, _ in codes(dimension_layout_findings({"views": [row]}))]

# ---- plan 11 G-4 / ГОСТ 2.308: the datums
def test_a_repeated_base_letter_is_named():
    from kompas_mcp.review import gdt_findings
    row = view(1, [])
    row["bases"] = [{"ref": 1, "letter": "А"}, {"ref": 2, "letter": "Б"}, {"ref": 3, "letter": "А"}]
    fs = [f for f in gdt_findings({"views": [row]}) if f["code"] == "GDT_BASE_DUP"]
    assert codes(fs) == [("GDT_BASE_DUP", "warning")], fs
    assert fs[0]["letter"] == "А" and fs[0]["refs"] == [1, 3]


def test_distinct_base_letters_and_an_empty_report_are_quiet():
    from kompas_mcp.review import gdt_findings
    row = view(1, [])
    row["bases"] = [{"ref": 1, "letter": "А"}, {"ref": 2, "letter": "Б"}, {"ref": 3, "letter": ""}]
    row["tolerances"] = [{"ref": 4, "cells": ["⊥", "0,1", "А"]}, {"ref": 5, "cells": ["∥", "0,2", "Б"]}]
    assert gdt_findings({"views": [row]}) == []
    assert gdt_findings({"views": [view(2, [])]}) == []

# ---- plan 11 G-4 / ГОСТ 2.308: the tolerance frame's cells
def test_a_tolerance_frame_row_is_parsed_into_sign_value_and_datums():
    from kompas_mcp.review import parse_tolerance_cells
    p = parse_tolerance_cells(["⊥", "0,1", "В"])
    assert p == {"sign": "⊥", "value": "0,1", "bases": ["В"], "other": []}
    p2 = parse_tolerance_cells(["⌀", "0,02", "А", "Б", "Ⓜ"])
    assert p2["sign"] == "⌀" and p2["value"] == "0,02" and p2["bases"] == ["А", "Б"] and p2["other"] == ["Ⓜ"]


def test_a_frame_naming_an_unmarked_datum_is_named_and_an_unused_base_is_info():
    from kompas_mcp.review import gdt_findings
    row = view(1, [])
    row["bases"] = [{"ref": 1, "letter": "А"}]
    row["tolerances"] = [{"ref": 9, "cells": ["⊥", "0,1", "В"]}]
    fs = gdt_findings({"views": [row]})
    assert ("GDT_BASE_MISSING", "warning") in codes(fs), fs
    assert ("GDT_BASE_UNUSED", "info") in codes(fs), fs


def test_a_frame_and_its_marked_base_are_quiet():
    from kompas_mcp.review import gdt_findings
    row = view(1, [])
    row["bases"] = [{"ref": 1, "letter": "В"}]
    row["tolerances"] = [{"ref": 9, "cells": ["⊥", "0,1", "В"]}]
    assert gdt_findings({"views": [row]}) == []

def test_a_position_tolerance_without_a_datum_is_named():
    from kompas_mcp.review import gdt_findings
    row = view(1, [])
    row["bases"] = [{"ref": 1, "letter": "В"}]
    row["tolerances"] = [{"ref": 9, "cells": ["⊥", "0,1"]}]
    fs = gdt_findings({"views": [row]})
    assert ("GDT_TOL_NO_BASE", "warning") in codes(fs), fs
    assert ("GDT_BASE_UNUSED", "info") in codes(fs), fs          # В is marked but unused
    row["tolerances"] = [{"ref": 9, "cells": ["⊥", "0,1", "В"]}]
    assert ("GDT_TOL_NO_BASE", "warning") not in codes(gdt_findings({"views": [row]}))
    # a form tolerance / a profile may stand alone
    row["tolerances"] = [{"ref": 9, "cells": ["◯", "0,02"]}, {"ref": 10, "cells": ["⌓", "0,05"]}]
    assert ("GDT_TOL_NO_BASE", "warning") not in codes(gdt_findings({"views": [row]}))

# ---- plan 11 G-3 / ГОСТ 2.307 п. 5.26: which row goes nearer the outline
def test_a_long_dimension_nearer_the_outline_than_a_short_one_is_info():
    from kompas_mcp.review import dimension_layout_findings
    long_near = {**h(0, 80, y=0, ref=1), "line": [40.0, 85.0]}
    short_far = {**h(0, 20, y=0, ref=2), "line": [10.0, 70.0]}
    row = view(1, [long_near, short_far])
    row["lines"] = [[0, 0, 100, 0], [0, 100, 100, 100], [0, 0, 0, 100], [100, 0, 100, 100]]
    fs = dimension_layout_findings({"views": [row]})
    assert ("DIM_ROW_ORDER", "info") in codes(fs), fs


def test_the_short_nearest_the_outline_and_a_report_without_lines_are_quiet():
    from kompas_mcp.review import dimension_layout_findings
    short_near = {**h(0, 20, y=0, ref=1), "line": [10.0, 85.0]}
    long_far = {**h(0, 80, y=0, ref=2), "line": [40.0, 70.0]}
    row = view(1, [short_near, long_far])
    row["lines"] = [[0, 0, 100, 0], [0, 100, 100, 100], [0, 0, 0, 100], [100, 0, 100, 100]]
    assert "DIM_ROW_ORDER" not in [c for c, _ in codes(dimension_layout_findings({"views": [row]}))]
    bare = view(2, [{**h(0, 80, y=0, ref=1), "line": [40.0, 85.0]}, {**h(0, 20, y=0, ref=2), "line": [10.0, 70.0]}])
    assert "DIM_ROW_ORDER" not in [c for c, _ in codes(dimension_layout_findings({"views": [bare]}))]

# ---- plan 11 G-5 / ГОСТ Р 2.316-2023: the technical requirements themselves
def _tt(*lines):
    return {"technical_requirements": list(lines)}


def test_a_heading_over_the_technical_requirements_is_named():
    from kompas_mcp.review import tt_findings
    fs = tt_findings(_tt("Технические требования", "1. Материал — Сталь 10."))
    assert [(f["code"], f["severity"]) for f in fs] == [("TT_HEADER", "warning")], fs
    assert tt_findings(_tt("1. Материал — Сталь 10.")) == []


def test_the_reference_dimension_line_is_worded_exactly():
    from kompas_mcp.review import tt_findings
    bad = tt_findings(_tt("1. Материал — Сталь 10.", "* Размер для справок"))
    assert [f["code"] for f in bad] == ["TT_REF_DIM_WORDING"], bad
    assert tt_findings(_tt("1. Материал — Сталь 10.", "*Размеры для справок.")) == []
    # a NUMBERED TT line is the same wording (the acceptance sheet's «2. *Размеры для справок.» was a false positive)
    assert tt_findings(_tt("1. Материал — Сталь 10.", "2. *Размеры для справок.")) == []


def test_tt_groups_out_of_order_are_info_and_the_right_order_is_quiet():
    from kompas_mcp.review import tt_findings
    wrong = tt_findings(_tt("1. Размеры для справок смотреть на листе.", "2. Материал — Сталь 10."))
    assert [f["code"] for f in wrong] == ["TT_ORDER"], wrong
    right = tt_findings(_tt("1. Материал — Сталь 10.", "2. Размеры для справок смотреть на листе."))
    assert right == [], right
    assert tt_findings({"technical_requirements": []}) == []
