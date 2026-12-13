import asyncio

from mcp.client import Client

from kompas_mcp.policy import Policy
from kompas_mcp.server import build_server
from kompas_mcp.supervisor import Supervisor

EXPECTED = ["kompas_status", "doc_list", "doc_open", "job_status", "inspect_model", "select", "selection_get",
            "view_capture", "material_pick", "variables_set", "sketch_create",
            "aux_plane", "part_extrude", "part_revolve", "part_sweep_loft",
            "part_thread_rib_draft", "part_sheet_metal", "part_body", "part_fillet_chamfer", "part_shell",
            "part_pattern",
            "part_hole", "batch", "feature_edit", "part_set_properties", "doc_create",
            "doc_save", "doc_close", "inspect_check", "drw_set_stamp", "drw_create_views",
            "drw_add_section", "drw_add_dimension", "drw_draw", "drw_add_base", "drw_add_geom_tolerance",
            "drw_add_positions",
            "drw_rebuild", "spec_create", "spec_edit", "project_check", "drw_view_edit", "drw_tech_requirements",
            "export",
            "asm_add_component",
            "asm_mate",
            "asm_edit",
            "asm_check_collisions",
            "asm_bom", "embodiment"]


def make(policy=None):
    return build_server(policy or Policy(roots=("C:\\fake",)), Supervisor(backend="fake"))


async def _tools(server):
    async with Client(server) as c:
        return (await c.list_tools()).tools


def test_tool_list_is_stable_and_annotated():
    tools = asyncio.run(_tools(make()))
    names = [t.name for t in tools]
    assert names == EXPECTED
    assert asyncio.run(_tools(make())) == tools  # deterministic across instances
    for t in tools:
        assert t.annotations.open_world_hint is False
        assert t.description and len(t.description) > 40
    editing = {"doc_open", "material_pick", "variables_set", "sketch_create", "aux_plane",
               "part_extrude", "part_revolve", "part_sweep_loft",
            "part_thread_rib_draft", "part_sheet_metal", "part_body", "part_fillet_chamfer", "part_shell",
               "part_pattern", "part_hole",
               "batch", "feature_edit", "part_set_properties", "doc_create", "doc_save",
               "doc_close", "inspect_check", "drw_set_stamp", "drw_create_views",
               "drw_add_section", "drw_add_dimension", "drw_draw", "drw_add_base", "drw_add_geom_tolerance",
               "drw_add_positions",
            "drw_rebuild", "spec_create", "spec_edit", "drw_view_edit", "drw_tech_requirements", "export",
            "asm_add_component",
            "asm_mate", "asm_edit",
               "asm_check_collisions",
               "asm_bom", "embodiment"}
    assert all(t.annotations.read_only_hint for t in tools if t.name not in editing)


def test_enterprise_hides_screenshots():
    p = Policy(roots=("C:\\fake",), enterprise=True, allow_screenshot=False, redact=True)
    names = [t.name for t in asyncio.run(_tools(make(p)))]
    assert "view_capture" not in names


def test_calls_errors_and_image():
    async def go():
        server = make()
        async with Client(server) as c:
            lst = await c.call_tool("doc_list", {})
            assert not lst.is_error
            doc = lst.structured_content["documents"][0]["doc"]
            r = await c.call_tool("inspect_model", {"doc": doc, "sections": ["tree"]})
            assert not r.is_error and r.structured_content["tree"]
            bad = await c.call_tool("inspect_model", {"doc": "doc:1:deadbeef"})
            assert bad.is_error and bad.structured_content["error"]["code"] == "STALE_REF"
            img = await c.call_tool("view_capture", {"doc": doc})
            assert any(getattr(x, "type", "") == "image" for x in img.content)
            denied = await c.call_tool("doc_open", {"path": "C:\\Windows\\win.ini"})
            assert denied.is_error and denied.structured_content["error"]["code"] == "PATH_DENIED"
            mats = await c.call_tool("select", {"kind": "material", "query": "zzz-no-such"})
            assert mats.structured_content["count"] == 0 and "material_pick" in mats.structured_content["note"]
            st = await c.call_tool("kompas_status", {})
            assert st.structured_content["policy"]["status"] == "unmanaged"
        await server.kompas_app.sup.close()
    asyncio.run(go())


def test_redaction_roundtrip():
    from kompas_mcp.redact import Redactor
    r = Redactor(True)
    out = r.redact({"properties": {"marking": "АБВГ.123456.001", "material": "Сталь 45"}})
    tok = out["properties"]["marking"]
    assert tok.startswith("⟨D:") and out["properties"]["material"] == "Сталь 45"
    assert r.unredact({"marking": tok}) == {"marking": "АБВГ.123456.001"}
