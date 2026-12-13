"""Таблица соединений (ТЭ4, ГОСТ 2.702-2011 п. 5.4.24) of scheme nets, without KOMPAS."""
import pytest

from kompas_mcp.ecad.te4 import COLUMNS, paginate, te4_lines


def test_a_net_of_n_pins_is_n_minus_one_wires_numbered_through_the_nets():
    ls = te4_lines([["C1:1", "R1:2"], ["R1:2", "R2:1", "R3:2"]], "МГТФ 0,12")
    assert [ln.row() for ln in ls] == [("1", "C1:1", "R1:2", "МГТФ 0,12", ""), ("2", "R1:2", "R2:1", "МГТФ 0,12", ""),
                                       ("3", "R2:1", "R3:2", "МГТФ 0,12", "")]
    assert te4_lines([["X1:1"]]) == []


def test_the_graphs_fill_an_a4_field_on_the_5_mm_grid():
    assert sum(w for _, w in COLUMNS) == 185 and all(w % 5 == 0 for _, w in COLUMNS)
    assert [t.split("\n")[0] for t, _ in COLUMNS] == ["Обозначение", "Откуда идет", "Куда поступает",
                                                      "Данные провода", "Примечание"]


def test_paginate():
    ls = te4_lines([[f"X1:{k}", f"X2:{k}"] for k in range(7)])
    assert [len(p) for p in paginate(ls, 3, 2)] == [3, 2, 2]
    with pytest.raises(ValueError):
        paginate(ls, 0, 2)
