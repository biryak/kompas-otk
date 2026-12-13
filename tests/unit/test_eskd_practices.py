"""ESKD practices plan 08, wave 1: Russian finding texts, coverage, `changed` in errors, placeholder designations."""

from __future__ import annotations

import re
from pathlib import Path

from kompas_mcp import review
from kompas_mcp.errors import Code, KompasMcpError
from kompas_mcp.findings_ru import COVERAGE_CODES, FIX, TEXTS, present

SRC = Path(__file__).resolve().parents[2] / "src" / "kompas_mcp"


def _emitted_codes() -> set[str]:
    """Every finding code the server can emit: add("sev", "CODE" …) and {"code": "CODE"} with a severity."""
    codes: set[str] = set()
    for p in SRC.rglob("*.py"):
        text = p.read_text(encoding="utf-8")
        codes |= set(re.findall(r'add\(\s*"(?:error|warning|info)",\s*"([A-Z_]+)"', text))
        codes |= set(re.findall(r'"severity": "(?:error|warning|info)", "code": "([A-Z_]+)"', text))
        codes |= set(re.findall(r'"code": "(VIEW_[A-Z_]+)"', text))
        codes |= set(re.findall(r'\("(VIEW_[A-Z_]+)", "', text))
        codes |= set(re.findall(r'"(ASSEMBLY_NOT_OPEN|ASSEMBLY_AMBIGUOUS)"', text))
    return codes


def test_every_finding_code_has_russian_text():
    codes = _emitted_codes()
    assert len(codes) > 50
    missing = sorted(c for c in codes if c not in TEXTS and c not in COVERAGE_CODES)
    assert missing == []
    jargon = r"view \d|\[\d\]|handle|receipt|\bjob\b|\brev\b|batch|associative|items?, e\.g\."
    for code, (ru, _gost) in TEXTS.items():
        assert ru and not re.search(jargon, ru), code
        latin = re.sub(r"«[^»]*»|ТЗ|req_\*|СБ|БЧ", "", ru)
        assert not re.search(r"[A-Za-z]{3,}", latin), (code, ru)


def test_present_moves_coverage_out_of_findings():
    raw = {"summary": {}, "findings": [
        {"severity": "error", "code": "DIM_TEXT_OVERRIDDEN", "message": "view 1: …", "view": 1},
        {"severity": "info", "code": "MODEL_NOT_OPEN", "message": "open x.m3d"},
        {"severity": "info", "code": "NOT_IN_MODEL", "message": "…"},
    ]}
    out = present(raw, "drawing")
    assert [f["code"] for f in out["findings"]] == ["DIM_TEXT_OVERRIDDEN"]
    f = out["findings"][0]
    assert f["ru"].startswith("Размерное число") and f["gost"] == "ГОСТ 2.307-2011"
    assert f["fix"]["ai"].startswith("удалить")
    assert set(FIX) <= set(TEXTS)
    assert out["standards"] == {"ГОСТ 2.307-2011": "Нанесение размеров и предельных отклонений"}
    assert out["summary"] == {"error": 1, "warning": 0, "info": 0}
    cov = out["coverage"]
    assert cov["not_checked"][0]["what"].endswith("откройте модель")
    assert any("выбор видов" in x["what"] for x in cov["not_checked"])     # the permanent line (plan 08, 1.4)
    assert "нормоконтроль" in cov["note"]


def test_present_counts_checked_requirements():
    fs = review.requirement_findings({"variables": [{"name": "req_mass_max_kg", "value": 2.0, "note": "ТЗ"}],
                                      "mass": {"mass_kg": 1.0}})
    out = present({"findings": fs}, "part")
    assert out["findings"] == []
    assert "требования ТЗ: 1" in out["coverage"]["checked"]


def test_placeholder_designation():
    assert review.is_placeholder_designation("АБВГ.711141.001")
    assert review.is_placeholder_designation(" АБВГ.301261.010 СБ")
    assert not review.is_placeholder_designation("ВЛДР.711141.001")
    rep = {"properties": {"marking": "АБВГ.711141.001", "name": "Плита", "material": "Сталь 45"},
           "mass": {"mass_setting_mode": 0, "volume_mm3": 1.0}}
    assert "DESIGNATION_PLACEHOLDER" in {f["code"] for f in review.findings(rep)}
    _, fs = review.set_findings([{"type": "part", "file": "a.m3d", "path": "a", "designation": "АБВГ.711141.001"}])
    assert "SET_DESIGNATION_PLACEHOLDER" in {f["code"] for f in fs}


def test_errors_say_whether_anything_changed():
    assert KompasMcpError(Code.VALIDATION, "x").to_dict()["changed"] == "no"
    assert KompasMcpError(Code.TIMEOUT_UNKNOWN_OUTCOME, "x").to_dict()["changed"] == "unknown"
    assert KompasMcpError(Code.ROLLBACK_INCOMPLETE, "x").to_dict()["changed"] == "yes"
    d = KompasMcpError(Code.MODAL_DIALOG, "x").to_dict()
    assert d["changed"] == "no" and "диалог" in d["user_action"]
    assert "user_action" not in KompasMcpError(Code.VALIDATION, "x").to_dict()
    e = KompasMcpError(Code.KOMPAS_ERROR, "x", changed="no")
    assert KompasMcpError.from_dict(e.to_dict()).to_dict()["changed"] == "no"
    for c in Code:
        assert KompasMcpError(c, "x").to_dict()["changed"] in ("no", "yes", "unknown")


def test_std_scales_are_gost_2302():
    from kompas_mcp.backends.com_layout import LayoutOps
    s = LayoutOps.STD_SCALES
    assert 0.5 in s and 2.5 in s and 1 / 3 not in s and 3 not in s


