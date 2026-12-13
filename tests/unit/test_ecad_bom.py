"""BOM reader (plan 10-И, task 3): seven dialects of the KOMPAS samples, one row per reference designator."""

from pathlib import Path

import pytest

from kompas_mcp.ecad.bom import BomError, parse_bom
from kompas_mcp.ecad.idf import parse_board

ROOT = Path(r"C:\Program Files\ASCON\KOMPAS-3D v25\Samples\ECAD_KOMPAS")
needs_samples = pytest.mark.skipif(not ROOT.exists(), reason="KOMPAS samples are not installed")


def _write(tmp_path, name, text, encoding="utf-8"):
    f = tmp_path / name
    f.write_bytes(text.encode(encoding))
    return f


def test_pcad_rows_and_group_count(tmp_path):
    f = _write(tmp_path, "a.bom", '"Count";"ComponentName";"RefDes";"PatternName";"Value"\n\n'
               '"2";"BAS216";"VD1";"SOD110";""\n"";"BAS216";"VD2";"SOD110";""\n', "cp1251")
    b = parse_bom(f)
    assert b.dialect == "pcad" and [r.refdes for r in b.rows] == ["VD1", "VD2"]
    assert b.declared_count == 2 and b.rows[1].pattern == "SOD110"


def test_protel_group_is_expanded(tmp_path):
    f = _write(tmp_path, "p.csv", '"Bill of Material"\n"On 03.12.2026"\n\n'
               '"Comment","Pattern","Quantity","Components"\n\n"0.1uF","RAD0.2","3","C1, C2, C10",""\n')
    b = parse_bom(f)
    assert b.dialect == "protel" and [r.refdes for r in b.rows] == ["C1", "C2", "C10"]
    assert {r.name for r in b.rows} == {"0.1uF"} and b.declared_count == 3


def test_orcad_fixed_columns_with_continuation(tmp_path):
    f = _write(tmp_path, "o.BOM", "Bill of Materials\n\n"
               "Item    Count   Mfg ID          Attributes                      RefDes          \n\n"
               "1       3       1N4009          DO-35                           D1, D2,         \n"
               "                                                                D3              \n\n"
               "2       1       2N2405          TO-205AD                        Q7              \n")
    b = parse_bom(f)
    assert b.dialect == "orcad" and [r.refdes for r in b.rows] == ["D1", "D2", "D3", "Q7"]
    assert b.rows[3].pattern == "TO-205AD" and b.declared_count == 4


def test_html_total_line_is_not_a_row(tmp_path):
    f = _write(tmp_path, "m.htm", "<html><table><tr><th>#<th>QTY<th>REFDES<th>PACKAGE<th>VALUE"
               "<tr><td>1<td>2<td>C1, C3<td>CC0805<td>0.22uF"
               "<tr><td>&nbsp;<td>2<td>&nbsp;<td>&nbsp;<td>&nbsp;</table></html>")
    b = parse_bom(f)
    assert (b.dialect, len(b.rows), b.declared_count, b.stated_total, b.without_refdes) == ("html", 2, 2, 2, [])


def test_row_without_designator_is_reported(tmp_path):
    f = _write(tmp_path, "x.csv", "Comment,Designator,Quantity\nR 10k,,1\nC 1u,C1,1\n")
    b = parse_bom(f)
    assert [r.refdes for r in b.rows] == ["C1"] and b.without_refdes == [["R 10k", "", "1"]]


def test_unknown_header_lists_what_it_saw(tmp_path):
    f = _write(tmp_path, "u.csv", "Part,Qty\nR1,1\n")
    with pytest.raises(BomError, match="reference designator"):
        parse_bom(f)


def test_ranges_are_expanded_since_kicad_writes_them(tmp_path):
    """KiCad groups designators as «R1-R4»; the reader expands such a run instead of refusing it (13.12), and still
    refuses a range it cannot read (crossing prefixes, non-increasing)."""
    f = _write(tmp_path, "r.csv", "Comment,Designator\n10k,R1-R4\n")
    assert [r.refdes for r in parse_bom(f).rows] == ["R1", "R2", "R3", "R4"]
    f2 = _write(tmp_path, "bad.csv", "Comment,Designator\n10k,R4-R1\n")
    with pytest.raises(BomError, match="increasing"):
        parse_bom(f2)


def test_height_is_kept_raw(tmp_path):
    f = _write(tmp_path, "h.bom", '"Count";"ComponentName";"RefDes";"ComponentHeight"\n"1";"X";"R1";"400"\n')
    r = parse_bom(f).rows[0]
    assert r.height_mm is None and r.extra["height_raw"] == "400"


