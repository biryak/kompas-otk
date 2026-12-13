"""tests/areas.py stays complete: every live test module and every source file has its areas
(docs/perf/TESTS.md, item 1), so scripts/affected_tests.py never silently skips a live test."""

from pathlib import Path

from areas import ALL, MODULE_AREAS, SOURCE_AREAS, areas_for

ROOT = Path(__file__).resolve().parents[2]


def test_every_live_module_has_areas():
    mods = {p.stem for p in (ROOT / "tests" / "integration").glob("test_*.py")}
    assert mods == set(MODULE_AREAS)


def test_every_source_file_has_areas():
    src = ROOT / "src" / "kompas_mcp"
    files = {p.relative_to(src).as_posix() for p in src.rglob("*") if p.is_file() and "__pycache__" not in p.parts}
    assert files - set(SOURCE_AREAS) == set()


def test_areas_for():
    assert areas_for(["docs/release-notes.md", "tests/unit/test_core.py"]) == set()
    assert areas_for(["src/kompas_mcp/findings_ru.py"]) == {"review"}
    assert areas_for(["src/kompas_mcp/backends/com_docs.py"]) >= {"drawing", "spec"}
    assert areas_for(["src/kompas_mcp/new_module.py"]) == set(ALL)        # unknown -> everything
    assert areas_for(["tests/integration/test_v19_eskd.py"]) == {"drawing", "review"}
