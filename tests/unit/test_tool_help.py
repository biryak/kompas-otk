"""Two tiers of the tool descriptions (src/kompas_mcp/tool_help.py, backlog-next Б2): the short listing is a prefix of
the full one, the help names every parameter, the marker never reaches a client, and the full listing is the one the
snapshot pins (tests/unit/test_tool_schema_snapshot.py)."""

import asyncio
import json

import pytest
from mcp.client import Client

from kompas_mcp import tool_help
from kompas_mcp.policy import Policy
from kompas_mcp.server import build_server
from kompas_mcp.supervisor import Supervisor


async def _listing(mode: str, monkeypatch) -> tuple[list, dict]:
    monkeypatch.setenv(tool_help.MODE_ENV, mode)
    server = build_server(Policy(roots=(r"C:\fake",)), Supervisor(backend="fake"))
    async with Client(server) as c:
        tools = (await c.list_tools()).tools
        helps = {}
        for t in tools:
            r = await c.call_tool("kompas_status", {"help": t.name})
            assert not r.is_error, (t.name, r)
            helps[t.name] = r.structured_content or json.loads(r.content[0].text)
        bad = await c.call_tool("kompas_status", {"help": "no_such_tool"})
        assert bad.is_error and "part_hole" in str(bad.content), bad
    return tools, helps


def _descriptions(schema, out=None):
    out = [] if out is None else out
    if isinstance(schema, dict):
        for k, v in schema.items():
            if k == "description" and isinstance(v, str):
                out.append(v)
            else:
                _descriptions(v, out)
    elif isinstance(schema, list):
        for v in schema:
            _descriptions(v, out)
    return out


@pytest.mark.parametrize("mode", ["full", "short"])
def test_the_marker_never_reaches_a_client_and_the_help_is_whole(mode, monkeypatch):
    tools, helps = asyncio.run(_listing(mode, monkeypatch))
    for t in tools:
        texts = [t.description or "", *_descriptions(t.input_schema)]
        assert not [x for x in texts if tool_help.MORE in x], t.name
        h = helps[t.name]
        h = h.get("result", h) if isinstance(h, dict) else h
        assert set(h["schema"]["properties"]) == set((t.input_schema.get("properties") or {})), t.name
        assert "parameters" not in h, t.name               # perf 52087c3 P3: the descriptions once, in the schema
        assert tool_help.MORE not in json.dumps(h, ensure_ascii=False), t.name
        if mode == "full":
            assert h["description"] == t.description, t.name       # full listing = the help's text


def test_the_short_tier_is_a_prefix_of_the_full_one(monkeypatch):
    full, _ = asyncio.run(_listing("full", monkeypatch))
    short, _ = asyncio.run(_listing("short", monkeypatch))
    fd = {t.name: t for t in full}
    for t in short:
        f = fd[t.name]
        d = t.description or ""
        if d.endswith(tool_help.HELP_NOTE.format(name=t.name)):
            d = d[:-len(tool_help.HELP_NOTE.format(name=t.name))]
        assert (f.description or "").startswith(d), t.name
        for a, b in zip(_descriptions(t.input_schema), _descriptions(f.input_schema), strict=True):
            a = a[:-len(tool_help.CUT)] if a.endswith(tool_help.CUT) and a != b else a
            assert b.startswith(a), (t.name, a, b)


def test_split_and_join():
    m = tool_help.MORE
    assert tool_help.full_text(f"Short.{m} Details.") == "Short. Details."
    assert tool_help.short_text(f"Short.{m} Details.") == "Short."
    assert tool_help.short_text("No marker.") == "No marker."
    assert tool_help.full_text(None) is None and tool_help.short_text(None) is None
