"""scripts/precommit.py stops a commit only on the findings the perf audit lists under «Блокирует коммит» of
docs/perf/OPEN.md (owner, 02.12.2026): P3 and the watch-items of the other sections do not stop it."""

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _blocking():
    spec = importlib.util.spec_from_file_location("precommit", ROOT / "scripts" / "precommit.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.blocking


HEAD = "# Открытые замечания\n\n## Блокирует коммит\n\n<!-- правило\n- не пункт, а пример в комментарии -->\n\n"
TAIL = "\n## P2 — следить\n\n1. падение G — ждём следующего случая\n\n## P3\n\n- мелочь\n"


def test_an_empty_gate_section_lets_the_commit_through():
    blocking = _blocking()
    assert blocking(HEAD + "нет\n" + TAIL) == []
    assert blocking("# no such section\n\n## P3\n\n- x\n") == []
    assert blocking("") == []


def test_items_of_the_gate_section_stop_the_commit_and_other_sections_do_not():
    blocking = _blocking()
    got = blocking(HEAD + "- P1 abc1234: Close(0) выбрасывает правки пользователя\n2. P2 def5678: тест падает\n" + TAIL)
    assert got == ["- P1 abc1234: Close(0) выбрасывает правки пользователя", "2. P2 def5678: тест падает"]


def test_the_gate_section_ends_at_the_next_heading():
    blocking = _blocking()
    assert blocking("## Блокирует коммит\n\nнет\n\n## P3\n\n- x\n## Блокирует коммит (старое)\n- y\n") == []
