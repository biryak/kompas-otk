"""Record / replay of real KOMPAS responses (PLAN §11). Lets CI exercise the full server stack against
answers captured from a live KOMPAS, without KOMPAS.

Record:  KOMPAS_MCP_RECORD=<file.jsonl> on a live run -> the worker appends {method, params, result|error}.
Replay:  backend "replay" with KOMPAS_MCP_CASSETTE=<file.jsonl>. Requests are matched by (method, params)
         in order of first unused match. Connection generations inside handles are normalised to {GEN}."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from ..errors import Code, KompasMcpError

_GEN_RE = re.compile(r"\b(doc|obj|topo):\d+:")


def _scrub(text: str) -> str:
    """Cassettes are committed: strip the user's profile path and account name."""
    home = os.path.expanduser("~")
    user = os.environ.get("USERNAME") or os.path.basename(home)
    for needle, repl in ((home.replace("\\", "\\\\"), "%USERPROFILE%"), (home, "%USERPROFILE%")):
        text = text.replace(needle, repl)
    if user and len(user) > 2:
        text = re.sub(re.escape(user), "<user>", text, flags=re.I)
    return text


def normalise(obj: Any) -> Any:
    return json.loads(_GEN_RE.sub(lambda m: f"{m[1]}:{{GEN}}:", json.dumps(obj, ensure_ascii=False)))


def localise(obj: Any, gen: int) -> Any:
    return json.loads(json.dumps(obj, ensure_ascii=False).replace("{GEN}", str(gen)))


def record(path: str, method: str, params: dict[str, Any], *, result: Any = None,
           error: dict[str, Any] | None = None) -> None:
    rec: dict[str, Any] = {"method": method, "params": normalise(params)}
    if error is not None:
        rec["error"] = normalise(error)
    else:
        rec["result"] = normalise(result)
    with open(path, "a", encoding="utf-8") as f:
        f.write(_scrub(json.dumps(rec, ensure_ascii=False)) + "\n")


class ReplayBackend:
    name = "replay"

    def __init__(self, gen: int, cassette: str | None = None):
        self.gen = gen
        path = Path(cassette or os.environ["KOMPAS_MCP_CASSETTE"])
        self.tape = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
        self.used = [False] * len(self.tape)

    def __getattr__(self, method: str):
        if method.startswith("_"):
            raise AttributeError(method)

        def play(**params: Any) -> Any:
            key = normalise(params)
            for i, rec in enumerate(self.tape):
                if not self.used[i] and rec["method"] == method and rec["params"] == key:
                    self.used[i] = True
                    if "error" in rec:
                        raise KompasMcpError.from_dict(localise(rec["error"], self.gen))
                    out = localise(rec["result"], self.gen)
                    if isinstance(out, dict):
                        out["backend"] = "replay"
                    return out
            raise KompasMcpError(Code.CAPABILITY_MISSING, f"replay: no recorded answer for {method}",
                                 details={"params": key})
        return play
