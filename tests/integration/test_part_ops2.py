"""Live phase-2: revolve (shaft, G2-like), shell (box, G4-like), offset plane, mirror/linear patterns."""

import math
import os
import sys
from pathlib import Path

import pytest

pytestmark = [pytest.mark.kompas,
              pytest.mark.skipif(os.environ.get("KOMPAS_INTEGRATION") != "1", reason="KOMPAS_INTEGRATION!=1")]
SPIKES = Path(__file__).resolve().parents[2] / "spikes"
PI = math.pi


@pytest.fixture(scope="module")
def be():
    from kompas_mcp.backends.com import ComBackend
    return ComBackend(gen=21)


def new_doc(be):
    sys.path.insert(0, str(SPIKES))
    import _live as L  # noqa: E402
    doc = L.new_part(be.app())
    return next(x["doc"] for x in be.doc_list()["documents"] if x["active"]), doc


def vol(be, h):
    return be.inspect_model(h, ["mass"])["mass"]["volume_mm3"]


def test_shaft_by_revolve_with_groove(be):
    """Stepped shaft Ø30x40 / Ø40x60 on axis X (sketch on XY = front view, shaft horizontal)."""
    h, doc = new_doc(be)
    try:
        # ONE closed half-profile above the axis: Ø30 x 40, then Ø40 x 60
        prof = [[0, 0], [100, 0], [100, 20], [40, 20], [40, 15], [0, 15]]
        r = be.batch(h, [
            {"op": "sketch", "plane": "XY", "name": "Эск_профиль_вала",
             "entities": [{"type": "polyline", "points": prof}]},
            {"op": "revolve", "sketch": "$0", "axis": "X", "angle": 360, "name": "Вал"},
        ])
        expect = PI * 15**2 * 40 + PI * 20**2 * 60
        assert r["receipt"]["metrics_after"]["volume_mm3"] == pytest.approx(expect, rel=1e-6)
        bbox = be.inspect_model(h, ["bbox"])["bbox_mm"]["size"]
        assert bbox == pytest.approx([100, 40, 40], abs=1e-6)  # axis along X
        # groove 2 mm deep, 3 mm wide at x=50..53 on the Ø40 step: revolve-cut
        sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 50, "y": 18, "w": 3, "h": 2}], name="Эск_проточка")
        cut = be.part_revolve(h, sk["created"][0], axis="X", op="cut", name="Проточка")
        assert cut["receipt"]["volume_delta_mm3"] == pytest.approx(-PI * (20**2 - 18**2) * 3, rel=1e-6)
    finally:
        doc.Close(0)


def test_box_with_shell_offset_plane_and_patterns(be):
    """Box 120x80x60 open at the top, 3 mm walls (G4-like); boss on an offset plane; mirror + linear copy."""
    h, doc = new_doc(be)
    try:
        sk = be.sketch_create(h, "XY", [{"type": "rect", "x": -60, "y": -40, "w": 120, "h": 80}], name="Эск_короб")
        be.part_extrude(h, sk["created"][0], depth=60, name="Короб")
        top = be.select(h, {"kind": "face", "surface_type": "plane", "extreme": "max_z", "expect_count": 1})
        sh = be.part_shell(h, [top["candidates"][0]["topo"]], thickness=3, name="Оболочка_3")
        inner = 114 * 74 * 57
        assert sh["receipt"]["metrics_after"]["volume_mm3"] == pytest.approx(120 * 80 * 60 - inner, rel=1e-6)

        pl = be.aux_plane(h, base="XY", offset=60, name="Пл_верх")
        boss_sk = be.sketch_create(h, pl["created"][0], [{"type": "circle", "xc": 40, "yc": 25, "r": 5}],
                                   name="Эск_бобышка")
        boss = be.part_extrude(h, boss_sk["created"][0], depth=10, name="Бобышка")
        v1 = vol(be, h)
        be.part_pattern(h, "mirror", [boss["created"][0]], plane="ZY", name="Бобышка_зеркально")
        v2 = vol(be, h)
        assert v2 - v1 == pytest.approx(PI * 25 * 10, rel=1e-6)
        be.part_pattern(h, "linear", [boss["created"][0]], axis="Y", count=2, step=-50, name="Бобышки_ряд")
        assert vol(be, h) - v2 == pytest.approx(PI * 25 * 10, rel=1e-6)
    finally:
        doc.Close(0)


