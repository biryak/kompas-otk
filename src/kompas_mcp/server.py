"""MCP server (PLAN §5). Static tool set chosen by profile at start-up; deterministic order."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from importlib import resources

from mcp.server import MCPServer

from . import __version__
from .app import App
from .policy import Policy, load_policy
from .supervisor import Supervisor

INSTRUCTIONS = resources.files("kompas_mcp.data").joinpath("server_instructions.md").read_text(encoding="utf-8")


def build_server(policy: Policy | None = None, supervisor: Supervisor | None = None) -> MCPServer:
    """The registration order below is the order of the tool list the client sees (pinned by the snapshot test)."""
    from .prompts import register_prompts
    from .resources import register_resources
    from .tools_asm import register_asm_tools
    from .tools_core import register_core_tools
    from .tools_docs import register_doc_tools, register_set_check
    from .tools_drawing import register_drawing_edit_tools, register_drawing_tools
    from .tools_electric import register_electric_tools
    from .tools_export import register_export_tool
    from .tools_part import register_part_tools
    from .tools_part_edit import register_part_edit_tools
    from .tools_spec import register_spec_tools

    policy = policy or load_policy()
    app = App(policy, supervisor or Supervisor(backend="com"))

    @asynccontextmanager
    async def lifespan(_server: MCPServer) -> AsyncIterator[App]:
        try:
            yield app
        finally:
            await app.sup.close()

    mcp = MCPServer(name="kompas-mcp", title="KOMPAS-3D", version=__version__, instructions=INSTRUCTIONS,
                    lifespan=lifespan)

    register_core_tools(mcp, app)
    if policy.profile != "read-only":
        register_part_tools(mcp, app)
        register_part_edit_tools(mcp, app)
        register_doc_tools(mcp, app)
        register_drawing_tools(mcp, app)
        register_spec_tools(mcp, app)
        register_set_check(mcp, app)
        register_drawing_edit_tools(mcp, app)
        register_export_tool(mcp, app)
        register_asm_tools(mcp, app)
        if "electric" in policy.toolsets:      # plan 10-И §10 (Р20): a separate set with its own budget
            register_electric_tools(mcp, app)
    register_prompts(mcp)
    register_resources(mcp, app)
    # docs/perf/TOKENS.md item 1: no automatic titles and null wrappers in tools/list (−13,8 KB per request); the
    # pydantic model of each tool still checks the arguments and takes null
    from .schema_slim import slim_schema
    from .tool_help import publish
    for tool in mcp._tool_manager.list_tools():
        # two tiers (tool_help.py, backlog-next Б2): the listing shows the short or the full one, the help the full
        tool.description, tool.parameters = publish(tool.name, tool.description, slim_schema(tool.parameters))
        # perf 2271c17: an unknown argument was dropped silently — `dept` for `depth` ran with the default depth.
        # The arguments model refuses it now (the published schema was built above and stays as it is)
        model = tool.fn_metadata.arg_model
        model.model_config["extra"] = "forbid"
        model.model_rebuild(force=True)

    mcp.kompas_app = app  # type: ignore[attr-defined]  # for tests / diagnostics
    return mcp
