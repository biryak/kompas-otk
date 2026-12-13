"""Two tiers of tool descriptions (docs/perf/TOKENS.md item 3, backlog-next Б2).

A description (of a tool or of a parameter) may hold the marker MORE: the text before it is what the listing shows in
the short mode, the whole text (marker removed) is the full description — in the listing in the full mode, and always
in kompas_status(help=<tool>). One source: the full text stays in the code where it was written (after a real agent
error, as a rule); the short one is its prefix, never a rewrite.

KOMPAS_MCP_DESCRIPTIONS=short publishes the short tier; anything else (the default until the agent runs of Б2 show
the short listing works as well) the full one, byte for byte as before the marker went in.
"""

from __future__ import annotations

import copy
import os
from typing import Any

MORE = "‖"                    # «‖»: never in a description's own text (tests/unit/test_tool_help.py)
MODE_ENV = "KOMPAS_MCP_DESCRIPTIONS"
CUT = " …"                         # the visible sign that a parameter's description goes on in the help
HELP_NOTE = " More: kompas_status(help='{name}')."

_FULL: dict[str, dict[str, Any]] = {}     # tool name -> {"description": full text, "parameters": full schema}


def short_mode() -> bool:
    return os.environ.get(MODE_ENV, "").strip().lower() == "short"


def full_text(text: str | None) -> str | None:
    return None if text is None else text.replace(MORE, "")


def short_text(text: str | None) -> str | None:
    if text is None or MORE not in text:
        return text
    return text.split(MORE, 1)[0].rstrip()


def _walk(schema: Any, fn) -> Any:
    """A copy of a JSON schema with fn applied to every `description` string."""
    if isinstance(schema, list):
        return [_walk(x, fn) for x in schema]
    if not isinstance(schema, dict):
        return schema
    out: dict[str, Any] = {}
    for k, v in schema.items():
        if k == "description" and isinstance(v, str):
            out[k] = fn(v)
        elif k in ("properties", "$defs", "definitions", "patternProperties") and isinstance(v, dict):
            out[k] = {name: _walk(sub, fn) for name, sub in v.items()}   # a parameter may be called «description»
        else:
            out[k] = _walk(v, fn)
    return out


def _has_more(schema: Any) -> bool:
    found = False

    def see(text: str) -> str:
        nonlocal found
        found = found or MORE in text
        return text
    _walk(schema, see)
    return found


def publish(name: str, description: str | None, parameters: dict[str, Any]) -> tuple[str | None, dict[str, Any]]:
    """Note the full tier of a tool and return what the listing shows (description, parameters)."""
    _FULL[name] = {"description": full_text(description), "parameters": _walk(copy.deepcopy(parameters), full_text)}
    if not short_mode():
        return full_text(description), _walk(parameters, full_text)
    cut = (description is not None and MORE in description) or _has_more(parameters)

    def short_param(text: str) -> str:
        return short_text(text) + CUT if MORE in text else text
    desc = short_text(description)
    if cut:
        desc = (desc or "") + HELP_NOTE.format(name=name)
    return desc, _walk(parameters, short_param)


def help_for(name: str) -> dict[str, Any]:
    """The full description of a tool: its text and every parameter's (nested specs from $defs included)."""
    if name not in _FULL:
        raise KeyError(name)
    t = _FULL[name]
    # perf 52087c3 P3: «parameters» repeated every description the schema holds anyway (sketch_create: 7 661 B of
    # help against 4 589 B in the listing) — the schema alone (properties, required, $defs) is the whole tool
    return {"tool": name, "description": t["description"], "schema": t["parameters"]}


def tool_names() -> list[str]:
    return sorted(_FULL)
