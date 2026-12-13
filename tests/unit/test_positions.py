from kompas_mcp.review import position_findings


def test_positions_vs_specification():
    assert position_findings(["1", "2", "3"], ["1", "2", "3"]) == []
    fs = {f["code"]: f for f in position_findings(["1", "3", "3", "7"], ["1", "2", "3"])}
    assert fs["POSITION_MISSING"]["positions"] == ["2"]
    assert fs["POSITION_EXTRA"]["positions"] == ["7"]
    assert fs["POSITION_DUPLICATE"]["positions"] == ["3"] and fs["POSITION_DUPLICATE"]["severity"] == "warning"
    assert position_findings(["4, 5"], ["4", "5"]) == []      # one leader carrying two positions
