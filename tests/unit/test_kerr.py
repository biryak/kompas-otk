"""Protocol 60 (B75): a refusal carried KOMPAS's last error «Успешное завершение» as its reason."""
import types

from kompas_mcp.backends.com import ComBackend


def _be(code: int, text: str) -> ComBackend:
    be = object.__new__(ComBackend)
    be.app = lambda: types.SimpleNamespace(KompasError=types.SimpleNamespace(Code=code, Description=text))
    return be


def test_a_success_code_is_not_given_as_the_reason():
    assert _be(0, "Успешное завершение")._kerr() == {
        "code": 0, "description": "KOMPAS gave no reason (its last error reads «success»)"}
    assert _be(54, "Невозможно выполнить операцию")._kerr() == {"code": 54,
                                                               "description": "Невозможно выполнить операцию"}


def test_an_assembly_rebuild_box_gets_its_own_hint():
    """Protocol 63 (lesson 30): «Перестроить сборку?» got the hint about a drawing's views."""
    import pytest

    from kompas_mcp.errors import KompasMcpError
    be = object.__new__(ComBackend)
    box = {"windows": [{"title": "КОМПАС-3D", "class": "#32770", "text": ["Перестроить сборку?"]}]}
    be.modal_dialog = lambda: box
    be._answer_rebuild_boxes = lambda: []
    with pytest.raises(KompasMcpError) as e:
        be._guard_modal()
    assert "assembly" in e.value.hint and "drawing" not in e.value.hint, e.value.hint


def test_click_sent_reads_the_first_element_of_the_sendmessagetimeout_answer():
    """SendMessageTimeout: pywin32 returns (ret, lresult); ret is nonzero when the message went through and lresult is
    the window proc's own answer (BM_CLICK answers 0). ERROR_TIMEOUT means a stuck UI thread — no click."""
    from kompas_mcp.backends.com import click_sent
    assert click_sent((1, 0), 0) is True          # delivered; the proc's 0 is not the flag
    assert click_sent((0, 0), 0) is False         # not delivered
    assert click_sent(1, 0) is True               # a plain int answer
    assert click_sent(0, 0) is False
    assert click_sent((1, 0), 1460) is False      # ERROR_TIMEOUT somewhere on the way
    assert click_sent(None, 0) is False
