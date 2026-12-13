"""Phase 5 (v1) logic that runs without KOMPAS: parsing KOMPAS's specification xlsx export."""


def test_spec_xlsx_rows_sections_wrap_and_quantities(tmp_path):
    from kompas_mcp.specification import parse_spec_xlsx
    from kompas_mcp.xlsx_lite import read_xlsx, write_xlsx
    header = ["Формат", "Зона", "Позиция", "Обозначение", "Наименование", "Количество", "Примечание"]
    rows = [[], ["", "", "", "", "Детали"], [], ["", "", 1, "АБВГ.741124.001", "Пластина", 1],
            ["", "", 2, "АБВГ.758491.002", "Шайба", 204, "*"], [], ["", "", "", "", "Стандартные изделия"],
            ["", "", 3, "", "Болт М10-6gx40.58.016", 4], ["", "", "", "", "ГОСТ 7798-70"],
            ["", "", "", "", "Материалы"], ["", "", 4, "", "Лента", "1,5"]]
    f = write_xlsx(tmp_path / "s.xlsx", header, rows)
    got = parse_spec_xlsx(read_xlsx(f))
    assert got == [
        {"section": "Детали", "position": "1", "designation": "АБВГ.741124.001", "name": "Пластина", "quantity": 1},
        {"section": "Детали", "position": "2", "designation": "АБВГ.758491.002", "name": "Шайба", "quantity": 204,
         "note": "*"},
        {"section": "Стандартные изделия", "position": "3", "name": "Болт М10-6gx40.58.016 ГОСТ 7798-70",
         "quantity": 4},
        {"section": "Материалы", "position": "4", "name": "Лента", "quantity": 1.5}]


def test_spec_xlsx_unknown_layout_falls_back(tmp_path):
    from kompas_mcp.specification import parse_spec_xlsx
    from kompas_mcp.xlsx_lite import read_xlsx, write_xlsx
    f = write_xlsx(tmp_path / "s.xlsx", ["A", "B"], [[1, 2]])
    assert parse_spec_xlsx(read_xlsx(f)) is None
    assert parse_spec_xlsx([]) is None


def test_spec_xlsx_all_sheets_with_repeated_header(tmp_path):
    import shutil
    import zipfile

    from kompas_mcp.specification import parse_spec_xlsx
    from kompas_mcp.xlsx_lite import read_xlsx, write_xlsx
    header = ["Формат", "Зона", "Позиция", "Обозначение", "Наименование", "Количество", "Примечание"]
    a = write_xlsx(tmp_path / "a.xlsx", header, [["", "", "", "", "Детали"], ["", "", 1, "А.1", "Плита", 1]])
    b = write_xlsx(tmp_path / "b.xlsx", header, [["", "", 2, "А.2", "Штифт", 204]])
    two = tmp_path / "two.xlsx"
    shutil.copy(a, two)
    with zipfile.ZipFile(b) as zb, zipfile.ZipFile(two, "a") as z2:   # second sheet = b's first sheet
        z2.writestr("xl/worksheets/sheet2.xml", zb.read("xl/worksheets/sheet1.xml"))
    assert len(read_xlsx(two)) == 3                                    # default: first sheet only
    rows = parse_spec_xlsx(read_xlsx(two, all_sheets=True))
    assert [(r["position"], r["quantity"], r["section"]) for r in rows] == [("1", 1, "Детали"), ("2", 204, "Детали")]


def test_doc_and_api_resources_fake():
    import asyncio
    import base64
    import json

    from mcp.client import Client

    from kompas_mcp.policy import Policy
    from kompas_mcp.server import build_server
    from kompas_mcp.supervisor import Supervisor
    server = build_server(Policy(roots=("C:/fake",)), Supervisor(backend="fake"))

    async def main():
        async with Client(server) as c:
            tpl = [t.uri_template for t in (await c.list_resource_templates()).resource_templates]
            assert tpl == ["kompas://doc/{doc}/preview.png", "kompas://doc/{doc}/{section}", "kompas://api/{name}",
                           "kompas://api/{name}/{member}"]
            h = json.loads((await c.call_tool("doc_list", {})).content[0].text)["documents"][0]["doc"]
            r = json.loads((await c.read_resource(f"kompas://doc/{h}/mass")).contents[0].text)
            assert r["doc"] == h and "mass" in r, r
            png = (await c.read_resource(f"kompas://doc/{h}/preview.png")).contents[0]
            assert png.mime_type == "image/png" and base64.b64decode(png.blob).startswith(b"\x89PNG")
            bad = json.loads((await c.read_resource(f"kompas://doc/{h}/bogus")).contents[0].text)
            assert bad["error"]["code"] == "VALIDATION" and "stamp" in bad["error"]["details"]["allowed"]
            api = json.loads((await c.read_resource("kompas://api/IPrat7")).contents[0].text)
            # with KOMPAS installed: close matches; without (CI): a KOMPAS_ERROR, never an exception
            assert ("IPart7" in api.get("similar", [])) or api["error"]["code"] == "KOMPAS_ERROR", api
    asyncio.run(main())
