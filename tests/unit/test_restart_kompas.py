"""backlog-next A2: scripts/restart_kompas.py takes the entries of earlier live runs out of recent_files.xml (between
KOMPAS's exit and its start), and nothing of the user's."""

import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "restart_kompas", Path(__file__).resolve().parents[2] / "scripts" / "restart_kompas.py")
rk = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rk)


def _xml(*paths: str) -> str:
    body = "".join(f"\t<file>{p}</file>\n" for p in paths)
    return ('<?xml version="1.0" encoding="utf-16"?>\n<documents>\n' + body + "</documents>\n<configuration>\n"
            "\t<loadSamplesFromFolder>false</loadSamplesFromFolder>\n</configuration>\n")


def test_live_run_files_go_and_the_users_stay(tmp_path):
    live, temp = tmp_path / "kompas-mcp-live-tests", tmp_path / "Temp"
    user = tmp_path / "Documents" / "Деталь.m3d"
    user.parent.mkdir()
    user.write_bytes(b"x")
    old_run = live / "run-20261124-184000" / "t" / "a.cdw"            # gone with its folder
    spike = temp / "s87_abc" / "block.m3d"                              # a vanished spike file under %TEMP%
    alive = temp / "keep" / "b.m3d"                                     # a file under %TEMP% that exists: kept
    alive.parent.mkdir(parents=True)
    alive.write_bytes(b"x")
    text = _xml(str(user), str(old_run), str(spike), str(alive))
    new, dropped = rk.prune_recent(text, live_root=live, temp_root=temp)
    assert sorted(dropped) == sorted([str(old_run), str(spike)])
    assert new == _xml(str(user), str(alive))                          # the rest byte for byte


def test_a_list_without_entries_of_runs_is_unchanged(tmp_path):
    text = _xml(str(tmp_path / "a.m3d"))
    new, dropped = rk.prune_recent(text, live_root=tmp_path / "live", temp_root=tmp_path / "tmp")
    assert new == text and dropped == []


def test_the_file_keeps_its_utf16_bom(tmp_path):
    f = tmp_path / "25" / "recent_files.xml"
    f.parent.mkdir()
    live = tmp_path / "live"
    mine = tmp_path / "mine.m3d"
    f.write_bytes(_xml(str(mine), str(live / "run-1" / "x.m3d")).encode("utf-16"))
    dropped = rk.prune_files([f], live_root=live, temp_root=tmp_path / "t")
    assert dropped == [str(live / "run-1" / "x.m3d")]
    raw = f.read_bytes()
    assert raw[:2] == bytes([0xFF, 0xFE]) and raw.decode("utf-16") == _xml(str(mine))


def test_recovery_copies_of_documents_under_temp_are_removed_and_others_kept(tmp_path):
    temp = tmp_path / "Temp"
    temp.mkdir()
    mine = temp / "k9uewyta.m3$"
    mine.write_bytes(b"\x00" + str(temp / "s125-work-1" / "A.m3d").encode("utf-16-le") + b"\x00")   # odd alignment
    other = temp / "abc12345.m3$"
    other.write_bytes(str(tmp_path / "Documents" / "B.m3d").encode("utf-16-le"))
    notrec = temp / "keep$"
    notrec.write_bytes(str(temp).encode("utf-16-le"))
    assert rk.prune_recovery_files(temp) == ["k9uewyta.m3$"]
    assert not mine.exists() and other.exists() and notrec.exists()
