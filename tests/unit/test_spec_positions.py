"""Protocols 49, 50 (lessons 25, 30): the position numbers of the answer right after spec_create were not those after
the next change and save of the specification (13 = the M8 bolt, 14 = M12; afterwards 13 = M12, 14 = M8). Rows as the
protocol files give them (calls 25-30-spec, 25-70-spec-b-final, 30-42-attach-probe)."""
from kompas_mcp.specification import positions_out_of_order


def _rows(*pairs):
    return [{"section": "Стандартные изделия", "position": p, "name": n} for p, n in pairs]


def test_numbers_that_are_not_in_the_order_of_the_rows_are_named():
    fresh = _rows(("14", "Болт M12x40 DIN 933"), ("13", "Болт M8x25 DIN 933"), ("16", "Винт M12x40 DIN 912"),
                  ("17", "Винт M12x60 DIN 912"), ("15", "Винт M8x25 DIN 7991"), ("18", "Кольцо В50"))
    assert positions_out_of_order(fresh) == ["Болт M8x25 DIN 933 (13 after 14)", "Винт M8x25 DIN 7991 (15 after 17)"]


def test_the_numbers_after_the_next_save_are_in_order():
    settled = _rows(("13", "Болт M12x40 DIN 933"), ("14", "Болт M8x25 DIN 933"), ("15", "Винт M12x40 DIN 912"),
                    ("16", "Винт M12x60 DIN 912"), ("17", "Винт M8x25 DIN 7991"), ("18", "Кольцо В50"))
    assert positions_out_of_order(settled) == []


def test_rows_without_a_number_and_gaps_for_reserve_rows_are_not_a_finding():
    rows = [{"section": "Документация", "name": "Сборочный чертеж"}, *_rows(("1", "Вал"), ("10", "Шайба"),
                                                                           ("13", "Болт"), ("26", "Мотор"))]
    assert positions_out_of_order(rows) == []