def test_holes_with_threads(be):
    """Plate 80x50x12 (G4/G5-like): blind M8 at (20,15) from the x=0/y=0 faces, through M20x1.5 with a tap drill
    Ø18.5; position checked via the centre of mass shift; the whole call is one Ctrl+Z."""
    h, doc = new_doc(be)
    undo = lambda: doc.DocumentFrames(0).ExecuteKompasCommand(57643, False)  # noqa: E731
    face = lambda ext: be.select(h, {"kind": "face", "surface_type": "plane", "extreme": ext,  # noqa: E731
                                     "expect_count": 1})["candidates"][0]["topo"]
    try:
        sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 80, "h": 50}], name="Эск")
        be.part_extrude(h, sk["created"][0], depth=12, name="Плита")
        m0 = be.inspect_model(h, ["mass"])["mass"]
        r = be.part_hole(h, face("max_z"), ref1=face("min_x"), dist1=20, ref2=face("min_y"), dist2=15,
                         depth=10, thread="M8",
                         thread_length=8, name="Отв_М8")
        th = r["threads"][0]
        assert (th["designation"], th["p"], th["designation_read_back"]) == ("M8", 1.25, "M8")
        assert len(r["created"]) == 2                                   # hole + thread
        assert r["receipt"]["new_features"] == ["Отв_М8", "Резьба M8"]
        rr = (8 - 1.0825317547305482 * 1.25) / 2       # ISO D1 of M8 (thread.db rounds it to 6.647; protocol 53)
        dv = -PI * rr**2 * (10 + rr / math.tan(math.radians(59)) / 3)   # cylinder + 118° drill point
        assert r["receipt"]["volume_delta_mm3"] == pytest.approx(dv, rel=1e-6)
        m1 = be.inspect_model(h, ["mass"])["mass"]
        centre = [(m0["volume_mm3"] * m0["center_mm"][k] - m1["volume_mm3"] * m1["center_mm"][k]) / -dv
                  for k in range(2)]
        assert centre == pytest.approx([20, 15], abs=1e-3)

        r2 = be.part_hole(h, face("max_z"), ref1=face("max_x"), dist1=20, ref2=face("max_y"), dist2=15,
                          diameter=18.5, through=True,
                          thread="M20x1.5", name="Отв_М20")
        assert r2["threads"][0]["designation"] == "M20x1.5"
        assert r2["receipt"]["volume_delta_mm3"] == pytest.approx(-PI * 18.5**2 / 4 * 12, rel=1e-6)
        undo()                                                          # ONE Ctrl+Z removes hole + thread
        names = [t["name"] for t in be.inspect_model(h, ["tree"])["tree"]]
        assert "Отв_М20" not in names and "Резьба M20x1.5" not in names and names[-1] == "Резьба M8"
    finally:
        doc.Close(0)


def test_edit_delete_properties_and_undo_barrier(be):
    """Exclude/delete/properties are one Ctrl+Z each; rename is not undoable but must NOT let the user's
    Ctrl+Z destroy the previous operation (undo barrier)."""
    h, doc = new_doc(be)
    undo = lambda: doc.DocumentFrames(0).ExecuteKompasCommand(57643, False)  # noqa: E731
    try:
        sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 50, "h": 40}], name="Эск")
        be.part_extrude(h, sk["created"][0], depth=10, name="Плита")
        sk2 = be.sketch_create(h, "XY", [{"type": "circle", "xc": 25, "yc": 20, "r": 5}], name="Эск_отв")
        hole = be.part_extrude(h, sk2["created"][0], op="cut", through=True, direction="reverse",
                               name="Отв")["created"][0]
        names = lambda: [t["name"] for t in be.inspect_model(h, ["tree"])["tree"]]  # noqa: E731

        r = be.feature_edit(h, hole, rename="Отв_D10")
        assert "Отв_D10" in names() and "undo_note" in r["receipt"]
        undo()                                            # consumes the barrier only
        assert names()[-1] == "Отв_D10"                   # previous operation (the hole) is still there

        be.feature_edit(h, hole, exclude=True)
        assert vol(be, h) == pytest.approx(50 * 40 * 10)
        # protocol 52 (lesson 1, V-35): an excluded operation came out in errors as «not built»
        assert be.inspect_model(h, ["errors"])["errors"] == []
        undo()
        assert vol(be, h) == pytest.approx(50 * 40 * 10 - PI * 25 * 10)

        p = be.part_set_properties(h, marking="АБВГ.711141.001", name="Плита опорная")
        assert p["after"] == {"marking": "АБВГ.711141.001", "name": "Плита опорная"}
        undo()
        props = be.inspect_model(h, ["properties"])["properties"]
        assert props["marking"] == "" and props["name"] != "Плита опорная"

        be.feature_delete(h, hole)
        assert "Отв_D10" not in names()
        undo()
        assert "Отв_D10" in names()
    finally:
        doc.Close(0)
