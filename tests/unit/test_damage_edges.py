"""protocol 53 (lesson 1, V75): an edit (the width 80 -> 100) left a rounding with 2 of its 3 edges — ok, errors []. A
rounding that loses edges is damage now (com_stage._damage over the edge counts _health reads)."""
from kompas_mcp.backends.com_stage import StageOps


def health(edges, invalid=()):
    return {"invalid": set(invalid), "working": set(), "floored": set(), "edges": edges}


def test_a_rounding_that_loses_an_edge_is_named():
    out = StageOps._damage(health({"R2": 3, "R5": 8}), health({"R2": 2, "R5": 8}))
    assert out == ["R2 (rounds 2 of its 3 edges now)"]


def test_more_edges_or_a_deleted_rounding_say_nothing():
    assert StageOps._damage(health({"R2": 3}), health({"R2": 4})) == []
    assert StageOps._damage(health({"R2": 3}), health({}), present={"other"}) == []
