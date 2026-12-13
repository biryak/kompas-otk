"""perf 977ad9a P2: a file path inside a tool's structured arguments (a fragment of a sketch, an insert of drw_draw,
the table of part_pattern) went to the backend unchecked — PATH_DENIED never fired for it."""
import asyncio

from mcp.client import Client

from kompas_mcp.policy import Policy
from kompas_mcp.server import build_server
from kompas_mcp.supervisor import Supervisor

OUTSIDE = r"C:\Windows\win.ini"


def test_a_file_outside_the_roots_is_refused_in_nested_arguments():
    async def go():
        server = build_server(Policy(roots=(r"C:\fake",)), Supervisor(backend="fake"))
        async with Client(server) as c:
            doc = (await c.call_tool("doc_list", {})).structured_content["documents"][0]["doc"]
            calls = (
                ("sketch_create", {"doc": doc, "plane": "XY", "fragments": [{"file": OUTSIDE, "x": 0, "y": 0}]}),
                ("drw_draw", {"doc": doc, "view": 0, "objects": [{"type": "insert", "file": OUTSIDE, "x": 1,
                                                                   "y": 1}]}),
                ("part_pattern", {"doc": doc, "kind": "linear", "features": ["obj:1"], "file": OUTSIDE}),
            )
            for name, args in calls:
                r = await c.call_tool(name, args)
                assert r.is_error and r.structured_content["error"]["code"] == "PATH_DENIED", (name, r)
    asyncio.run(go())


def test_a_file_outside_the_roots_is_refused_in_the_steps_of_a_batch():
    """Security audit c4b9416 (P2): batch passed the files of its steps to the backend unchecked — a sketch fragment, a
    pattern table, a body copy source — also a UNC path."""
    async def go():
        server = build_server(Policy(roots=(r"C:\fake",)), Supervisor(backend="fake"))
        async with Client(server) as c:
            doc = (await c.call_tool("doc_list", {})).structured_content["documents"][0]["doc"]
            steps = (
                {"op": "sketch", "plane": "XY", "entities": [], "fragments": [{"file": OUTSIDE, "x": 0, "y": 0}]},
                {"op": "pattern", "kind": "table", "features": ["obj:1"], "file": OUTSIDE},
                {"op": "body", "kind": "copy", "source": r"\\attacker\share\x.m3d"},
                {"op": "sketch", "plane": "XY", "entities": [], "fragments": [{"file": r"\\host\s\f.frw", "x": 0,
                                                                               "y": 0}]},
            )
            for step in steps:
                r = await c.call_tool("batch", {"doc": doc, "ops": [step]})
                assert r.is_error and r.structured_content["error"]["code"] == "PATH_DENIED", (step, r)
    asyncio.run(go())


def test_a_unc_path_is_refused_before_the_file_system_is_touched(monkeypatch):
    """Security audit 3086633: check_path called exists() / realpath() on a UNC path first — the network (SMB, the
    user's NTLM hash) was reached and only then came PATH_DENIED. The text decides now."""
    import os
    from pathlib import Path

    import pytest

    from kompas_mcp.errors import KompasMcpError
    from kompas_mcp.policy import check_path

    def boom(*a, **k):
        raise AssertionError("the file system was touched for a UNC path")
    monkeypatch.setattr(Path, "exists", boom)
    monkeypatch.setattr(os.path, "realpath", boom)
    policy = Policy(roots=(r"C:\fake",))
    for p in ("\\\\attacker\\share\\x.m3d", "//attacker/share/x.m3d"):
        with pytest.raises(KompasMcpError, match="outside the allowed roots"):
            check_path(p, policy, write=False)
