"""Plan 09 wave П2 without KOMPAS: the pure parts of the review changes (live cases: tests/integration/
test_p09_review_noise.py)."""

import os

from kompas_mcp import review, template_material
from kompas_mcp.findings_ru import TEXTS


def _rows():
    return [{"section": "Детали", "position": "1", "designation": "ОМТ-02.002", "name": "Опора"},
            {"section": "Детали", "position": "2", "designation": "ОМТ-02.003", "name": "Стержень с резьбой"},
            {"section": "Стандартные изделия", "position": "3", "name": "Гайка 2.М6-6H ГОСТ 3032-76"}]


def _at(name, des=""):
    return [{"designation": des, "name": name}, {"designation": "ОМТ-02.000", "name": "Держатель"}]


def test_leaders_pointing_at_their_parts_give_nothing():
    leaders = [{"text": "1", "points_at": _at("Опора", "ОМТ-02.002")},
               {"text": "2", "points_at": _at("Стержень с резьбой", "ОМТ-02.003")},
               {"text": "3", "points_at": _at("Гайка 2.М6-6H  ГОСТ 3032-76")}]          # spaces differ: same
    assert review.position_part_findings(leaders, _rows()) == []


def test_swapped_numbers_are_named_with_the_right_position():
    """Gap Ж4, lesson 07 step П7."""
    leaders = [{"text": "1", "points_at": _at("Стержень с резьбой", "ОМТ-02.003"), "view": 1},
               {"text": "2", "points_at": _at("Опора", "ОМТ-02.002"), "view": 1}]
    fs = review.position_part_findings(leaders, _rows())
    assert [(f["code"], f["position"], f["its_position"]) for f in fs] == [
        ("POSITION_WRONG_PART", "1", ["2"]), ("POSITION_WRONG_PART", "2", ["1"])]


def test_arrow_off_any_part_and_unknown_part_are_info():
    leaders = [{"text": "1", "points_at": None}, {"text": "2", "points_at": _at("Шайба", "ОМТ-02.009")},
               {"text": "3"}]                                   # model not open: not checked at all
    fs = review.position_part_findings(leaders, _rows())
    assert sorted((f["severity"], f["code"]) for f in fs) == [("info", "POSITION_ARROW_OFF_PART"),
                                                              ("info", "POSITION_TARGET_UNKNOWN")]


def test_broken_mate_excluded_items_and_default_material():
    rep = {"errors": [{"name": "Под углом (Гайка - Опора)", "valid": False, "error": 0, "mate": "angle",
                       "obj": "obj:1"}],
           "properties": {"marking": "АБВГ.1", "name": "Деталь 1", "material": "Сталь 10 ГОСТ 1050-2013",
                          "material_from_template": True},
           "components": [{"obj": "c1", "name": "Опора", "fixed": True},
                          {"obj": "c2", "name": "Гайка", "fixed": False, "excluded": True}],
           "mates": [{"name": "На расстоянии", "kind": "distance", "excluded": True}]}
    fs = review.findings(rep, handbook_materials=set())
    codes = [f["code"] for f in fs]
    assert "MATE_INVALID" in codes and "FEATURE_INVALID" not in codes
    assert "MATERIAL_DEFAULT" in codes and "MATERIAL_UNVERIFIED" not in codes
    ex = next(f for f in fs if f["code"] == "EXCLUDED_IN_ASSEMBLY")
    assert ex["components"] == ["Гайка"] and ex["mates"] == ["На расстоянии"]
    assert "COMPONENTS_FREE" not in codes                        # an excluded component is not «free»


