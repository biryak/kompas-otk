"""Plan 09 item 3.7: a draft of a change notice from the AI change log (audit.notice_xlsx) and its prompt."""
import zipfile

from kompas_mcp.audit import Audit
from kompas_mcp.prompts import render

ROWS = [
    {"method": "variables_set", "doc": "doc:1:0000000a", "outcome": "ok", "undo": "explicit (see before)",
     "args": {"items": [{"name": "L", "value": 125}]}, "before": {"L": 120}},
    {"method": "doc_save", "doc": "doc:1:0000000a", "outcome": "ok"},                    # not a change of content
    {"method": "feature_set", "doc": "doc:1:0000000a", "outcome": "error", "error": "VERIFY_FAILED"},  # rolled back
    {"method": "drw_rebuild", "doc": "doc:1:0000000b", "outcome": "ok", "undo": "ctrl_z", "args": {"save": False}},
]


def test_draft_lists_the_changes_and_leaves_people_their_columns(tmp_path):
    p = Audit.notice_xlsx(ROWS, tmp_path / "n.xlsx", {"doc:1:0000000a": "Вал.m3d"})
    with zipfile.ZipFile(p) as z:
        xml = z.read("xl/worksheets/sheet1.xml").decode("utf-8")
    assert "Вал.m3d" in xml and "Изменены переменные (размеры)" in xml and "120" in xml and "125" in xml
    assert "Чертёж перестроен по модели" in xml and "doc:1:0000000b" in xml     # an unknown doc: its handle
    assert "doc_save" not in xml and "VERIFY_FAILED" not in xml
    assert "Причина изменения (конструктор)" in xml and "ЧЕРНОВИК ИИ" in xml and "2.503" in xml


def test_prompt_with_and_without_a_document():
    assert "(документ Вал)" in render("change_notice", {"doc": "Вал"})
    t = render("change_notice", {})
    assert "(документ" not in t and "номер, причину" in t


def test_remarks_table_marks_status_proposed_only(tmp_path):
    rows = [dict(ROWS[0], remark="НК-3: размер L не из ряда"), dict(ROWS[1], remark="НК-3: размер L не из ряда"),
            dict(ROWS[3], remark="ТК-1: перестроить чертёж"), ROWS[0]]
    p = Audit.remarks_xlsx(rows, tmp_path / "r.xlsx", {"doc:1:0000000a": "Вал.m3d"})
    with zipfile.ZipFile(p) as z:
        xml = z.read("xl/worksheets/sheet1.xml").decode("utf-8")
    assert "НК-3: размер L не из ряда" in xml and "ТК-1" in xml and "Вал.m3d" in xml
    assert "предложено" in xml and "закрыто" not in xml and "doc_save" not in xml
    assert Audit.remarks_xlsx([ROWS[0]], tmp_path / "none.xlsx", {}) is None      # no remark worked on: no file


def test_a_remark_marks_the_changes_that_follow(tmp_path):
    a = Audit(folder=tmp_path)
    a.remark = "НК-1: фаска"
    a.write(method="variables_set", params={"doc": "doc:1:0000000a", "items": []}, mutating=True, gen=1,
            duration_s=0.1, outcome="ok", result={"receipt": {}})
    a.remark = None
    a.write(method="variables_set", params={"doc": "doc:1:0000000a", "items": []}, mutating=True, gen=1,
            duration_s=0.1, outcome="ok", result={"receipt": {}})
    assert [r.get("remark") for r in a.session] == ["НК-1: фаска", None]
    assert render("remarks_work", {"remarks": "НК-1: фаска"}).startswith("Работа по замечаниям")
