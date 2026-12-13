"""docs/perf/TOKENS.md item 1: the published schemas lose the automatic titles and the null wrappers, nothing else."""

import asyncio
import json

from kompas_mcp.schema_slim import slim_schema


def test_titles_and_null_wrappers_go_names_and_text_stay():
    s = {"title": "Args", "type": "object", "required": ["doc"],
         "properties": {"doc": {"title": "Doc", "type": "string", "description": "handle"},
                        "title": {"title": "Title", "type": "string"},            # a parameter named «title»
                        "x": {"anyOf": [{"type": "number"}, {"type": "null"}], "default": None, "title": "X",
                              "description": "mm"},
                        "kind": {"anyOf": [{"$ref": "#/$defs/K"}, {"type": "null"}], "default": None},
                        "two": {"anyOf": [{"type": "number"}, {"type": "string"}, {"type": "null"}]},
                        "keep": {"type": "integer", "default": 3}},
         "$defs": {"K": {"title": "K", "enum": ["a", "b"], "type": "string"}}}
    before = json.dumps(s)
    out = slim_schema(s)
    assert json.dumps(s) == before                                     # the input is not changed
    assert "title" not in out and "title" in out["properties"]
    assert out["properties"]["title"] == {"type": "string"}
    assert out["properties"]["x"] == {"type": "number", "description": "mm"}
    assert out["properties"]["kind"] == {"$ref": "#/$defs/K"}
    assert out["properties"]["two"] == {"anyOf": [{"type": "number"}, {"type": "string"}]}
    assert out["properties"]["keep"] == {"type": "integer", "default": 3}
    assert out["$defs"]["K"] == {"enum": ["a", "b"], "type": "string"} and out["required"] == ["doc"]


def test_the_server_still_takes_null_for_an_optional_argument():
    from mcp.client import Client

    from kompas_mcp.policy import Policy
    from kompas_mcp.server import build_server
    from kompas_mcp.supervisor import Supervisor

    async def go():
        server = build_server(Policy(roots=("C:\\fake",)), Supervisor(backend="fake"))
        async with Client(server) as c:
            tools = {t.name: t for t in (await c.list_tools()).tools}
            def titled(s):          # a schema with its own string title anywhere inside
                if isinstance(s, list):
                    return any(titled(x) for x in s)
                if not isinstance(s, dict):
                    return False
                return isinstance(s.get("title"), str) or any(
                    titled(v) for k, v in s.items() if k not in ("properties", "$defs")) or any(
                    titled(v) for k in ("properties", "$defs") for v in (s.get(k) or {}).values())
            assert not [n for n, t in tools.items() if titled(t.input_schema)]
            r = await c.call_tool("doc_list", {})
            assert not r.is_error
            bad = await c.call_tool("kompas_status", {"workflow": 123})          # a wrong type is refused
            assert bad.is_error, bad
            typo = await c.call_tool("kompas_status", {"workflw": "make_drawing"})  # an unknown argument too
            assert typo.is_error and "workflw" in str(typo.content), typo
            r = await c.call_tool("kompas_status", {"workflow": None})
            return r
    r = asyncio.run(go())
    assert not r.is_error, r


def test_nested_keys_are_checked_too():
    """perf 729d3f8: {"ofset": 5} inside a dimension, a misspelt entity key and a batch step key were dropped
    silently (or ended in INTERNAL); each is now a VALIDATION error that names the key."""
    import pytest

    from kompas_mcp.backends.com_part import batch_unknown_keys
    from kompas_mcp.backends.com_sketch import check_keys
    from kompas_mcp.errors import KompasMcpError
    from kompas_mcp.tools_drawing import DimensionSpec
    with pytest.raises(ValueError, match="ofset"):
        DimensionSpec(kind="linear", p1=[0, 0, 0], p2=[1, 0, 0], ofset=5)
    check_keys([{"type": "circle", "xc": 0, "yc": 0, "r": 1, "id": "c", "_kind": "circle"}], [], [])
    with pytest.raises(KompasMcpError, match=r"unknown \['rr'\]"):
        check_keys([{"type": "circle", "xc": 0, "yc": 0, "rr": 1, "r": 1}], [], [])
    with pytest.raises(KompasMcpError, match=r"missing \['r'\]"):
        check_keys([{"type": "circle", "xc": 0, "yc": 0}], [], [])
    with pytest.raises(KompasMcpError, match="ofset"):
        check_keys([], [], [{"type": "length", "of": "e0", "ofset": 5}])

    def op(ctx, sketch, depth=0.0, op="boss"):
        return None

    def loose(ctx, face, **kw):
        return None
    assert batch_unknown_keys(op, {"sketch": "obj:1", "dept": 5}) == ["dept"]
    assert batch_unknown_keys(op, {"sketch": "obj:1", "depth": 5}) == []
    assert batch_unknown_keys(loose, {"face": "t", "anything": 1}) == []


def test_constraints_section_needs_a_sketch():
    """perf 9f37c29: inspect_model(sections=['constraints']) without obj gave an empty report silently."""
    from mcp.client import Client

    from kompas_mcp.policy import Policy
    from kompas_mcp.server import build_server
    from kompas_mcp.supervisor import Supervisor

    async def go():
        server = build_server(Policy(roots=(r"C:\fake",)), Supervisor(backend="fake"))
        async with Client(server) as c:
            made = await c.call_tool("doc_create", {"kind": "part"})
            doc = json.loads(made.content[0].text)["document"]["doc"]
            return await c.call_tool("inspect_model", {"doc": doc, "sections": ["constraints"]})
    r = asyncio.run(go())
    assert r.is_error and "give obj" in str(r.content), r


def test_a_misspelt_key_of_a_free_form_dict_is_a_validation_error_not_internal():
    """Lessons 1-3 re-pass: display={'saved_orientations': …} reached the method call and came back as INTERNAL with a
    Python traceback. A wrong keyword at the call itself is the caller's mistake; a TypeError raised deeper is not."""
    from kompas_mcp.worker import _map_exception

    def method(*, save_orientation=None):
        return save_orientation

    def deeper():
        return method(nope=1)
    try:
        method(saved_orientations=["x"])
    except TypeError as e:
        err = _map_exception(e)
        assert err["code"] == "VALIDATION" and "saved_orientations" in err["message"], err
        assert "Traceback" not in str(err)
    try:
        deeper()
    except TypeError as e:
        assert _map_exception(e)["code"] == "INTERNAL"
