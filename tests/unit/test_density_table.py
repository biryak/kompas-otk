"""KOMPAS's density table (Sys/GRAPHIC.DNS) as a source of materials, and the materials of opened models
(owner decision Р7, 30.11). A short sample file in tmp_path; the real table is never read or copied here."""

import asyncio
import json

import pytest
from mcp.client import Client

from kompas_mcp import density_table
from kompas_mcp.materials_seen import SeenMaterials
from kompas_mcp.policy import Policy
from kompas_mcp.server import build_server
from kompas_mcp.supervisor import Supervisor

APP: list = []                                  # the server's App of the current run()


def run(fn):
    async def go():
        server = build_server(Policy(roots=(r"C:ake",)), Supervisor(backend="fake"))
        APP[:] = [server.kompas_app]
        try:
            async with Client(server) as c:
                return await fn(c)
        finally:
            await server.kompas_app.sup.close()
    return asyncio.run(go())

SAMPLE = """{ Металлы

  { Стали
    Сталь 10 ГОСТ 1050-2013                = 7.856|0
    Сталь 45 ГОСТ 1050-2013                = 7.81|0
  }

  { Чугуны
    СЧ18 ГОСТ 1412-85                      = 7.20|0
 �}

  БрАЖМц10-3-1,5 ГОСТ 18175-78            = 7,60|0
  Паронит ПОН ГОСТ 481-80                  = 2|1
}
"""


def _write(tmp_path, text=SAMPLE, enc="utf-16"):
    p = tmp_path / "GRAPHIC.DNS"
    p.write_bytes(text.encode(enc, errors="replace"))
    return p


def test_rows_groups_and_numbers_are_read():
    items, skipped = density_table.parse(SAMPLE)
    by = {m["kompas_name"]: m for m in items}
    assert skipped == 0 and len(items) == 5
    assert by["СЧ18 ГОСТ 1412-85"]["density_g_cm3"] == 7.2 and by["СЧ18 ГОСТ 1412-85"]["group"] == "Металлы / Чугуны"
    assert by["БрАЖМц10-3-1,5 ГОСТ 18175-78"]["density_g_cm3"] == 7.6          # a comma in the name and in the number
    assert by["Паронит ПОН ГОСТ 481-80"]["density_g_cm3"] == 2.0 and by["Паронит ПОН ГОСТ 481-80"]["group"] == "Металлы"
    assert all(m["source"] == "density_table" and m["material_id"].startswith("gd-") for m in items)


def test_damaged_rows_are_skipped_and_counted():
    text = "{ g\n  Сталь = abc|0\n  Нулевая = 0|0\n  Огромная = 99999|0\n  мусор без числа\n  Хорошая = 1.5|0\n}\n"
    items, skipped = density_table.parse(text)
    assert [m["kompas_name"] for m in items] == ["Хорошая"] and skipped == 4


def test_duplicates_one_row_twice_is_dropped_two_densities_are_both_kept():
    items, _ = density_table.parse("Сталь А = 7.8|0\nСталь А = 7.8|0\nСталь А = 7.9|0\n")
    assert [m["density_g_cm3"] for m in items] == [7.8, 7.9]
    assert items[0]["material_id"] != items[1]["material_id"]
    again, _ = density_table.parse("Сталь А = 7.8|0\nСталь А = 7.9|0\n")
    assert [m["material_id"] for m in again] == [m["material_id"] for m in items]       # stable ids


def test_double_space_name_is_kept_as_written_and_found_with_one_space():
    items, _ = density_table.parse("Сталь 10  ГОСТ 1050-2013 = 7.82|0\nСталь 10 ГОСТ 1050-2013 = 7.856|0\n")
    assert [m["kompas_name"] for m in items] == ["Сталь 10  ГОСТ 1050-2013", "Сталь 10 ГОСТ 1050-2013"]
    tab = density_table.Table(items)
    assert len(tab.search("сталь 10 гост")) == 2 and len(tab.search("СТАЛЬ   10  ГОСТ")) == 2   # case, spaces
    assert density_table.norm("Ёлка  Ё") == "елка е"


