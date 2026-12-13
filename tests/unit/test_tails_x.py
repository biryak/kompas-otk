"""plan 09 «Хвосты после рефакторинга» Х.1–Х.8 (behaviour bugs found by the refactoring audit), on the fake
backend through the MCP client; Х.5 (drw_tech_requirements lines=[]) is live (test_p09_honest_edits)."""

import asyncio
import json

import pytest

from kompas_mcp.errors import Code, KompasMcpError
from kompas_mcp.jobs import MAX_JOBS, Jobs
from kompas_mcp.policy import Policy
from kompas_mcp.server import build_server
from kompas_mcp.supervisor import Supervisor


def _text(r) -> str:
    return r.content[0].text


def test_tails_through_the_client(tmp_path):
    from mcp.client import Client
    sup = Supervisor(backend="fake")
    server = build_server(Policy(roots=(str(tmp_path),)), sup)

    async def go():
        async with Client(server) as c:
            # Х.1: changes_export does not replace an existing file
            out = tmp_path / "log.xlsx"
            out.write_bytes(b"user's own")
            r = await c.call_tool("kompas_status", {"changes_export": str(out)})
            assert r.is_error and "CONFIRMATION_REQUIRED" in _text(r) and out.read_bytes() == b"user's own", r
            h = json.loads(_text(await c.call_tool("doc_create", {"kind": "part"})))["document"]["doc"]
            # Х.2: a handle of another worker generation is STALE_REF in doc_save too
            gen = int(h.split(":")[1])
            old = h.replace(f"doc:{gen}:", f"doc:{gen + 7}:", 1)
            r = await c.call_tool("doc_save", {"doc": old, "path": str(tmp_path / "a.m3d")})
            assert r.is_error and "STALE_REF" in _text(r), r
            # Х.4: a folder that does not exist is said before the override question
            r = await c.call_tool("export", {"sources": [h], "formats": ["step214"],
                                             "out_dir": str(tmp_path / "nope"), "release_override": True})
            assert r.is_error and "not an existing folder" in _text(r), r
            # Х.6: the preview resource of a stale handle answers the JSON error, not «Error reading resource»
            with pytest.raises(Exception) as ei:
                await c.read_resource(f"kompas://doc/{old}/preview.png")
            assert "STALE_REF" in str(ei.value), ei.value
            # Х.3: closing with lost changes is in the change log
            r = await c.call_tool("doc_close", {"doc": h, "discard_changes": True})
            assert not r.is_error, r
            log = json.loads(_text(await c.call_tool("kompas_status", {"changes": True})))
            assert any(x.get("method") == "doc_close" for x in log.get("changes", [])), log
    asyncio.run(go())


def test_a_previous_material_without_density_is_not_internal():
    """Х.7: material_apply worked, then remembering the previous material raised (no density) -> INTERNAL."""
    from kompas_mcp.app import App

    class Fake(App):
        def __init__(self):            # only what apply_material touches
            pass

        async def mutate(self, method, doc, params=None, **kw):
            return {"receipt": {"before": {"material": "Без плотности", "density_g_cm3": None}}}
    res = asyncio.run(Fake().apply_material("doc:1:x", "Сталь 45", 7.85))
    assert "restore_material_id" not in res and "no density" in res["restore_note"], res


def test_jobs_refuse_when_all_are_still_running():
    """Х.8: with MAX_JOBS unfinished jobs the table grew without a bound."""
    async def go():
        jobs = Jobs()
        gate = asyncio.Event()

        async def run(it):
            await gate.wait()
            return {}
        for _ in range(MAX_JOBS):
            jobs.start("t", [{"n": 1}], run)
        with pytest.raises(KompasMcpError) as ei:
            jobs.start("t", [{"n": 1}], run)
        assert ei.value.code == Code.BUSY
        gate.set()
        await asyncio.sleep(0.05)
        jobs.start("t", [{"n": 1}], run)           # finished ones are forgotten again
    asyncio.run(go())
