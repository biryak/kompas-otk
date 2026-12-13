from kompas_mcp.review import set_findings


def test_set_matrix_and_findings():
    files = [
        {"path": "C:/p/a.a3d", "file": "a.a3d", "type": "assembly", "designation": "АБВГ.301.010", "name": "Узел",
         "mtime": 200.0},
        {"path": "C:/p/b.m3d", "file": "b.m3d", "type": "part", "designation": "АБВГ.741.001", "name": "Плита",
         "mtime": 300.0},
        {"path": "C:/p/c.m3d", "file": "c.m3d", "type": "part", "designation": "АБВГ.741.001", "name": "Копия",
         "mtime": 100.0},
        {"path": "C:/p/b.cdw", "file": "b.cdw", "type": "drawing", "designation": "АБВГ.741.001", "litera": "О",
         "people": {"developer": True, "checker": False}, "models": ["c:/p/b.m3d"], "mtime": 250.0},
        {"path": "C:/p/a.spw", "file": "a.spw", "type": "specification", "designation": "АБВГ.301.010",
         "litera": "О1", "people": {"developer": True, "checker": True},
         "rows": [{"section": "Детали", "designation": "АБВГ.741.001", "name": "Плита"},
                  {"section": "Детали", "designation": "АБВГ.741.009", "name": "Шайба"}], "mtime": 400.0},
    ]
    matrix, fs = set_findings(files)
    codes = {f["code"] for f in fs}
    assert {"SET_DUPLICATE_DESIGNATION", "SET_NO_ASSEMBLY_DRAWING", "SET_ROW_WITHOUT_MODEL", "SET_LITERA_MIXED",
            "SET_PEOPLE_EMPTY"} <= codes
    assert "SET_NO_SPECIFICATION" not in codes
    row = next(r for r in matrix if r["designation"] == "АБВГ.301.010")
    assert row["specification"] == ["a.spw"] and row["drawing"] == []
    plate = next(r for r in matrix if r["designation"] == "АБВГ.741.001")
    assert plate["drawing"] == ["b.cdw"] and plate["in_specification_of"] == "a.spw"
