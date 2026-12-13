"""ESKD plan item 8: holes and threads in the model review — geometry and KOMPAS's own thread table only."""
from kompas_mcp.review import hole_findings

M8 = {"designation": "M8", "d": 8.0, "p": 1.25, "d1": 6.647, "d1_source": "KOMPAS thread.db", "internal": True}


def codes(holes):
    return sorted(f["code"] for f in hole_findings(holes))


def test_thread_to_bottom():
    hole = {"name": "A", "diameter": 6.647, "depth": 12, "thread": {**M8, "length": 12}}
    assert codes([hole]) == ["THREAD_TO_BOTTOM"]


def test_thread_with_reserve_is_clean():
    assert codes([{"name": "B", "diameter": 6.647, "depth": 20, "thread": {**M8, "length": 12}}]) == []


def test_through_hole_thread_full_length_is_clean():
    assert codes([{"name": "C", "diameter": 6.647, "through": True, "thread": {**M8, "length": 30}}]) == []


def test_hole_too_wide_and_below_d1():
    th = {**M8, "length": 10}
    assert codes([{"name": "D", "diameter": 8.0, "depth": 20, "thread": th}]) == ["THREAD_HOLE_TOO_WIDE"]
    assert codes([{"name": "E", "diameter": 6.0, "depth": 20, "thread": th}]) == ["THREAD_HOLE_BELOW_D1"]


def test_deep_hole_info():
    fs = hole_findings([{"name": "F", "diameter": 5, "depth": 60}])
    assert [f["code"] for f in fs] == ["HOLE_DEEP"] and fs[0]["severity"] == "info"
    assert hole_findings([{"name": "G", "diameter": 5, "depth": 40}]) == []


def test_same_findings_are_grouped():
    fs = hole_findings([{"name": f"H{i}", "diameter": 5, "depth": 60} for i in range(30)])
    assert len(fs) == 1 and fs[0]["count"] == 30 and len(fs[0]["names"]) == 20


def test_oblique_entry_or_exit():
    fs = hole_findings([{"name": "K", "diameter": 8, "through": True, "oblique_faces_deg": [18.4]}])
    assert [f["code"] for f in fs] == ["HOLE_OBLIQUE_FACE"] and "18.4°" in fs[0]["message"]
    assert [f["code"] for f in hole_findings([{"name": "L", "diameter": 8, "through": True,
                                                "perpendicular": False}])] == ["HOLE_OBLIQUE"]
