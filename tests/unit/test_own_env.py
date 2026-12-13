"""Crash J (30.11): an own KOMPAS started with the MCP SDK's 12 default variables died in the WPF font cache. The
launch completes the environment with the user's own block and never overwrites what is set."""
import sys

import pytest

from kompas_mcp.backends.com_own import complete_windows_env

SDK_DEFAULT = ["APPDATA", "HOMEDRIVE", "HOMEPATH", "LOCALAPPDATA", "PATH", "PROCESSOR_ARCHITECTURE", "SYSTEMDRIVE",
               "SYSTEMROOT", "TEMP", "USERNAME", "USERPROFILE"]


def _stripped(monkeypatch=None):
    import os
    return {k: v for k, v in os.environ.items() if k.upper() in SDK_DEFAULT}


@pytest.mark.skipif(sys.platform != "win32", reason="Windows environment block")
def test_missing_variables_are_added_and_set_ones_kept():
    env = _stripped()
    env["PATH"] = "kept"
    added = complete_windows_env(env)
    names = {k.upper() for k in env}
    assert {"WINDIR", "PROGRAMDATA", "ALLUSERSPROFILE", "PUBLIC"} <= names, sorted(names)
    assert env["PATH"] == "kept" and "PATH" not in {a.upper() for a in added}


def test_fallback_without_pywin32_makes_the_well_known_ones(monkeypatch):
    import builtins
    real = builtins.__import__

    def deny(name, *a, **k):
        if name.startswith("win32"):
            raise ImportError(name)
        return real(name, *a, **k)
    monkeypatch.setattr(builtins, "__import__", deny)
    env = {"SYSTEMROOT": r"D:\Windows"}
    complete_windows_env(env)
    assert env["WINDIR"] == r"D:\Windows" and env["ProgramData"] == r"D:\ProgramData" and env["PUBLIC"].startswith("D:")


def test_own_kompas_quits_first_when_the_worker_stdin_closes(monkeypatch):
    """CRASHES.md item 15: the SDK client kills the tree 2 s after EOF; the own KOMPAS (not in the tree) must have
    quit by then: documents closed without saving, Quit, no lock."""
    from kompas_mcp.backends import com_own
    calls: list[str] = []

    class Doc:
        def Close(self, mode):
            calls.append(f"close{mode}")

    class Docs:
        Count = 2

        def Item(self, i):
            return Doc()

    class App:
        Documents = Docs()

        def Quit(self):
            calls.append("quit")
    monkeypatch.setattr(com_own, "_OWN", [(App(), None, 1, None)])
    taken: list[float] = []

    class Lock:
        def __enter__(self):
            calls.append("lock")

        def __exit__(self, *e):
            calls.append("unlock")
    monkeypatch.setattr(com_own, "_lifecycle", lambda d, timeout_s=180.0: (taken.append(timeout_s), Lock())[1])
    monkeypatch.setattr(com_own, "own_dir", lambda: None)
    com_own.quit_own_fast()
    assert calls == ["lock", "close0", "close0", "quit", "unlock"] and com_own._OWN == [] and taken == [0.8]
    # the lock stays taken: quit anyway
    calls.clear()
    monkeypatch.setattr(com_own, "_OWN", [(App(), None, 1, None)])

    def stuck(d, timeout_s=180.0):
        raise TimeoutError("lock")
    monkeypatch.setattr(com_own, "_lifecycle", stuck)
    com_own.quit_own_fast()
    assert calls == ["close0", "close0", "quit"] and com_own._OWN == []
    com_own.quit_own_fast()                       # nothing left: nothing happens


