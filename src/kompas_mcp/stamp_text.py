"""Title-block (stamp) text helpers that need no COM."""

from __future__ import annotations

import re

# associative field: ^(#3~1:2)brackets=0;param=1;type=view;viewName=2;~)  ->  1:2
_FIELD_RE = re.compile(r"\^\(#\d+~(.*?)\)[^~]*~\)?")


def field_text(raw: str) -> str:
    """Visible text of a stamp cell: associative fields (scale, mass, …) are replaced by their current value."""
    return _FIELD_RE.sub(lambda m: m.group(1), raw or "")
