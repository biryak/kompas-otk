"""Live phase-2 operations on a NEW part: a flange like golden model G1, built only through backend ops.

The tests build ONE flange in order (a module fixture): run the module whole — `-k` picking test_03 alone, or xdist
without --dist loadfile, fails it for want of what test_01 / test_02 made (perf f91e5fe)."""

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
    return ComBackend(gen=11)


@pytest.fixture(scope="module")
def flange(be):
    sys.path.insert(0, str(SPIKES))
    import _live as L  # noqa: E402
    doc = L.new_part(be.app())
    handle = next(x["doc"] for x in be.doc_list()["documents"] if x["active"])
    yield handle, doc
    doc.Close(0)


def vol(be, h):
    return be.inspect_model(h, ["mass"])["mass"]["volume_mm3"]


def ntree(be, h):
    return be.inspect_model(h, ["tree"])["tree_total"]


def test_01_disk(be, flange):
    h, _ = flange
    sk = be.sketch_create(h, "XY", [{"type": "circle", "xc": 0, "yc": 0, "r": 70}], name="Эск_диск")
    r = be.part_extrude(h, sk["created"][0], depth=18, name="Диск")
    assert r["receipt"]["metrics_after"]["volume_mm3"] == pytest.approx(PI * 70**2 * 18, rel=1e-6)
    assert r["receipt"]["new_features"] == ["Диск"]


def test_02_wrong_side_cut_is_rejected_and_rolled_back(be, flange):
    from kompas_mcp.errors import KompasMcpError
    h, _ = flange
    sk = be.sketch_create(h, "XY", [{"type": "circle", "xc": 0, "yc": 0, "r": 25}], name="Эск_центр")
    n0, v0 = ntree(be, h), vol(be, h)
    with pytest.raises(KompasMcpError) as e:
        be.part_extrude(h, sk["created"][0], op="cut", through=True, direction="normal", name="Центр_неверно")
    assert e.value.code.value in ("VERIFY_FAILED", "KOMPAS_ERROR")
    assert ntree(be, h) == n0 and vol(be, h) == pytest.approx(v0)   # restored exactly
    r = be.part_extrude(h, sk["created"][0], op="cut", through=True, direction="reverse", name="Отв_центр_D50")
    assert r["receipt"]["volume_delta_mm3"] == pytest.approx(-PI * 25**2 * 18, rel=1e-6)


def test_03_hole_and_circular_pattern(be, flange):
    h, _ = flange
    v0 = vol(be, h)
    sk = be.sketch_create(h, "XY", [{"type": "circle", "xc": 55, "yc": 0, "r": 5.5}], name="Эск_отв_крепёжное")
    hole = be.part_extrude(h, sk["created"][0], op="cut", through=True, direction="reverse", name="Отв_D11")
    pat = be.part_pattern(h, "circular", [hole["created"][0]], axis="Z", count=6, name="Отв_крепёжные_6xD11")
    assert vol(be, h) == pytest.approx(v0 - 6 * PI * 5.5**2 * 18, rel=1e-6)
    assert pat["receipt"]["new_features"] == ["Отв_крепёжные_6xD11"]


def test_04_chamfer_by_selector(be, flange):
    h, _ = flange
    edges = be.select(h, {"kind": "edge", "curve_type": "circle", "radius_mm": 70, "expect_count": 2})
    v0 = vol(be, h)
    r = be.part_fillet_chamfer(h, "chamfer", [c["topo"] for c in edges["candidates"]], size=1.0,
                               name="Фаска_наружн_1x45")
    assert r["receipt"]["volume_delta_mm3"] < 0 and vol(be, h) < v0


def test_05_variables_drive_depth(be, flange):
    h, _ = flange
    tree = be.inspect_model(h, ["tree"])["tree"]
    disk = next(t["obj"] for t in tree if t["name"] == "Диск")
    fv = be.variables_list(h, disk)["variables"]
    assert fv, "extrusion should expose internal variables"
    depth_var = next(v for v in fv if abs(v["value"] - 18) < 1e-9)
    be.variables_set(h, [{"name": "H", "value": 18, "note": "Толщина фланца"}])
    be.variables_set(h, [{"obj": disk, "name": depth_var["name"], "expr": "H"}])
    v18 = vol(be, h)
    be.variables_set(h, [{"name": "H", "value": 20}])
    assert vol(be, h) > v18
    bbox = be.inspect_model(h, ["bbox"])["bbox_mm"]["size"]
    assert bbox[2] == pytest.approx(20)


def test_06_batch_dry_run_and_one_undo(be, flange):
    h, doc = flange
    n0, v0 = ntree(be, h), vol(be, h)
    ops = [{"op": "sketch", "plane": "XY", "entities": [{"type": "circle", "xc": 0, "yc": 0, "r": 40}],
            "name": "Эск_ступица"},
           {"op": "extrude", "sketch": "$0", "depth": 30, "direction": "reverse", "name": "Ступица"}]
    dry = be.batch(h, ops, dry_run=True)
    assert dry["dry_run"] and ntree(be, h) == n0 and vol(be, h) == pytest.approx(v0)
    real = be.batch(h, ops)
    assert len(real["created"]) == 2 and vol(be, h) > v0
    doc.DocumentFrames(0).ExecuteKompasCommand(57643, False)   # ONE Ctrl+Z removes the whole batch
    assert ntree(be, h) == n0 and vol(be, h) == pytest.approx(v0)
