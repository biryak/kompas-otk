"""Plan 09 п. 1.1: the model's own dimensions onto a drawing view (pure parts: which show in true length, radius of a
shaft step as ⌀, every size once)."""
import pytest

from kompas_mcp import dim_geometry as g


def front(p):                       # «Спереди»: X right, Y up
    return (p[0], p[1])


def top(p):                         # «Сверху»: X right, Z down
    return (p[0], -p[2])


def frame(p2):
    return g.view_frame(p2((0, 0, 0)), p2((1, 0, 0)), p2((0, 1, 0)), p2((0, 0, 1)))


ROWS = [{"kind": "linear", "value": 60.0, "variable": "L1", "source": "sketch", "p1": [60, 0, 0], "p2": [0, 0, 0]},
        {"kind": "linear", "value": 40.0, "variable": "L2", "source": "sketch", "p1": [60, 40, 0], "p2": [60, 0, 0]},
        {"kind": "linear", "value": 10.0, "variable": "v22", "source": "operation", "p1": [30, 20, 0],
         "p2": [30, 20, 10]},
        {"kind": "diameter", "value": 8.0, "variable": "v35", "source": "operation", "centre": [20, 20, 0],
         "axis": [0, 0, 1]},
        {"kind": "angle", "value": 45.0, "variable": "a"}]


def test_true_length_rows_go_to_the_view_the_rest_is_named():
    specs, skipped = g.model_dims_for_view(ROWS, front, frame(front))
    assert [(s["kind"], s.get("orientation")) for s in specs] == [
        ("linear", "horizontal"), ("linear", "vertical"), ("diameter", None)]
    assert specs[2]["center"] == [20, 20, 0] and specs[2]["radius"] == 4
    assert {s["variable"]: s["why"] for s in skipped} == {"v22": "not in true length in this view",
                                                         "a": "an angle: put it with kind=angle"}
    assert specs[0]["_from"] == "L1 = 60 (sketch)"


def test_a_hole_seen_from_the_side_is_a_diameter_dropped_if_unbound():
    specs, skipped = g.model_dims_for_view(ROWS, top, frame(top))
    by = {s["_from"].split(" ")[0]: s for s in specs}
    assert by["v22"]["orientation"] == "vertical"
    side = by["v35"]
    assert side["kind"] == "linear" and side["diameter_sign"] and side["_drop_unbound"]
    assert sorted((side["p1"][0], side["p2"][0])) == pytest.approx([16, 24])
    assert {s["variable"] for s in skipped} == {"L2", "a"}


def test_every_size_once_on_the_view_and_on_the_sheet():
    have = [(front([60, 0, 0]), front([0, 0, 0]))]
    specs, skipped = g.model_dims_for_view(ROWS, front, frame(front), have, have_rnd=[((20.0, 20.0), 4.0)])
    assert [s["_from"].split(" ")[0] for s in specs] == ["L2"]
    assert sum(s["why"] == "already dimensioned in this view" for s in skipped) == 2
    specs, skipped = g.model_dims_for_view(ROWS, front, frame(front),
                                           elsewhere=lambda r: 2 if r.get("variable") == "L2" else None)
    assert ("L2", "already dimensioned on view 2") in [(s["variable"], s["why"]) for s in skipped]
    twice = ROWS[:1] + [{**ROWS[0], "variable": "L9"}]
    specs, skipped = g.model_dims_for_view(twice, front, frame(front))
    assert len(specs) == 1 and skipped[0]["variable"] == "L9"


def test_rows_without_points_are_named():
    specs, skipped = g.model_dims_for_view([{"kind": "linear", "value": 5.0, "variable": "x", "p1": None,
                                             "p2": None}], front, frame(front))
    assert not specs and skipped[0]["why"] == "KOMPAS gave no points for it"


def test_a_shaft_step_radius_becomes_its_diameter_at_mid_length():
    cyl = [{"centre": (70.0, 0.0, 0.0), "axis": (1.0, 0.0, 0.0), "r": 20.0},
           {"centre": (20.0, 0.0, 0.0), "axis": (1.0, 0.0, 0.0), "r": 15.0}]
    r = {"kind": "linear", "value": 20.0, "variable": "R2", "source": "sketch", "p1": [100, 0, 0], "p2": [100, 20, 0]}
    g.radius_as_diameter(r, cyl)
    assert r["value"] == 40 and r["diameter_sign"] and r["radius_value"] == 20
    assert r["p1"] == pytest.approx([70, 20, 0]) and r["p2"] == pytest.approx([70, -20, 0])
    specs, _ = g.model_dims_for_view([r], front, frame(front))
    assert specs[0]["diameter_sign"] and specs[0]["offset"] == 0 and not specs[0]["_contour"]
    assert specs[0]["_from"] == "⌀40 by R2 = 20 (sketch)"
    plain = {"kind": "linear", "value": 40.0, "p1": [0, 15, 0], "p2": [40, 15, 0]}      # along the axis: stays
    g.radius_as_diameter(plain, cyl)
    assert plain["value"] == 40 and "diameter_sign" not in plain


def test_a_temporary_copy_stays_out_of_the_recent_list():
    """perf c057bfb P1 (crash A): off while the copy is open, the user's value back after, also after an error."""
    from kompas_mcp.backends.com_base import off_recent_list

    class SS:
        EnableAddFilesToRecentList = True

    class App:
        SystemSettings = SS()
    app = App()
    with off_recent_list(app):
        assert app.SystemSettings.EnableAddFilesToRecentList is False
    assert app.SystemSettings.EnableAddFilesToRecentList is True
    with pytest.raises(RuntimeError), off_recent_list(app):
        raise RuntimeError("Open failed")
    assert app.SystemSettings.EnableAddFilesToRecentList is True
    app.SystemSettings.EnableAddFilesToRecentList = False             # the user keeps it off: left off
    with off_recent_list(app):
        pass
    assert app.SystemSettings.EnableAddFilesToRecentList is False
