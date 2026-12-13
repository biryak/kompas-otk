"""Live: auxiliary planes at an angle / through three points, axes, points (research 04, gap 10; spike s32).
Only our own temporary documents."""

import os

import pytest

from kompas_mcp.errors import KompasMcpError

pytestmark = [pytest.mark.kompas,
              pytest.mark.skipif(os.environ.get("KOMPAS_INTEGRATION") != "1", reason="KOMPAS_INTEGRATION!=1")]


@pytest.fixture(scope="module")
def be():
    from kompas_mcp.backends.com import ComBackend
    return ComBackend(gen=97)


@pytest.fixture
def disc(be):
    """Disc Ø100 x 10 with a hole Ø6 at (40, 0)."""
    h = be.doc_create("part")["document"]["doc"]
    sk = be.sketch_create(h, "XY", [{"type": "circle", "xc": 0, "yc": 0, "r": 50}])
    be.part_extrude(h, sk["created"][0], depth=10)
    yield h
    try:
        be._resolve(h)[0].Close(0)
    except Exception:  # noqa: BLE001
        pass


def test_plane_at_angle_and_through_three_points(be, disc):
    r = be.aux_plane(disc, kind="angle", base="XY", line="X", angle=30, name="Пл30")
    m = be.measure(disc, r["created"][0], "XY")
    assert m["relation"] == "surfaces_intersect" and min(m["angle_deg"], 180 - m["angle_deg"]) == pytest.approx(30)
    r = be.aux_plane(disc, kind="three_points", points=[[60, 0, 0], [60, 10, 0], [60, 0, 10]])
    assert len(r["created"]) == 4                         # the plane + its three auxiliary points
    m = be.measure(disc, r["created"][0], "ZY")
    assert m["relation"] == "surfaces_parallel" and m["normal_distance_mm"] == pytest.approx(60)
    # П.15 / Г4: the answer says where the plane lies; 210° is refused (the same plane as 30°)
    assert r["plane"]["normal"] in ("+X", "-X") and r["plane"]["distance_from_origin_mm"] == pytest.approx(60), r
    with pytest.raises(KompasMcpError, match="angle=150 with reverse=true"):   # Т.6: the exact same plane, side up
        be.aux_plane(disc, kind="angle", base="XY", line="X", angle=210)
    assert be.aux_plane(disc, kind="angle", base="XY", line="X", angle=180)["created"]   # the base turned over
    sk = be.sketch_create(disc, be.aux_plane(disc, kind="angle", base="XY", line="X", angle=45)["created"][0],
                          [{"type": "circle", "xc": 0, "yc": 0, "r": 3}])
    assert sk["created"]


def test_axes_drive_a_pattern(be, disc):
    from kompas_mcp.errors import KompasMcpError
    cyl = be.select(disc, {"kind": "face", "surface_type": "cylinder", "expect_count": 1})["candidates"][0]["topo"]
    ax = be.aux_plane(disc, kind="axis", by="face", refs=[cyl], name="Ось диска")["created"][0]
    top = be.select(disc, {"kind": "face", "surface_type": "plane", "extreme": "max_z", "expect_count": 1}
                    )["candidates"][0]["topo"]
    hole = be.part_hole(disc, top, at=[40, 0], diameter=6, through=True)["created"][0]
    r = be.part_pattern(disc, "circular", [hole], axis=ax, count=5)
    assert r["receipt"]["volume_delta_mm3"] == pytest.approx(-4 * 3.141592653589793 * 9 * 10, rel=1e-6)
    a2 = be.aux_plane(disc, kind="axis", by="two_points", points=[[0, 0, 0], [0, 0, 50]])
    assert len(a2["created"]) == 3
    assert be.aux_plane(disc, kind="axis", by="two_planes", refs=["XY", "ZY"])["created"]
    assert be.aux_plane(disc, kind="point", at=[10, 20, 30])["created"]
    with pytest.raises(KompasMcpError) as e:
        be.aux_plane(disc, kind="axis", by="two_points", points=[[0, 0, 0]])
    assert e.value.code.value == "VALIDATION"


def test_batch_angle_plane_and_cut(be, disc):
    r = be.batch(disc, [{"op": "aux_plane", "kind": "angle", "base": "ZY", "line": "Y", "angle": 20},
                        {"op": "sketch", "plane": "$0", "entities": [{"type": "rect", "x": -5, "y": -2, "w": 10,
                                                                       "h": 4}]},
                        {"op": "extrude", "sketch": "$1", "direction": "both", "through": True,
                         "operation": "cut"}])
    assert r["receipt"]["volume_delta_mm3"] < 0
