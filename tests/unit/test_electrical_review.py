"""The electrical cross-check (plan 10-И П6) without KOMPAS: runs read back, a ПЭ3 read back, the findings."""
import pytest

from kompas_mcp.ecad.pe3 import COLUMNS, pe3_lines, pe3_read
from kompas_mcp.ecad.refdes import expand_runs, group_runs
from kompas_mcp.review import connectors_without_mate, electrical_findings

ITEMS = [("R1", "Резистор С2-33Н-0,125-10 кОм±5%", ""), ("R2", "Резистор С2-33Н-0,125-10 кОм±5%", ""),
         ("R3", "Резистор С2-33Н-0,125-10 кОм±5%", ""), ("R5", "Резистор С2-33Н-0,125-1 кОм±5%", ""),
         ("C1", "Конденсатор К10-17б-Н50-0,1мкФ", ""), ("C2", "Конденсатор К10-17б-Н50-0,1мкФ", ""),
         ("VD1", "Диод 1N4148 в очень длинном корпусе с длинным именем для переноса строки", ""),
         ("X1", "Вилка PLS-10", "")]
CLEAN = [{"ref": r, "name": n, "footprint": True} for r, n, _ in ITEMS]


def _table(items):
    rows = [tuple(t for t, _ in COLUMNS)]
    return rows + [(ln.ref, ln.name, ln.qty, ln.note) for ln in pe3_lines(items).lines]


def _codes(fs):
    return sorted(f["code"] for f in fs)


@pytest.mark.parametrize("refs", [["R1", "R2", "R3", "R5"], ["VD1", "VD2"], ["C1", "C3", "C4", "C5", "X1"]])
def test_expand_runs_undoes_group_runs(refs):
    assert expand_runs(", ".join(group_runs(refs))) == refs


def test_expand_runs_star_dots_and_refusal():
    assert expand_runs("R4*, R6...R8") == ["R4", "R6", "R7", "R8"]
    with pytest.raises(ValueError):
        expand_runs("R3…C5")
    with pytest.raises(ValueError):
        expand_runs("см. схему")


def test_pe3_read_back_gives_the_items():
    rows = pe3_read(_table(ITEMS))
    got = {r: row.name for row in rows for r in row.refs}
    assert set(got) == {r for r, _, _ in ITEMS}
    assert all(row.qty == len(row.refs) for row in rows)
    long = next(n for r, n, _ in ITEMS if r == "VD1")
    assert "".join(got["VD1"].split()) == "".join(long.split())      # the wrapped name joined


def test_clean_set_gives_no_findings():
    spec = [{"name": ITEMS[0][1], "quantity": 3, "note": "R1…R3"}, {"name": ITEMS[3][1], "quantity": 1, "note": "R5"},
            {"name": ITEMS[4][1], "quantity": 2, "note": "C1, C2"}, {"name": ITEMS[6][1], "quantity": 1, "note": "VD1"},
            {"name": ITEMS[7][1], "quantity": 1, "note": "X1"}]
    fs = electrical_findings(CLEAN, pe3_read(_table(ITEMS)), spec, {r for r, _, _ in ITEMS}, [])
    assert fs == []


def test_pe3_from_bom_with_value_after_the_name_is_the_same_name():
    asm = [{"ref": "C1", "name": "Конденсатор К10-17б", "footprint": True}]
    fs = electrical_findings(asm, pe3_read(_table([("C1", "Конденсатор К10-17б 0,1 мкФ", "")])), None)
    assert fs == []


def test_spoiled_assembly_and_documents():
    asm = [*CLEAN, {"ref": "R1", "name": ITEMS[0][1], "footprint": True},      # R1 twice
           {"ref": "", "name": "SOT-23", "footprint": True},                      # no designator
           {"ref": "R9", "name": "Резистор", "footprint": True},                  # not in ПЭ3 / IDF
           {"ref": "1R", "name": "?", "footprint": True}]
    pe3 = pe3_read(_table([i for i in ITEMS if i[0] != "X1"] + [("HL1", "Индикатор", "")]))
    next(r for r in pe3 if r.text == "R1…R3").qty = 2                            # «Кол.» spoiled
    spec = [{"name": "Вилка другая", "quantity": 2, "note": "X1"}]
    fs = electrical_findings(asm, pe3, spec, {r for r, _, _ in ITEMS} | {"R4"}, ["X1"])
    by = {(f["code"], f.get("where")): f for f in fs}
    assert by[("ERI_DUPLICATE", None)]["designators"] == ["R1"]
    assert by[("ERI_BAD_DESIGNATOR", None)]["designators"] == ["1R"]
    assert by[("ERI_NO_DESIGNATOR", None)]["names"] == ["SOT-23"]
    assert by[("ERI_NOT_LISTED", "ПЭ3")]["designators"] == ["R9", "X1"]
    assert by[("ERI_NOT_IN_ASSEMBLY", "ПЭ3")]["designators"] == ["HL1"]
    assert by[("ERI_QTY_DIFFERS", "ПЭ3")]["rows"] == ["R1…R3: 2 ≠ 3"]
    assert by[("ERI_QTY_DIFFERS", "specification")]["rows"] == ["Вилка другая: 2 ≠ 1"]
    assert by[("ERI_NAME_DIFFERS", "specification")]["designators"] == ["X1"]
    assert by[("ERI_NOT_PLACED", None)]["designators"] == ["R4"]
    assert by[("ERI_NOT_FROM_IDF", None)]["designators"] == ["R9"]
    assert by[("CONNECTOR_NO_MATE", None)]["designators"] == ["X1"]


