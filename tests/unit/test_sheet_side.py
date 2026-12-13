"""Protocol 52: which side a flange or a stamping took, from the part's box before and after (com_sheet.grew_along,
went_outside) — pure arithmetic, no KOMPAS."""

from kompas_mcp.backends.com_sheet import grew_along, went_outside

BOX = [0.0, 0.0, -99.0, 298.0, 52.0, 99.0]           # a box 298 × 52 × 198: walls stand along Z


def test_a_flange_out_of_a_standing_box_is_named():
    out = went_outside(BOX, [0.0, 0.0, -107.0, 298.0, 54.0, 99.0], (0.0, 0.0, -1.0), 1.0)
    assert out is not None and out.startswith("-Z") and "-99.000…99.000 → -107.000…99.000" in out


def test_inward_and_flat_say_nothing():
    assert went_outside(BOX, BOX, (0.0, 0.0, 1.0), 1.0) is None                       # inward: the box as it was
    flat = [0.0, 0.0, 0.0, 100.0, 60.0, 2.0]
    assert went_outside(flat, [0.0, 0.0, 0.0, 107.0, 60.0, 32.0], (0.0, 0.0, 1.0), 2.0) is None  # a new height
    assert went_outside(BOX, [0.0, 0.0, -120.0, 298.0, 52.0, 99.0], (0.6, 0.0, 0.8), 1.0) is None  # not an axis


def test_grew_along_names_the_side():
    assert grew_along(BOX, [0.0, 0.0, -99.0, 298.0, 52.0, 101.0], (0.0, 0.0, -1.0)) == "+Z"
    assert grew_along(BOX, [0.0, -0.7, -99.0, 298.0, 52.0, 99.0], (0.0, 1.0, 0.0)) == "-Y"
    assert grew_along(None, BOX, (0.0, 0.0, 1.0)) is None


def test_a_tilted_face_within_25_degrees_counts():
    """s203 (lesson 14 step 8.24): the tail's face 10° off Z (−0.17, 0, 0.98) — the flange under the base is named."""
    tail0 = [-69.0, 0.0, 0.0, 0.0, 18.0, 2.28]
    out = went_outside(tail0, [-73.8, 0.0, -1.438, 0.0, 18.0, 2.28], (-0.17364818, 0.0, 0.98480775), 0.3)
    assert out is not None and out.startswith("-Z"), out
