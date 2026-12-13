"""The INSTRUMENT-MAKING (electric) tool set: plan 10-И §10, owner decision Р20 of 13.12.

The set is opt-in (`KOMPAS_MCP_TOOLSETS=electric`), registered after the mechanics tools and measured against its own
budget: the mechanics `tools/list` must stay exactly the snapshot a client already knows.
"""

import asyncio
import json
from pathlib import Path

import test_perf_rules as perf
from mcp.client import Client

from kompas_mcp.policy import Policy
from kompas_mcp.server import build_server
from kompas_mcp.supervisor import Supervisor

SNAPSHOT = Path(__file__).resolve().parents[1] / "snapshots" / "tools.json"
ELECTRIC = {"ecad_read", "board_build", "ugo_find", "ecad_export_idf", "pe3_create", "vp_create", "te4_create",
            "harness_check", "harness_table", "harness_flat"}


def _surface(toolsets: tuple[str, ...], profile: str = "standard") -> list[dict]:
    server = build_server(Policy(roots=(r"C:\fake",), profile=profile, toolsets=toolsets),
                          Supervisor(backend="fake"))

    async def go():
        async with Client(server) as c:
            return [t.model_dump(mode="json", exclude_none=True) for t in (await c.list_tools()).tools]

    return asyncio.run(go())


def _sizes(tools: list[dict]) -> dict[str, int]:
    return {t["name"]: len(json.dumps({"name": t["name"], "description": t.get("description"),
                                       "inputSchema": t.get("input_schema")}, ensure_ascii=False,
                                      separators=(",", ":")).encode()) for t in tools}


def test_the_default_surface_has_no_electric_tools_and_is_the_snapshot():
    names = [t["name"] for t in _surface(("mechanics",))]
    assert not (ELECTRIC & set(names))
    snapshot = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    assert names == [t["name"] for t in snapshot["tools"]]


def test_electric_adds_its_tools_after_the_mechanics_ones():
    base = _surface(("mechanics",))
    both = _surface(("mechanics", "electric"))
    assert [t["name"] for t in both[:len(base)]] == [t["name"] for t in base]   # mechanics untouched, same order
    assert ELECTRIC <= {t["name"] for t in both}


def test_the_electric_surface_has_its_own_budget():
    both = _surface(("mechanics", "electric"))
    total = sum(_sizes(both).values())
    assert total <= perf.TOOLS_BUDGET_B + perf.ELECTRIC_TOOLS_BUDGET_B, total
    extra = total - sum(_sizes(_surface(("mechanics",))).values())
    assert 0 < extra <= perf.ELECTRIC_TOOLS_BUDGET_B, extra


def test_read_only_keeps_the_electric_set_off():
    names = {t["name"] for t in _surface(("mechanics", "electric"), profile="read-only")}
    assert not (ELECTRIC & names)


def test_the_policy_parses_the_toolset_setting(monkeypatch):
    from kompas_mcp.policy import load_policy
    monkeypatch.setenv("KOMPAS_MCP_TOOLSETS", "mechanics,electric")
    p = load_policy()
    assert p.toolsets == ("mechanics", "electric")
    assert p.summary()["toolsets"] == ["mechanics", "electric"]
    monkeypatch.setenv("KOMPAS_MCP_TOOLSETS", "electric,unknown")
    p = load_policy()
    assert p.toolsets == ("mechanics", "electric") and any("unknown" in n for n in p.notes)


TINY = """.HEADER
BOARD_FILE 3.0 "test" 2026/12/03.00:00:00 1
TINY MM
.END_HEADER
.BOARD_OUTLINE UNOWNED
1.6
0 0 0 0
0 50 0 0
0 50 30 0
0 0 30 0
0 0 0 0
.END_BOARD_OUTLINE
.DRILLED_HOLES
3.2 5 5 NPTH BOARD MTG UNOWNED
.END_DRILLED_HOLES
.PLACEMENT
SOD110 BAS216 VD1
10 12 0 90 TOP PLACED
.END_PLACEMENT
"""


def _electric_client(tmp_path):
    server = build_server(Policy(roots=(str(tmp_path),), toolsets=("mechanics", "electric")),
                          Supervisor(backend="fake"))
    return Client(server)


def test_ecad_read_parses_a_board_without_kompas(tmp_path):
    f = tmp_path / "t.emn"
    f.write_text(TINY, encoding="utf-8")

    async def go():
        async with _electric_client(tmp_path) as c:
            r = await c.call_tool("ecad_read", {"path": str(f)})
            return json.loads(r.content[0].text)

    out = asyncio.run(go())
    assert out["board"]["name"] == "TINY" and out["board"]["thickness_mm"] == 1.6
    assert out["board"]["components"] == [{"refdes": "VD1", "package": "SOD110", "part": "BAS216",
                                           "x_mm": 10.0, "y_mm": 12.0, "rotation_deg": 90.0, "side": "TOP"}]


def test_ugo_find_reads_the_local_electric_base(tmp_path):
    from kompas_mcp.ecad import ugo_ke
    if ugo_ke.find_db() is None:
        import pytest
        pytest.skip("КОМПАС-Электрик base is not on this machine")

    async def go():
        async with _electric_client(tmp_path) as c:
            r = await c.call_tool("ugo_find", {"query": "резистор"})
            return json.loads(r.content[0].text)

    out = asyncio.run(go())
    assert out["kind"] == "ugo" and out["candidates"], out
    assert "ugo" in out["candidates"][0]


def test_the_electric_tools_refuse_bad_arguments_before_kompas(tmp_path):
    async def go(name: str, args: dict):
        async with _electric_client(tmp_path) as c:
            return await c.call_tool(name, args)

    # a wrong extension is refused by the VALIDATION of the tool itself (a fake backend has no COM at all)
    for name, args in (("pe3_create", {"path": str(tmp_path / "x.spw")}),
                       ("ecad_export_idf", {"doc": "doc:1:aa", "out_path": str(tmp_path / "x.emn.bak")}),
                       ("harness_flat", {"path": str(tmp_path / "x.spw"), "assembly": "doc:1:aa"})):
        r = asyncio.run(go(name, args))
        assert r.is_error or "ERROR" in (r.content[0].text if r.content else ""), (name, r)
