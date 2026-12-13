"""Plan 11 G-8 / ГОСТ Р 2.104-2023: the stamp's form follows the sheet — the first sheet takes form 1 (layout style 1
of GRAPHIC_2023.LYT), the following ones form 2а (style 2). The review names a first sheet with 2а and a later sheet
with form 1; an enterprise layout is the enterprise's business."""
from kompas_mcp.review import sheet_form_findings


def _rep(*styles, lib="GRAPHIC_2023.LYT"):
    return {"sheets": [{"layout_style": s, "layout_library": lib} for s in styles]}


def codes(fs):
    return [(f["code"], f["severity"], f.get("sheet")) for f in fs]


def test_a_first_sheet_with_form_2a_is_named():
    assert codes(sheet_form_findings(_rep(2))) == [("SHEET_FORM", "warning", 1)]


def test_a_later_sheet_with_form_1_is_named():
    assert codes(sheet_form_findings(_rep(1, 1))) == [("SHEET_FORM", "warning", 2)]
    assert codes(sheet_form_findings(_rep(1, 2))) == []


def test_an_enterprise_layout_and_a_report_without_styles_are_quiet():
    assert sheet_form_findings(_rep(2, lib="ENTERPRISE.LYT")) == []
    assert sheet_form_findings({"sheets": [{"format": "A4"}]}) == []
    assert sheet_form_findings({}) == []

# ---- plan 11 G-8: the stamp's «Формат» cell against the sheet
def test_a_stamp_format_that_disagrees_with_the_sheet_is_info():
    from kompas_mcp.review import sheet_format_findings
    rep = {"sheets": [{"format": "A4"}]}
    fs = sheet_format_findings(rep, {"format": "A3"})
    assert [(f["code"], f["severity"]) for f in fs] == [("SHEET_FORMAT", "info")], fs
    assert sheet_format_findings(rep, {"format": "А4"}) == []
    assert sheet_format_findings(rep, {"format": ""}) == []
    assert sheet_format_findings(rep, {"format": "не формат"})


def test_a_hand_written_stamp_format_is_named():
    from kompas_mcp.review import sheet_format_findings
    fs = sheet_format_findings({"sheets": [{"format": "A3"}]}, {"format": "лист A3"})
    assert fs and fs[0]["code"] == "SHEET_FORMAT" and fs[0].get("stamp") == "лист A3", fs


# ---- ГОСТ Р 2.201/2.104: the assembly drawing's designation carries its code (pass 85)
def test_the_assembly_designation_must_carry_the_code():
    from kompas_mcp.review import assembly_doc_code_findings
    fs = assembly_doc_code_findings("АБВ.100", True)
    assert [(f["code"], f["severity"]) for f in fs] == [("ASSEMBLY_DOC_CODE", "warning")], fs
    assert assembly_doc_code_findings("АБВ.100 СБ", True) == []
    assert assembly_doc_code_findings("АБВ.100", False) == []          # a part drawing has no «СБ»
    assert assembly_doc_code_findings("", True) == []                  # an empty cell is STAMP_EMPTY's business

# ---- pass 89: the specification's rows without a position (the part-under-arrow check cannot pair those numbers)
def test_unnumbered_specification_rows_are_named_once():
    from kompas_mcp.review import position_spec_unnumbered_findings
    rows = [{"position": "1", "designation": "АБВ.001", "name": "Вал"},
            {"position": "", "designation": "", "name": "Болт М8x25"},
            {"position": "", "designation": "", "name": "Шайба 8"}]
    fs = position_spec_unnumbered_findings(["1", "13", "14"], rows)
    assert [(f["code"], f["severity"]) for f in fs] == [("POSITION_SPEC_UNNUMBERED", "warning")], fs
    assert fs[0]["rows"] == 2 and "Болт М8x25" in fs[0]["message"], fs
    assert position_spec_unnumbered_findings(["1"], [{"position": "1", "name": "Вал"}]) == []
    assert position_spec_unnumbered_findings([], rows) == []
