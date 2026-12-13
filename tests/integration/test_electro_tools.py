"""Live through the INSTRUMENT-MAKING tool set (plan 10-И §10, Р20): the same calls a client makes, not the backend —
ecad_read on the ASCON board, board_build + pe3_create + ecad_export_idf on it, and ugo_find against the local
КОМПАС-Электрик base. Samples of the installation, nothing copied."""

import asyncio
import json
import os
from pathlib import Path

import pytest

pytestmark = [pytest.mark.kompas, pytest.mark.electro,
              pytest.mark.skipif(os.environ.get("KOMPAS_INTEGRATION") != "1", reason="KOMPAS_INTEGRATION!=1")]

RELE = Path(r"C:\Program Files\ASCON\KOMPAS-3D v25\Samples\ECAD_KOMPAS\3D\Rele_board")
need_rele = pytest.mark.skipif(not (RELE / "PL_RELE.brd").is_file(), reason="KOMPAS ECAD samples not installed")


class _DirectSup:
    """The server's supervisor without a worker process: this test's backend (own KOMPAS under -n)."""

    def __init__(self, be):
        self.be, self.gen = be, be.gen

    async def call(self, method, params=None, **_kw):
        return getattr(self.be, method)(**(params or {}))

    async def close(self):
        pass


@pytest.fixture(scope="module")
def be():
    from kompas_mcp.backends.com import ComBackend
    return ComBackend(gen=1010)


@pytest.fixture
def opened(be):
    hs: list[str] = []
    yield hs
    for h in reversed(hs):
        try:
            be._resolve(h)[0].Close(0)
        except Exception:  # noqa: BLE001
            pass


def _server(be, tmp_path):
    from kompas_mcp.policy import Policy
    from kompas_mcp.server import build_server
    roots = (str(tmp_path), str(RELE), str(RELE.parent))
    return build_server(Policy(roots=roots, toolsets=("mechanics", "electric")), _DirectSup(be))


def _call(server, name, args):
    async def go():
        from mcp.client import Client
        async with Client(server) as c:
            r = await c.call_tool(name, args)
            return json.loads(r.content[0].text) if r.content else {}
    return asyncio.run(go())


@need_rele
def test_ecad_read_through_the_tool(be, tmp_path):
    out = _call(_server(be, tmp_path), "ecad_read",
                {"path": str(RELE / "PL_RELE.brd"), "bom": str(RELE / "PL_RELE.bom")})
    assert out["board"]["placements"] > 0 and out["board"]["holes"] > 0, out["board"]
    assert out["bom"]["rows"] > 0 and out["bom"]["dialect"], out["bom"]
    assert "mismatches" in out["bom"]


@need_rele
def test_board_unit_pe3_and_the_idf_back_through_the_tools(be, opened, tmp_path):
    server = _server(be, tmp_path)
    saved = str(tmp_path / "board.a3d")
    built = _call(server, "board_build", {"path": str(RELE / "PL_RELE.brd"), "out_path": saved,
                                          "bom": str(RELE / "PL_RELE.bom"), "name": "Плата тест"})
    doc = built["document"]
    opened.append(doc)
    assert Path(saved).is_file()
    assert be.inspect_model(doc, ["bbox"])["bbox_mm"]["size"][0] > 0
    pe3 = _call(_server(be, tmp_path), "pe3_create",
                {"path": str(tmp_path / "pe3.cdw"), "assembly": doc})
    opened.append(pe3["doc"])
    assert pe3.get("elements", 0) > 0 and pe3.get("lines", 0) > 0, pe3
    table_rows = be._pe3_tables(be._resolve(pe3["doc"])[0])
    quantities = [r[2] for r in table_rows if r[2].strip().isdigit()]
    assert quantities, table_rows[:5]       # s252e: «Кол.» is written for the rows (our own tables, not the style)
    vp_path = tmp_path / "vp.cdw"
    vp = _call(_server(be, tmp_path), "vp_create", {"path": str(vp_path), "assembly": doc})
    opened.append(vp["doc"])
    assert vp_path.is_file() and vp.get("elements", 0) > 0 and vp.get("items"), vp
    out = tmp_path / "back.emn"
    res = _call(server, "ecad_export_idf", {"doc": doc, "out_path": str(out)})
    assert out.is_file() and out.stat().st_size > 0, res
    from kompas_mcp.ecad.idf import parse_board
    board = parse_board(out)
    assert board.placements and board.holes, {"placements": len(board.placements), "holes": len(board.holes)}


