"""Plan 09 item 3.3: degrees of freedom left by mates (dof.py); the live bush on a shaft is in
tests/integration/test_p09_asm_checks.py, the tutorial «Держатель» (all closed) in spikes/s74."""

from kompas_mcp import dof, review
from kompas_mcp.findings_ru import TEXTS

X, Y, Z = (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)


def _line(a, p):
    return {"kind": "line", "a": a, "p": p}


def _plane(n, p):
    return {"kind": "plane", "n": n, "p": p}


def _kinds(m):
    return sorted((x["move"], tuple(x.get("direction") or x["axis"])) for x in m)


def test_shaft_in_a_bush_turns_and_a_plate_on_a_face_slides_and_turns():
    conc = dof.mate_rows("concentric", _line(X, (0, 0, 0)), _line(X, (5, 0, 0)))
    assert _kinds(dof.free_motions(conc)) == [("rotate", X), ("translate", X)]
    face = dof.mate_rows("coincident", _plane(X, (10, 0, 0)), _plane((-1.0, 0, 0), (10, 3, 4)))
    assert _kinds(dof.free_motions(conc + face)) == [("rotate", X)]
    plate = dof.mate_rows("coincident", _plane(Z, (0, 0, 20)), _plane((0, 0, -1.0), (3, 3, 20)))
    assert _kinds(dof.free_motions(plate)) == [("rotate", Z), ("translate", Y), ("translate", X)]
    assert len(dof.free_motions([])) == 6


def test_rotation_axis_point_and_closing_mates():
    off = _line(Y, (7, 0, 2))
    rows = dof.mate_rows("concentric", off, off) + dof.mate_rows("distance", _plane(Y, (0, 5, 0)),
                                                                 _plane((0, -1.0, 0), (1, 5, 1)))
    [m] = dof.free_motions(rows)
    assert m["move"] == "rotate" and m["through"] == [7, 0, 2]
    stop = dof.mate_rows("parallel", _plane(X, (7, 0, 0)), _plane(X, (0, 0, 0)))
    assert dof.free_motions(rows + stop) == []
    # an angle of 0° between planes keeps the normals together: as parallel
    assert dof.free_motions(rows + dof.mate_rows("angle", _plane(X, (7, 0, 0)), _plane(X, (0, 0, 0)))) == []
    assert dof.mate_rows("symmetric", _plane(X, (0, 0, 0)), _plane(X, (1, 0, 0))) is None
    assert dof.mate_rows("perpendicular", _plane(X, (0, 0, 0)), _plane(X, (1, 0, 0))) is None


def test_review_names_the_component_and_the_motion():
    rep = {"components": [{"obj": "a", "name": "Вал", "fixed": False,
                           "free_motions": [{"move": "rotate", "axis": [1, 0, 0], "through": [0, 0, 0]}]},
                          {"obj": "b", "name": "Корпус", "fixed": True}], "mates": []}
    fs = [f for f in review.findings(rep, handbook_materials=set()) if f["code"] == "COMPONENT_DOF_OPEN"]
    assert fs and "Вал — turns about X through (0, 0, 0)" in fs[0]["message"]
    assert TEXTS["COMPONENT_DOF_OPEN"][0]


def test_shared_sizes_of_the_skeleton_are_compared():
    comps = [{"name": "Каркас", "skeleton": True, "vars": {"H": 100.0, "B": 60.0}},
             {"name": "Корпус", "vars": {"H": 100.0, "L": 200.0}},
             {"name": "Крышка", "vars": {"H": 98.0, "L": 40.0, "D": 30.0}, "shared": ["D"]},
             {"name": "Втулка", "vars": {"D": 31.0}}]
    fs = review.var_mismatch_findings(comps)
    assert sorted(f["variable"] for f in fs) == ["D", "H"]                 # L differs too, but nobody shares it
    h = next(f for f in fs if f["variable"] == "H")
    assert h["values"] == {"Каркас": 100.0, "Корпус": 100.0, "Крышка": 98.0} and "from Каркас" in h["message"]
    two = [{"name": "Вал", "vars": {"L": 1.0}}, {"name": "Ось", "vars": {"L": 2.0}}]
    assert review.var_mismatch_findings(two) == []
    assert TEXTS["VAR_MISMATCH"][0]


def test_parts_left_unread_are_named():
    rep = {"components": [{"obj": "a", "name": "Корпус", "fixed": True, "vars_unread": True}], "mates": []}
    fs = [f for f in review.findings(rep, handbook_materials=set()) if f["code"] == "VARS_NOT_ALL_CHECKED"]
    assert fs and fs[0]["names"] == ["Корпус"] and TEXTS["VARS_NOT_ALL_CHECKED"][0]
