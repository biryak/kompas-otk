"""Phase 3 without KOMPAS: export planning, header privacy, jobs, export job end-to-end on the fake backend."""

import asyncio
import json
from pathlib import Path

import pytest
from mcp.client import Client

from kompas_mcp import exchange_privacy as xp
from kompas_mcp.errors import Code, KompasMcpError
from kompas_mcp.jobs import Jobs
from kompas_mcp.policy import Policy
from kompas_mcp.server import build_server
from kompas_mcp.supervisor import Supervisor
from kompas_mcp.tools_export import plan_targets, safe_stem

USER_TEMP = r"C:\Users\ivanov\AppData\Local\Temp\kompas-mcp-export\ab12cd34"


def test_plan_targets_names_and_collisions(tmp_path):
    docs = [{"doc": "doc:1:a", "name": "Фланец.m3d"}, {"doc": "doc:1:b", "name": "Фланец.m3d"},
            {"doc": "doc:1:c", "name": 'бад<имя>?.cdw'}]
    items = plan_targets(docs, ["step214", "step242", "pdf"], tmp_path)
    names = [Path(i["out_path"]).name for i in items]
    assert names[:2] == ["Фланец_AP214.stp", "Фланец_AP242.stp"]
    assert names[3:5] == ["Фланец_AP214_2.stp", "Фланец_AP242_2.stp"]
    assert items[3]["renamed_from"] == "Фланец_AP214.stp" and "renamed_from" not in items[0]   # said, not silent
    assert safe_stem('бад<имя>?.cdw') == "бад_имя__" and len(set(n.lower() for n in names)) == len(names)


STEP = ("ISO-10303-21;\nHEADER;\nFILE_DESCRIPTION(('KOMPAS'),'2;1');\nFILE_NAME('" + USER_TEMP + r"\Деталь.stp',"
        "'2026-11-14T10:00:00',('ivanov'),('ООО Ромашка'),'C3D','KOMPAS-3D','');\nFILE_SCHEMA(('AUTOMOTIVE_DESIGN'));"
        "\nENDSEC;\nDATA;\n#1=CARTESIAN_POINT('',(0.,0.,0.));\nENDSEC;\nEND-ISO-10303-21;\n")


def x2(s: str) -> str:
    """independent ISO 10303-21 \\X2\\ encoding of a non-ASCII run"""
    return "\\X2\\" + "".join(f"{ord(c):04X}" for c in s) + "\\X0\\"


def test_clean_step():
    out = xp.clean_step(STEP, "Деталь.stp")
    assert f"FILE_NAME('{x2('Деталь')}.stp','2026-11-14T10:00:00',(''),(''),'C3D'," in out
    assert "ivanov" not in out and "#1=CARTESIAN_POINT" in out


def _iges(glob: str) -> str:
    s = [f"{'':72}S      1"]
    g = [f"{glob[i:i + 72]:<72}G{i // 72 + 1:>7}" for i in range(0, len(glob), 72)]
    d = [f"{'     110       1       0       0       0       0       0       000000000':<72}D      1"]
    p = [f"{'110,0.,0.,0.,1.,0.,0.;':<64}{1:>8}P      1"]
    t = f"S{1:>7}G{len(g):>7}D{len(d):>7}P{len(p):>7}".ljust(72) + "T      1"
    return "\n".join(s + g + d + p + [t]) + "\n"


