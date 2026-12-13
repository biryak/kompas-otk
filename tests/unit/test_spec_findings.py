"""Plan 11 G-10 / ГОСТ Р 2.106-2019: the specification's sections and their order, and the «Кол.» of a row."""
from kompas_mcp.review import spec_findings


def _row(section, name="Деталь", quantity=1):
    return {"section": section, "name": name, "quantity": quantity}


def codes(fs):
    return [(f["code"], f["severity"]) for f in fs]


def test_sections_out_of_the_standard_order_are_named():
    rows = [_row("Детали"), _row("Сборочные единицы")]
    fs = spec_findings(rows)
    assert ("SPEC_SECTION_ORDER", "warning") in codes(fs), fs
    assert fs[0]["sections"] == ["Детали", "Сборочные единицы"]


def test_the_right_order_and_the_documentation_first_are_quiet():
    rows = [{**_row("Документация"), "format": "A4"}, _row("Сборочные единицы"), _row("Детали"),
            _row("Стандартные изделия"), _row("Прочие изделия"), _row("Материалы")]
    assert codes(spec_findings(rows)) == []


def test_a_row_without_a_quantity_is_named():
    rows = [_row("Детали", "Вал", quantity=0), _row("Детали", "Пластина", quantity=2)]
    fs = spec_findings(rows)
    assert codes(fs) == [("SPEC_NO_QUANTITY", "warning")], fs
    assert fs[0]["rows"] == 1


def test_an_empty_specification_is_quiet():
    assert spec_findings([]) == []
    assert spec_findings([{"section": "Детали", "quantity": 1}]) == []

def test_a_documentation_row_without_a_format_is_info():
    from kompas_mcp.review import spec_findings
    rows = [{"section": "Документация", "designation": "АБВ.001", "name": "Сборочный чертёж", "quantity": 1},
            {"section": "Документация", "designation": "АБВ.002", "name": "Ведомость", "quantity": 1, "format": "A4"},
            {"section": "Детали", "name": "Пластина", "quantity": 1}]
    fs = [f for f in spec_findings(rows) if f["code"] == "SPEC_NO_FORMAT"]
    assert len(fs) == 1 and fs[0]["severity"] == "info" and fs[0]["rows"] == 1, fs
    assert [f for f in spec_findings([{"section": "Детали", "name": "Пластина", "quantity": 1}])
            if f["code"] == "SPEC_NO_FORMAT"] == []
