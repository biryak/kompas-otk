"""Live: sketch parametrics (research 04, gap 6; spikes s29-s29c) — constraints, driving dimensions, reading a sketch,
changing a driving value (one Ctrl+Z), tying it to a part variable, adding to an existing sketch.
Only our own temporary documents."""

import math
import os

import pytest

pytestmark = [pytest.mark.kompas,
              pytest.mark.skipif(os.environ.get("KOMPAS_INTEGRATION") != "1", reason="KOMPAS_INTEGRATION!=1")]


@pytest.fixture(scope="module")
def be():
    from kompas_mcp.backends.com import ComBackend
    return ComBackend(gen=81)


def _close(be, h):
    try:
        be._resolve(h)[0].Close(0)
    except Exception:  # noqa: BLE001
        pass


def _vol(be, h):
    d, _ = be._resolve(h)
    d3, part = be._top_part(d)
    return be._fresh_mass(d3, part)["volume_mm3"]


def _undo(be, h):
    be._resolve(h)[0].DocumentFrames(0).ExecuteKompasCommand(57643, False)


@pytest.fixture
def plate(be, tmp_path):
    """Parametric plate W x H x 10 with a hole D: W=100, H=60, D=10."""
    h = be.doc_create("part")["document"]["doc"]
    r = be.sketch_create(h, "XY", [{"type": "rect", "id": "p", "x": 0, "y": 0, "w": 100, "h": 60},
                                   {"type": "circle", "id": "c", "xc": 30, "yc": 30, "r": 5}],
                         name="Эск", constraints=[{"type": "fix", "a": "p.0:start"},
                                                  {"type": "fix", "a": "c:center"}],
                         dimensions=[{"type": "length", "of": "p.0", "var": "W"},
                                     {"type": "vertical", "a": "p.1:start", "b": "p.1:end", "var": "H"},
                                     {"type": "diameter", "of": "c", "var": "D"}])
    assert r["sketch"]["dimension_vars"] == ["W", "H", "D"]
    sk = r["created"][0]
    be.part_extrude(h, sk, depth=10, name="Плита")
    h = be.doc_save(h, str(tmp_path / "pplate.m3d"))["document"]["doc"]
    yield h, sk
    _close(be, h)


def test_sketch_definition_reads_geometry_and_driving_dimensions(be, plate):
    from kompas_mcp.backends.com import cast
    h, sk = plate
    assert _vol(be, h) == pytest.approx(60000 - math.pi * 25 * 10, rel=1e-9)
    d = be.variables_list(h, obj=sk)["definition"]
    assert d["kind"] == "sketch"
    assert d["params"] == pytest.approx({"W": 100.0, "H": 60.0, "D": 10.0})
    assert sorted(d["editable"]) == ["D", "H", "W"]
    sketch = d["sketch"]
    assert sorted(e["type"] for e in sketch["entities"]) == ["circle", "line", "line", "line", "line"]
    assert all(x["driving"] for x in sketch["dimensions"]) and len(sketch["dimensions"]) == 3
    assert sketch["constraints_state"] in ("fully_defined", "under_defined")
    assert not cast(be._resolve(h)[0], "IKompasDocument").Changed, "reading a sketch must not change the model"


def test_change_driving_dimensions_one_undo(be, plate):
    h, sk = plate
    v0 = _vol(be, h)
    r = be.feature_set(h, sk, {"W": 120, "D": 20})
    assert r["after"]["W"] == pytest.approx(120) and r["after"]["D"] == pytest.approx(20)
    assert _vol(be, h) == pytest.approx(120 * 60 * 10 - math.pi * 100 * 10, rel=1e-9)
    _undo(be, h)
    assert _vol(be, h) == pytest.approx(v0, rel=1e-9)
    assert be.variables_list(h, obj=sk)["definition"]["params"]["W"] == pytest.approx(100)


def test_sketch_dimension_follows_a_part_variable(be, plate):
    h, sk = plate
    be.variables_set(h, [{"name": "LH", "value": 40}])
    be.feature_set(h, sk, {"H": "LH"})
    assert _vol(be, h) == pytest.approx(100 * 40 * 10 - math.pi * 25 * 10, rel=1e-9)
    r = be.variables_set(h, [{"name": "LH", "value": 50}])
    assert r.get("sketches_resolved", 0) >= 1
    assert _vol(be, h) == pytest.approx(100 * 50 * 10 - math.pi * 25 * 10, rel=1e-9)
    dims = be.variables_list(h, obj=sk)["definition"]["sketch"]["dimensions"]
    assert any(x.get("var") == "H" and x.get("expr") == "LH" for x in dims)


