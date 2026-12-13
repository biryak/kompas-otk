"""KOMPAS_MCP_LAUNCH=own (spike s76): the register of KOMPAS instances that parallel live tests start — what attach
mode ignores, what is forgotten, which orphan is ended, and that a reused pid is never taken for ours (perf 7eb28b5
P1: the user's KOMPAS must not be ended)."""
import json

from kompas_mcp.backends import com_own


def _setup(tmp_path, monkeypatch, procs):
    """procs: pid -> (creation time, image) of running processes; creation time "unknown" = cannot be read."""
    monkeypatch.setattr(com_own, "own_dir", lambda: tmp_path)
    monkeypatch.setattr(com_own, "_created", lambda pid: procs.get(pid, (None, ""))[0])

    def probe(pid):
        if pid not in procs:
            return com_own.GONE, None
        t = procs[pid][0]
        return (com_own.UNKNOWN, None) if t == "unknown" else (None, t)
    monkeypatch.setattr(com_own, "_probe", probe)
    monkeypatch.setattr(com_own, "_image", lambda pid: procs.get(pid, (None, ""))[1])
    ended = []
    monkeypatch.setattr(com_own, "_end", lambda pid: ended.append(pid))
    return ended


def _note(tmp_path, pid, created, owner, owner_created):
    (tmp_path / f"{pid}.json").write_text(json.dumps({"created": created, "owner": owner,
                                                      "owner_created": owner_created}), encoding="utf-8")


def test_ours_kept_gone_forgotten_orphan_ended_only_in_own_mode(tmp_path, monkeypatch):
    procs = {100: (10.0, "KOMPAS.exe"), 200: (20.0, "KOMPAS.exe"), 7: (5.0, "python.exe")}
    ended = _setup(tmp_path, monkeypatch, procs)
    _note(tmp_path, 100, 10.0, 7, 5.0)          # ours, its starter runs
    _note(tmp_path, 200, 20.0, 9001, 6.0)       # its starter died: an orphan
    _note(tmp_path, 300, 30.0, 7, 5.0)          # KOMPAS gone
    assert com_own.own_pids() == {100, 200}     # attach mode: the orphan is left out, not ended
    assert ended == []
    assert (tmp_path / "300.json").exists()     # perf 7269e32 P3: a reader does not tidy
    assert com_own.own_pids(end_orphans=True) == {100}
    assert ended == [200]
    assert sorted(p.name for p in tmp_path.iterdir()) == ["100.json"]


def test_a_reused_pid_is_never_ours(tmp_path, monkeypatch):
    # the noted KOMPAS ended without its note; Windows gave the pid to the user's new KOMPAS / another program
    procs = {100: (99.0, "KOMPAS.exe"), 101: (50.0, "notepad.exe")}
    ended = _setup(tmp_path, monkeypatch, procs)
    _note(tmp_path, 100, 10.0, 9001, 6.0)
    _note(tmp_path, 101, 50.0, 9001, 6.0)       # same creation time but not KOMPAS
    assert com_own.own_pids(end_orphans=True) == set()
    assert ended == [] and list(tmp_path.iterdir()) == []


def test_a_reused_owner_pid_does_not_keep_an_orphan(tmp_path, monkeypatch):
    procs = {100: (10.0, "KOMPAS.exe"), 7: (77.0, "explorer.exe")}     # pid 7 is another process now
    ended = _setup(tmp_path, monkeypatch, procs)
    _note(tmp_path, 100, 10.0, 7, 5.0)
    assert com_own.own_pids(end_orphans=True) == set() and ended == [100]


def test_a_note_that_cannot_be_read_back_is_kept_and_counted_ours(tmp_path, monkeypatch):
    """perf 7269e32 P3: OpenProcess refused (access denied) is not «gone» — the note stays, the instance is ours,
    nothing is ended, even with end_orphans."""
    procs = {100: ("unknown", "KOMPAS.exe"), 7: ("unknown", "python.exe")}
    ended = _setup(tmp_path, monkeypatch, procs)
    _note(tmp_path, 100, 10.0, 7, 5.0)
    assert com_own.own_pids(end_orphans=True) == {100}
    assert ended == [] and (tmp_path / "100.json").exists()


