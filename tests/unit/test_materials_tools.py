import asyncio

import pytest
from mcp.client import Client

from kompas_mcp.policy import Policy
from kompas_mcp.server import build_server
from kompas_mcp.supervisor import Supervisor


@pytest.fixture(autouse=True)
def seen_file(tmp_path, monkeypatch):
    monkeypatch.setenv("KOMPAS_MCP_MATERIALS_SEEN", str(tmp_path / "seen.json"))
    monkeypatch.delenv("KOMPAS_MCP_FAKE_PICK", raising=False)


APP: list = []                                  # the server's App of the current run()


def run(fn, policy=None):
    async def go():
        server = build_server(policy or Policy(roots=(r"C:\fake",)), Supervisor(backend="fake"))
        APP[:] = [server.kompas_app]
        try:
            async with Client(server) as c:
                return await fn(c)
        finally:
            await server.kompas_app.sup.close()
    return asyncio.run(go())


def test_pick_applies_and_remembers():
    async def fn(c):
        doc = (await c.call_tool("doc_list", {})).structured_content["documents"][0]["doc"]
        r = await c.call_tool("material_pick", {"doc": doc})
        assert not r.is_error, r.structured_content
        picked = r.structured_content["picked"]
        assert picked["kompas_name"] == "Сталь 45 ГОСТ 1050-2013" and picked["density_g_cm3"] == 7.81
        assert r.structured_content["applied"]["receipt"]["undo_supported"] is False
        sel = await c.call_tool("select", {"kind": "material", "query": "сталь 45"})
        assert sel.structured_content["candidates"][0]["material_id"] == picked["material_id"]
        again = await c.call_tool("part_set_properties", {"doc": doc, "material_id": picked["material_id"]})
        assert not again.is_error
    run(fn)


def test_unknown_material_is_refused():
    async def fn(c):
        doc = (await c.call_tool("doc_list", {})).structured_content["documents"][0]["doc"]
        r = await c.call_tool("part_set_properties", {"doc": doc, "material_id": "st45"})
        assert r.is_error and r.structured_content["error"]["code"] == "NOT_FOUND"
        assert "material_pick" in r.structured_content["error"]["hint"]
    run(fn)


def test_cancelled_pick(monkeypatch):
    monkeypatch.setenv("KOMPAS_MCP_FAKE_PICK", "cancel")
    async def fn(c):
        r = await c.call_tool("material_pick", {})
        assert not r.is_error and r.structured_content["cancelled"] is True
    run(fn)


def test_read_only_profile_has_no_material_edit_tools():
    async def fn(c):
        return [t.name for t in (await c.list_tools()).tools]
    names = run(fn, Policy(roots=(r"C:\fake",), profile="read-only"))
    assert "material_pick" not in names and "part_set_properties" not in names


def test_model_values_never_shadow_handbook(tmp_path):
    from kompas_mcp.materials_seen import SeenMaterials
    s = SeenMaterials(tmp_path / "s.json")
    kh = s.add("Сталь 45 ГОСТ 1050-2013", 7.81)
    md = s.add("Сталь 45 ГОСТ 1050-2013", 7.85, source="model")
    assert kh["material_id"] != md["material_id"]
    assert s.get(kh["material_id"])["density_g_cm3"] == 7.81
    assert SeenMaterials(tmp_path / "s.json").get(md["material_id"])["source"] == "model"  # persisted


def test_audit_records_mutation(tmp_path):
    import json
    import os
    from pathlib import Path

    async def fn(c):
        doc = (await c.call_tool("doc_list", {})).structured_content["documents"][0]["doc"]
        await c.call_tool("material_pick", {"doc": doc})
        gen = doc.split(":")[1]
        await c.call_tool("inspect_model", {"doc": f"doc:{gen}:deadbeef"})  # reaches the worker -> NOT_FOUND
    run(fn)
    files = list(Path(os.environ["KOMPAS_MCP_AUDIT_DIR"]).glob("audit-*.jsonl"))
    recs = [json.loads(x) for f in files for x in f.read_text(encoding="utf-8").splitlines()]
    apply = [r for r in recs if r["method"] == "material_apply"]
    assert apply and apply[0]["mutating"] and apply[0]["outcome"] == "ok" and "undo_supported" in apply[0]
    assert any(r["outcome"] == "error" and r["error"]["code"] == "NOT_FOUND" for r in recs)


def test_seen_materials_picked_in_another_session_are_visible(tmp_path):
    """One server per AI session: a material picked through one server is selectable in another without a
    restart, and a pick in the second does not drop the first one's entries."""
    from kompas_mcp.materials_seen import SeenMaterials
    a, b = SeenMaterials(tmp_path / "s.json"), SeenMaterials(tmp_path / "s.json")
    assert b.search("") == []
    x = a.add("Сталь 40Х ГОСТ 4543-2016", 7.85)
    assert [m["material_id"] for m in b.search("40х")] == [x["material_id"]] and b.get(x["material_id"])
    y = b.add("Сталь 45 ГОСТ 1050-2013", 7.81)
    assert {m["material_id"] for m in a.search("")} == {x["material_id"], y["material_id"]}
    assert not list(tmp_path.glob("*.tmp"))


