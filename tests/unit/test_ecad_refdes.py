"""Reference designators (plan 10-И, task 4)."""

import pytest

from kompas_mcp.ecad.refdes import duplicates, group_runs, sort_refdes, split_refdes


def test_split():
    assert split_refdes("VD12") == ("VD", 12)
    assert split_refdes("XS") == ("XS", None)
    assert split_refdes("с3") == ("С", 3)  # Cyrillic designators of Russian schemes
    with pytest.raises(ValueError, match="R1-R4"):
        split_refdes("R1-R4")


def test_sort_by_code_then_number():
    assert sort_refdes(["VD1", "R1", "C10", "C2"]) == ["C2", "C10", "R1", "VD1"]
    assert sort_refdes(["XS1", "XS"]) == ["XS", "XS1"]
    assert sort_refdes([]) == []


def test_runs():
    assert group_runs(["R3", "R1", "R2", "R5"]) == ["R1…R3", "R5"]
    assert group_runs(["C1", "C2", "C4"]) == ["C1", "C2", "C4"]  # two in a row stay apart
    assert group_runs(["R1", "R2", "R3"], sep="-") == ["R1-R3"]
    assert group_runs(["R1", "R2", "R3", "VD4"]) == ["R1…R3", "VD4"]
    assert group_runs([]) == []


def test_duplicates():
    assert duplicates(["R2", "C1", "R2", "C1", "VD1"]) == ["C1", "R2"]
    assert duplicates(["R1"]) == []


def test_designator_boxes_that_overlap_are_named_in_pairs():
    """pass 66 C-7: drw_add_positions(refdes) wrote designators over one another and did not say it."""
    from kompas_mcp.backends.com_drawing_refdes import overlaps
    boxes = [("R1", 0, 0, 5, 3.7), ("R2", 4, 1, 9, 4.7), ("C1", 20, 0, 25, 3.7), ("VD1", 4.9, 3.8, 9, 7)]
    assert overlaps(boxes) == [["R1", "R2"], ["R2", "VD1"]]
    assert overlaps([("R1", 0, 0, 5, 3.7), ("R2", 5, 0, 10, 3.7)]) == []    # touching is not covering


def test_a_designator_on_another_components_body_is_named():
    """advisor on 25a0529: a designator moved above a small body can lie on a neighbour's outline (C-6 again)."""
    from kompas_mcp.backends.com_drawing_refdes import covers
    texts = [("C2", 10, 10, 14, 13), ("R1", 30, 0, 34, 3)]
    bodies = [("C2", 10, 5, 12, 9), ("DA1", 12, 12, 20, 20), ("R1", 30, 0, 34, 3)]
    assert covers(texts, bodies) == [("C2", "DA1")]


def test_server_board_rows_are_told_from_the_users_by_their_note():
    from kompas_mcp.backends.com_spec import designators_only
    assert designators_only("VD1…VD13") and designators_only("X1, X2, R4*") and designators_only("K1-K8")
    assert not designators_only("") and not designators_only("см. схему") and not designators_only("VD1, поз. 3")
