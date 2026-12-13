import asyncio

import pytest

from kompas_mcp.errors import Code, KompasMcpError
from kompas_mcp.supervisor import Supervisor


def run(coro):
    return asyncio.run(coro)


async def _with_sup(fn, **kw):
    sup = Supervisor(backend="fake", **kw)
    try:
        return await fn(sup)
    finally:
        await sup.close()


def test_roundtrip_and_handles():
    async def go(sup):
        lst = await sup.call("doc_list")
        doc = lst["documents"][0]["doc"]
        assert doc.startswith(f"doc:{sup.gen}:")
        tree = await sup.call("inspect_model", {"doc": doc, "sections": ["tree"]})
        assert tree["backend"] == "fake" and tree["tree"][0]["obj"].startswith("obj:")
    run(_with_sup(go))


def test_error_mapping_and_unknown_method():
    async def go(sup):
        with pytest.raises(KompasMcpError) as e:
            await sup.call("inspect_model", {"doc": "doc:1:deadbeef", "sections": []})
        assert e.value.code is Code.STALE_REF
        with pytest.raises(KompasMcpError) as e:
            await sup.call("no_such_method")
        assert e.value.code is Code.VALIDATION
    run(_with_sup(go))


def test_timeout_kills_worker_bumps_gen_and_flags_review():
    async def go(sup):
        first = (await sup.call("doc_list"))["documents"][0]["doc"]
        gen0, pid0 = sup.gen, sup.info()["worker_pid"]
        with pytest.raises(KompasMcpError) as e:
            await sup.call("_test_sleep", {"seconds": 30}, timeout=1.0, mutating=True, doc_key="abcd1234")
        assert e.value.code is Code.TIMEOUT_UNKNOWN_OUTCOME
        assert sup.gen == gen0 + 1 and sup.info()["worker_pid"] is None
        # old handle is stale after restart
        with pytest.raises(KompasMcpError) as e:
            await sup.call("inspect_model", {"doc": first, "sections": ["tree"]})
        assert e.value.code is Code.STALE_REF
        assert sup.info()["worker_pid"] not in (None, pid0)
        # mutations on the flagged doc are refused until reviewed
        with pytest.raises(KompasMcpError) as e:
            await sup.call("doc_list", mutating=True, doc_key="abcd1234")
        assert e.value.code is Code.NEEDS_REVIEW
        assert sup.clear_review("abcd1234")
        await sup.call("doc_list", mutating=True, doc_key="abcd1234")
    run(_with_sup(go))


def test_worker_crash_is_reported_and_recovers():
    async def go(sup):
        await sup.call("doc_list")
        with pytest.raises(KompasMcpError) as e:
            await sup.call("_test_crash")
        assert e.value.code is Code.KOMPAS_DISCONNECTED
        assert (await sup.call("doc_list"))["documents"]
        assert sup.info()["restarts"] == 1
    run(_with_sup(go))