def test_fit_on_one_part_of_a_concentric_mate_is_named():
    """Plan 09 п. 1.5 FIT_HALF_ONLY (s70): one side toleranced — named; both or neither — not."""
    def side(name, tol=(), plain=()):
        return {"component": name, "diameter": 30.0, "toleranced": list(tol), "plain": list(plain)}
    rep = {"components": [{"obj": "c1", "name": "Вал", "fixed": True}, {"obj": "c2", "name": "Втулка"}],
           "mates": [{"name": "Соосность:1", "kind": "concentric", "fit": [side("Вал", ["R1"]), side("Втулка")]},
                     {"name": "Соосность:2", "kind": "concentric",
                      "fit": [side("Вал", ["R1"]), side("Втулка", ["D"])]},
                     {"name": "Соосность:3", "kind": "concentric", "fit": [side("Вал", plain=["R1"]), side("Втулка")]},
                     {"name": "Соосность:4", "kind": "concentric",
                      "fit": [side("Втулка", plain=["D"]), side("Вал", ["R1"])]}]}
    fs = [f for f in review.findings(rep, handbook_materials=set()) if f["code"] == "FIT_HALF_ONLY"]
    assert [(f["mate"], f["components"]) for f in fs] == [("Соосность:1", ["Вал", "Втулка"]),
                                                         ("Соосность:4", ["Вал", "Втулка"])]
    assert "no variable sizes it" in fs[0]["message"] and "D there has none" in fs[1]["message"]
    assert "FIT_HALF_ONLY" in TEXTS
    rep["mates"].append({"name": "Соосность:5", "kind": "concentric", "fit_skipped": True})
    left = [f for f in review.findings(rep, handbook_materials=set()) if f["code"] == "FIT_NOT_ALL_CHECKED"]
    assert [(f["severity"], f["names"]) for f in left] == [("info", ["Соосность:5"])]
    assert "FIT_NOT_ALL_CHECKED" in TEXTS


def test_project_check_finds_the_drawing_by_its_model():
    """Gap Б4 (07 #13): the model got a new designation, its drawing kept the old one and was neither stale nor
    in the matrix."""
    files = [{"path": "C:/p/s.m3d", "file": "s.m3d", "type": "part", "designation": "ОМТ-02.003", "name": "Стержень",
              "mtime": 300.0},
             {"path": "C:/p/s.cdw", "file": "s.cdw", "type": "drawing", "designation": "ОМТ-02.001",
              "models": [os.path.normcase("C:/p/s.m3d")], "mtime": 200.0}]
    matrix, fs = review.set_findings(files)
    codes = {f["code"] for f in fs}
    assert {"SET_DRAWING_STALE", "SET_DRAWING_DESIGNATION"} <= codes, fs
    assert "SET_NO_DRAWING" not in codes
    assert matrix[0]["drawing"] == ["s.cdw"]


def test_template_material_is_remembered_per_user(tmp_path, monkeypatch):
    monkeypatch.setenv("KOMPAS_MCP_TEMPLATE_MATERIAL", str(tmp_path / "t.json"))
    assert template_material.get() is None
    assert not template_material.is_template("Сталь 10 ГОСТ 1050-2013", 7.856)
    template_material.remember("Сталь 10 ГОСТ 1050-2013", 7.856)
    assert template_material.is_template("Сталь 10 ГОСТ 1050-2013", 7.855999999)
    assert not template_material.is_template("Сталь 10  ГОСТ 1050-2013", 7.856)     # picked from the handbook
    assert not template_material.is_template("Сталь 10 ГОСТ 1050-2013", 7.82)


def test_every_new_code_has_russian_text():
    for code in ("MATE_INVALID", "EXCLUDED_IN_ASSEMBLY", "MATERIAL_DEFAULT", "DIMS_NEVER_BOUND", "DRAWING_STALE",
                 "STAMP_MASS_ZERO", "STAMP_MATERIAL_DEFAULT", "CHAMFER_DIM_EXCLUDED", "POSITION_WRONG_PART",
                 "POSITION_TARGET_UNKNOWN", "POSITION_ARROW_OFF_PART", "SET_DRAWING_DESIGNATION"):
        assert TEXTS.get(code, ("",))[0], code
