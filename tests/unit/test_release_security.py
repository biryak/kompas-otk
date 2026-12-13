"""Security audit before 0.7.0 (docs/security/d055091.md): redaction of the change log and tool-layer paths,
confirmation bound to the question."""
import asyncio
from types import SimpleNamespace

from kompas_mcp.confirm import KEY, ask_user
from kompas_mcp.redact import Redactor


def test_session_log_and_paths_are_redacted():
    r = Redactor(True)
    log = {"changes": [{"method": "drw_set_stamp", "before": {"developer": "Петров"},
                        "after": {"developer": "Иванов"}, "saved_to": "C:/Users/ivanov/a.cdw"}]}
    out = str(r.redact(log))
    assert "Петров" not in out and "Иванов" not in out and "ivanov" not in out
    for key in ("root", "exported", "xlsx", "path"):
        assert "ivanov" not in r.redact("C:/Users/ivanov/x", key)


def _ctx(state, answer):
    caps = SimpleNamespace(elicitation=object())
    resp = SimpleNamespace(action="accept", content={"confirm": True})
    return SimpleNamespace(client_capabilities=caps, protocol_version="2026-07-28",
                           input_responses={KEY: resp} if answer else None, request_state=state)


def test_confirmation_is_bound_to_the_question():
    first = asyncio.run(ask_user(_ctx(None, False), "Вписать: Иванов?"))
    state = first.request_state
    assert asyncio.run(ask_user(_ctx(state, True), "Вписать: Иванов?")) == "elicitation"
    again = asyncio.run(ask_user(_ctx(state, True), "Вписать: Петров?"))   # old answer, other values
    assert again != "elicitation" and again.request_state != state


def test_component_file_paths_are_redacted():
    r = Redactor(True)
    res = {"component": {"name": "Вал", "file": "C:/Users/ivanov/Вал.m3d", "linked": True},
           "components": [{"file": "C:/Users/ivanov/Корпус.m3d"}], "import": {"cleared_marking": "Open CASCADE"}}
    out = str(r.redact(res))
    assert "ivanov" not in out and "Open CASCADE" not in out
    assert r.unredact(r.redact(res)) == res
