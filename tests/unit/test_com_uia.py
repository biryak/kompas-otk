"""backends/com_uia: «Перестроить чертеж?» answered «Да» through UI Automation (Т.6, lesson 7, gap 9)."""

import json
import subprocess


def test_drawing_of_the_question():
    from kompas_mcp.backends.com_uia import drawing_of
    assert drawing_of(' Изменена модель, отображаемая в чертеже\n"asm.cdw".\nПерестроить чертеж? Да Нет') \
        == "asm.cdw"
    assert drawing_of("Перестроить чертеж?") is None


def test_the_window_handle_is_the_only_input(monkeypatch):
    from kompas_mcp.backends import com_uia
    seen = {}

    def run(args, **kw):
        seen["args"] = args
        return subprocess.CompletedProcess(args, 0, json.dumps({"text": "x", "pressed": True}).encode(), b"")
    monkeypatch.setattr(com_uia.subprocess, "run", run)
    assert com_uia.answer_rebuild_prompt(0x1B213CC) == {"text": "x", "pressed": True}
    assert seen["args"][-1] == str(0x1B213CC) and "Перестроить чертеж" in seen["args"][-2]


def test_an_unreadable_window_is_none(monkeypatch):
    from kompas_mcp.backends import com_uia

    def run(args, **kw):
        raise subprocess.TimeoutExpired(args, 20)
    monkeypatch.setattr(com_uia.subprocess, "run", run)
    assert com_uia.answer_rebuild_prompt(1) is None


def test_all_windows_go_to_one_powershell(monkeypatch):
    # perf 7f4dbfc P2: one process for every candidate window, not one each
    from kompas_mcp.backends import com_uia
    calls = []

    def run(args, **kw):
        calls.append(args)
        rows = [{"hwnd": 11, "text": "Дерево", "pressed": False}, {"hwnd": 12, "text": "q", "pressed": True}]
        return subprocess.CompletedProcess(args, 0, json.dumps(rows).encode(), b"")
    monkeypatch.setattr(com_uia.subprocess, "run", run)
    got = com_uia.answer_rebuild_prompts([11, 12])
    assert len(calls) == 1 and calls[0][-2:] == ["11", "12"] and [r["pressed"] for r in got] == [False, True]
    assert com_uia.answer_rebuild_prompts([]) == [] and len(calls) == 1


def test_the_question_of_a_specification_is_in_the_script_and_its_answer_comes_back(monkeypatch):
    """Full live run 02.12.2026: a specification's «Открыть сборку?» is answered «Нет» by the same script; the
    answer given is told apart from «Да» to «Перестроить чертеж?»."""
    from kompas_mcp.backends import com_uia
    seen = {}

    def run(args, **kw):
        seen["script"] = args[-3]
        rows = [{"hwnd": 21, "text": "… Открыть сборку? Да Нет", "pressed": True, "answer": "no"},
                {"hwnd": 22, "text": "… Перестроить чертеж? Да Нет", "pressed": True, "answer": "yes"}]
        return subprocess.CompletedProcess(args, 0, json.dumps(rows).encode(), b"")
    monkeypatch.setattr(com_uia.subprocess, "run", run)
    got = com_uia.answer_rebuild_prompts([21, 22])
    assert [r["answer"] for r in got] == ["no", "yes"]
    assert "Открыть сборку" in seen["script"] and "в спецификации" in seen["script"] and "'Нет'" in seen["script"]
