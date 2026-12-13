"""Live, re-pass of lessons 4-6 (protocol 36): four calls answered ok with a result that was not the one asked for.
Only our own temporary documents."""

import os

import pytest

pytestmark = [pytest.mark.kompas,
              pytest.mark.skipif(os.environ.get("KOMPAS_INTEGRATION") != "1", reason="KOMPAS_INTEGRATION!=1")]


@pytest.fixture(scope="module")
def be():
    from kompas_mcp.backends.com import ComBackend
    return ComBackend(gen=123)


@pytest.fixture
def part(be):
    h = be.doc_create("part")["document"]["doc"]
    yield h
    try:
        be._resolve(h)[0].Close(0)
    except Exception:  # noqa: BLE001
        pass


def _volume(be, h):
    d3, p = be._top_part(be._resolve(h)[0])
    return be._fresh_mass(d3, p)["volume_mm3"]


def test_negative_size_is_refused_not_mirrored(be, part):
    """A horizontal size of -20 moved the drawn rectangle to the other side of the point (x −250…−20 became
    20…250) while the variable read 20."""
    for dim in ({"type": "horizontal", "a": "r.0:start", "b": "r.2:start", "value": -20},
                {"type": "horizontal", "a": "r.0:start", "b": "r.2:start", "expr": "-20"}):
        with pytest.raises(Exception, match="cannot be negative"):
            be.sketch_create(part, "XY", [{"type": "rect", "id": "r", "x": -250, "y": 0, "w": 230, "h": 40}],
                             dimensions=[dim])


def test_feature_edit_keeps_the_draft_angle(be, part):
    """feature_edit(direction=both, depth2) on an extrusion with draft=10 set «Угол 1» to 0: the cone became a prism."""
    sk = be.sketch_create(part, "XY", [{"type": "rect", "x": -10, "y": -10, "w": 20, "h": 20}])["created"][0]
    ex = be.part_extrude(part, sk, depth=10, draft=10)["created"][0]
    cone = _volume(be, part)
    assert cone < 20 * 20 * 10 - 50                      # it is a cone
    be.feature_set(part, ex, {"depth": 12})
    v12 = _volume(be, part)
    assert v12 < 20 * 20 * 12 - 50                        # the depth changed, the draft stayed
    be.feature_set(part, ex, {"direction": "both", "depth2": 5})
    both = _volume(be, part)
    assert both > v12 and both < 20 * 20 * 17 - 50       # the second side added, the first still tapers


def test_mirror_of_a_through_cut_warns_and_geometric_does_not(be, part):
    """A mirror of an operation whose depth is evaluated (through all / to an object) re-evaluates it for every
    copy; the answer was ok and the cut was 2.3 times too big."""
    sk = be.sketch_create(part, "XY", [{"type": "rect", "x": -25, "y": -15, "w": 50, "h": 30}])["created"][0]
    be.part_extrude(part, sk, depth=10)
    hole = be.sketch_create(part, "XY", [{"type": "circle", "xc": 10, "yc": 5, "r": 3}])["created"][0]
    cut = be.part_extrude(part, hole, op="cut", through=True, direction="both")["created"][0]
    r = be.part_pattern(part, "mirror", [cut], plane="ZY")
    assert any("not blind" in w for w in r.get("warnings", []))
    # the hole is off the ZX plane (y = 5): a hole ON it mirrors onto itself and the mirror rightly says so (cca00d8)
    r2 = be.part_pattern(part, "mirror", [cut], plane="ZX", geometric=True)
    assert not r2.get("warnings")


def test_hide_all_auxiliary_hides_everything_and_says_so(be, part):
    sk = be.sketch_create(part, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 20, "h": 10}])["created"][0]
    be.part_extrude(part, sk, depth=5)
    r = be.doc_display(part, hide_all={"dimensions": True})
    assert r["display_after"]["hide_all"]["designations"] and any("designations" in w for w in r["warnings"])
    r = be.doc_display(part, hide_all={"dimensions": False})
    assert not r["display_after"]["hide_all"]["designations"]
    r = be.doc_display(part, hide_all={"auxiliary": True})
    assert all(r["display_after"]["hide_all"].values()) and any("also hid" in w for w in r["warnings"])
    r = be.doc_display(part, hide_all={"auxiliary": False})
    assert not any(r["display_after"]["hide_all"].values())
    with pytest.raises(Exception, match="read back"):                       # alone it does nothing: said so
        be.doc_display(part, hide_all={"designations": True})
