"""protocol 45: MODAL_DIALOG named no window — KOMPAS's «Сохранить изменения в документе …?» is a WPF box, Win32 reads
no text from it; the text UI Automation read once is kept and shown by modal_dialog()."""
from types import SimpleNamespace

from kompas_mcp.backends import com as com_mod
from kompas_mcp.backends.com import ComBackend

MAIN, BOX = 100, 200


def _backend(monkeypatch, box_text):
    be = ComBackend.__new__(ComBackend)
    be._app = SimpleNamespace(MainWindowHandle=MAIN)
    be._box_text = box_text
    gui = SimpleNamespace(
        IsWindowEnabled=lambda h: h != MAIN,
        EnumWindows=lambda cb, x: cb(BOX, x),
        IsWindowVisible=lambda h: True,
        GetWindow=lambda h, c: MAIN,
        GetWindowText=lambda h: "",
        GetClassName=lambda h: "HwndWrapper[DefaultDomain;;x]",
        EnumChildWindows=lambda h, cb, x: None, error=OSError)
    monkeypatch.setattr(com_mod, "win32gui", gui)
    monkeypatch.setattr(com_mod, "win32process", SimpleNamespace(GetWindowThreadProcessId=lambda h: (0, 7)))
    return be


def test_wpf_box_text_is_shown(monkeypatch):
    be = _backend(monkeypatch, {BOX: 'Сохранить изменения в документе "a.a3d"?'})
    got = be.modal_dialog()
    assert got["windows"][0]["text"] == ['Сохранить изменения в документе "a.a3d"?']


def test_wpf_box_without_cached_text_has_none(monkeypatch):
    got = _backend(monkeypatch, {}).modal_dialog()
    assert "text" not in got["windows"][0]


def test_ui_event_goes_to_the_audit_file(monkeypatch, tmp_path):
    import json

    from kompas_mcp.audit import write_ui_event
    monkeypatch.setenv("KOMPAS_MCP_AUDIT_DIR", str(tmp_path))
    write_ui_event("rebuild_box_answered_yes", drawings=["a.cdw"])
    rec = json.loads(next(tmp_path.glob("audit-*.jsonl")).read_text(encoding="utf-8").splitlines()[0])
    assert rec["method"] == "ui:rebuild_box_answered_yes" and rec["params"] == {"drawings": ["a.cdw"]}


def test_an_empty_wpf_read_is_read_once_more(monkeypatch):
    """protocol 52 (Y58 [2]): the box was read before WPF drew it — MODAL_DIALOG named no text. _guard_modal reads
    once more after a moment and names the question it got then."""
    import pytest

    from kompas_mcp.errors import KompasMcpError
    be = _backend(monkeypatch, {})
    reads = []

    def answer():
        reads.append(1)
        if len(reads) == 2:                      # the second read finds the drawn question
            be._box_text[BOX] = 'Сохранить изменения в документе "b.m3d"?'
        return []
    be._answer_rebuild_boxes = answer
    monkeypatch.setattr(com_mod.time, "sleep", lambda s: None)
    with pytest.raises(KompasMcpError, match="Сохранить изменения"):
        be._guard_modal()
    assert len(reads) == 2


def test_a_rebuild_answered_during_a_call_is_named_in_its_answer():
    """Protocol 54 (A57 / A58): the guard answered «Перестроить чертеж?» «Да» and the answer said nothing."""
    from types import SimpleNamespace

    from kompas_mcp.worker import _say_rebuilt
    be = SimpleNamespace(_rebuild_answered=["old.cdw"])
    res: dict = {"ok": True}
    be._rebuild_answered.append("probe.cdw")
    _say_rebuilt(be, 1, res)
    assert "probe.cdw" in res["warnings"][0] and "old.cdw" not in res["warnings"][0]
    quiet: dict = {"rebuilt_in_memory": ["probe.cdw"]}
    _say_rebuilt(be, 1, quiet)
    assert "warnings" not in quiet


def test_an_unknown_key_is_named_without_our_method():
    """Protocol 63 (lesson 1, A52 [3]): «DisplayOps.doc_display() got an unexpected keyword argument 'thread_view'»."""
    from kompas_mcp.worker import _map_exception

    e = TypeError("DisplayOps.doc_display() got an unexpected keyword argument 'thread_view'")
    r = _map_exception(e)
    assert r["code"] == "VALIDATION" and r["message"] == "unknown key 'thread_view'", r


def test_a_box_answered_without_a_drawing_rebuilt_lets_the_call_go_on(monkeypatch):
    """Full live run 02.12.2026: a specification's «Открыть сборку?» is answered «Нет» — no drawing is rebuilt, so
    the answer has no drawings to return; the guard reads the windows again all the same and does not stop the call
    on a box that is gone."""
    be = _backend(monkeypatch, {})
    box = {"open": True}
    monkeypatch.setattr(com_mod.win32gui, "IsWindowEnabled", lambda h: h != MAIN or not box["open"], raising=False)

    def answer():
        box["open"] = False
        return []
    be._answer_rebuild_boxes = answer
    be._guard_modal()                                      # no MODAL_DIALOG


def test_the_answers_of_the_boxes_are_sorted_by_the_question(monkeypatch):
    """«Да» to «Перестроить чертеж?» names its drawing; «Нет» to a specification's «Открыть сборку?» is counted
    apart, and both go to the audit."""
    from kompas_mcp.backends import com_uia
    be = _backend(monkeypatch, {})
    be._not_rebuild_box, be._rebuild_answered, be._assembly_not_opened = set(), [], []
    gui = com_mod.win32gui
    gui.IsWindow = lambda h: True
    gui.GetWindowRect = lambda h: (0, 0, 400, 150)
    events = []
    monkeypatch.setattr("kompas_mcp.audit.write_ui_event", lambda e, **kw: events.append((e, kw)))
    monkeypatch.setattr(com_uia, "answer_rebuild_prompts", lambda hs: [
        {"hwnd": BOX, "text": 'Изменена модель, отображаемая в чертеже "a.cdw". Перестроить чертеж?',
         "pressed": True, "answer": "yes"},
        {"hwnd": BOX + 1, "text": "Для обновления данных в спецификации … Открыть сборку?", "pressed": True,
         "answer": "no"}])
    assert be._answer_rebuild_boxes() == ["a.cdw"]
    assert be._rebuild_answered == ["a.cdw"] and len(be._assembly_not_opened) == 1
    assert [e for e, _ in events] == ["rebuild_box_answered_yes", "open_assembly_box_answered_no"]


def test_a_declined_question_of_a_specification_is_named_in_the_answer():
    from types import SimpleNamespace

    from kompas_mcp.worker import _say_not_opened
    be = SimpleNamespace(_assembly_not_opened=["old"])
    res: dict = {"ok": True}
    _say_not_opened(be, 1, res)
    assert "warnings" not in res
    be._assembly_not_opened.append("new")
    _say_not_opened(be, 1, res)
    assert "Открыть сборку?" in res["warnings"][0] and "«Нет»" in res["warnings"][0]
