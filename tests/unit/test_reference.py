"""select(kind='thread'|'fit') answers from KOMPAS's own tables, with the source (video review, task 3)."""

import asyncio
import json

import pytest
from mcp.client import Client

from kompas_mcp import threads, tolerances
from kompas_mcp.policy import Policy
from kompas_mcp.server import build_server
from kompas_mcp.supervisor import Supervisor


def _have(fn):
    try:
        fn()
        return True
    except Exception:  # noqa: BLE001
        return False


async def _select(**kw):
    server = build_server(Policy(roots=(r"C:\fake",)), Supervisor(backend="fake"))
    async with Client(server) as c:
        r = await c.call_tool("select", kw)
        return json.loads(r.content[0].text)


@pytest.mark.skipif(not _have(threads.find_db), reason="KOMPAS thread.db not installed")
def test_thread_with_source():
    r = asyncio.run(_select(kind="thread", query="M20x1.5"))
    assert r["d"] == 20 and r["p"] == 1.5 and r["source"]["database"] == "thread.db" and r["source"]["table"]


@pytest.mark.skipif(not _have(tolerances.find_db), reason="KOMPAS tolerance.db not installed")
def test_fit_with_source():
    r = asyncio.run(_select(kind="fit", query="50H7"))
    assert r["upper_mm"] == pytest.approx(0.025) and r["lower_mm"] == 0 and r["source"]["database"] == "tolerance.db"
    bad = asyncio.run(_select(kind="fit", query="H7"))
    assert bad["error"]["code"] == "VALIDATION"
