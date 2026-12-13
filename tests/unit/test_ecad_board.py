"""Level 0 (plan 10-И П1): the COM-free parts of the board unit from IDF — library next to the board, component models
by name, the placement matrix of a TOP / BOTTOM component."""

import math

import pytest

from kompas_mcp.backends.com_ecad import find_library, is_idf_board, match_models, placement_matrix


def test_idf_board_by_extension():
    assert is_idf_board(r"C:\x\PL_RELE.brd") and is_idf_board("a.EMN") and not is_idf_board("a.m3d")


def test_library_of_the_same_name_any_case(tmp_path):
    (tmp_path / "Board.EMN").write_text("")
    (tmp_path / "board.emp").write_text("")
    (tmp_path / "other.emp").write_text("")
    assert find_library(str(tmp_path / "Board.EMN")).endswith("board.emp")
    (tmp_path / "x.brd").write_text("")
    assert find_library(str(tmp_path / "x.brd")) is None


def test_models_by_part_or_package_name(tmp_path):
    for f in ("Diode_BAS216_SOD110.m3d", "Conn_PW10_2_M.m3d", "Conn_PW10_10_M.m3d", "Cap_EHR_50V_47mkF.m3d",
              "R_0805.m3d", "R_0805_hi.m3d", "notes.txt"):
        (tmp_path / f).write_text("")
    keys = [("SOD110", "BAS216"), ("CWF-2", "PW10-2-M"), ("CWF-10", "PW10-10-M"), ("ECAP6", "EHR_50B_0611"),
            ("0805", "RC0805")]
    got, rep = match_models(keys, str(tmp_path))
    assert got[("SOD110", "BAS216")].endswith("Diode_BAS216_SOD110.m3d")
    assert got[("CWF-2", "PW10-2-M")].endswith("Conn_PW10_2_M.m3d")
    assert got[("CWF-10", "PW10-10-M")].endswith("Conn_PW10_10_M.m3d")
    assert ("ECAP6", "EHR_50B_0611") not in got                       # another capacitor: a body from the library
    assert ("0805", "RC0805") not in got                               # two candidates, neither holds both names
    assert rep["ambiguous"] == [{"package": "0805", "part": "RC0805", "models": ["R_0805.m3d", "R_0805_hi.m3d"]}]


@pytest.mark.parametrize("top", [True, False])
def test_placement_matrix_turns_and_flips(top):
    m = placement_matrix(10.0, 20.0, 1.6, 90.0, top)
    xa, ya, za, o = m[0:3], m[4:7], m[8:11], m[12:15]
    assert o == [10.0, 20.0, 1.6] and m[15] == 1.0
    assert za == [0.0, 0.0, 1.0 if top else -1.0]
    assert xa[0] == pytest.approx(0.0, abs=1e-12) and xa[1] == pytest.approx(1.0 if top else -1.0)
    # right-handed: y = z × x
    assert ya == pytest.approx([za[1] * xa[2] - za[2] * xa[1], za[2] * xa[0] - za[0] * xa[2],
                                za[0] * xa[1] - za[1] * xa[0]])
    assert math.isclose(sum(v * v for v in ya), 1.0)


def test_bom_value_or_footprint_other_than_the_idf_is_named():
    """pass 66 C-11: C2 «0,47мкФ» in the BOM against «0,33мкФ» in the IDF, C4 on another footprint — taken unsaid."""
    from types import SimpleNamespace as NS

    from kompas_mcp.backends.com_ecad import bom_vs_idf
    from kompas_mcp.ecad.bom import BomRow
    rows = NS(rows=[BomRow("C2", "Конденсатор", "C0805", "0,47мкФ", None), BomRow("C4", "К", "CP_D8H11", "", None),
                    BomRow("R1", "Резистор", "r0805", "10 кОм", None), BomRow("C2", "x", "C0805", "0,33мкФ", None)])
    board = NS(placements=[NS(refdes="C2", package="C0805", part="0,33мкФ"),
                           NS(refdes="C4", package="CP_D6H11", part="100мкФ"),
                           NS(refdes="R1", package="R0805", part="10кОм")])
    assert bom_vs_idf(rows, board) == [{"refdes": "C2", "value": {"bom": "0,47мкФ", "idf": "0,33мкФ"}},
                                       {"refdes": "C4", "footprint": {"bom": "CP_D8H11", "idf": "CP_D6H11"}}]
