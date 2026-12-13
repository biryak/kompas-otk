"""perf d82b66c: the live-test hygiene helpers of tests/integration/conftest.py on temp folders, without KOMPAS."""

import importlib.util
import os
import time
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "live_conftest", Path(__file__).resolve().parents[1] / "integration" / "conftest.py")
live = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(live)


def _run_folder(root: Path, mtime: float) -> Path:
    d = root / "run-x"
    (d / "t").mkdir(parents=True)
    f = d / "t" / "a.m3d"
    f.write_bytes(b"x")
    os.utime(f, (mtime, mtime))
    return d


def test_a_run_folder_is_deleted_only_when_kompas_cannot_hold_it(tmp_path):
    started = time.time() - 3600
    old = _run_folder(tmp_path / "old", started - 60)
    new = _run_folder(tmp_path / "new", started + 60)
    kompas = (123, started)
    assert live._deletable(old, set(), None)                          # no KOMPAS: nothing in memory
    assert live._deletable(old, set(), kompas)                        # written before this KOMPAS started
    assert not live._deletable(new, set(), kompas)                    # this KOMPAS may hold it in memory
    in_list = os.path.normcase(str(old / "t" / "a.m3d"))
    assert not live._deletable(old, {in_list}, None)                  # in recent_files.xml
    (new / live.NO_RECENT_MARK).write_text(f"123 {started:.0f}", encoding="utf-8")
    assert live._deletable(new, set(), kompas)                        # kept out of the list by this KOMPAS's run
    assert not live._deletable(new, set(), (124, started + 5))        # the mark of another KOMPAS


def test_cpu_busy_between_two_readings():
    assert live.cpu_busy([100, 300, 100], [160, 400, 200]) == 70.0     # idle 60 of 200
    assert live.cpu_busy(None, [1, 2, 3]) is None and live.cpu_busy([1, 2, 3], [1, 2, 3]) is None


def test_an_aged_kompas_is_named_at_the_start():
    assert live.aged_kompas(1.5, 2000) is None                         # perf 0a1f7d6: the new bounds
    assert "running 2.5 h" in live.aged_kompas(2.5, 2000)
    assert "2600 MB" in live.aged_kompas(1.5, 2600)
    assert live.aged_kompas(1.0, 1500) is None
    assert live.aged_kompas(None, None) is None
    assert "running 7.0 h" in live.aged_kompas(7.0, 1500)
    assert live.aged_kompas(1.0, 4000) == live.aged_kompas(None, 4000) and "4000 MB" in live.aged_kompas(1.0, 4000) \
        and "running" not in live.aged_kompas(1.0, 4000)
    msg = live.aged_kompas(8.2, 4700)
    assert "8.2 h" in msg and "4700 MB" in msg and "restart" in msg
    par = live.aged_kompas(30.0, 5700, parallel=True)                   # perf 134ae5f: a -n run warns too
    assert "attached KOMPAS" in par and "restart_kompas.py" in par and "workers" in par
    assert live.aged_kompas(1.0, 1500, parallel=True) is None


def test_area_marks_select_and_the_killer_tests_run_last():
    """22.11: the collection hook went trylast (to order after pytest-randomly) and its area marks came after the
    -m selection — `-m sketch` collected nothing, `-m "not perf"` ran the perf tests."""
    import subprocess
    import sys

    def collect(marks: str) -> list[str]:
        out = subprocess.run([sys.executable, "-m", "pytest", "tests/integration", "--collect-only", "-q", "-m", marks,
                              "-p", "no:randomly", "-p", "no:cacheprovider"], capture_output=True, text=True,
                             cwd=Path(__file__).resolve().parents[2], timeout=60, check=False,
                             env={k: v for k, v in os.environ.items() if k != "KOMPAS_INTEGRATION"}).stdout
        return [ln for ln in out.splitlines() if "::" in ln]
    rest = collect("not perf")          # one collection (≈2 s): marks set after -m would leave the perf tests in
    assert rest and not [t for t in rest if t.split("::")[-1] in live.PERF_TESTS], rest
    tail = [t.split("::")[0].rsplit("/", 1)[-1][:-3] for t in rest[-3:]]
    assert set(tail) <= {*live.LAST_MODULES, "test_phase4_live"}, rest[-3:]
