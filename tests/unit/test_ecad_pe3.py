"""Level 0 (plan 10-И П2, Р18): ПЭ3 lines in ГОСТ 2.701 order and their sheets — no KOMPAS."""

from kompas_mcp.ecad.pe3 import COLUMNS, NAME_CHARS, Pe3Line, paginate, pe3_lines


def test_columns_fill_the_a4_field():
    assert sum(w for _, w in COLUMNS) == 185.0


def test_order_runs_quantities_and_blank_lines_between_codes():
    items = [("R3", "Резистор 10 кОм", ""), ("C1", "Конденсатор 0,1 мкФ", ""), ("R1", "Резистор 10 кОм", ""),
             ("R2", "Резистор 10 кОм", ""), ("R5", "Резистор 1 кОм", ""), ("R6", "Резистор 1 кОм", ""),
             ("VD10", "Диод BAS216", ""), ("VD2", "Диод BAS216", "")]
    p = pe3_lines(items)
    got = [(x.ref, x.name, x.qty) for x in p.lines]
    assert got == [("C1", "Конденсатор 0,1 мкФ", "1"), ("", "", ""),
                   ("R1…R3", "Резистор 10 кОм", "3"), ("R5, R6", "Резистор 1 кОм", "2"), ("", "", ""),
                   ("VD2", "Диод BAS216", "1"), ("VD10", "Диод BAS216", "1")]     # 2 and 10 are not consecutive
    assert p.elements == 8 and p.refused == [] and p.duplicates == []


def test_a_gap_in_numbers_or_another_name_breaks_the_run():
    p = pe3_lines([("R1", "A", ""), ("R2", "A", ""), ("R3", "B", ""), ("R4", "A", "")])
    assert [(x.ref, x.qty) for x in p.lines] == [("R1, R2", "2"), ("R3", "1"), ("R4", "1")]


def test_bad_and_duplicate_designators_are_said():
    p = pe3_lines([("R1", "A", ""), ("R1", "A", ""), ("R-1", "A", ""), ("", "A", "")])
    assert p.refused == ["R-1", ""] and p.duplicates == ["R1"] and p.elements == 1


def test_a_long_name_continues_on_the_next_lines_of_its_row():
    long = "Микросхема " + "К1533ЛА3 " * 10
    p = pe3_lines([("DD1", long, "с прим.")])
    assert len(p.lines) > 1 and p.lines[0].ref == "DD1" and p.lines[0].qty == "1"
    assert all(not x.ref and not x.qty for x in p.lines[1:])
    assert all(len(x.name) <= NAME_CHARS for x in p.lines)


def test_pages_do_not_start_or_end_blank_and_keep_a_row_whole():
    lines = [Pe3Line(f"R{i}", "x", "1") for i in range(1, 4)] + [Pe3Line()] + \
        [Pe3Line("VD1", "a"), Pe3Line("", "b"), Pe3Line("", "c")] + [Pe3Line(f"X{i}", "y", "1") for i in range(1, 4)]
    pages = paginate(lines, first=5, following=4)
    assert [len(p) for p in pages] == [3, 4, 2]            # the 3-line VD1 row is moved whole to sheet 2
    assert all(not p[0].blank and not p[-1].blank for p in pages)
    assert pages[1][0].ref == "VD1"
    assert sum(len(p) for p in pages) == len([x for x in lines if not x.blank])


def test_elements_without_a_name_are_said():
    p = pe3_lines([("R1", "", ""), ("R2", "", ""), ("C1", "Конденсатор", "")])
    assert p.without_name == ["R1", "R2"]


def test_every_width_is_a_multiple_of_the_table_grid():
    from kompas_mcp.backends.com_pe3 import GRID_MM
    assert all(w % GRID_MM == 0 for _, w in COLUMNS)


def test_a_starred_designator_is_listed_with_its_star_and_the_note():
    p = pe3_lines([("R3", "Резистор 1 кОм", ""), ("R4*", "Резистор 1 кОм", ""), ("R5", "Резистор 1 кОм", "")])
    assert p.refused == [] and p.elements == 3
    assert [(x.ref, x.qty, x.note) for x in p.lines] == [
        ("R3", "1", ""), ("R4*", "1", "Подбирают при"), ("", "", "регулировании"), ("R5", "1", "")]