@pytest.mark.parametrize("enc", ["utf-16", "utf-16-le", "utf-8-sig", "cp1251"])
def test_encodings(tmp_path, enc):
    tab = density_table.load(_write(tmp_path, enc=enc))
    assert not tab.reason and "СЧ18 ГОСТ 1412-85" in tab.names


def test_missing_empty_and_garbage_files_give_an_empty_table_and_a_reason(tmp_path):
    assert density_table.load(tmp_path / "nope").reason.endswith("not found")
    empty = tmp_path / "e.dns"
    empty.write_bytes(b"")
    assert density_table.load(empty).items == [] and "no material rows" in density_table.load(empty).reason
    junk = tmp_path / "j.dns"
    junk.write_bytes(b"\xff\xfe\x00")                       # BOM and half a character
    tab = density_table.load(junk)
    assert tab.items == [] and tab.reason
    junk.write_bytes(bytes(range(256)) * 4)
    assert density_table.load(junk).items == []


def test_the_file_is_read_again_when_it_changes(tmp_path):
    p = _write(tmp_path, "A = 1.5|0\n")
    assert density_table.load(p).names == {"A"}
    p.write_bytes("A = 1.5|0\nB = 2.5|0\n".encode("utf-16"))
    assert density_table.load(p).names == {"A", "B"}


def test_env_override_names_the_file(tmp_path, monkeypatch):
    p = _write(tmp_path)
    monkeypatch.setenv("KOMPAS_MCP_DENSITY_TABLE", str(p))
    assert density_table.table_path() == p and "СЧ18 ГОСТ 1412-85" in SeenMaterials(tmp_path / "s.json").table().names


def test_seen_search_lists_table_rows_after_the_seen_ones_without_repeating_them(tmp_path):
    s = SeenMaterials(tmp_path / "s.json", table=_write(tmp_path))
    assert len(s.search("")) == 5 and [m["kompas_name"] for m in s.search("сч18")] == ["СЧ18 ГОСТ 1412-85"]
    kh = s.add("Сталь 45 ГОСТ 1050-2013", 7.81)                     # the same name and density as a table row
    names = [(m["kompas_name"], m["source"]) for m in s.search("сталь 45")]
    assert names == [("Сталь 45 ГОСТ 1050-2013", "kompas_handbook")] and kh
    assert len(s.search("")) == 5 and not s.search("", include_table=False)[1:]
    assert not (tmp_path / "s.json").read_text(encoding="utf-8").count("gd-")     # table rows are never stored


def test_get_resolves_a_table_id_and_verified_names_leave_out_model_values(tmp_path):
    s = SeenMaterials(tmp_path / "s.json", table=_write(tmp_path))
    mid = next(m["material_id"] for m in s.search("сч18"))
    assert s.get(mid)["density_g_cm3"] == 7.2 and s.get("gd-00000000") is None
    s.add("Сталь 10  ГОСТ 1050-2013", 7.82, source="model")
    v = s.verified_names()
    assert "СЧ18 ГОСТ 1412-85" in v and "Сталь 10  ГОСТ 1050-2013" not in v          # typed by hand proves nothing
    assert s.knows("Сталь 10  ГОСТ 1050-2013", 7.82) and s.knows("Сталь 45 ГОСТ 1050-2013", 7.81)
    assert s.knows("Сталь 45 ГОСТ 1050-2013", 7.0) is None


def test_select_and_part_set_properties_take_a_table_material(tmp_path, monkeypatch):
    monkeypatch.setenv("KOMPAS_MCP_DENSITY_TABLE", str(_write(tmp_path)))

    async def fn(c):
        doc = (await c.call_tool("doc_list", {})).structured_content["documents"][0]["doc"]
        sel = (await c.call_tool("select", {"kind": "material", "query": "сч 18"})).structured_content
        assert sel["count"] == 0                                                   # «сч 18» is not «сч18»
        sel = (await c.call_tool("select", {"kind": "material", "query": "СЧ18"})).structured_content
        cand = sel["candidates"][0]
        assert sel["count"] == 1 and cand["source"] == "density_table" and "source_ru" not in cand
        assert "density_table" not in sel                                         # the table was read: no reason
        r = await c.call_tool("part_set_properties", {"doc": doc, "material_id": cand["material_id"]})
        assert not r.is_error, r.structured_content
        mat = r.structured_content["material"]
        assert mat["receipt"]["after"]["material"] == "СЧ18 ГОСТ 1412-85" and mat["receipt"]["after"][
            "density_g_cm3"] == 7.2
        assert "таблица плотностей КОМПАС" in mat["source"]
        assert mat["receipt"]["before"]["material"] == ""                          # receipt.before: the way back
    run(fn)


