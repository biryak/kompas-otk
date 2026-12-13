"""The gen_py cache is shared by every server process: generation runs under a cross-process lock and a module in
on-demand form (a package) or without its probe class is treated as broken (live 0.7.1: KOMPAS could not be
attached by anyone)."""
import types

import pytest

from kompas_mcp.com.genpath import _Lock, _usable


def test_on_demand_package_and_missing_probe_are_broken():
    pkg = types.SimpleNamespace(__file__="C:/g/69AC2981x0x1x0/__init__.py", IApplication=object)
    assert not _usable(pkg, "api7")
    cut = types.SimpleNamespace(__file__="C:/g/69AC2981x0x1x0.py")
    assert not _usable(cut, "api7")
    full = types.SimpleNamespace(__file__="C:/g/69AC2981x0x1x0.py", IApplication=object)
    assert _usable(full, "api7") and _usable(types.SimpleNamespace(__file__="x.py"), "const")


def test_lock_is_exclusive(tmp_path):
    with _Lock(tmp_path):
        with pytest.raises(TimeoutError):
            with _Lock(tmp_path, timeout_s=0.5):
                pass
    with _Lock(tmp_path, timeout_s=0.5):                 # released after the first one
        pass


def test_old_broken_copies_are_removed(tmp_path):
    import os
    import time

    from kompas_mcp.com.genpath import BROKEN_KEEP_S, _drop_old_broken
    past, now = int(time.time() - BROKEN_KEEP_S - 60), int(time.time())
    old_dir = tmp_path / f"69AC.broken-1-{past}"
    old_dir.mkdir()
    (old_dir / "x.py").write_text("x")
    old_file = tmp_path / f"75C9.py.broken-1-{past}"
    old_file.write_text("x")
    fresh = tmp_path / f"0422.py.broken-2-{now}"           # set aside now, from files a month old: kept
    fresh.write_text("x")
    os.utime(fresh, (past, past))
    _drop_old_broken(tmp_path)
    assert not old_dir.exists() and not old_file.exists() and fresh.exists()
