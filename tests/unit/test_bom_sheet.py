"""ESKD plan item 9: the asm_bom .xlsx sheets — multi-level list with mass and where used, and the ВП draft."""
from kompas_mcp.tools_asm import bom_sheet

ITEMS = [
    {"section": "Сборочные единицы", "designation": "Т.100", "name": "Узел", "quantity": 2, "material": "",
     "mass_kg": 0.094, "used_in": [{"in": "Т.000", "per_unit": 2}]},
    {"section": "Детали", "designation": "Т.002", "name": "Деталь_Б", "quantity": 4, "material": "Сталь",
     "mass_kg": 0.0157, "used_in": [{"in": "Т.100", "per_unit": 2}]},
    {"section": "Стандартные изделия", "designation": "", "name": "Винт М6", "quantity": 8, "material": "",
     "mass_kg": 0.004, "used_in": [{"in": "Т.100", "per_unit": 4}]},
]


def test_multi_level_sheet():
    head, rows, opts = bom_sheet(ITEMS, "bom", "all")
    assert head[3] == "Кол. на изделие" and opts["sheet_name"] == "Состав"
    assert rows[0][6] is None                                  # no total mass for an assembly row
    assert rows[1][6] == 0.0628 and rows[1][7] == "Т.100 ×2"


def test_vp_draft_sheet():
    head, rows, opts = bom_sheet(ITEMS[2:], "vp", "all")
    assert head[:2] == ["Наименование", "Обозначение"] and "черновик" in opts["sheet_name"]
    assert rows == [["Винт М6", "", "Т.100 ×4", 8, ""]]


def test_top_level_sheet_unchanged():
    head, rows, _ = bom_sheet(ITEMS, "bom", "top")
    assert head == ["Раздел", "Обозначение", "Наименование", "Кол.", "Материал"] and len(rows[0]) == 5


def test_vs_draft_with_embodiments():
    rows = [{"section": "Сборочные единицы", "designation": "Т.000", "name": "Изделие", "material": "",
             "by_embodiment": {"Т.000": 1, "Т.000-01": 1}, "used_in": []},
            {"section": "Сборочные единицы", "designation": "Т.100", "name": "Узел", "material": "",
             "by_embodiment": {"Т.000": 2, "Т.000-01": 0}, "used_in": [{"in": "Т.000", "per_unit": 2}]}]
    head, out, opts = bom_sheet(rows, "vs", "all")
    assert head == ["Обозначение", "Наименование", "Куда входит", "Кол. Т.000", "Кол. Т.000-01", "Примечание"]
    assert out[1] == ["Т.100", "Узел", "Т.000 ×2", 2, 0, ""] and "ВС" in opts["sheet_name"]