def test_select_without_a_table_says_why_and_still_lists_the_seen_ones():
    async def fn(c):
        sel = (await c.call_tool("select", {"kind": "material"})).structured_content
        assert sel["count"] == 0 and "not found" in sel["density_table"]
    run(fn)


def test_select_cuts_a_long_list(tmp_path, monkeypatch):
    rows = "\n".join(f"Материал {i} = 1.{i % 9 + 1}|0" for i in range(100))
    monkeypatch.setenv("KOMPAS_MCP_DENSITY_TABLE", str(_write(tmp_path, rows)))

    async def fn(c):
        sel = (await c.call_tool("select", {"kind": "material"})).structured_content
        assert sel["count"] == 100 and len(sel["candidates"]) == 40 and "narrow" in sel["truncated"]
    run(fn)


def test_unknown_id_hint_points_at_select():
    async def fn(c):
        doc = (await c.call_tool("doc_list", {})).structured_content["documents"][0]["doc"]
        r = await c.call_tool("part_set_properties", {"doc": doc, "material_id": "gd-12345678"})
        assert r.is_error and "select(kind='material'" in r.structured_content["error"]["hint"]
    run(fn)


def test_the_material_of_a_read_model_is_remembered_once_and_given_to_another_part():
    async def fn(c):
        app = APP[0]
        sample = {"type": "part", "properties": {"material": "Сталь 10  ГОСТ 1050-2013", "density_g_cm3": 7.82}}
        await app.remember_model_material(sample)
        mid = sample["properties"]["material_id"]
        assert app.seen.get(mid)["source"] == "model" and app.seen.get(mid)["density_g_cm3"] == 7.82
        again = {"type": "part", "mass": {"material": "Сталь 10  ГОСТ 1050-2013", "density_g_cm3": 7.82}}
        await app.remember_model_material(again)                               # known: no second entry
        assert again["mass"]["material_id"] == mid and len(app.seen.search("", include_table=False)) == 1
        sel = (await c.call_tool("select", {"kind": "material", "query": "сталь 10 гост"})).structured_content
        assert [m["material_id"] for m in sel["candidates"]] == [mid]
        doc = (await c.call_tool("doc_list", {})).structured_content["documents"][0]["doc"]
        r = await c.call_tool("part_set_properties", {"doc": doc, "material_id": mid})
        assert r.structured_content["material"]["receipt"]["after"]["material"] == "Сталь 10  ГОСТ 1050-2013"
        assert "открытой модели" in r.structured_content["material"]["source"]
    run(fn)


def test_what_is_not_a_chosen_material_is_not_remembered():
    """One server for all the cases (perf 29cd33f P3: a server and a worker per case cost 0.3-0.5 s each)."""
    cases = [
        {"type": "assembly", "properties": {"material": "X", "density_g_cm3": 7.8}},
        {"type": "part", "properties": {"material": "", "density_g_cm3": 7.8}},
        {"type": "part", "properties": {"material": "X", "density_g_cm3": 0}},
        {"type": "part", "properties": {"material": "X", "density_g_cm3": 7.8, "material_from_template": True}},
        {"type": "part", "mass": {"note": "no material"}},
        {"type": "part"},
    ]

    async def fn(c):
        for res in cases:
            await APP[0].remember_model_material(res)
            assert APP[0].seen.search("", include_table=False) == [], res
            assert "material_id" not in json.dumps(res), res
    run(fn)