def test_listed_twice_in_the_specification():
    fs = electrical_findings(CLEAN[:3], None, [{"name": ITEMS[0][1], "quantity": 3, "note": "R1…R3"},
                                               {"name": ITEMS[0][1], "quantity": 1, "note": "R2"}])
    assert _codes(fs) == ["ERI_LISTED_TWICE"]


def test_connector_mate_by_touching_box_and_the_housing_is_not_one():
    unit = [0, 0, 0, 100, 60, 15]
    x1, x2 = [90, 20, 1.6, 100, 40, 10], [0, 20, 1.6, 10, 40, 10]
    housing = [-5, -5, -5, 105, 65, 30]
    plug = [100.02, 22, 2, 120, 38, 9]                # 0.02 mm off X1: touching
    assert connectors_without_mate([("X1", x1), ("X2", x2)], [("Корпус", housing), ("Розетка", plug)],
                                   [unit]) == ["X2"]


def test_a_part_0_4_mm_away_is_not_a_mate():
    assert connectors_without_mate([("X1", [0, 0, 0, 10, 10, 10])], [("Крышка", [0, 0, 10.4, 50, 50, 12.4])],
                                   [[-1, -1, -1, 60, 60, 11]]) == ["X1"]


def test_present_puts_not_open_documents_in_coverage():
    from kompas_mcp.findings_ru import present
    fs = electrical_findings(CLEAN[:1], None, None) + [
        {"severity": "info", "code": "ERI_PE3_NOT_OPEN", "message": "open the ПЭ3"},
        {"severity": "error", "code": "ERI_DUPLICATE", "message": "x", "designators": ["R1"]}]
    out = present({"findings": fs}, "electrical")
    assert [f["code"] for f in out["findings"]] == ["ERI_DUPLICATE"] and out["findings"][0]["gost"] == "ГОСТ 2.710-81"
    assert any("ПЭ3" in x["what"] for x in out["coverage"]["not_checked"])
    assert out["coverage"]["checked"][0].startswith("позиционные обозначения")


def test_an_unchecked_item_leaves_the_checked_list():
    """pass 67 F-C2: the mating parts not checked are not in `checked` too."""
    from kompas_mcp.findings_ru import present
    cov = present({"findings": [{"severity": "info", "code": "CONNECTORS_NOT_CHECKED", "message": "x"}]},
                  "electrical")["coverage"]
    assert not any(c.startswith("ответные части") for c in cov["checked"])
    assert cov["not_checked"][0]["what"].startswith("ответные части")


def test_no_designators_at_all_is_not_checked():
    """pass 67 F67-A4: an assembly not from ECAD — the designators go to not_checked, not «0 findings» checked."""
    from kompas_mcp.findings_ru import present
    cov = present({"findings": [{"severity": "info", "code": "ERI_NO_DESIGNATORS", "message": "x"}]},
                  "electrical")["coverage"]
    assert not any(c.startswith("позиционные обозначения") for c in cov["checked"])
    assert cov["not_checked"][0]["what"].startswith("позиционные обозначения")


def test_pe3_read_back_is_checked():
    """pass 66 F-B5: the review reads a ПЭ3's tables — a designator twice, rows out of order, «Кол.» wrong."""
    from kompas_mcp.ecad.pe3 import pe3_read
    from kompas_mcp.review import pe3_findings
    rows = [("Поз. обозна-\nчение", "Наименование", "Кол.", "Примечание"),
            ("C1…C3", "Конденсатор", "3", ""), ("R2", "Резистор", "1", ""), ("R1", "Резистор", "2", ""),
            ("C3", "Конденсатор", "1", ""), ("", "Резисторы", "", ""), ("R4*", "Резистор", "1", "")]
    got = {f["code"]: f for f in pe3_findings(pe3_read(rows))}
    assert set(got) == {"PE3_DUPLICATE", "PE3_ORDER", "PE3_QTY"}
    assert got["PE3_DUPLICATE"]["refs"] == ["C3"] and got["PE3_QTY"]["rows"] == ["R1"]
    assert pe3_findings(pe3_read([("C1", "К", "1", ""), ("R1", "Р", "1", ""), ("R4*", "Р", "1", "")])) == []


def test_connectors_of_subassemblies_mate_across_them():
    """pass 67 F-C2: in a product of devices and a harness, XP1 of a device meets XS1 of the harness; XP2 of the
    other device meets nothing; two connectors of ONE subassembly touching each other are no mates."""
    from kompas_mcp.review import connectors_unmated
    groups = {0: [("XP1", [0, 0, 0, 10, 20, 5])], 1: [("XS1", [0, 0, 5, 10, 20, 10]), ("XS2", [30, 0, 5, 40, 20, 10])],
              2: [("XP2", [100, 0, 0, 110, 20, 5])]}
    assert connectors_unmated(groups) == ["XS2", "XP2"]