def test_seen_materials_concurrent_picks_are_all_kept(tmp_path):
    """Several server processes adding at once: read-merge-write runs under a cross-process lock, so no pick
    is dropped (perf cd42cc2: the merge had a ~2 ms race window)."""
    import json
    import subprocess
    import sys
    path = tmp_path / "s.json"
    code = ("import sys; from pathlib import Path; from kompas_mcp.materials_seen import SeenMaterials; "
            "s = SeenMaterials(Path(sys.argv[1])); [s.add(f'M{sys.argv[2]}-{i}', 7.8) for i in range(15)]")
    procs = [subprocess.Popen([sys.executable, "-c", code, str(path), str(n)]) for n in range(6)]
    assert all(p.wait(timeout=120) == 0 for p in procs)
    names = {m["kompas_name"] for m in json.loads(path.read_text(encoding="utf-8")).values()}
    assert names == {f"M{n}-{i}" for n in range(6) for i in range(15)}
    assert not list(tmp_path.glob("*.tmp"))


def test_seen_materials_search_while_adding_in_a_thread(tmp_path, monkeypatch):
    """material_pick adds in a thread while select(kind='material') searches in the event loop: search must
    never see the dict change under it (perf 2cb828f). Without the lock (its fallback) nothing re-reads the
    file, so add used to change the very dict search iterates."""
    import threading

    from kompas_mcp import materials_seen
    from kompas_mcp.materials_seen import SeenMaterials

    def no_lock(*a, **k):
        raise OSError("lock unavailable")
    monkeypatch.setattr(materials_seen, "_Lock", no_lock)
    s = SeenMaterials(tmp_path / "s.json")
    for i in range(300):
        s.add(f"Сталь {i}", 7.8)
    errors: list[BaseException] = []

    def adder():
        try:
            for i in range(200):
                s.add(f"Латунь {i}", 8.4)
        except BaseException as e:      # noqa: BLE001
            errors.append(e)
    t = threading.Thread(target=adder)
    t.start()
    while t.is_alive():
        s.search("сталь")
    t.join()
    assert not errors and len(s.search("")) == 500


def test_pick_keeps_the_polynom_handbook_link():
    """A material picked in the ПОЛИНОМ handbook keeps its link (location): it goes into the part with the material,
    is remembered, opens the next handbook window there, and the previous handbook material is restorable."""
    async def fn(c):
        doc = (await c.call_tool("doc_list", {})).structured_content["documents"][0]["doc"]
        r = await c.call_tool("material_pick", {"doc": doc})
        sc = r.structured_content
        loc = "BOSimple***Material:00000000-0000-0000-0000-000000000045"
        assert sc["source"] == "polynom" and sc["picked"]["polynom_location"] == loc
        assert sc["applied"]["receipt"]["after"]["material_location"] == loc
        assert APP[0].seen.last_location() == loc
        again = await c.call_tool("part_set_properties", {"doc": doc, "material_id": sc["picked"]["material_id"]})
        prev = again.structured_content["material"]["receipt"]["before"]
        assert prev["material_location"] == loc                    # the link was in the part
        restore = APP[0].seen.get(again.structured_content["material"]["restore_material_id"])
        assert restore["source"] == "kompas_handbook" and restore["polynom_location"] == loc
    run(fn)


def test_polynom_helper_answer_is_parsed(monkeypatch):
    """The helper prints one ASCII JSON line; no line, a crash or a timeout give a usable answer."""
    import subprocess
    from types import SimpleNamespace

    from kompas_mcp.com import polynom
    out = '{"available": true, "cancelled": false, "material": "\u0412\u041a8", "density_g_cm3": 14.65}\n'
    seen_kw: dict = {}
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: seen_kw.update(k) or SimpleNamespace(
        stdout="noise\n" + out, stderr="", returncode=0))
    assert polynom.pick(1)["material"] == "ВК8"
    # the worker's stdin is a pipe its reader thread blocks on: a child inheriting it hangs at start-up (live)
    assert seen_kw["stdin"] is subprocess.DEVNULL
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: SimpleNamespace(stdout="", stderr="boom", returncode=3))
    r = polynom.pick(1)
    assert r["available"] is False and "3" in r["reason"]

    def slow(*a, **k):
        raise subprocess.TimeoutExpired("x", 1)
    monkeypatch.setattr(subprocess, "run", slow)
    assert polynom.pick(1) == {"available": True, "cancelled": True, "timed_out": True}
