"""Plan 09 Л.4 (s80): the side of a bend line that stayed put, from the vertices before and after."""
from kompas_mcp.backends.com_sheet import kept_side, line_side

A, D, N = (30, 0, 0), (0, 60, 0), (0, 0, -1)          # the line x = 30 on the bottom face (normal -Z)


def test_line_side():
    assert line_side(A, D, N, (80, 30, 0)) == -line_side(A, D, N, (10, 30, 0)) != 0
    assert line_side(A, D, N, (30, 10, 0)) == 0


def test_kept_side():
    before = [(0, 0, 0), (0, 60, 0), (100, 0, 0), (100, 60, 0)]
    long_stays = [(30, 0, -30), (30, 60, -30), (100, 0, 0), (100, 60, 0)]
    assert kept_side(before, long_stays, A, D, N) == line_side(A, D, N, (100, 0, 0))
    assert kept_side(before, before, A, D, N) is None                     # nothing moved (s78's false success)
    assert kept_side(before, [(1, 0, 0), (0, 61, 0), (99, 0, 0), (100, 59, 0)], A, D, N) is None


# lesson 8 «Планка» (Л.9): a bend's placement is checked before KOMPAS is touched, and set in the order KOMPAS wants
def test_check_place():
    import pytest

    from kompas_mcp.backends.com_sheet import check_place
    from kompas_mcp.errors import KompasMcpError
    check_place(None)
    check_place({"disposal": "centre", "width": 11, "left": 3.5, "right": 3.5, "offset": 5, "offset_type": "in"})
    check_place({"relief": "round", "relief_depth": 1, "relief_width": 2, "slope_left": 45, "slope_right": 45})
    for bad in ({"disposal": "middle"}, {"offset_type": "up"}, {"wdth": 1}, {"width": -1}, {"left": True},
                {"width": "11"}, {"relief": "oval"}, {"relief_depth": 1}, {"slope_left": 90}):
        with pytest.raises(KompasMcpError):
            check_place(bad)


def test_apply_place_sets_the_disposal_first_and_the_widening_side():
    from kompas_mcp.backends.com_sheet import apply_place, read_place

    class Bend:
        def __init__(self):
            self.__dict__["log"] = []
            self.__dict__.update(Disposal=0, Width=0.0, DistanceLeftSide=0.0, DistanceRightSide=0.0, Offset=0.0,
                                 OffsetType=0, LeftSideType=0, RightSideType=0, WithoutBendRelease=True,
                                 BendRelease=0, DismissalDepth=0.0, DismissalWidth=3.0, DeviationLeftSide=0.0,
                                 DeviationRightSide=0.0)

        def __setattr__(self, k, v):
            self.log.append(k)
            self.__dict__[k] = v

    b = Bend()
    apply_place(b, {"width": 14, "left": 4, "widen_right": 4, "disposal": "right_width"})
    assert b.log[0] == "Disposal" and b.Disposal == 6 and b.RightSideType == 1 and b.WideningRightSide == 4.0
    assert read_place(b) == {"disposal": "right_width", "width": 14.0, "left": 4.0, "right": 0.0, "offset": 0.0,
                             "offset_type": "in"}
    # s85, s86: a relief of this bend and the sides' slope (Уклон: Deviation*Side, by angle)
    b = Bend()
    apply_place(b, {"relief": "round", "relief_depth": 1, "relief_width": 2, "slope_left": 45, "slope_right": 45})
    assert (b.WithoutBendRelease, b.BendRelease, b.LeftSideType, b.DeviationRightSide) == (False, 1, 0, 45.0)
    r = read_place(b)
    assert (r["relief"], r["relief_depth"], r["relief_width"], r["slope_left"]) == ("round", 1.0, 2.0, 45.0)


def test_moved_sees_a_tab_inside_the_box():
    # perf 71ab599 P3: straighten / rebend of a tab inside the part's box leaves the box as it was
    from kompas_mcp.backends.com_sheet import moved
    before = [(0, 0, 0), (10, 0, 0), (5, 0, 3)]
    assert not moved(before, list(reversed(before)))
    assert not moved(before, [(0, 0, 0.00001), (10, 0, 0), (5, 0, 3)])
    assert moved(before, [(0, 0, 0), (10, 0, 0), (5, 2, 0)])


def test_kept_side_matches_vertices_by_distance_not_rounding():
    # 1.000049 and 1.00005 round apart to 4 places though they are the same vertex (a flaky jog, ЮЗГУ «Корпус»)
    from kompas_mcp.backends.com_sheet import kept_side
    before = [(0.0, 1.000049, 1.0), (0.0, 1.0, -1.0)]
    after = [(0.0, 1.00005, 1.0), (3.0, 1.0, -1.0)]
    assert kept_side(before, after, (0, 0, 0), (0, 1, 0), (1, 0, 0)) is not None


def test_blank_size_is_taken_along_the_blank_not_the_model_axes():
    """Lesson 30 pass: a blank 243.469 x 120 lying at 20° to the model axes read 230.15 x 120 by its axis box."""
    import math

    from kompas_mcp.backends.com_sheet import blank_size
    c, s = math.cos(math.radians(20)), math.sin(math.radians(20))
    pts = [(x * c, y, x * s) for x in (0, 243.469) for y in (0, 120)]       # a flat rectangle on a 20° slope
    n = (-s, 0.0, c)
    assert blank_size(pts, n) == [243.47, 120.0]
    flat = [(x, y, 0.0) for x in (0, 100) for y in (0, 51)]
    assert blank_size(flat, (0, 0, 1)) == [100.0, 51.0]
