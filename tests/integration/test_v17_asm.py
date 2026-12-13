"""Live: symmetric mate (video review, task 4; spike s36) and the assembly review's free components / distance
mates. Only our own temporary documents."""

import os

import pytest

pytestmark = [pytest.mark.kompas,
              pytest.mark.skipif(os.environ.get("KOMPAS_INTEGRATION") != "1", reason="KOMPAS_INTEGRATION!=1")]


@pytest.fixture(scope="module")
def be():
    from kompas_mcp.backends.com import ComBackend
    return ComBackend(gen=107)


def test_symmetric_mate_centres_and_review_flags_free_parts(be, tmp_path):
    from kompas_mcp import review
    from kompas_mcp.errors import KompasMcpError
    hs = []
    try:
        files = []
        for nm, w, h_, t in (("plate", 100, 60, 10), ("block", 20, 20, 20)):
            h = be.doc_create("part")["document"]["doc"]
            sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": w, "h": h_}])
            be.part_extrude(h, sk["created"][0], depth=t)
            h = be.doc_save(h, str(tmp_path / f"{nm}.m3d"))["document"]["doc"]
            be._resolve(h)[0].Close(0)
            files.append(str(tmp_path / f"{nm}.m3d"))
        a = be.doc_create("assembly")["document"]["doc"]
        hs.append(a)
        plate = be.asm_add_component(a, files[0], fixed=True)["created"][0]
        block = be.asm_add_component(a, files[1])["created"][0]
        loose = be.asm_add_component(a, files[1])["created"][0]
        mid = be.aux_plane(a, "ZY", offset=50, reverse=True)["created"][0]          # x = +50

        def face(comp, normal):
            return be.select(a, {"kind": "face", "created_by": comp, "normal": normal, "expect_count": 1}
                             )["candidates"][0]["topo"]
        be.asm_mate(a, "coincident", face(block, [0, 0, -1]), face(plate, [0, 0, 1]))
        top = be._assembly(a)[2]
        n_mates = top.MateConstraints.Count
        # plan 09 П.2 / gap А7: an over-constrained mate used to stay in the assembly as an invalid record
        with pytest.raises(KompasMcpError, match="rejected") as rej:
            be.asm_mate(a, "angle", face(block, [0, 0, -1]), face(plate, [0, 0, 1]), value=30)
        assert rej.value.details["mate_left_in_assembly"] is False
        assert be._assembly(a)[2].MateConstraints.Count == n_mates
        with pytest.raises(KompasMcpError):
            be.asm_mate(a, "symmetric", face(block, [-1, 0, 0]), face(block, [1, 0, 0]))   # no plane
        r = be.asm_mate(a, "symmetric", face(block, [-1, 0, 0]), face(block, [1, 0, 0]), plane=mid)
        box = next(p["bbox_mm"] for p in r["placement"] if p["obj"] == block)
        assert box["min"][0] == pytest.approx(40) and box["max"][0] == pytest.approx(60)
        comps = be.asm_components(a)
        free = [c["obj"] for c in comps["components"] if c.get("free")]
        assert free == [loose]
        assert {m["kind"] for m in comps["mates"]} >= {"coincident", "symmetric"}
        light = be.asm_components(a, light=True)
        assert [c["obj"] for c in light["components"] if c.get("free")] == [loose]
        assert not set(light["components"][0]) & {"bbox_mm", "placement", "file", "marking"}   # light: no heavy reads
        f = next(x for x in review.findings({"components": light["components"], "mates": light["mates"]})
                 if x["code"] == "COMPONENTS_FREE")
        assert f["count"] == 1
    finally:
        for h in reversed(hs):
            try:
                be._resolve(h)[0].Close(0)
            except Exception:  # noqa: BLE001
                pass
