"""The tool surface a client sees — names, order, descriptions, input schemas, annotations — is pinned to a
snapshot, so a refactoring of the tool modules cannot change it unnoticed. An intended change is recorded with
`KOMPAS_UPDATE_SNAPSHOT=1 uv run pytest tests/unit/test_tool_schema_snapshot.py` and shows up in the diff.
The short tier of the descriptions (KOMPAS_MCP_DESCRIPTIONS=short, tool_help.py) has its own snapshot: where a
marker ‖ cuts a description shows up in its diff too."""

import asyncio
import json
import os
import sys
from pathlib import Path

import pytest
from mcp.client import Client

from kompas_mcp import tool_help
from kompas_mcp.policy import Policy
from kompas_mcp.server import INSTRUCTIONS, build_server
from kompas_mcp.supervisor import Supervisor

SNAPSHOT = Path(__file__).resolve().parents[1] / "snapshots" / "tools.json"
SHORT_SNAPSHOT = SNAPSHOT.with_name("tools_short.json")
# plan 10-И §10 (Р20): the opt-in instrument-making set has its own surface and its own budget
ELECTRIC_SNAPSHOT = SNAPSHOT.with_name("tools_electric.json")


async def _surface(toolsets: tuple[str, ...] = ("mechanics",)) -> dict:
    server = build_server(Policy(roots=(r"C:\fake",), toolsets=toolsets), Supervisor(backend="fake"))
    async with Client(server) as c:
        tools = (await c.list_tools()).tools
        prompts = (await c.list_prompts()).prompts
    return {"instructions": INSTRUCTIONS,
            "tools": [t.model_dump(mode="json", exclude_none=True) for t in tools],
            "prompts": [p.model_dump(mode="json", exclude_none=True) for p in prompts]}


# Python 3.13 strips the indentation of docstrings at compile time, earlier versions keep it: the descriptions
# taken from docstrings differ in whitespace there, so the snapshot is compared on 3.13+ only.
def _matches(snapshot: Path) -> None:
    toolsets = ("mechanics", "electric") if snapshot is ELECTRIC_SNAPSHOT else ("mechanics",)
    text = json.dumps(asyncio.run(_surface(toolsets)), ensure_ascii=False, indent=1, sort_keys=True) + "\n"
    if os.environ.get("KOMPAS_UPDATE_SNAPSHOT") == "1":
        snapshot.write_text(text, encoding="utf-8", newline="\n")
    assert snapshot.exists(), f"no snapshot {snapshot.name}: run once with KOMPAS_UPDATE_SNAPSHOT=1"
    assert text == snapshot.read_text(encoding="utf-8"), (
        f"the tool surface ({snapshot.name}) changed; if intended, rerun with KOMPAS_UPDATE_SNAPSHOT=1 and review "
        "the diff")


@pytest.mark.skipif(sys.version_info < (3, 13), reason="docstring indentation differs before Python 3.13")
def test_tool_surface_matches_snapshot(monkeypatch):
    monkeypatch.delenv(tool_help.MODE_ENV, raising=False)       # the full tier, whatever the shell has set
    _matches(SNAPSHOT)


@pytest.mark.skipif(sys.version_info < (3, 13), reason="docstring indentation differs before Python 3.13")
def test_short_tool_surface_matches_snapshot(monkeypatch):
    monkeypatch.setenv(tool_help.MODE_ENV, "short")
    _matches(SHORT_SNAPSHOT)


@pytest.mark.skipif(sys.version_info < (3, 13), reason="docstring indentation differs before Python 3.13")
def test_electric_tool_surface_matches_snapshot(monkeypatch):
    """The instrument-making set is pinned apart: it is opt-in and has its own budget, so its growth must not change
    the mechanics snapshot."""
    monkeypatch.delenv(tool_help.MODE_ENV, raising=False)
    _matches(ELECTRIC_SNAPSHOT)


def test_what_the_backend_takes_is_in_the_tool_schemas():
    """The backend gained arguments the tool layer did not pass on (a tool edit that silently did not apply made them
    unreachable for every client: lesson recheck E, 28.11.2026). Each one is asserted here by name."""
    tools = {t["name"]: t for t in asyncio.run(_surface())["tools"]}

    def props(name: str) -> dict:
        return tools[name]["input_schema"]["properties"]

    def enum_of(prop: dict) -> list:
        return prop.get("enum") or next((x["enum"] for x in prop.get("anyOf", ()) if "enum" in x), [])
    assert {"fixed_face", "wall_inside"} <= set(props("part_sheet_metal"))
    assert "shell" in enum_of(props("part_sheet_metal")["kind"])
    assert "swap" in props("part_fillet_chamfer") and "source" in props("part_body")
    assert "copy" in enum_of(props("part_body")["kind"])
    assert {"explode_on", "explode_off", "color", "edit_part"} <= set(enum_of(props("asm_edit")["action"]))
    assert {"color", "variables"} <= set(props("asm_edit"))
    assert "file_names" in props("export")
