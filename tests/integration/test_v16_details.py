"""Live: external cosmetic thread, rib, draft (research 04, gap 8; spike s31). Only our own temporary documents."""

import math
import os

import pytest

pytestmark = [pytest.mark.kompas,
              pytest.mark.skipif(os.environ.get("KOMPAS_INTEGRATION") != "1", reason="KOMPAS_INTEGRATION!=1")]


@pytest.fixture(scope="module")
def be():
    from kompas_mcp.backends.com import ComBackend
    return ComBackend(gen=95)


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


def _undo(be, h):
    be._resolve(h)[0].DocumentFrames(0).ExecuteKompasCommand(57643, False)


def _threads(be, h):
    from kompas_mcp.backends.com import cast
    d, _ = be._resolve(h)
    _, part = be._top_part(d)
    return cast(part, "ISymbols3DContainer").Threads.Count


def test_external_thread_on_a_shaft(be, doc):
    from kompas_mcp.errors import KompasMcpError
    sk = be.sketch_create(doc, "XY", [{"type": "circle", "xc": 0, "yc": 0, "r": 10}])
    be.part_extrude(doc, sk["created"][0], depth=50)
    cyl = be.select(doc, {"kind": "face", "surface_type": "cylinder", "expect_count": 1})["candidates"][0]["topo"]
    v0 = _vol(be, doc)
    with pytest.raises(KompasMcpError) as e:
        be.part_thread_rib_draft(doc, "thread", face=cyl, thread="M16")
    assert e.value.code.value == "VALIDATION" and _threads(be, doc) == 0
    r = be.part_thread_rib_draft(doc, "thread", face=cyl, thread="M20", length=30)
    t = r["threads"][0]
    assert t["designation_read_back"] == "M20" and t["external"] is True and t["length_mm"] == pytest.approx(30)
    assert _vol(be, doc) == pytest.approx(v0, rel=1e-12) and _threads(be, doc) == 1
    _undo(be, doc)
    assert _threads(be, doc) == 0


def test_rib_in_an_l_bracket(be, doc):
    sk = be.sketch_create(doc, "XY", [{"type": "polyline", "points": [[0, 0], [60, 0], [60, 8], [8, 8], [8, 60],
                                                                      [0, 60]]}])
    be.part_extrude(doc, sk["created"][0], depth=40)
    v0 = _vol(be, doc)
    pl = be.aux_plane(doc, "XY", offset=20)["created"][0]
    rs = be.sketch_create(doc, pl, [{"type": "line", "x1": 8, "y1": 40, "x2": 40, "y2": 8}])["created"][0]
    be.part_thread_rib_draft(doc, "rib", sketch=rs, thickness=6, name="Ребро")
    assert _vol(be, doc) == pytest.approx(v0 + 32 * 32 / 2 * 6, rel=1e-9)   # triangle legs 32 x 32, 6 mm thick
    _undo(be, doc)
    assert _vol(be, doc) == pytest.approx(v0, rel=1e-12)
    # the same through batch: sketch + rib = one Ctrl+Z
    be.batch(doc, [{"op": "sketch", "plane": pl, "entities": [{"type": "line", "x1": 8, "y1": 30, "x2": 30,
                                                                "y2": 8}]},
                   {"op": "rib", "sketch": "$0", "thickness": 4}])
    assert _vol(be, doc) == pytest.approx(v0 + 22 * 22 / 2 * 4, rel=1e-9)


def test_draft_inward_and_outward(be, doc):
    sk = be.sketch_create(doc, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 50, "h": 30}])
    be.part_extrude(doc, sk["created"][0], depth=20)
    base = be.select(doc, {"kind": "face", "surface_type": "plane", "extreme": "min_z", "expect_count": 1}
                     )["candidates"][0]["topo"]
    sides = [c["topo"] for c in be.select(doc, {"kind": "face", "surface_type": "plane"})["candidates"]
             if abs(c["normal"][2]) < 1e-6]
    assert len(sides) == 4
    t = 20 * math.tan(math.radians(3))
    be.part_thread_rib_draft(doc, "draft", faces=sides, base=base, angle=3)
    assert _vol(be, doc) == pytest.approx(20 * 1500 - 20 * t * 80 + 4 / 3 * 20 * t * t, rel=1e-6)
    _undo(be, doc)
    assert _vol(be, doc) == pytest.approx(30000, rel=1e-12)
    base = be.select(doc, {"kind": "face", "surface_type": "plane", "extreme": "min_z", "expect_count": 1}
                     )["candidates"][0]["topo"]
    sides = [c["topo"] for c in be.select(doc, {"kind": "face", "surface_type": "plane"})["candidates"]
             if abs(c["normal"][2]) < 1e-6]
    dr = be.part_thread_rib_draft(doc, "draft", faces=sides, base=base, angle=3, outward=True)["created"][0]
    assert _vol(be, doc) > 30000
    # plan 09 П.3 / gap А14 (s63): KOMPAS would copy the pattern without the draft — refused before anything is made
    v = _vol(be, doc)
    with pytest.raises(Exception, match="without its draft"):
        be.part_pattern(doc, "circular", [dr], axis="Z", count=3)
    assert _vol(be, doc) == pytest.approx(v, rel=1e-12)