def test_own_kompas_held_by_a_box_is_ended(monkeypatch, tmp_path):
    """Pass 59, group B: after --stop the own KOMPAS stayed 60 s on «Перестроить чертеж?» (Close and Quit wait on a
    box) and was killed by hand. A box open before the quit: no COM call, that process is ended; a box that comes up
    after the Quit: ended too; leaving with no box: left alone; WER writing a dump: never ended."""
    from kompas_mcp.backends import com_own
    calls: list[str] = []

    class Docs:
        Count = 1

        def Item(self, i):
            class D:
                def Close(self, mode):
                    calls.append("close")
            return D()

    class App:
        Documents = Docs()

        def Quit(self):
            calls.append("quit")

    alive = {"v": True}
    box = {"v": True}
    monkeypatch.setattr(com_own, "_lifecycle", lambda d, timeout_s=180.0: (_ for _ in ()).throw(TimeoutError()))
    monkeypatch.setattr(com_own, "own_dir", lambda: tmp_path)
    monkeypatch.setattr(com_own, "_same", lambda pid, created: alive["v"])
    monkeypatch.setattr(com_own, "_modal_up", lambda pid: box["v"])
    monkeypatch.setattr(com_own, "_wer_on", lambda pid: False)
    monkeypatch.setattr(com_own, "_gone", lambda pid, created, wait_s: True)
    monkeypatch.setattr(com_own, "QUIT_HOLD_S", 0.2)
    monkeypatch.setattr(com_own, "_end", lambda pid: (calls.append(f"end{pid}"), alive.update(v=False)))
    (tmp_path / "7.json").write_text("{}", encoding="utf-8")

    monkeypatch.setattr(com_own, "_OWN", [(App(), None, 7, 1.0)])         # a box before the quit
    com_own.quit_own_fast()
    assert calls == ["end7"] and not (tmp_path / "7.json").exists()

    calls.clear()
    alive["v"], box["v"] = True, False
    app = App()

    def quit_then_box():
        calls.append("quit")
        box["v"] = True                                                     # «Сохранить изменения?» after Quit
    app.Quit = quit_then_box
    monkeypatch.setattr(com_own, "_OWN", [(app, None, 8, 1.0)])
    com_own.quit_own_fast()
    assert calls == ["close", "quit", "end8"] and app.HideMessage == 2

    calls.clear()
    alive["v"], box["v"] = True, False                                      # still leaving, no box: left alone
    monkeypatch.setattr(com_own, "_OWN", [(App(), None, 9, 1.0)])
    t0 = __import__("time").monotonic()
    com_own.quit_own_fast()
    assert calls == ["close", "quit"] and __import__("time").monotonic() - t0 < 0.8

    calls.clear()
    alive["v"], box["v"] = True, True                                       # WER writes its dump: not ended
    monkeypatch.setattr(com_own, "_wer_on", lambda pid: True)
    monkeypatch.setattr(com_own, "_OWN", [(App(), None, 10, 1.0)])
    com_own.quit_own_fast()
    assert calls == []


def test_own_kompas_closes_documents_within_a_budget_then_quits(monkeypatch):
    """Pass 61 (group A): 12 documents took 14.6 s to close one by one, the --serve supervisor killed the worker at
    10 s before Quit and the own KOMPAS lived on. Closing stops at CLOSE_BUDGET_S; Quit is always sent."""
    import time

    from kompas_mcp.backends import com_own
    calls: list[str] = []

    class Docs:
        Count = 10

        def Item(self, i):
            class D:
                def Close(self, mode):
                    time.sleep(0.03)  # perf-ok: a slow Close of KOMPAS, imitated (5 × 0.03 s at most)
                    calls.append("close")
            return D()

    class App:
        Documents = Docs()

        def Quit(self):
            calls.append("quit")
    monkeypatch.setattr(com_own, "_OWN", [(App(), None, 11, None)])
    monkeypatch.setattr(com_own, "_lifecycle", lambda d, timeout_s=180.0: (_ for _ in ()).throw(TimeoutError()))
    monkeypatch.setattr(com_own, "own_dir", lambda: None)
    monkeypatch.setattr(com_own, "_modal_up", lambda pid: False)
    monkeypatch.setattr(com_own, "CLOSE_BUDGET_S", 0.05)
    com_own.quit_own_fast()
    assert calls[-1] == "quit" and 1 <= calls.count("close") <= 4, calls
