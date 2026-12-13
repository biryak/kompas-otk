"""Plan 09 п. 3.1 without KOMPAS: which pairs of components asm_check_collisions(min_gap_mm) measures, in what order,
and what its note says (perf 490391c)."""
from kompas_mcp.backends.com_asm_check import AsmCheckOps


def test_close_pairs_nearest_boxes_first():
    boxes = [[0, 0, 0, 10, 10, 10],          # 0
             [10.5, 0, 0, 20, 10, 10],       # 1: 0,5 from 0
             [10.2, 0, 0, 12, 10, 10],       # 2: 0,2 from 0, overlaps 1
             [100, 100, 100, 110, 110, 110],  # 3: far from all
             None]                            # 4: no box - measured, first
    pairs = AsmCheckOps._close_pairs(boxes, 1.0)
    assert set(pairs) == {(0, 1), (0, 2), (1, 2), (0, 4), (1, 4), (2, 4), (3, 4)}
    assert pairs.index((0, 2)) < pairs.index((0, 1))           # 0,2 mm before 0,5 mm
    assert AsmCheckOps._close_pairs([[0, 0, 0, 1, 1, 1], [1.8, 1.8, 0, 2, 2, 1]], 1.0) == []   # corner: 1,13 mm


def test_gap_note_names_the_budget_and_the_failed_pairs():
    assert "nominal" in AsmCheckOps._gap_note(3, 3, [])
    note = AsmCheckOps._gap_note(10, 4, ["Вал – Втулка"])
    assert "6 of 10 close pairs not measured" in note and "Вал – Втулка" in note


def test_box_of_a_part_inside_a_moved_turned_subassembly():
    """plan 10-И П5 (s270): GetGabarit of a nested part is in the subassembly's axes."""
    from kompas_mcp.backends.com_asm_check import box_in
    moved = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 5, 7, 3, 1]
    assert box_in([0, 0, 0, 2, 1, 0.5], moved) == [5, 7, 3, 7, 8, 3.5]
    turned = [0, 1, 0, 0, -1, 0, 0, 0, 0, 0, 1, 0, 10, 0, 0, 1]      # X axis along Y: 90° about Z
    assert box_in([0, 0, 0, 2, 1, 0.5], turned) == [9, 0, 0, 10, 2, 0.5]
