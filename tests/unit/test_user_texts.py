"""Protocol 62 (lesson 34, B08 / B21 / B23): answers said «protocol 56», «s81», «lesson 14 step 8.24» — our own
references, meaningless to the user. No string a backend or tool returns carries them (docstrings and comments may)."""
import ast
import re
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src" / "kompas_mcp"
INTERNAL = re.compile(r"\bprotocol \d+|\bs\d{2,3}[a-z]?\b(?![./])|\blesson \d+ step|\bperf [0-9a-f]{7}\b")


def _docstrings(tree: ast.AST) -> set[int]:
    ids = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                ids.add(id(first.value))
    return ids


def test_no_internal_reference_in_a_user_text():
    bad = []
    for f in sorted(SRC.rglob("*.py")):
        tree = ast.parse(f.read_text(encoding="utf-8"))
        skip = _docstrings(tree)
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in skip:
                m = INTERNAL.search(node.value)
                if m:
                    bad.append(f"{f.relative_to(SRC)}:{node.lineno}: {m.group(0)!r} in {node.value[:60]!r}")
    assert not bad, "internal references in user texts:\n" + "\n".join(bad)
