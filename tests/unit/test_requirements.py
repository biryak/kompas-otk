"""ТЗ requirements kept in the model as req_* variables and AI assumptions (engineer lifecycle review, item 5)."""

from kompas_mcp.review import findings, requirement_findings


def _rep(**kw):
    vs = [{"name": k, "value": v[0], "note": v[1], "external": False} for k, v in kw.items()]
    return {"variables": vs, "mass": {"mass_kg": 6.4}, "bbox_mm": {"size": [210.0, 100.0, 150.0]}}


def test_requirements_against_mass_box_and_variables():
    rep = _rep(req_mass_max_kg=(6.0, "ТЗ п. 3.1"), req_bbox_x_max_mm=(200.0, "ТЗ п. 3.2"),
               req_bbox_z_max_mm=(160.0, ""), H=(100.0, "межосевая высота"), req_H=(100.0, "ТЗ"),
               L=(52.0, "ПРИНЯТО ИИ: длина хвостовика, подтвердить"), req_L_min=(55.0, "ТЗ п. 4"))
    fs = requirement_findings(rep)
    viol = {f["requirement"]: f for f in fs if f["code"] == "REQ_VIOLATED"}
    assert set(viol) == {"req_mass_max_kg", "req_bbox_x_max_mm", "req_L_min"}
    assert "ТЗ п. 3.1" in viol["req_mass_max_kg"]["message"]
    assert [f["variable"] for f in fs if f["code"] == "ASSUMPTION_UNCONFIRMED"] == ["L"]
    assert next(f for f in fs if f["code"] == "REQ_CHECKED")["count"] == 5


def test_centre_of_mass_requirement():
    """Plan 09 п. 2.7: req_cog_<axis>_<max|min>_mm against the centre of mass (inspect_model mass.center_mm)."""
    rep = _rep(req_cog_x_max_mm=(50.0, "ТЗ п. 5: ЦМ не дальше 50 мм от оси"), req_cog_y_min_mm=(-1.0, "ТЗ"))
    rep["mass"]["center_mm"] = [62.5, 0.0, 3.0]
    fs = requirement_findings(rep)
    viol = [f for f in fs if f["code"] == "REQ_VIOLATED"]
    assert [(f["requirement"], f["actual"]) for f in viol] == [("req_cog_x_max_mm", 62.5)]
    assert "centre of mass X" in viol[0]["message"] and "ТЗ п. 5" in viol[0]["message"]
    assert next(f for f in fs if f["code"] == "REQ_CHECKED")["count"] == 2
    assert not [f for f in requirement_findings(_rep(req_cog_x_max_mm=(50.0, ""))) if f["code"] == "REQ_UNCHECKED"]


def test_unknown_requirement_and_no_note_noise():
    rep = _rep(req_torque_nm=(50.0, "ТЗ п. 2"))
    codes = [f["code"] for f in findings(rep)]
    assert "REQ_UNCHECKED" in codes and "VARIABLES_WITHOUT_NOTE" not in codes
