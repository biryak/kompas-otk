"""Live: drawing completeness (video review, task 5; spike s37) — general roughness, roughness on a surface bound to
its edge, the drawing review reporting a missing general roughness. Only our own temporary documents."""

import os

import pytest

pytestmark = [pytest.mark.kompas,
              pytest.mark.skipif(os.environ.get("KOMPAS_INTEGRATION") != "1", reason="KOMPAS_INTEGRATION!=1")]


@pytest.fixture(scope="module")
def be():
    from kompas_mcp.backends.com import ComBackend
    return ComBackend(gen=109)


def test_roughness_general_and_on_a_surface(be, tmp_path):
    hs = []
    try:
        h = be.doc_create("part")["document"]["doc"]
        sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 100, "h": 60}])
        be.part_extrude(h, sk["created"][0], depth=10)
        model = str(tmp_path / "p.m3d")
        h = be.doc_save(h, model)["document"]["doc"]
        hs.append(h)
        dh = be.doc_create("drawing")["document"]["doc"]
        hs.append(dh)
        front = be.drw_create_views(dh, model, ["front"], scale=1.0, x=60, y=180)["views"][0]["number"]
        codes = {f["code"] for f in be.doc_review(dh)["findings"]}
        assert "NO_GENERAL_ROUGHNESS" in codes
        r = be.drw_tech_requirements(dh, general_roughness={"text": "Ra 6,3"})
        assert r["general_roughness"] == {"text": "Ra 6,3", "method": "removal", "add_sign": True}
        r = be.drw_add_dimension(dh, front, [{"kind": "roughness", "p1": [50, 60, 10], "text": "Ra 1,6"}])
        assert r["dimensions"][0]["associative"] is True and "warnings" not in r, r.get("warnings")
        rep = be.inspect_model(dh, ["review"])
        fv = {v["number"]: v for v in rep["views"]}[front]
        assert fv["roughness"] == ["Ra 1,6"] and rep["general_roughness"] == "Ra 6,3"
        assert "NO_GENERAL_ROUGHNESS" not in {f["code"] for f in rep["review"]["findings"]}
        be._resolve(dh)[0].DocumentFrames(0).ExecuteKompasCommand(57643, False)    # one Ctrl+Z: the sign goes
        fv = {v["number"]: v for v in be.inspect_model(dh, [])["views"]}[front]
        assert "roughness" not in fv
    finally:
        for x in reversed(hs):
            try:
                be._resolve(x)[0].Close(0)
            except Exception:  # noqa: BLE001
                pass