def test_ugo_find_through_the_tool(be, tmp_path):
    from kompas_mcp.ecad import ugo_ke
    if ugo_ke.find_db() is None:
        pytest.skip("КОМПАС-Электрик base is not on this machine")
    out = _call(_server(be, tmp_path), "ugo_find", {"query": "резистор"})
    assert out["candidates"] and out["kind"] == "ugo", out


def test_harness_tools_read_and_produce_the_tables(be, opened, tmp_path):
    """П8 through the tool layer: a connector with two connection points, twice in an assembly, one wire — harness_check
    reads the points and the wire, harness_table and harness_flat make their drawings."""
    from kompas_mcp.backends.com import cast
    h = be.doc_create("part")["document"]["doc"]
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 10, "h": 20}])["created"][0]
    be.part_extrude(h, sk, depth=5.0)
    be.aux_plane(h, kind="connection", at=[10, 20, 5], name="1")
    be.aux_plane(h, kind="connection", at=[0, 20, 5], name="2")
    conn = str(tmp_path / "conn.m3d")
    opened.append(be.doc_save(h, conn)["document"]["doc"])
    a = be.doc_create("assembly")["document"]["doc"]
    a = be.doc_save(a, str(tmp_path / "harness.a3d"))["document"]["doc"]
    opened.append(a)
    be.part_set_properties(a, marking="ТСТ.469135.002", name="Жгут тест")
    be.asm_add_component(a, conn, refdes="XS1")
    be.asm_add_component(a, conn, refdes="XS2", fixed=False)
    top = cast(be._resolve(a)[0], "IKompasDocument3D").TopPart
    p2 = cast(top.Parts.Item(1), "IPart7")
    cast(p2.Placement, "IPlacement3D").InitByMatrix3D([0.0, 1.0, 0, 0, -1.0, 0.0, 0, 0, 0, 0, 1.0, 0,
                                                       100.0, 0.0, 0.0, 1.0])
    p2.UpdatePlacement(True)
    p2.Update()
    w = be.doc_create("part")["document"]["doc"]
    w = be.doc_save(w, str(tmp_path / "wires.m3d"))["document"]["doc"]
    opened.append(w)
    be.asm_add_component(a, str(tmp_path / "wires.m3d"), fixed=False)
    be.part_sweep_loft(w, kind="wire", name="1", wire={"route": ["XS1:1", [40, 40, 5], "XS2:1"],
                                                       "diameter": 1.2, "assembly": a})
    be.doc_save(w)
    top.RebuildModel(True)
    server = _server(be, tmp_path)
    check = _call(server, "harness_check", {"assembly": a})
    assert check["harness"]["wires"] and check["harness"]["points"], check
    table = _call(server, "harness_table", {"path": str(tmp_path / "table.cdw"), "assembly": a})
    opened.append(table["doc"])
    assert table.get("wires") == 1, table
    flat = _call(server, "harness_flat", {"path": str(tmp_path / "flat.cdw"), "assembly": a})
    opened.append(flat["doc"])
    assert flat.get("branches"), flat


def test_te4_through_the_tool(be, opened, tmp_path):
    """П7/П2: таблица соединений (ТЭ4) made through the tool from a scheme's nets: two УГО insertions with pins and two
    wires between them."""
    fr = be.doc_create("fragment")["document"]["doc"]
    be.drw_draw(fr, 0, [{"type": "rect", "x": -5, "y": -8, "w": 10, "h": 16}])
    fp = str(tmp_path / "XS_2414.frw")
    fr = be.doc_save(fr, fp)["document"]["doc"]
    opened.append(fr)
    pins = {"1": [-5, 5], "2": [-5, -5]}
    s = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(s)
    be.drw_draw(s, 0, [
        {"type": "insert", "file": fp, "x": 100, "y": 200, "refdes": "XS1", "name": "Розетка", "pins": pins},
        {"type": "insert", "file": fp, "x": 200, "y": 200, "refdes": "XS2", "name": "Розетка", "pins": pins},
        {"type": "line", "x1": 95, "y1": 205, "x2": 195, "y2": 205},
        {"type": "line", "x1": 95, "y1": 195, "x2": 195, "y2": 195}])
    be.drw_set_stamp(s, {"designation": "ТСТ.469135.003", "doc_code": "Э4"})
    out = _call(_server(be, tmp_path), "te4_create", {"path": str(tmp_path / "te4.cdw"), "assembly": s,
                                                      "wire_data": "Провод МГШВ 0,35"})
    opened.append(out["doc"])
    assert out.get("sheets", 0) >= 1 and out.get("wires", 0) >= 1, out
