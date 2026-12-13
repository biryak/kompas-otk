"""Live tests against a running, licensed KOMPAS-3D. Run with KOMPAS_INTEGRATION=1.
They create NEW unsaved documents only and close them; user documents are never touched."""

import os
import sys
from pathlib import Path

import pytest

pytestmark = [pytest.mark.kompas,
              pytest.mark.skipif(os.environ.get("KOMPAS_INTEGRATION") != "1", reason="KOMPAS_INTEGRATION!=1")]

SPIKES = Path(__file__).resolve().parents[2] / "spikes"


@pytest.fixture(scope="module")
def be():
    from kompas_mcp.backends.com import ComBackend
    return ComBackend(gen=7)


@pytest.fixture
def plate(be):
    """100x60x10 plate with a through hole Ø20, built with the spike helpers, closed afterwards."""
    sys.path.insert(0, str(SPIKES))
    import _live as L  # noqa: E402
    doc = L.new_part(be.app())
    part = doc.TopPart
    L.extrude(part, L.sketch_rect(part, L.o3d_planeXOY, 0, 0, 100, 60, "Эск_плита"), 10.0, name="Плита")
    L.mass(part)  # poison the МЦХ cache on purpose (phase-0 finding)
    L.extrude(part, L.sketch_circle(part, L.o3d_planeXOY, 50, 30, 10, "Эск_отв"), 0, cut=True, through=True,
              direction=L.dtReverse, name="Отв_D20")
    handle = next(x["doc"] for x in be.doc_list()["documents"] if x["active"])
    yield handle, doc
    doc.Close(0)


def test_status(be):
    s = be.status()
    assert s["connected"] and s["kompas"]["version"].startswith("25.")
    assert s["hide_message"] == 0


def test_inspect_fresh_mass_and_no_side_effects(be, plate):
    handle, doc = plate
    changed_before = doc.Changed
    r = be.inspect_model(handle, ["tree", "mass", "bbox", "variables", "properties", "errors", "naming",
                                  "embodiment"])
    assert abs(r["mass"]["volume_mm3"] - 56858.4073) < 0.01  # cache refreshed despite earlier read
    assert r["bbox_mm"]["size"] == pytest.approx([100, 60, 10])
    names = [t["name"] for t in r["tree"]]
    assert "Плита" in names and "Отв_D20" in names
    assert all(t["obj"] and t["obj"].startswith("obj:7:") for t in r["tree"])
    assert r["errors"] == []
    assert doc.Changed == changed_before  # read-only inspection leaves no dirty flag


def test_select_faces_with_expect_count(be, plate):
    handle, _ = plate
    r = be.select(handle, {"kind": "face", "surface_type": "cylinder", "radius_mm": 10, "expect_count": 1})
    assert r["count"] == 1 and r["candidates"][0]["topo"].startswith("topo:7:")
    top = be.select(handle, {"kind": "face", "surface_type": "plane", "extreme": "max_z", "expect_count": 1})
    assert top["candidates"][0]["normal"] == pytest.approx([0, 0, 1])
    from kompas_mcp.errors import KompasMcpError
    with pytest.raises(KompasMcpError) as e:
        be.select(handle, {"kind": "face", "surface_type": "plane", "expect_count": 1})
    assert e.value.code.value == "SELECTION_MISMATCH" and len(e.value.details["candidates"]) == 6


def test_view_capture_png(be, plate):
    handle, _ = plate
    r = be.view_capture(handle, 600)
    assert r["width"] > 0 and r["png_base64"].startswith("iVBOR")


def test_stale_and_garbage_handles(be, plate):
    from kompas_mcp.errors import KompasMcpError
    with pytest.raises(KompasMcpError) as e:
        be.inspect_model("doc:6:0a1b2c3d", ["tree"])
    assert e.value.code.value == "STALE_REF"
    handle, _ = plate
    with pytest.raises(KompasMcpError) as e:
        be.select(handle, {"kind": "face", "created_by": "obj:7:" + handle.split(":")[2] + ":AAAA"})
    assert e.value.code.value == "VALIDATION"  # never reaches FindObjectById


def test_material_apply_verified_with_backup_and_inverse_restore(be, plate):
    import os
    handle, doc = plate
    before = be.inspect_model(handle, ["mass"])["mass"]
    r = be.material_apply(handle, "Сталь 45 ГОСТ 1050-2013", 7.81)
    rc = r["receipt"]
    assert rc["verification"] == "measured" and rc["after"]["material"] == "Сталь 45 ГОСТ 1050-2013"
    assert rc["after"]["mass_kg"] == pytest.approx(rc["after"]["volume_mm3"] * 7.81e-6, rel=1e-9)
    assert rc["backup_path"] and os.path.isfile(rc["backup_path"]) and os.path.getsize(rc["backup_path"]) > 0
    assert rc["undo_supported"] is False  # KOMPAS does not record material changes in Undo
    # inverse operation restores the previous material
    back = be.material_apply(handle, rc["before"]["material"], rc["before"]["density_g_cm3"])
    assert back["receipt"]["after"]["material"] == before["material"]
    assert back["receipt"]["backup_path"] == rc["backup_path"]  # one backup per document
    os.remove(rc["backup_path"])


def test_material_apply_refuses_read_only(be, tmp_path):
    import sys
    sys.path.insert(0, str(SPIKES))
    import _live as L  # noqa: E402

    from kompas_mcp.errors import KompasMcpError
    app = be.app()
    d = L.new_part(app)
    L.extrude(d.TopPart, L.sketch_rect(d.TopPart, L.o3d_planeXOY, 0, 0, 10, 10, "s"), 5.0)
    path = str(tmp_path / "ro.m3d")
    d.SaveAs(path)
    d.Close(0)
    opened = be.doc_open(path, read_only=True)["document"]
    try:
        with pytest.raises(KompasMcpError) as e:
            be.material_apply(opened["doc"], "Сталь 45 ГОСТ 1050-2013", 7.81)
        assert e.value.code.value == "VALIDATION"
    finally:
        for x in be._iter_docs():
            if x.PathName and x.PathName.lower() == path.lower():
                x.Close(0)
