# tests/unit/test_ecad_idf.py
import os
from pathlib import Path

import pytest

from kompas_mcp.ecad.idf import IdfError, parse_board
from kompas_mcp.ecad.idf_lib import find_package, parse_library
from kompas_mcp.ecad.idf_write import write_board

SAMPLES = Path(r"C:\Program Files\ASCON\KOMPAS-3D v25\Samples\ECAD_KOMPAS\3D")
needs_samples = pytest.mark.skipif(not SAMPLES.exists(), reason="KOMPAS samples are not installed")

TINY = """.HEADER
BOARD_FILE 3.0 "test" 2026/12/03.00:00:00 1
TINY MM
.END_HEADER
.BOARD_OUTLINE UNOWNED
1.6
0 0 0 0
0 50 0 0
0 50 30 0
0 0 30 0
0 0 0 0
.END_BOARD_OUTLINE
.DRILLED_HOLES
3.2 5 5 NPTH BOARD MTG UNOWNED
.END_DRILLED_HOLES
.PLACEMENT
SOD110 BAS216 VD1
10 12 0 90 TOP PLACED
.END_PLACEMENT
"""


def test_tiny_board_in_mm(tmp_path):
    f = tmp_path / "t.emn"
    f.write_text(TINY, encoding="utf-8")
    b = parse_board(f)
    assert (b.name, b.units, b.thickness_mm) == ("TINY", "MM", 1.6)
    assert len(b.outline) == 5 and b.outline[2][1:3] == (50.0, 30.0)
    assert b.holes[0].dia_mm == 3.2 and b.holes[0].plating == "NPTH"
    p = b.placements[0]
    assert (p.refdes, p.package, p.x_mm, p.rot_deg, p.side) == ("VD1", "SOD110", 10.0, 90.0, "TOP")


def test_unclosed_section_names_it(tmp_path):
    f = tmp_path / "bad.emn"
    f.write_text(TINY.replace(".END_PLACEMENT\n", ""), encoding="utf-8")
    with pytest.raises(IdfError, match="PLACEMENT"):
        parse_board(f)


def test_library_file_is_refused(tmp_path):
    f = tmp_path / "lib.emp"
    f.write_text('.HEADER\nLIBRARY_FILE 3.0 "x" 2026/12/03.00:00:00 1\n.END_HEADER\n', encoding="utf-8")
    with pytest.raises(IdfError, match="BOARD_FILE"):
        parse_board(f)


@needs_samples
def test_rele_board_numbers():
    b = parse_board(SAMPLES / "Rele_board" / "PL_RELE.brd")
    xs = [o[1] for o in b.outline]
    ys = [o[2] for o in b.outline]
    assert b.units == "THOU" and b.thickness_mm == pytest.approx(1.6256)
    assert (len(b.holes), len(b.placements)) == (63, 26)
    assert (max(xs) - min(xs), max(ys) - min(ys)) == (pytest.approx(74.0), pytest.approx(44.0))


@needs_samples
@pytest.mark.parametrize(("name", "holes", "parts", "skipped"), [
    ("01_Digdemo_PCAD.brd", 1182, 69, []),
    ("02_Modfax_PCAD.brd", 422, 125, []),
    ("03_Demo_Mentor.emn", 2676, 270, ["PLACE_KEEPOUT", "ROUTE_KEEPOUT", "ROUTE_OUTLINE", "VIA_KEEPOUT"]),
    ("04_Demo_Protel.EMN", 0, 36, []),
    ("05_DemoSMD_OrCAD.EMN", 4, 36, []),
])
def test_five_dialects(name, holes, parts, skipped):
    b = parse_board(SAMPLES / name)
    assert (len(b.holes), len(b.placements), b.skipped) == (holes, parts, skipped)


# --- library (.pro / .emp) ---------------------------------------------------------------------------------------

TINY_LIB = """.HEADER
LIBRARY_FILE 3.0 "test" 2026/12/03.00:00:00 1
.END_HEADER
.ELECTRICAL
SOD110 BAS216 THOU 40
PROP CAPACITANCE 10
0 -10 -10 0
0 10 -10 0
0 -10 -10 0
.END_ELECTRICAL
"""


def test_tiny_library_in_thou(tmp_path):
    f = tmp_path / "t.emp"
    f.write_text(TINY_LIB, encoding="utf-8")
    pkg = parse_library(f)[("SOD110", "BAS216")]
    assert pkg.kind == "ELECTRICAL" and pkg.height_mm == pytest.approx(1.016)
    assert len(pkg.outline) == 3 and pkg.outline[1][1] == pytest.approx(0.254)
    assert pkg.props == {"CAPACITANCE": "10"}


def test_board_file_is_refused_as_library(tmp_path):
    f = tmp_path / "b.emn"
    f.write_text(TINY, encoding="utf-8")
    with pytest.raises(IdfError, match="LIBRARY_FILE"):
        parse_library(f)


def test_find_package_falls_back_to_the_package(tmp_path):
    f = tmp_path / "t.emp"
    f.write_text(TINY_LIB, encoding="utf-8")
    lib = parse_library(f)
    assert find_package(lib, "SOD110", "BAS216")[1] is True
    pkg, exact = find_package(lib, "SOD110", "BAS316")
    assert pkg is not None and pkg.part == "BAS216" and exact is False
    assert find_package(lib, "SOT23", "X") == (None, False)


