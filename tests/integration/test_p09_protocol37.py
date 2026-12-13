"""Live, re-pass of lessons 7-10 (protocol 37): calls that answered ok with a result that was not the one asked for.
Only our own temporary documents."""
# ruff: noqa: F811  (the fixtures imported from p09_common are the tests' parameters)

import os

import pytest
from p09_common import _plate, be, opened  # noqa: F401  (fixtures)

pytestmark = [pytest.mark.kompas,
              pytest.mark.skipif(os.environ.get("KOMPAS_INTEGRATION") != "1", reason="KOMPAS_INTEGRATION!=1")]


def _fan(be, h, drawn_end, a, b, value):
    ents = [{"type": "line", "id": "ax1", "x1": 0, "y1": 0, "x2": 50, "y2": 0},
            {"type": "line", "id": "ax2", "x1": 0, "y1": 0, "x2": drawn_end[0], "y2": drawn_end[1]}]
    return be.sketch_create(h, "XY", ents, constraints=[{"type": "coincident", "a": "ax1:start", "b": "origin"},
                                                        {"type": "coincident", "a": "ax2:start", "b": "origin"}],
                            dimensions=[{"type": "angle", "a": a, "b": b, "value": value},
                                        {"type": "length", "of": "ax1", "value": 50},
                                        {"type": "length", "of": "ax2", "value": 50}])


def test_angle_is_counter_clockwise_from_a_to_b_and_a_reversed_one_is_refused(be, opened):
    """The fan drawn 60° BELOW the first ray with 60 asked from a to b was mirrored above it by the solver and the
    answer was ok and fully defined."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    with pytest.raises(Exception, match="counter-clockwise") as e:
        _fan(be, h, (25, -43.30127), "ax1", "ax2", 60)
    assert "swap a and b" in e.value.hint
    r = _fan(be, h, (25, -43.30127), "ax2", "ax1", 60)               # the way out: the other way round
    ents = be.variables_list(h, r["created"][0])["definition"]["sketch"]["entities"]
    assert abs(ents[1]["y2"] + 43.30127) < 1e-3                       # the drawn ray stayed where it was drawn


def test_alone_view_with_main_of_another_side_is_refused(be, opened, tmp_path):
    """views=[front], main=top, alone=true drew «Спереди» and said ok: `main` is the flat pattern's side there."""
    _, path = _plate(be, opened, tmp_path)
    dh = be.doc_create("drawing")["document"]["doc"]
    opened.append(dh)
    with pytest.raises(Exception, match="flat pattern only"):
        be.drw_create_views(dh, path, ["front"], scale=1.0, x=80, y=180, main="top", alone=True)
    r = be.drw_create_views(dh, path, ["top"], scale=1.0, x=80, y=180, alone=True)
    assert r["views"][0]["name"] == "Сверху"
    # protocol 60 (lesson 8, A50): x, y is the view's origin, as the description says — x=70 had given 100
    assert (r["views"][0]["x"], r["views"][0]["y"]) == (pytest.approx(80), pytest.approx(180)), r["views"]


def test_close_says_when_an_assembly_keeps_the_discarded_changes(be, opened, tmp_path):
    """doc_close(discard_changes) of a part an open assembly holds: ok, and the part stayed open with its changes."""
    h, path = _plate(be, opened, tmp_path)
    asm = be.doc_create("assembly")["document"]["doc"]
    opened.append(asm)
    be.asm_add_component(asm, path)
    be.variables_set(h, [{"name": "kk", "value": 3.0}])
    r = be.doc_close(h, discard_changes=True)
    assert r.get("changes_kept_in_memory") is True and any("NOT discarded" in w for w in r["warnings"]), r
    r = be.doc_close(asm, discard_changes=True)
    assert "changes_kept_in_memory" not in r
