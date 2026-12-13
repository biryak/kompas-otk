"""Live: multi-body parts — new_body, boolean union/difference/intersect, cut off by a plane, move/copy a body
(research 04, gap 11; spike s34). Only our own temporary documents."""

import os

import pytest

pytestmark = [pytest.mark.kompas,
              pytest.mark.skipif(os.environ.get("KOMPAS_INTEGRATION") != "1", reason="KOMPAS_INTEGRATION!=1")]


@pytest.fixture(scope="module")
def be():
    from kompas_mcp.backends.com import ComBackend
    return ComBackend(gen=101)


@pytest.fixture
def two(be):
    """Two 40x40x10 bodies overlapping by 20x20x10: (0..40, 0..40) and (20..60, 20..60)."""
    h = be.doc_create("part")["document"]["doc"]
    s1 = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 40, "h": 40}])["created"][0]
    be.part_extrude(h, s1, depth=10)
    s2 = be.sketch_create(h, "XY", [{"type": "rect", "x": 20, "y": 20, "w": 40, "h": 40}])["created"][0]
    be.part_extrude(h, s2, depth=10, new_body=True)
    yield h
    try:
        be._resolve(h)[0].Close(0)
    except Exception:  # noqa: BLE001
        pass


def _vol(be, h):
    d, _ = be._resolve(h)
    d3, part = be._top_part(d)
    return be._fresh_mass(d3, part)["volume_mm3"]


def _bodies(be, h):
    return be.inspect_model(h, ["bodies"])["bodies"]


@pytest.mark.parametrize(("operation", "volume"), [("union", 28000), ("difference", 12000), ("intersect", 4000)])
def test_boolean(be, two, operation, volume):
    bs = _bodies(be, two)
    assert len(bs) == 2 and _vol(be, two) == pytest.approx(32000)
    r = be.part_body(two, "boolean", base=bs[0]["obj"], tools=[bs[1]["obj"]], operation=operation)
    assert _vol(be, two) == pytest.approx(volume) and len(r["bodies"]) == 1
    be._resolve(two)[0].DocumentFrames(0).ExecuteKompasCommand(57643, False)
    assert _vol(be, two) == pytest.approx(32000)


def test_move_and_copy_a_body(be, two):
    bs = _bodies(be, two)
    r = be.part_body(two, "move", bodies=[bs[1]["obj"]], offset=[100, 0, 0])
    moved = [b for b in r["bodies"] if b["bbox_mm"][0] > 100]
    assert len(moved) == 1 and moved[0]["bbox_mm"][:3] == [120.0, 20.0, 0.0]
    assert _vol(be, two) == pytest.approx(32000)
    bs = _bodies(be, two)
    r = be.part_body(two, "move", bodies=[bs[0]["obj"]], offset=[0, 0, 50], copy=True)
    assert len(r["bodies"]) == 3 and _vol(be, two) == pytest.approx(48000)


def test_cut_off_keeps_the_chosen_side(be):
    h = be.doc_create("part")["document"]["doc"]
    try:
        s1 = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 40, "h": 40}])["created"][0]
        be.part_extrude(h, s1, depth=10)
        pl = be.aux_plane(h, "ZY", offset=15, reverse=True)["created"][0]        # x = +15
        be.part_body(h, "cut_off", plane=pl, keep_point=[5, 20, 5])
        assert _vol(be, h) == pytest.approx(15 * 40 * 10)
        assert _bodies(be, h)[0]["bbox_mm"] == [0.0, 0.0, 0.0, 15.0, 40.0, 10.0]
        be._resolve(h)[0].DocumentFrames(0).ExecuteKompasCommand(57643, False)
        be.part_body(h, "cut_off", plane=pl, keep_point=[30, 20, 5])
        assert _vol(be, h) == pytest.approx(25 * 40 * 10)
    finally:
        be._resolve(h)[0].Close(0)