@needs_samples
@pytest.mark.parametrize(("name", "dialect", "rows", "first"), [
    ("BOM/01_Digdemo_PCAD.bom", "pcad", 69, "U13"),
    ("BOM/02_Modfax_PCAD.bom", "pcad", 125, "D2"),
    ("BOM/03_Demo_Mentor.htm", "html", 119, "C1"),
    ("BOM/04_Demo_Protel.CSV", "protel", 36, "C1"),
    ("BOM/05_DEMO_Orcad.BOM", "orcad", 54, "D1"),
    ("BOM/05_Demo_Cadence.htm", "html", 57, "G1"),
    ("BOM/06_Demo_Altium.csv", "altium", 45, "C1"),
    ("3D/Rele_board/PL_RELE.bom", "pcad", 26, "VD1"),
])
def test_samples(name, dialect, rows, first):
    b = parse_bom(ROOT / name)
    assert (b.dialect, len(b.rows), b.rows[0].refdes) == (dialect, rows, first)
    assert b.declared_count == rows and b.without_refdes == []
    assert all(r.refdes for r in b.rows) and len({r.refdes for r in b.rows}) == rows


@needs_samples
def test_altium_russian_columns_survive():
    r = parse_bom(ROOT / "BOM" / "06_Demo_Altium.csv").rows[0]
    assert r.pattern == "0805" and r.extra["Раздел спецификации"] == "Прочие изделия"
    assert r.extra["Description"].startswith("Конденсатор К10-17В")


@needs_samples
def test_rele_bom_matches_its_board():
    refs = {r.refdes for r in parse_bom(ROOT / "3D" / "Rele_board" / "PL_RELE.bom").rows}
    assert refs == {p.refdes for p in parse_board(ROOT / "3D" / "Rele_board" / "PL_RELE.brd").placements}


@needs_samples
def test_orcad_value_under_attributes_is_read_pass66():
    rows = {r.refdes: r for r in parse_bom(ROOT / "BOM" / "05_DEMO_Orcad.BOM").rows}
    assert (rows["R4"].pattern, rows["R4"].value) == ("RC05", "330")
    assert rows["R1"].value == "1k" and rows["R23"].value == "1k" and rows["C5"].value == "1n"
    assert rows["D1"].value == "" and rows["D1"].pattern == "DO-35"


@needs_samples
def test_the_full_name_comes_before_the_comment_pass66():
    rows = {r.refdes: r for r in parse_bom(ROOT / "BOM" / "06_Demo_Altium.csv").rows}
    assert rows["C2"].name.startswith("Конденсатор К50-68") and "ТУ" in rows["C2"].name


def test_kicad_bom_reference_column_and_ranges(tmp_path):
    """KiCad (owner's ECAD list): a «Reference» column, a value and a footprint, and grouped ranges «C1-C3»."""
    f = tmp_path / "kicad.csv"
    f.write_text('Reference,Value,Footprint\n"C1-C3","100nF","C_0603"\n"R1","10k","R_0603"\n', encoding="utf-8")
    b = parse_bom(f)
    assert b.dialect == "kicad"
    assert [r.refdes for r in b.rows] == ["C1", "C2", "C3", "R1"], [r.refdes for r in b.rows]
    assert b.rows[0].value == "100nF" and b.rows[0].pattern == "C_0603"


def test_delta_design_bom_with_russian_headers(tmp_path):
    """Delta Design exports Russian headers; they map to the same fields, the dialect is named."""
    f = tmp_path / "delta.csv"
    f.write_text("Поз. обозн.;Наименование;Корпус;Количество;Номинал\n"
                 "R1;Резистор;R0603;1;10к\nVD1;Диод;SOD110;1;\n", encoding="utf-8")
    b = parse_bom(f)
    assert b.dialect == "delta"
    rows = {r.refdes: r for r in b.rows}
    assert rows["R1"].name == "Резистор" and rows["R1"].pattern == "R0603" and rows["R1"].value == "10к"
    assert rows["VD1"].name == "Диод"


def test_kicad_export_with_designation_column(tmp_path):
    """A real KiCad BOM export (Nitrokey pro-hardware, fabrication/v6/BOM.csv): «Designator» is the designator,
    «Designation» the value («0.1uF»), «Quantity» the count, a row may carry several designators."""
    f = tmp_path / "kicad_export.csv"
    f.write_text("Id;Designator;Package;Quantity;Designation;Digikey Part Number\n"
                 "1;JP1;boot;1;JUMPER;n.a.\n"
                 "3;\"C3,C7,C6,C5,C4,C8\";c_0402;6;0.1uF;No tantalum\n", encoding="utf-8")
    b = parse_bom(f)
    rows = {r.refdes: r for r in b.rows}
    assert rows["JP1"].value == "JUMPER" and rows["JP1"].pattern == "boot"
    assert rows["C3"].value == "0.1uF" and len([r for r in b.rows if r.refdes.startswith("C")]) == 6
    assert b.declared_count == 7


def test_a_range_between_different_prefixes_is_refused(tmp_path):
    f = tmp_path / "bad.csv"
    f.write_text("Reference,Value\nC1-R4,1\n", encoding="utf-8")
    with pytest.raises(Exception, match="crosses prefixes"):
        parse_bom(f)