@needs_samples
@pytest.mark.parametrize(("board", "library", "entries", "by_package"), [
    ("Rele_board/PL_RELE.brd", "Rele_board/PL_RELE.pro", 6, 0),
    ("01_Digdemo_PCAD.brd", "01_Digdemo_PCAD.pro", 27, 0),
    ("02_Modfax_PCAD.brd", "02_Modfax_PCAD.pro", 40, 0),
    ("03_Demo_Mentor.emn", "03_Demo_Mentor.emp", 22, 0),
    ("04_Demo_Protel.EMN", "04_Demo_Protel.EMP", 13, 7),
    ("05_DemoSMD_OrCAD.EMN", "05_DemoSMD_OrCAD.EMP", 11, 13),
])
def test_every_placement_finds_its_package(board, library, entries, by_package):
    b = parse_board(SAMPLES / board)
    lib = parse_library(SAMPLES / library)
    found = [find_package(lib, p.package, p.part) for p in b.placements]
    assert len(lib) == entries
    assert all(pkg is not None for pkg, _ in found)
    assert sum(not exact for _, exact in found) == by_package


# --- writer and the round trip -----------------------------------------------------------------------------------

def _same(a, b):
    assert (a.name, a.thickness_mm) == (b.name, pytest.approx(b.thickness_mm, abs=1e-4))
    assert [(o[0], pytest.approx(o[1], abs=1e-4), pytest.approx(o[2], abs=1e-4), o[3]) for o in a.outline] == \
        [tuple(o) for o in b.outline]
    assert len(a.holes) == len(b.holes) and len(a.placements) == len(b.placements)
    for h, g in zip(a.holes, b.holes, strict=True):
        assert (h.dia_mm, h.x_mm, h.y_mm, h.plating) == (pytest.approx(g.dia_mm, abs=1e-4),
                                                         pytest.approx(g.x_mm, abs=1e-4),
                                                         pytest.approx(g.y_mm, abs=1e-4), g.plating)
        assert (h.assoc, h.kind, h.owner) == (g.assoc, g.kind, g.owner)     # pass 67 F67-A1: K7 PIN ECAD kept
    for p, q in zip(a.placements, b.placements, strict=True):
        assert (p.package, p.part, p.refdes, p.side, p.rot_deg) == (q.package, q.part, q.refdes, q.side, q.rot_deg)
        assert (p.x_mm, p.y_mm, p.z_mm) == (pytest.approx(q.x_mm, abs=1e-4), pytest.approx(q.y_mm, abs=1e-4),
                                            pytest.approx(q.z_mm, abs=1e-4))


def test_round_trip_tiny_with_spaces_in_names(tmp_path):
    src = tmp_path / "t.emn"
    src.write_text(TINY.replace("SOD110 BAS216 VD1", '"SOD 110" BAS216 VD1'), encoding="utf-8")
    a = parse_board(src)
    b = parse_board(write_board(a, tmp_path / "out.emn"))
    _same(b, a)
    assert b.placements[0].package == "SOD 110" and b.skipped == []


@needs_samples
@pytest.mark.parametrize("name", ["Rele_board/PL_RELE.brd", "01_Digdemo_PCAD.brd", "02_Modfax_PCAD.brd",
                                  "03_Demo_Mentor.emn", "04_Demo_Protel.EMN", "05_DemoSMD_OrCAD.EMN"])
@pytest.mark.parametrize("units", ["MM", "THOU"])
def test_round_trip_samples(tmp_path, name, units):
    a = parse_board(SAMPLES / name)
    out = write_board(a, tmp_path / "out.emn", units=units)
    _same(parse_board(out), a)
    text = out.read_text(encoding="utf-8")
    assert str(tmp_path) not in text and os.environ.get("USERNAME", "\0") not in text


def test_outline_owner_is_kept(tmp_path):
    """pass 69 F69-A2: the writer wrote «.BOARD_OUTLINE OWNED» (no such owner) whatever the source said."""
    src = tmp_path / "t.emn"
    src.write_text(TINY, encoding="utf-8")
    a = parse_board(src)
    assert a.outline_owner == "UNOWNED"
    a.outline_owner = "MCAD"
    out = write_board(a, tmp_path / "o.emn")
    assert ".BOARD_OUTLINE MCAD" in out.read_text(encoding="utf-8") and parse_board(out).outline_owner == "MCAD"


def test_library_subset_copies_the_used_entries(tmp_path):
    """pass 69: the exported board's .emp — the source library's entries of its placements, as they are."""
    from kompas_mcp.ecad.idf_lib import write_library_subset
    two = TINY_LIB + TINY_LIB.split(".END_HEADER\n")[1].replace("SOD110 BAS216", "SOT23 BC847")
    src = tmp_path / "s.emp"
    src.write_text(two, encoding="utf-8")
    assert set(parse_library(src)) == {("SOD110", "BAS216"), ("SOT23", "BC847")}
    out = tmp_path / "o.emp"
    assert write_library_subset(src, {("SOT23", "BC847")}, out) == [("SOT23", "BC847")]
    lib = parse_library(out)
    assert list(lib) == [("SOT23", "BC847")] and lib[("SOT23", "BC847")].height_mm == pytest.approx(1.016)


@needs_samples
def test_library_subset_of_rele(tmp_path):
    from kompas_mcp.ecad.idf_lib import write_library_subset
    b = parse_board(SAMPLES / "Rele_board" / "PL_RELE.brd")
    keep = {(p.package, p.part) for p in b.placements}
    got = write_library_subset(SAMPLES / "Rele_board" / "PL_RELE.pro", keep, tmp_path / "r.emp")
    assert set(got) == keep and set(parse_library(tmp_path / "r.emp")) == keep
