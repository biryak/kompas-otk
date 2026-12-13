"""Contract tests: every API7 name the COM backend uses must exist in each supported TLB snapshot.
Runs without KOMPAS (snapshots are produced by tools/tlb_snapshot.py on a machine with KOMPAS)."""

import ast
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
API_USES_SRC = ROOT / "src" / "kompas_mcp" / "backends" / "api_uses.py"
# every COM module of the backend: a new com_*.py is checked without being listed here
COM_FILES = sorted(API_USES_SRC.parent.glob("com*.py"))
SNAPSHOTS = sorted((ROOT / "tests" / "contracts").glob("v*.json"))


def _api_uses() -> list[str]:
    tree = ast.parse(API_USES_SRC.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "API_USES" for t in node.targets):
            return list(ast.literal_eval(node.value))
    raise AssertionError("API_USES not found")


@pytest.fixture(scope="module", params=SNAPSHOTS, ids=lambda p: p.stem)
def api7(request):
    return json.loads(request.param.read_text(encoding="utf-8"))["libs"]["api7"]["types"]


def test_snapshots_exist():
    if not SNAPSHOTS:
        pytest.skip("no TLB snapshots in tests/contracts (regenerate with tools/tlb_snapshot.py on a KOMPAS machine)")


def test_every_used_member_exists(api7):
    missing = [u for u in _api_uses()
               if u.split(".")[0] not in api7 or u.split(".")[1] not in api7[u.split(".")[0]].get("members", {})]
    assert not missing, f"members missing in this KOMPAS version: {missing}"


def test_every_cast_interface_is_declared_and_exists(api7):
    src = "\n".join(f.read_text(encoding="utf-8") for f in COM_FILES)
    casts = set(re.findall(r'(?:try_)?cast\([^,]+,\s*"(I\w+)"', src))
    declared = {u.split(".")[0] for u in _api_uses()}
    assert casts <= set(api7), f"unknown interfaces: {casts - set(api7)}"
    undeclared = casts - declared - {"IKompasDocument2D"}
    assert not undeclared, f"interfaces cast but not listed in API_USES: {undeclared}"
