"""Plan 11 G-3 / ГОСТ 2.307 п. 5.26, 5.50: the rows of dimensions. An explicit dimension with offset_from=contour
keeps its line `offset` SHEET mm beyond the VIEW'S OUTLINE (not the measured points), several of one call stand in rows
8 mm apart, and the SHORTEST goes nearest the outline. The helpers live in dim_geometry (contour_offset / stack)."""
import math

from kompas_mcp import dim_geometry as g


def test_five_rows_stand_ten_millimetres_apart_shortest_nearest():
    vals = [(0, "horizontal", 10.0, 50.0), (1, "horizontal", 10.0, 40.0), (2, "horizontal", 10.0, 30.0),
            (3, "horizontal", 10.0, 20.0), (4, "horizontal", 10.0, 10.0)]
    rows = g.stack(vals)
    assert rows == {4: 10.0, 3: 18.0, 2: 26.0, 1: 34.0, 0: 42.0}, rows


def test_a_row_follows_the_outline_not_the_measured_points():
    box = (0.0, 0.0, 100.0, 40.0)              # the view's outline, view mm
    # the measured points sit 5 mm inside the outline: the line must still stand `off` beyond the outline
    pts = [(10.0, 35.0), (60.0, 35.0)]
    assert math.isclose(g.contour_offset("horizontal", pts, box, 10.0, 1.0), 15.0)
    # a negative offset goes below the outline
    assert math.isclose(g.contour_offset("horizontal", pts, box, -10.0, 1.0), -45.0)
    # points beyond the outline: the line is pulled back to the same `off`
    pts_out = [(10.0, 55.0), (60.0, 55.0)]
    assert math.isclose(g.contour_offset("horizontal", pts_out, box, 10.0, 1.0), -5.0)
    # a scale of 1:2 halves the sheet-mm distance of the row: the points at x=0, the outline at 50 -> 25 + 8 = 33
    assert math.isclose(g.contour_offset("vertical", [(0.0, 10.0), (0.0, 30.0)], (0.0, 0.0, 50.0, 40.0), 8.0, 0.5),
                        33.0)
