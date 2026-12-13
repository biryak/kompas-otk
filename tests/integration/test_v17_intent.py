"""Live: design intent by default (video review, task 2) — parametric sketches with automatic driving dimensions,
review findings for under-defined sketches and holes made as sketch cuts. Only our own temporary documents."""

import math
import os

import pytest

pytestmark = [pytest.mark.kompas,
              pytest.mark.skipif(os.environ.get("KOMPAS_INTEGRATION") != "1", reason="KOMPAS_INTEGRATION!=1")]


@pytest.fixture(scope="module")
def be():
    from kompas_mcp.backends.com import ComBackend
    return ComBackend(gen=105)


@pytest.fixture
def doc(be):
    h = be.doc_create("part")["document"]["doc"]
    yield h
    try:
        be._resolve(h)[0].Close(0)
    except Exception:  # noqa: BLE001
        pass


def _vol(be, h):
    d, _ = be._resolve(h)
    d3, part = be._top_part(d)
    return be._fresh_mass(d3, part)["volume_mm3"]


def test_rect_and_circle_come_out_fully_defined(be, doc):
    r = be.sketch_create(doc, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 100, "h": 60},
                                     {"type": "circle", "xc": 30, "yc": 30, "r": 5}],
                         parametric=True, auto_dimensions=True)
    info = r["sketch"]
    assert info["constraints_state"] == "fully_defined", info
    assert sorted(info["auto_dimension_vars"]) == ["D1", "L1", "L2"]
    sk = r["created"][0]
    be.part_extrude(doc, sk, depth=10)
    be.feature_set(doc, sk, {"L1": 120})
    assert _vol(be, doc) == pytest.approx(120 * 60 * 10 - math.pi * 25 * 10, rel=1e-9)


def test_auto_dimension_names_are_free_in_the_whole_part(be, doc):
    """Plan 09 П.7: a second sketch with a circle used to get D1 again — KOMPAS popped up «Недопустимое имя
    переменной» and the dimension stayed non-driving while the call answered ok."""
    from kompas_mcp.errors import KompasMcpError
    a = be.sketch_create(doc, "XY", [{"type": "circle", "xc": 0, "yc": 0, "r": 20}],
                         parametric=True, auto_dimensions=True)
    be.part_extrude(doc, a["created"][0], depth=10)
    b = be.sketch_create(doc, "ZX", [{"type": "circle", "xc": 0, "yc": 0, "r": 5}],
                         parametric=True, auto_dimensions=True)
    assert a["sketch"]["auto_dimension_vars"] == ["D1"]
    assert b["sketch"]["auto_dimension_vars"] == ["D2"], b
    assert b["sketch"]["constraints_state"] == "fully_defined" and not b["sketch"].get("notes"), b
    with pytest.raises(KompasMcpError, match="already used in this part"):
        be.sketch_create(doc, "ZY", [{"type": "circle", "xc": 0, "yc": 0, "r": 3}],
                         dimensions=[{"type": "diameter", "of": "e0", "var": "D1"}], parametric=True)


def test_review_flags_under_defined_sketches_and_holes_as_cuts(be, doc):
    from kompas_mcp import review
    plate = be.sketch_create(doc, "XY", [{"type": "polyline", "points": [[0, 0], [80, 0], [60, 40], [0, 40]]}])
    be.part_extrude(doc, plate["created"][0], depth=10)
    top = be.select(doc, {"kind": "face", "surface_type": "plane", "extreme": "max_z", "expect_count": 1}
                    )["candidates"][0]["topo"]
    c = be.sketch_create(doc, top, [{"type": "circle", "xc": 20, "yc": 20, "r": 4}])
    be.part_extrude(doc, c["created"][0], op="cut", through=True)
    rep = be.inspect_model(doc, review.REVIEW_NEEDS)
    cut = [s for s in rep["sketches"] if s.get("cut_circles_only")]
    assert len(cut) == 1 and cut[0]["circles"] == 1
    codes = {f["code"]: f for f in review.findings(rep)}
    assert "HOLES_AS_SKETCH_CUTS" in codes and "SKETCHES_UNDER_DEFINED" in codes


def test_batch_sketch_is_parametric_by_default(be, doc):
    r = be.batch(doc, [{"op": "sketch", "plane": "XY", "entities": [{"type": "rect", "x": 0, "y": 0, "w": 40,
                                                                      "h": 20}]},
                       {"op": "extrude", "sketch": "$0", "depth": 5}])
    d, ref = be._resolve(doc)
    d3, part = be._top_part(d)
    states = be._sketch_states(part)
    assert [s["constraints_state"] for s in states] == ["fully_defined"]
    assert r["receipt"]["volume_delta_mm3"] == pytest.approx(4000)
