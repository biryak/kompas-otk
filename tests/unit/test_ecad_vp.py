"""ВП layout (plan 10-И П2 tail): a row per purchased item, groups by letter code, quantities, pages, line numbers."""

from kompas_mcp.ecad.vp import COLUMNS, QTY_FIRST, QTY_LAST, VpItem, number_lines, paginate, vp_lines


def _it(ref, name, supplier=""):
    return VpItem(ref, name, supplier)


def test_one_row_per_name_grouped_by_letter_code():
    items = [_it("VD2", "Диод BAS216"), _it("R1", "Резистор 10 кОм"), _it("VD1", "Диод BAS216"),
             _it("R2", "Резистор 1 кОм"), _it("R3", "Резистор 10 кОм"), _it("C1", "Конденсатор 0,1 мкФ")]
    vp = vp_lines(items, where="АБВГ.468332.001")
    rows = [ln.cells for ln in vp.lines]
    assert [r[1] for r in rows] == ["Конденсатор 0,1 мкФ", "", "Резистор 1 кОм", "Резистор 10 кОм", "",
                                    "Диод BAS216"]
    r10 = rows[3]
    assert r10[QTY_FIRST] == r10[QTY_LAST] == "2" and r10[7] == r10[8] == "" and r10[5] == "АБВГ.468332.001"
    assert vp.rows == 4 and vp.elements == 6 and not vp.refused


def test_a_long_name_wraps_and_stays_on_one_sheet():
    long = "Резистор С2-33Н-0,125-10 кОм±5%-А-Д-В ОЖО.467.173 ТУ"
    items = [_it(f"R{i}", long if i == 5 else f"Резистор {i}") for i in range(1, 9)]
    vp = vp_lines(items)
    wrapped = [ln for ln in vp.lines if not ln.starts_row and not ln.blank]
    assert wrapped and all(len(ln.cells[1]) <= int(COLUMNS[1][1] * 38 / 110) for ln in vp.lines)
    pages = paginate(vp.lines, 5, 30)
    for p in pages:
        assert p[0].starts_row                    # a sheet never starts inside a wrapped row
    number_lines(pages)
    assert [ln.cells[0] for p in pages for ln in p] == [str(i) for i in range(1, sum(map(len, pages)) + 1)]


def test_refused_and_duplicate_designators_are_said_and_supplier_kept():
    vp = vp_lines([_it("R1", "Р", "Yageo"), _it("R1", "Р"), _it("1-R", "x"), _it("C1", "")])
    assert vp.refused == ["1-R"] and vp.duplicates == ["R1"] and vp.without_name == ["C1"]
    assert any(ln.cells[4] == "Yageo" for ln in vp.lines)