def test_clean_iges_rewrites_globals_and_t_record():
    path = USER_TEMP + r"\Деталь.igs"
    glob = (f"1H,,1H;,7H Деталь,{len(path)}H{path},0H,3H1.0,32,38,6,308,15,7Hunknown,1,2,2HMM,1000,1,"
            "16H-17741013:141942,1E-6,50000,6Hivanov,7Hunknown,0,0,13H261113:141942;")
    src = _iges(glob)
    out = xp.clean_iges(src, "Деталь.igs")
    assert "ivanov" not in out and USER_TEMP not in out
    glines = [ln for ln in out.splitlines() if len(ln) >= 73 and ln[72] == "G"]
    joined = "".join(ln[:72] for ln in glines)
    assert "10H" + "Деталь.igs".encode("cp1251").decode("latin-1") in joined
    assert ",0H,7Hunknown" not in joined  # author + org emptied
    assert all(len(ln) == 80 for ln in out.splitlines())
    t = out.splitlines()[-1]
    assert t[8:16] == f"G{len(glines):>7}"
    from kompas_mcp import importer
    assert importer.iges_units(out)[0]["unit"] == "mm"   # still a valid global section


def test_jobs_checkpoints_and_partial():
    async def main():
        jobs = Jobs()

        async def run(it):
            await asyncio.sleep(0.01)
            if it["n"] == 2:
                raise KompasMcpError(Code.KOMPAS_ERROR, "boom")
            return {"value": it["n"] * 10}
        j = jobs.start("t", [{"n": 1}, {"n": 2}, {"n": 3}], run)
        v = (await jobs.wait(j.id, 5)).view()
        assert v["status"] == "partial" and v["done"] == 2 and v["failed"] == 1 and v["pending"] == 0
        assert [r.get("value") for r in v["results"]] == [10, None, 30]
        with pytest.raises(KompasMcpError):
            jobs.get("job-nope")
    asyncio.run(main())


def test_export_job_end_to_end_fake(tmp_path):
    server = build_server(Policy(roots=(str(tmp_path),)), Supervisor(backend="fake"))

    async def main():
        async with Client(server) as c:
            docs = json.loads((await c.call_tool("doc_list", {})).content[0].text)["documents"]
            h = docs[0]["doc"]
            r = await c.call_tool("export", {"sources": [h], "formats": ["step214", "pdf"],
                                             "out_dir": str(tmp_path), "wait_s": 10})
            v = json.loads(r.content[0].text)
            assert v["status"] == "done" and v["done"] == 2, v
            again = json.loads((await c.call_tool("export", {"sources": [h], "formats": ["step214"],
                                                             "out_dir": str(tmp_path)})).content[0].text)
            assert again["error"]["code"] == "CONFIRMATION_REQUIRED"
            denied = json.loads((await c.call_tool("export", {"sources": [h], "formats": ["stl"],
                                                              "out_dir": r"C:\Windows"})).content[0].text)
            assert denied["error"]["code"] == "PATH_DENIED"
            st = json.loads((await c.call_tool("job_status", {"job_id": v["job_id"]})).content[0].text)
            assert st["status"] == "done"
    asyncio.run(main())
    assert sorted(p.name for p in tmp_path.iterdir() if p.is_file()) == ["Фланец.pdf", "Фланец.stp"]


def test_review_findings():
    from kompas_mcp import review
    rep = {"errors": [{"name": "Вырез:3", "error": 28, "obj": "obj:1:x:y"}],
           "tree": [{"name": "Вырез:3", "excluded": False}, {"name": "Плита", "excluded": True}],
           "naming": {"default_named": ["Вырез:3", "Эскиз:1"]},
           "properties": {"marking": "", "name": "Деталь", "material": "Сталь самодельная"},
           "mass": {"mass_setting_mode": 1, "volume_mm3": 100.0},
           "variables": [{"name": "H", "note": "", "external": False}, {"name": "D", "note": "Диаметр"}]}
    fs = review.findings(rep, {"Сталь 45 ГОСТ 1050-2013"})
    codes = [f["code"] for f in fs]
    assert codes[0] == "FEATURE_INVALID" and set(codes) >= {"DEFAULT_NAMES", "NO_DESIGNATION", "NO_NAME",
                                                             "MATERIAL_UNVERIFIED", "MASS_MANUAL",
                                                             "VARIABLES_WITHOUT_NOTE", "FEATURES_EXCLUDED"}
    assert review.summary(fs) == {"error": 1, "warning": 4, "info": 3}
    clean_rep = {"errors": [], "tree": [], "naming": {"default_named": []},
                 "properties": {"marking": "ВЛДР.711141.001", "name": "Плита", "material": "Сталь 45 ГОСТ 1050-2013"},
                 "mass": {"mass_setting_mode": 0, "volume_mm3": 1.0}, "variables": []}
    assert review.findings(clean_rep, {"Сталь 45 ГОСТ 1050-2013"}) == []


