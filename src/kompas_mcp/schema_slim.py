"""The published input schemas without what the model does not need (docs/perf/TOKENS.md «Обновление 21.11.2026»,
item 1: −13,8 KB of tools/list in every request, the text the model reads is not changed):

- the automatic `title` of every parameter and schema (it repeats the parameter name);
- `anyOf: [X, {"type": "null"}]` of an optional parameter -> X, and `default: null`: that a parameter is optional
  is said by `required`.

The server still takes null: arguments are checked by the pydantic model of the tool, not by the published schema.
"""

from __future__ import annotations

from typing import Any

_NULL = {"type": "null"}


def slim_schema(schema: Any) -> Any:
    """A slimmed copy of a JSON schema (the input is not changed)."""
    return _schema(schema)


def _schema(s: Any) -> Any:
    if isinstance(s, list):
        return [_schema(x) for x in s]
    if not isinstance(s, dict):
        return s
    out: dict[str, Any] = {}
    for k, v in s.items():
        if k == "title" and isinstance(v, str):
            continue                                   # the schema's own automatic title
        if k == "default" and v is None:
            continue
        if k in ("properties", "$defs", "definitions", "patternProperties") and isinstance(v, dict):
            out[k] = {name: _schema(sub) for name, sub in v.items()}   # names are kept, even one called «title»
        elif k in ("anyOf", "oneOf") and isinstance(v, list) and _NULL in v and len(v) > 1:
            alts = [_schema(x) for x in v if x != _NULL]
            if len(alts) == 1 and isinstance(alts[0], dict):
                for mk, mv in alts[0].items():      # X itself; the keys of the outer schema win
                    out.setdefault(mk, mv)
            else:
                out[k] = alts
        else:
            out[k] = _schema(v)
    return out