def test_add_to_existing_sketch(be, plate):
    h, sk = plate
    v0 = _vol(be, h)
    r = be.sketch_create(h, into=sk, entities=[{"type": "circle", "id": "c2", "xc": 70, "yc": 30, "r": 4}],
                         dimensions=[{"type": "diameter", "of": "c2"}])
    assert r["sketch"]["dimension_vars"] == ["D1"]
    assert _vol(be, h) == pytest.approx(v0 - math.pi * 16 * 10, rel=1e-9)
    be.feature_set(h, sk, {"D1": 10})
    assert _vol(be, h) == pytest.approx(v0 - math.pi * 25 * 10, rel=1e-9)


def test_bad_references_are_rejected_before_drawing(be, plate):
    from kompas_mcp.errors import KompasMcpError
    h, sk = plate
    v0 = _vol(be, h)
    with pytest.raises(KompasMcpError) as e:
        be.sketch_create(h, into=sk, entities=[{"type": "circle", "id": "q", "xc": 70, "yc": 30, "r": 4}],
                         constraints=[{"type": "concentric", "a": "q", "b": "nope"}])
    assert e.value.code.value == "VALIDATION"
    with pytest.raises(KompasMcpError) as e:
        be.feature_set(h, sk, {"Z": 5})
    assert e.value.code.value == "VALIDATION"
    assert _vol(be, h) == pytest.approx(v0, rel=1e-12)
    ents = be.variables_list(h, obj=sk)["definition"]["sketch"]["entities"]
    assert sum(e["type"] == "circle" for e in ents) == 1


def test_line_arc_constraints_build_a_valid_profile(be):
    h = be.doc_create("part")["document"]["doc"]
    try:
        r = be.sketch_create(h, "XY", [
            {"type": "line", "id": "a", "x1": 0, "y1": 0, "x2": 40, "y2": 0},
            {"type": "arc", "id": "r", "xc": 40, "yc": 10, "r": 10, "a1": -90, "a2": 90, "ccw": True},
            {"type": "line", "id": "b", "x1": 40, "y1": 20, "x2": 0, "y2": 20},
            {"type": "line", "id": "c", "x1": 0, "y1": 20, "x2": 0, "y2": 0}],
            constraints=[{"type": "coincident", "a": "a:end", "b": "r:start"},
                         {"type": "coincident", "a": "r:end", "b": "b:start"},
                         {"type": "coincident", "a": "b:end", "b": "c:start"},
                         {"type": "coincident", "a": "c:end", "b": "a:start"},
                         {"type": "tangent", "a": "a", "b": "r"}],
            dimensions=[{"type": "radius", "of": "r", "var": "R"}])
        be.part_extrude(h, r["created"][0], depth=5)
        assert _vol(be, h) == pytest.approx((40 * 20 + math.pi * 100 / 2) * 5, rel=1e-6)
        be.feature_set(h, r["created"][0], {"R": 12})
        assert _vol(be, h) == pytest.approx((40 * 24 + math.pi * 144 / 2) * 5, rel=1e-6)
    finally:
        _close(be, h)

def test_a_closed_but_unmerged_contour_says_how_to_fix_it(be):
    """Verification 87 (lesson 33): KOMPAS error 19 for a contour whose ends meet within a thousandth but were never
    merged into points - a 'tangent' constraint does not merge them. The refusal must say so."""
    h = be.doc_create("part")["document"]["doc"]
    try:
        g = 0.0005                                                   # a gap below the eye and above the merge
        sk = be.sketch_create(h, "XY", [{"type": "line", "x1": 0, "y1": 0, "x2": 40, "y2": 0},
                                        {"type": "line", "x1": 40, "y1": 0, "x2": 40 + g, "y2": 20},
                                        {"type": "line", "x1": 40 + g, "y1": 20, "x2": 0, "y2": 20},
                                        {"type": "line", "x1": 0, "y1": 20, "x2": 0, "y2": -g}])["created"][0]
        with pytest.raises(Exception, match="coincident|merged"):
            be.part_extrude(h, sk, depth=5)
    finally:
        _close(be, h)