def test_prompts_listed():
    server = build_server(Policy(roots=(r"C:\fake",)), Supervisor(backend="fake"))

    async def main():
        async with Client(server) as c:
            names = [p.name for p in (await c.list_prompts()).prompts]
            assert names == ["review_model", "design_inputs", "calc_inputs", "tech_control", "change_notice",
                             "remarks_work", "from_prototype", "create_part_from_spec",
                             "modify_parameter", "fill_title_block", "batch_export", "make_drawing", "assembly_bom",
                             "review_documents", "precheck"]
            r = await c.get_prompt("design_inputs", {"spec": "кронштейн"})
            assert "req_" in r.messages[0].content.text and "не строишь" in r.messages[0].content.text
            r = await c.get_prompt("calc_inputs", {"doc": "doc:1:a", "what": "вала на изгиб"})
            assert "Оценка — не расчёт" in r.messages[0].content.text
            r = await c.get_prompt("precheck", {"folder": "D:/КБ/304512"})
            assert "КОМПАС-Эксперт" in r.messages[0].content.text and "project_check" in r.messages[0].content.text
            r = await c.get_prompt("review_documents", {"docs": "doc:1:a, doc:2:b", "tz": "длина 120"})
            assert "длина 120" in r.messages[0].content.text and "inspect_model" in r.messages[0].content.text
            r = await c.get_prompt("review_model", {"doc": "doc:1:abc"})
            assert "doc:1:abc" in r.messages[0].content.text and "review" in r.messages[0].content.text
            r = await c.get_prompt("assembly_bom", {"doc": "doc:5:abc"})
            assert "spec_create" in r.messages[0].content.text and "doc:5:abc" in r.messages[0].content.text
            r = await c.get_prompt("make_drawing", {"model": "C:/x/m.m3d"})
            assert "drw_add_positions" in r.messages[0].content.text
    asyncio.run(main())


def test_header_encodings_non_ascii():
    out = xp.clean_step(STEP, "Деталь_01.stp", author="Иванов")
    assert f"FILE_NAME('{x2('Деталь')}_01.stp'" in out
    assert f"('{x2('Иванов')}')" in out
    out.encode("latin-1")                                        # writable as the file's 8-bit text
    path = USER_TEMP + r"\x.igs"
    glob = (f"1H,,1H;,7H Деталь,{len(path)}H{path},0H,3H1.0,32,38,6,308,15,7Hunknown,1,2,2HMM,1000,1,"
            "16H-17741013:141942,1E-6,50000,6Hivanov,7Hunknown,0,0,13H261113:141942;")
    ig = xp.clean_iges(_iges(glob), "Деталь_01.igs")
    g = "".join(ln[:72] for ln in ig.splitlines() if len(ln) >= 73 and ln[72] == "G")
    assert "13H" + "Деталь_01.igs".encode("cp1251").decode("latin-1") in g


def test_stamp_field_text():
    from kompas_mcp.stamp_text import field_text
    assert field_text("^(#3~1:2)brackets=0;param=1;type=view;viewName=2;~)") == "1:2"
    assert field_text("Фланец") == "Фланец"


def test_stamp_field_text_without_closing_paren():
    from kompas_mcp.stamp_text import field_text
    assert field_text("^(#3~1:2)brackets=0;param=1;type=view;viewName=2;~") == "1:2"