def test_an_unreadable_note_still_names_its_instance(tmp_path, monkeypatch):
    """perf 3f1a9b8: a half-written / held note — the pid from its name, a live KOMPAS.exe is ours; a pid of
    another program or a gone one is not."""
    procs = {100: (10.0, "KOMPAS.exe"), 101: (11.0, "notepad.exe")}
    _setup(tmp_path, monkeypatch, procs)
    for pid in (100, 101, 102):
        (tmp_path / f"{pid}.json").write_text("{", encoding="utf-8")
    assert com_own.own_pids() == {100}


def test_the_note_is_replaced_while_a_reader_holds_it(tmp_path, monkeypatch):
    calls = []
    real = com_own.os.replace

    def flaky(a, b):
        calls.append(1)
        if len(calls) < 3:
            raise PermissionError("held")
        real(a, b)
    monkeypatch.setattr(com_own.os, "replace", flaky)
    com_own._write_json(tmp_path / "1.json", {"x": 1})
    assert json.loads((tmp_path / "1.json").read_text(encoding="utf-8")) == {"x": 1} and len(calls) == 3


def test_mode_is_attach_unless_asked(monkeypatch):
    monkeypatch.delenv("KOMPAS_MCP_LAUNCH", raising=False)
    assert com_own.launch_mode() == "attach"
    monkeypatch.setenv("KOMPAS_MCP_LAUNCH", "Own")
    assert com_own.launch_mode() == "own"


def test_a_launch_in_progress_is_seen_until_its_launcher_dies(tmp_path, monkeypatch):
    import time
    procs = {7: (5.0, "python.exe")}
    _setup(tmp_path, monkeypatch, procs)
    now = time.time()
    (tmp_path / "launching-7.json").write_text(json.dumps({"owner": 7, "owner_created": 5.0, "since": now}),
                                               encoding="utf-8")
    (tmp_path / "launching-8.json").write_text(json.dumps({"owner": 8, "owner_created": 6.0, "since": now - 5}),
                                               encoding="utf-8")                   # its launcher is gone
    assert com_own.launching_since() == now
    assert len(list(tmp_path.iterdir())) == 2                  # a reader (attach) does not tidy the marks
    monkeypatch.setenv("KOMPAS_MCP_LAUNCH", "own")
    assert com_own.launching_since() == now
    assert [p.name for p in tmp_path.iterdir()] == ["launching-7.json"]


class _App:
    class Documents:
        Count = 0

    def Quit(self):
        pass


def test_quit_keeps_the_note_while_the_instance_still_runs(tmp_path, monkeypatch):
    monkeypatch.setattr(com_own, "own_dir", lambda: tmp_path)
    monkeypatch.setattr(com_own, "_end", lambda pid: None)
    monkeypatch.setattr(com_own, "_gone", lambda pid, created, wait_s: False)      # never exits
    monkeypatch.setattr(com_own, "_wer_on", lambda pid: False)
    monkeypatch.setattr(com_own, "_same", lambda pid, created: True)
    monkeypatch.setattr(com_own, "_wer_on", lambda pid: False)
    monkeypatch.setattr(com_own, "_same", lambda pid, created: True)
    (tmp_path / "100.json").write_text("{}", encoding="utf-8")
    com_own._OWN[:] = [(_App(), None, 100, 10.0)]
    com_own._quit_own()
    assert (tmp_path / "100.json").exists()               # the user's server keeps leaving it out
    monkeypatch.setattr(com_own, "_gone", lambda pid, created, wait_s: True)
    com_own._OWN[:] = [(_App(), None, 100, 10.0)]
    com_own._quit_own()
    assert not (tmp_path / "100.json").exists()