def test_metric_thread_designation():
    from kompas_mcp.backends.com_drawing import parse_metric_thread as p
    assert p("M10") == {"d": 10.0, "pitch": None, "rest": ""}
    assert p("M20x1,5") == {"d": 20.0, "pitch": "1,5", "rest": "×1,5"}
    assert p("М12×1.25LH") == {"d": 12.0, "pitch": "1,25", "rest": "×1,25LH"}
    assert p("10") is None and p("M10-6H") is None


def _drw(tt, dims=(), names=()):
    views = [{"number": 1, "name": n, "dimensions": list(dims) if i == 0 else []} for i, n in enumerate(names or
                                                                                                        ["Спереди 1"])]
    return {"technical_requirements": list(tt), "views": views}


def _codes(fs):
    return {f["code"] for f in fs}


def test_drawing_text_checks():
    cells = {"name": "Вал", "designation": "ВЛДР.711141.031", "material": "Сталь 45"}
    plain = {"kind": "linear", "value": 40}
    fs = review.drawing_text_findings(_drw(["1. Острые кромки притупить."], [plain]), cells, assembly=False)
    assert "GENERAL_TOLERANCE_MISSING" in _codes(fs)
    ok_tt = ["1. Неуказанные предельные отклонения размеров по ГОСТ 30893.1-m."]
    assert "GENERAL_TOLERANCE_MISSING" not in _codes(review.drawing_text_findings(_drw(ok_tt, [plain]), cells,
                                                                                     assembly=False))
    assert "GENERAL_TOLERANCE_MISSING" not in _codes(review.drawing_text_findings(_drw([], [plain]), cells,
                                                                                     assembly=True))
    star = {"kind": "linear", "value": 120, "suffix": "*", "upper_mm": 0}
    fs = review.drawing_text_findings(_drw(ok_tt, [star]), cells, assembly=False)
    assert next(f for f in fs if f["code"] == "REF_DIM_NO_TT")["severity"] == "warning"
    fs = review.drawing_text_findings(_drw(ok_tt + ["2. * Размеры для справок."], [star]), cells, assembly=False)
    assert "REF_DIM_NO_TT" not in _codes(fs)
    fs = review.drawing_text_findings(_drw(["1. А.", "3. Б.", "3. В."]), cells, assembly=False)
    assert next(f for f in fs if f["code"] == "TT_NUMBERING")["numbers"] == [1, 3, 3]
    fs = review.drawing_text_findings(_drw(["1. Твёрдость ___ HRC.", "2. Покрытие [указать]."]), cells,
                                      assembly=False)
    assert next(f for f in fs if f["code"] == "TT_PLACEHOLDER")["lines"][0].startswith("1.")


def test_view_letters_and_stamp():
    cells = {"name": "", "designation": "ВЛДР.711141.031", "material": ""}
    names = ["Спереди 1", "Разрез А-А", "Сечение А-А", "Сечение В-В", "Вид Й"]
    fs = review.drawing_text_findings(_drw([], names=names), cells, assembly=False)
    c = _codes(fs)
    assert {"VIEW_LETTER_DUPLICATE", "VIEW_LETTER_FORBIDDEN", "VIEW_LETTER_ORDER"} <= c
    assert sum(f["code"] == "STAMP_EMPTY" for f in fs) == 2               # name and material of a part drawing
    fs = review.drawing_text_findings(_drw([], names=names), cells, assembly=True)
    assert sum(f["code"] == "STAMP_EMPTY" for f in fs) == 1               # an assembly drawing has no material
    lyt = r"C:\Program Files\ASCON\KOMPAS-3D v25\Sys\Graphic.lyt"
    assert "STAMP_FORM_OUTDATED" in _codes(review.drawing_text_findings(_drw([]), {}, assembly=False,
                                                                         layout_library=lyt))
    assert not review.drawing_text_findings(_drw([]), {}, assembly=False, layout_library=lyt, original=True)
    assert not review.drawing_text_findings(_drw([]), {}, assembly=False, layout_library=lyt.replace(
        "Graphic.lyt", "GRAPHIC_2023.LYT"))


def test_a_range_in_the_requirements_is_not_a_blank():
    """Protocol 58 (lesson 4, A31): «Неуказанные литейные радиусы 2…3 мм.» was refused as a template blank — an
    ellipsis between numbers is a range; a trailing one, «...» before words and underscores stay blanks."""
    from kompas_mcp.review import TT_PLACEHOLDER as tt
    assert not any(tt.search(t) for t in ("Неуказанные литейные радиусы 2…3 мм.", "HRC 40...45",
                                          "Элементы VD1...VD13 установить", "R1…R3"))   # pass 66 F-B11
    assert all(tt.search(t) for t in ("Сталь …", "Материал ... по ГОСТ", "Покрытие ____"))


def test_a_masked_designation_in_the_requirements_is_not_a_blank():
    """R3 cause 5 (lessons 9, 32/11; protocol 57): «Маркировать Ч и клеймить К по АБВ.XX.XXX ТУ.» - the lesson's own
    designation with masked digits - was refused as a template blank; a bare «XXX» stays one."""
    from kompas_mcp.review import TT_PLACEHOLDER as tt
    ok = ("Маркировать Ч и клеймить К по АБВ.XX.XXX ТУ.", "Маркировать Ч и клеймить К по АБВ.ХХ.ХХХ ТУ.",
          "Маркировать по АБВ.XXXXXX ТУ.")
    assert not any(tt.search(t) for t in ok)
    assert all(tt.search(t) for t in ("Покрытие XXX", "Покрытие ХХХ.", "Сталь xxx мм", "TODO"))
