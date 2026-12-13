"""Live-test hygiene: documents open BEFORE the session are never touched; empty, unchanged, unsaved documents
that appeared during the session (e.g. created late by KOMPAS after an internal error) are closed and reported."""

import os
import re
import shutil
import stat
import sys
import tempfile
import time
from pathlib import Path

import pytest
from areas import LEVEL2_MODULES, MODULE_AREAS, PERF_TESTS

# Files the live tests save end up in KOMPAS's recent list, and KOMPAS crashed drawing the preview of such a vanished
# file on its start page (crash A in docs/perf/CRASHES.md: GdipCreateHBITMAPFromBitmap -> purecall from
# RecentListItemModel.get_PreviewImage, 15.11, 20.11, 22.11). KOMPAS keeps that list in memory: it reads
# %APPDATA%/ASCON/KOMPAS-3D/<ver>/recent_files.xml at start and writes it only at a normal exit. So the live tests
# keep their files out of the list (no_recent_files below), write under their own root, and a run folder is deleted
# only when it is not among the last KEEP_RUNS, none of its files is in recent_files.xml, and the running KOMPAS
# cannot hold it in memory: the folder was last written before that KOMPAS started, or the run kept its files out of
# the list from start to end in that same KOMPAS (marker NO_RECENT_MARK, written by no_recent_files).
# Under %TEMP%, not %LOCALAPPDATA%: KOMPAS's SaveAs into %LOCALAPPDATA%\kompas-mcp reported success and wrote
# nothing on this machine (live; %TEMP% works)
LIVE_ROOT = Path(tempfile.gettempdir()) / "kompas-mcp-live-tests"
KEEP_RUNS = 3
NO_RECENT_MARK = ".kept-out-of-recent-list"


def _recent_files() -> set[str]:
    out: set[str] = set()
    base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / "ASCON" / "KOMPAS-3D"
    for f in base.glob("*/recent_files.xml"):
        try:
            text = f.read_text(encoding="utf-16")
        except (OSError, UnicodeError):
            continue
        out |= {os.path.normcase(p) for p in re.findall(r"<file>(.*?)</file>", text)}
    return out


def _kompas_started() -> tuple[int, float] | None:
    """(pid, creation time as epoch seconds) of the USER's running KOMPAS.exe, None when none runs (read only).
    perf PARALLEL.md item 2: the first KOMPAS.exe of tasklist may be a worker's own instance — those noted in
    own-instances and the ones being launched now are left out, as the server's app() does."""
    import subprocess
    try:
        txt = subprocess.run(["tasklist", "/FI", "IMAGENAME eq KOMPAS.exe", "/FO", "CSV", "/NH"],  # noqa: S607
                             capture_output=True, encoding="cp866", errors="replace", timeout=10,
                             check=False).stdout
        pids = [int(p) for p in re.findall(r'^"[^"]*","(\d+)"', txt, re.M)]
        import win32api
        import win32process

        from kompas_mcp.backends import com_own
        own = com_own.own_pids()
        since = com_own.launching_since()
        for pid in pids:
            if pid in own:
                continue
            hp = win32api.OpenProcess(0x1000, False, pid)   # PROCESS_QUERY_LIMITED_INFORMATION
            try:
                t = win32process.GetProcessTimes(hp)["CreationTime"].timestamp()
            finally:
                win32api.CloseHandle(hp)
            if since is not None and t >= since - 1:
                continue                                    # an own instance whose pid is not noted yet
            return pid, t
        return None
    except Exception:  # noqa: BLE001
        return None


def _last_written(d: Path) -> float:
    return max((Path(r, f).stat().st_mtime for r, _, fs in os.walk(d) for f in fs), default=d.stat().st_mtime)


def _writable_and_retry(func, path, _exc) -> None:
    """KOMPAS's lock file (~$name.m3~) is read-only, and one is left behind when KOMPAS dies with the document open
    (22.11: run-20261122-065156 could not be pruned)."""
    os.chmod(path, stat.S_IWRITE)
    func(path)


def _deletable(d: Path, recent: set[str], kompas: tuple[int, float] | None) -> bool:
    prefix = os.path.normcase(str(d)) + os.sep
    if any(r.startswith(prefix) for r in recent):
        return False
    try:                      # a run going on at the same time (the attach-only pass beside the workers, 24.11)
        pid, created = (d / ".owner").read_text(encoding="utf-8").split()
        from kompas_mcp.backends.com_own import _same
        if _same(int(pid), float(created)):
            return False
    except (OSError, ValueError):
        pass
    if kompas is None:
        return True
    mark = d / NO_RECENT_MARK
    if mark.exists() and mark.read_text(encoding="utf-8").strip() == f"{kompas[0]} {kompas[1]:.0f}":
        return True
    return _last_written(d) < kompas[1]


class _LiveTmp:
    """The part of pytest's TempPathFactory the live tests use: mktemp(name) under this run's folder."""

    def __init__(self, run: Path) -> None:
        self.run = run
        self.n = 0

    def mktemp(self, basename: str, numbered: bool = True) -> Path:
        self.n += 1
        d = self.run / (f"{basename}{self.n}" if numbered else basename)
        d.mkdir(parents=True, exist_ok=not numbered)
        return d

    def getbasetemp(self) -> Path:
        return self.run


@pytest.fixture(scope="session")
def tmp_path_factory():
    LIVE_ROOT.mkdir(parents=True, exist_ok=True)
    run = LIVE_ROOT / (time.strftime("run-%Y%m%d-%H%M%S") + (f"-{WORKER}" if WORKER else ""))
    run.mkdir(exist_ok=True)
    try:
        from kompas_mcp.backends.com_own import _created
        owner = f"{os.getpid()} {_created(os.getpid())}"
        (run / ".owner").write_text(owner, encoding="utf-8")   # kompas-closed: a new file
    except Exception:  # noqa: BLE001
        pass
    recent, kompas = _recent_files(), _kompas_started()
    old = sorted((p for p in LIVE_ROOT.iterdir() if p.is_dir() and p != run), key=lambda p: p.name)
    for d in old[:-KEEP_RUNS] if len(old) > KEEP_RUNS else []:
        try:
            if _deletable(d, recent, kompas):
                shutil.rmtree(d, **{"onexc" if sys.version_info >= (3, 12) else "onerror": _writable_and_retry})
        except OSError:
            continue
    return _LiveTmp(run)


@pytest.fixture
def tmp_path(request, tmp_path_factory):
    name = re.sub(r"[^\w]+", "_", request.node.name)[:40]
    return tmp_path_factory.mktemp(name)


# Tests that kill the worker or run the whole server over stdio close their last document, so KOMPAS shows its start
# page with the recent list — where crash A happened (docs/perf/CRASHES.md, 22.11: the run's first test, and ~70
# later tests failed with it). They run last, so such a crash costs only them.
LAST_MODULES = ("test_crash_recovery", "test_e2e_stdio")
LAST_TESTS = ("test_killed_worker_keeps_kompas_and_users_document",)


def _is_last(item) -> bool:
    return (item.module.__name__.rsplit(".", 1)[-1] in LAST_MODULES
            or (item.originalname or item.name) in LAST_TESTS)


class _LastOrder:
    """The tests that kill the worker or start the stdio server go to the end: after pytest-randomly's shuffle, if
    it is on (trylast). A plugin of its own, because the area marks below must be set BEFORE pytest selects by -m
    (perf, 22.11: with the whole hook trylast, `-m sketch` selected nothing and `-m "not perf"` kept the perf
    tests)."""

    @pytest.hookimpl(trylast=True)
    def pytest_collection_modifyitems(self, config, items):
        items[:] = [i for i in items if not _is_last(i)] + [i for i in items if _is_last(i)]


# Parallel live runs (s76): `-n auto --dist loadfile` gives each pytest-xdist worker its OWN KOMPAS
# (KOMPAS_MCP_LAUNCH=own, backends/com_own.py) — the user's KOMPAS is not touched. Modules that start the server as
# another process need a KOMPAS in the ROT (the user's): they are skipped under -n and run in a plain run.
ATTACH_ONLY = ("test_crash_recovery", "test_e2e_stdio", "test_interactive_material", "test_phase4_live")
WORKER = os.environ.get("PYTEST_XDIST_WORKER", "")
# 24.11.2026, measured on 8 cores / 32 GB (docs/perf/PARALLEL.md, TESTS.md): the full set 351 / 306 / 342 / 347 s on
# 3 / 4 / 5 / 6 own KOMPAS — past 4 every test gets dearer (the cores) and 6 left 0,3 GB available with heavy
# paging; an own KOMPAS ends at ≈1,9 GB
MAX_WORKERS = 4
OWN_MB = 1900                    # one own KOMPAS at its end
RESERVE_MB = 1500                # left available besides them
GATE_AVAIL_MB = 1500             # the gate between modules: below this available memory …
GATE_PAGES_IN_S = 1500           # … or above these hard page reads a second, a worker waits (not the first one)
GATE_MAX_S = 120
OLD_OWN_WAIT_S = 60              # own KOMPAS of a run cut short: waited for before the workers are counted
LOW_FREE_MB = 2000               # below this at a worker's end the run says so (paging slows both instances)


def _parallel_controller(config) -> bool:
    return not WORKER and bool(getattr(config.option, "numprocesses", None))


def pytest_xdist_auto_num_workers(config):
    """-n auto: as many own KOMPAS as the available memory holds with a reserve, at most MAX_WORKERS and half the
    logical processors (one KOMPAS keeps about one core busy)."""
    # perf 34b813c P2: own KOMPAS of a run that was cut short still quitting held 2–3 GB — the run got 1 worker and
    # took 13 min instead of 6. Wait (up to OLD_OWN_WAIT_S) until they are gone before the memory is measured.
    try:
        from kompas_mcp.backends import com_own
        t0 = time.monotonic()
        while com_own.own_pids() and time.monotonic() - t0 < OLD_OWN_WAIT_S:
            time.sleep(2.0)   # perf-ok: the own KOMPAS of an earlier run are quitting
    except Exception:  # noqa: BLE001  (no own mode: nothing to wait for)
        pass
    avail = _kompas_state(com=False).get("free_ram_mb") or 0
    by_mem = (avail - RESERVE_MB) // OWN_MB
    return max(1, min(MAX_WORKERS, (os.cpu_count() or 2) // 2, by_mem))


_GATE: dict = {"waited_s": 0.0}


def _pressure(avail_mb: float = GATE_AVAIL_MB, pages_in_s: float = GATE_PAGES_IN_S) -> str | None:
    """Available memory and hard page reads over one second (English counter names work on a Russian Windows)."""
    try:
        import win32pdh
        if "q" not in _GATE:
            q = win32pdh.OpenQuery()
            _GATE["q"] = q
            _GATE["pin"] = win32pdh.AddEnglishCounter(q, r"\Memory\Pages Input/sec")
            _GATE["avail"] = win32pdh.AddEnglishCounter(q, r"\Memory\Available MBytes")
            win32pdh.CollectQueryData(q)
            time.sleep(1.0)   # perf-ok: a rate counter needs two samples
        win32pdh.CollectQueryData(_GATE["q"])
        pin = win32pdh.GetFormattedCounterValue(_GATE["pin"], win32pdh.PDH_FMT_DOUBLE)[1]
        avail = win32pdh.GetFormattedCounterValue(_GATE["avail"], win32pdh.PDH_FMT_DOUBLE)[1]
    except Exception:  # noqa: BLE001  (no counters: no gate)
        return None
    if avail < avail_mb:
        return f"{avail:.0f} MB available"
    if pin > pages_in_s:
        return f"{pin:.0f} page reads/s"
    return None


@pytest.fixture(scope="module", autouse=True)
def pressure_gate():
    """The user (24.11): «в случае большой нагрузки — отключать по одному». A worker other than the first waits
    before its next module while the machine pages or runs out of memory; --dist loadfile then gives the modules
    still to run to the others. Up to GATE_MAX_S; the time waited is in the run's summary."""
    if WORKER and WORKER != "gw0" and os.environ.get("KOMPAS_INTEGRATION") == "1":
        # perf 7269e32: «one by one» — the last worker yields first: gw3 below 3 000 MB / over 500 pages/s,
        # gw2 2 250 / 750, gw1 1 500 / 1 500
        k = int(WORKER[2:]) if WORKER[2:].isdigit() else 1
        avail_mb = GATE_AVAIL_MB + 750 * (k - 1)
        pages_in_s = GATE_PAGES_IN_S / k
        t0 = time.monotonic()
        while _pressure(avail_mb, pages_in_s) and time.monotonic() - t0 < GATE_MAX_S:
            time.sleep(5.0)   # perf-ok: the gate — this worker yields to the others while the machine pages
        _GATE["waited_s"] += time.monotonic() - t0
    yield


_FAULT: list = []                 # the worker's faulthandler file (case F, docs/perf/CRASHES.md item 9)
_last: dict[str, str] = {}         # worker id -> the last test it reported (the controller)
_SESSION_T0 = time.time()          # perf 0b23c90 P3: an older run's fault log is not this crash's
KEEP_CRASH = 20                    # crash-*.json and non-empty fault-*.log kept (the evidence), like times-*


def pytest_configure(config):
    config.pluginmanager.register(_LastOrder(), "kompas-live-last-order")
    if WORKER and os.environ.get("KOMPAS_INTEGRATION") == "1":
        os.environ["KOMPAS_MCP_LAUNCH"] = "own"
        # case F (24.11.2026): a worker died with no WER event and no dump — a Python-level fault leaves its
        # stack here; an empty file is removed at the worker's end
        import faulthandler
        TIMES_DIR.mkdir(parents=True, exist_ok=True)
        f = open(TIMES_DIR / f"fault-{WORKER}-{time.strftime('%Y%m%d-%H%M%S')}.log", "w", encoding="utf-8")  # noqa: SIM115
        faulthandler.enable(file=f)
        _FAULT.append(f)
        # perf ee37cd1 P3: the controller holds a handle on this process to read its exit code after a death
        (TIMES_DIR / f"worker-{WORKER}.pid").write_text(str(os.getpid()), encoding="utf-8")   # kompas-closed: a marker


_HANDLES: dict[str, int] = {}      # worker id -> a process handle held by the controller (exit code after a death)
PROCESS_SYNCHRONIZE, PROCESS_QUERY_LIMITED = 0x00100000, 0x1000


def _hold_worker(worker: str) -> None:
    """Case F (24.11, 26.11: a worker died with no event, no dump, no fault log): a handle on the worker's process,
    opened while it lives, tells how it ended — 0xC00000FD stack overflow, 0xC0000409 fast fail, 3 os._exit, 1
    killed from outside (perf ee37cd1 P3)."""
    if worker in _HANDLES:
        return
    try:
        import win32api
        pid = int((TIMES_DIR / f"worker-{worker}.pid").read_text(encoding="utf-8"))
        _HANDLES[worker] = win32api.OpenProcess(PROCESS_SYNCHRONIZE | PROCESS_QUERY_LIMITED, False, pid)
    except Exception:  # noqa: BLE001  (diagnostics only)
        pass


def _worker_end(worker: str | None) -> dict:
    h = _HANDLES.get(worker or "")
    if h is None:
        return {}
    out: dict = {}
    try:
        import win32process
        code = win32process.GetExitCodeProcess(h)
        out["worker_exit_code"] = "still running" if code == 259 else f"{code & 0xFFFFFFFF:#x}"
        mi = win32process.GetProcessMemoryInfo(h)       # a dead process reads 0 now, its peaks stay (perf cbd9a5a P3)
        out["worker_working_set_mb"] = int(mi["WorkingSetSize"]) // 2 ** 20
        out["worker_peak_working_set_mb"] = int(mi["PeakWorkingSetSize"]) // 2 ** 20
        out["worker_peak_pagefile_mb"] = int(mi["PeakPagefileUsage"]) // 2 ** 20
    except Exception as e:  # noqa: BLE001
        out["worker_exit_error"] = str(e)[:100]
    return out


def _crash_note(what: str, worker: str | None, error: str) -> None:
    """Case F, CRASHES.md item 9: what is known the moment a worker is lost — written at once, since the
    INTERNALERROR that follows ends the session before the times file; the dead worker's own KOMPAS (its
    starter is gone) is noted and ended here, not left to the next run."""
    import json
    rec: dict = {"what": what, "worker": worker, "error": error[-4000:], "at": time.strftime("%Y-%m-%d %H:%M:%S"),
                 "last_test": _last.get(worker or "") if worker else dict(_last),
                 "free_ram_mb": _kompas_state(com=False).get("free_ram_mb"), **_worker_end(worker)}
    if worker is None and _HANDLES:                 # INTERNALERROR: which worker went, and how
        rec["workers"] = {w: _worker_end(w) for w in _HANDLES}
    try:
        from kompas_mcp.backends import com_own
        alive = sorted(com_own.own_pids())
        rec["own_kompas_before"] = {pid: _private_mb(pid) for pid in alive}
        rec["own_kompas_after"] = sorted(com_own.own_pids(end_orphans=True))   # ends only a dead starter's
    except Exception as e:  # noqa: BLE001  (diagnostics only)
        rec["own_kompas_error"] = str(e)
    for f in TIMES_DIR.glob(f"fault-{worker}-*.log" if worker else "fault-*.log"):
        try:                       # a worker that died left its file open: an empty one tells nothing
            if f.stat().st_mtime < _SESSION_T0 - 5:
                continue
            if f.stat().st_size == 0:
                f.unlink()
            else:
                rec.setdefault("fault_logs", []).append(str(f))
        except OSError:
            pass
    try:
        TIMES_DIR.mkdir(parents=True, exist_ok=True)
        out = TIMES_DIR / f"crash-{time.strftime('%Y%m%d-%H%M%S')}.json"
        out.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")   # kompas-closed: a new file
        _notes.append(f"[live-test crash] {what} {worker or ''}: {out}")     # before the rotation (perf 776324f)
        for pat in ("crash-*.json", "fault-*.log"):
            for old in sorted(TIMES_DIR.glob(pat), key=lambda f: f.stat().st_mtime)[:-KEEP_CRASH]:
                old.unlink(missing_ok=True)
    except OSError:
        pass


def _private_mb(pid: int) -> int | None:
    try:
        import win32api
        import win32process
        hp = win32api.OpenProcess(0x1000, False, pid)
        try:
            return int(win32process.GetProcessMemoryInfo(hp)["PagefileUsage"]) // 2 ** 20
        finally:
            win32api.CloseHandle(hp)
    except Exception:  # noqa: BLE001
        return None


def pytest_internalerror(excrepr, excinfo):
    if not WORKER and os.environ.get("KOMPAS_INTEGRATION") == "1":
        _crash_note("INTERNALERROR", None, str(excrepr))


@pytest.hookimpl(tryfirst=True)    # before -m / -k select (_pytest.mark)
def pytest_collection_modifyitems(config, items):
    """Area marks from tests/areas.py (docs/perf/TESTS.md, item 1): `-m drawing`, `-m "not perf"`. Under
    pytest-xdist each worker has its own KOMPAS; the modules that start the server as a process are skipped."""
    xdist = os.environ.get("PYTEST_XDIST_WORKER")
    for item in items:
        mod = item.module.__name__.rsplit(".", 1)[-1]
        for area in MODULE_AREAS.get(mod, ()):
            item.add_marker(getattr(pytest.mark, area))
        if item.originalname in PERF_TESTS or item.name in PERF_TESTS or mod in LEVEL2_MODULES:
            item.add_marker(pytest.mark.perf)
        if xdist and mod in ATTACH_ONLY:
            item.add_marker(pytest.mark.skip(reason="starts the server as a process: it attaches to the user's "
                                                    "KOMPAS through the ROT — run it without -n"))


_MODAL_PROBE: list = []


@pytest.fixture(autouse=True)
def stop_on_a_modal_box():
    """A modal box KOMPAS left open after a test (22.11.2026: «Перечитать измененные файлы?») makes every later test
    fail with MODAL_DIALOG after its time-outs. Stop the run at once and say which window it is (<1 ms per test:
    one IsWindowEnabled while nothing is open)."""
    if WORKER and os.environ.get("KOMPAS_INTEGRATION") == "1":
        from kompas_mcp.backends import com_own
        com_own.mark_window()          # perf 03f9c4d P2: «[ТЕСТ kompas-mcp — закроется сам]», minimised
    yield
    if os.environ.get("KOMPAS_INTEGRATION") != "1":
        return
    try:
        if not _MODAL_PROBE:
            from kompas_mcp.backends.com import ComBackend
            _MODAL_PROBE.append(ComBackend(gen=98))
        m = _MODAL_PROBE[0].modal_dialog()
    except Exception:  # noqa: BLE001  (KOMPAS not running or restarted: probe afresh next time)
        _MODAL_PROBE.clear()
        return
    if m and not m.get("transient_busy"):
        # perf 00a702d: the windows read so far were WPF boxes with no text yet — the server's own guard reads again
        # a moment later (UIA), answers «Перестроить чертеж?» «Да» and names any other box
        from kompas_mcp.errors import KompasMcpError
        try:
            _MODAL_PROBE[0]._guard_modal()
            import warnings
            warnings.warn(f"a box was open after this test and is gone now (a rebuild prompt answered «Да», or it "
                          f"closed by itself): {m['windows']}", stacklevel=1)
            return
        except KompasMcpError as e:
            m = {**m, "said": e.message, "windows": (e.details or {}).get("windows", m["windows"])}
        except Exception:  # noqa: BLE001  (the probe itself failed: keep what was read)
            pass
        text = (f"KOMPAS shows a modal window after this test: {m.get('said') or ''} {m['windows']} — ask the user "
                "to close it")
        if WORKER:
            # perf 00a702d P2: pytest.exit in an xdist worker ended its session without shouldstop — the controller
            # said INTERNALERROR «crashitem» and the window's text was lost; the test fails with it instead
            pytest.fail(text, pytrace=False)
        pytest.exit(text, returncode=3)


# Crash A (docs/perf/CRASHES.md): KOMPAS keeps its recent list in memory and writes recent_files.xml only at a normal
# exit, so the list on disk says nothing about what the start page will draw. While the live tests run, KOMPAS does
# not add files to that list at all (ISystemSettings.EnableAddFilesToRecentList, KOMPAS's «Добавлять открываемые
# файлы в список недавних документов»; spike s60: honoured for SaveAs and Open through the API), and the user's
# value comes back at the end. The value is also kept in RECENT_FLAG: if a run is killed before its teardown, the
# next run restores the user's value from it, not the False the killed run left.
RECENT_FLAG = Path(os.environ.get("LOCALAPPDATA", tempfile.gettempdir())) / "kompas-mcp" / "live-tests" / \
    f"recent-list-setting{'-' + WORKER if WORKER else ''}.txt"
# perf 2e21974: pytest captures a fixture's print() and shows it only on a failure; hygiene notes go to the summary
_notes: list[str] = []


@pytest.fixture(scope="session", autouse=True)
def no_recent_files(tmp_path_factory):
    if os.environ.get("KOMPAS_INTEGRATION") != "1":
        yield
        return
    from kompas_mcp.backends.com import ComBackend
    kompas = _kompas_started()
    try:
        ss = ComBackend(gen=97).app().SystemSettings
        if RECENT_FLAG.exists():   # perf d82b66c: say so, the setting was off for the user since the killed run
            _notes.append("[live-test hygiene] a previous live run was killed: KOMPAS's «Добавлять открываемые файлы "
                          "в список недавних документов» stayed off since then; this run gave it back at its end "
                          "(or turn it on in KOMPAS's settings by that name)")
        user = RECENT_FLAG.read_text(encoding="utf-8").strip() == "1" if RECENT_FLAG.exists() else \
            bool(ss.EnableAddFilesToRecentList)
        RECENT_FLAG.parent.mkdir(parents=True, exist_ok=True)
        RECENT_FLAG.write_text("1" if user else "0", encoding="utf-8")   # kompas-closed: our own file
        ss.EnableAddFilesToRecentList = False
    except Exception:  # noqa: BLE001  (KOMPAS not running: tests will say so)
        yield
        return
    try:
        yield
    finally:
        try:   # also after a KOMPAS restart during the run: harmless, the new process read the user's value
            ComBackend(gen=96).app().SystemSettings.EnableAddFilesToRecentList = user
            RECENT_FLAG.unlink(missing_ok=True)
            if kompas and _kompas_started() == kompas:   # the same KOMPAS all along: none of this run's files
                (tmp_path_factory.getbasetemp() / NO_RECENT_MARK).write_text(   # kompas-closed: our own file
                    f"{kompas[0]} {kompas[1]:.0f}", encoding="utf-8")
        except Exception as e:  # noqa: BLE001
            _notes.append(f"[live-test hygiene] could not give KOMPAS back «add files to the recent list» = {user}: "
                          f"{e}; the next live run restores it from {RECENT_FLAG}")


@pytest.fixture(scope="session", autouse=True)
def no_leaked_documents():
    if os.environ.get("KOMPAS_INTEGRATION") != "1":
        yield
        return
    from kompas_mcp.backends.com import ComBackend, cast
    be = ComBackend(gen=99)
    try:
        before = {cast(d, "IKompasDocument").Reference for d in be._iter_docs()}
    except Exception:  # noqa: BLE001  (KOMPAS not running: tests will say so)
        yield
        return
    yield
    leaked = []
    live = os.path.normcase(str(LIVE_ROOT))
    for kd in list(be._iter_docs()):
        # also unchanged files of a live run's folder (perf ad70dda: a saved test drawing stayed open, and a later
        # run's clean-up of that folder under the same KOMPAS can make it ask «Перечитать измененные файлы?»)
        ours = not kd.PathName or os.path.normcase(kd.PathName).startswith(live)
        if kd.Reference not in before and ours and not kd.Changed:
            leaked.append(f"{kd.Name or 'untitled'} (type {kd.DocumentType})")
            kd.Close(0)
    if leaked:
        _notes.append(f"[live-test hygiene] closed {len(leaked)} test document(s) left behind: {leaked}")


# perf rule (docs/perf/TESTS.md; audits 32d0977, b904a7c): a live test is a scenario on ONE document set, not a
# new part per case. The run ends with the tests over SLOW_TEST_S, so a slow new test is seen in the commit that
# adds it; `perf`-marked benchmarks are left out (their duration is the point).
SLOW_TEST_S = 30.0
_slow: list[tuple[float, str]] = []
# perf f40020e: a run took 20 min instead of 16-17 and there was nothing to compare by test. Every live run keeps
# nodeid -> seconds and KOMPAS's memory at the start and the end (a long-running KOMPAS slows down), last KEEP_TIMES
TIMES_DIR = Path(os.environ.get("LOCALAPPDATA", tempfile.gettempdir())) / "kompas-mcp" / "live-tests"
KEEP_TIMES = 10
_times: dict[str, dict[str, float]] = {}            # nodeid -> {setup, call, teardown} s
_kompas: dict[str, dict[str, int | None]] = {}


def _kompas_state(com: bool = True) -> dict[str, int | None]:
    """KOMPAS's private memory (the working set is trimmed by Windows: perf 6309bd6) and the open documents, read
    only: the process by tasklist, its PagefileUsage, the documents through the modal probe's backend."""
    import subprocess
    out: dict[str, int | None] = {"private_mb": None, "documents": None, "free_ram_mb": None}
    try:      # perf d655cf4: a run 25 % slower everywhere, with Memory Compression at 0,9 GB — the machine's RAM
        import ctypes

        class _MemStatus(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
        ms = _MemStatus()
        ms.dwLength = ctypes.sizeof(_MemStatus)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms)):
            out["free_ram_mb"] = int(ms.ullAvailPhys // 2 ** 20)
        # perf 0a1f7d6: the machine's CPU over the run (idle, kernel, user in 100 ns; kernel includes idle)
        ft = [ctypes.c_ulonglong() for _ in range(3)]
        if ctypes.windll.kernel32.GetSystemTimes(*(ctypes.byref(x) for x in ft)):
            out["cpu_ticks"] = [x.value for x in ft]          # type: ignore[assignment]
    except (AttributeError, OSError):          # not Windows
        pass
    try:
        txt = subprocess.run(["tasklist", "/FI", "IMAGENAME eq KOMPAS.exe", "/FO", "CSV", "/NH"],  # noqa: S607
                             capture_output=True, encoding="cp866", errors="replace", timeout=10,
                             check=False).stdout
        fields = re.findall(r'"([^"]*)"', txt)         # "KOMPAS.exe","pid","Console","1","2 756 296 КБ"
        if len(fields) >= 5:
            import win32api
            import win32process
            hp = win32api.OpenProcess(0x1000, False, int(fields[1]))   # PROCESS_QUERY_LIMITED_INFORMATION
            try:
                out["private_mb"] = int(win32process.GetProcessMemoryInfo(hp)["PagefileUsage"]) // 2 ** 20
            finally:
                win32api.CloseHandle(hp)
    except Exception:  # noqa: BLE001,S110  (diagnostics only)
        pass
    if not com:                                # a parallel run's controller: its KOMPAS instances are the workers'
        out["private_mb"] = None
        return out
    try:
        if not _MODAL_PROBE:
            from kompas_mcp.backends.com import ComBackend
            _MODAL_PROBE.append(ComBackend(gen=98))
        out["documents"] = len(_MODAL_PROBE[0].doc_list()["documents"])
        out["visible"] = bool(_MODAL_PROBE[0].app().Visible)    # perf 0a1f7d6: started from its window or COM
    except Exception:  # noqa: BLE001
        _MODAL_PROBE.clear()
    return out


# perf d82b66c: the same live set took 1 241 s on a KOMPAS running all day (4,7 GB) and 566 s right after a restart
AGED_H = 2.0      # perf ef9b5a4: runs grew 641 -> 1 006 s in 2 h of KOMPAS (free RAM 7 GB)
AGED_MB = 2560


def aged_kompas(age_h: float | None, private_mb: int | None, parallel: bool = False) -> str | None:
    """The warning printed at the start of a live run when KOMPAS has run long or grown big, else None.
    parallel: a -n run does not use the attached KOMPAS, but its memory is what the workers' own KOMPAS lack (perf
    134ae5f: 30 h, 5.7 GB — one worker, 33 min, where three took 13 min the day before)."""
    why = ([f"running {age_h:.1f} h"] if age_h is not None and age_h > AGED_H else []) + \
        ([f"{private_mb} MB private"] if private_mb is not None and private_mb > AGED_MB else [])
    if not why:
        return None
    if parallel:
        return (f"[live-test hygiene] the attached KOMPAS is {' and '.join(why)}: its memory is what the workers' own "
                f"KOMPAS need — restart it (scripts/restart_kompas.py; save your work first) for more workers")
    return (f"[live-test hygiene] KOMPAS is {' and '.join(why)}: restart it (save your work first) and the run "
            f"goes about twice as fast")


def pytest_sessionstart(session):
    # perf 4642c27: --collect-only (the unit test of the marks) must not reach the user's KOMPAS
    if os.environ.get("KOMPAS_INTEGRATION") == "1" and not session.config.option.collectonly and not WORKER:
        par = _parallel_controller(session.config)
        _kompas["start"] = st = _kompas_state(com=not par)
        started = _kompas_started()
        st["age_h"] = round((time.time() - started[1]) / 3600, 1) if started else None
        if par and started and st.get("private_mb") is None:
            st["private_mb"] = _private_mb(started[0])        # by pid, no COM: the summary named it None
        msg = aged_kompas(st["age_h"], st.get("private_mb"), parallel=par)
        tr = session.config.pluginmanager.get_plugin("terminalreporter")
        if msg and tr:
            tr.write_line(msg, yellow=True)
        # while the run goes, KOMPAS adds no file to its recent list, the user's own files included (no_recent_files)


def pytest_sessionfinish(session):
    """A parallel worker hands its own KOMPAS's pid and memory to the controller (perf 7eb28b5 P3: the times file
    held the user's KOMPAS, the workers' instances nowhere)."""
    for f in _FAULT:
        f.close()
        if Path(f.name).stat().st_size == 0:
            Path(f.name).unlink(missing_ok=True)
    if WORKER:                                  # a worker that ends normally leaves no marker (a dead one does)
        (TIMES_DIR / f"worker-{WORKER}.pid").unlink(missing_ok=True)
    if not WORKER or not hasattr(session.config, "workeroutput"):
        return
    try:
        from kompas_mcp.backends import com_own
        if not com_own._OWN:
            return
        pid = com_own._OWN[0][2]
        import win32api
        import win32process
        hp = win32api.OpenProcess(0x1000, False, pid)
        try:
            mb = int(win32process.GetProcessMemoryInfo(hp)["PagefileUsage"]) // 2 ** 20
            age = (time.time() - win32process.GetProcessTimes(hp)["CreationTime"].timestamp()) / 3600
        finally:
            win32api.CloseHandle(hp)
        free = _kompas_state(com=False).get("free_ram_mb")
        session.config.workeroutput["own_kompas"] = {"pid": pid, "private_mb": mb, "age_h": round(age, 2),
                                                     "free_ram_mb": free,
                                                     "gate_waited_s": round(_GATE["waited_s"], 1)}
    except Exception:  # noqa: BLE001  (diagnostics only)
        pass


def pytest_testnodedown(node, error):
    if error and os.environ.get("KOMPAS_INTEGRATION") == "1":
        _crash_note("worker down", node.gateway.id, str(error))
    own = getattr(node, "workeroutput", {}).get("own_kompas")
    if own:
        _kompas.setdefault("own", {})[node.gateway.id] = own        # type: ignore[union-attr]
        if (own.get("free_ram_mb") or LOW_FREE_MB) < LOW_FREE_MB:
            _notes.append(f"[live-test hygiene] {node.gateway.id} ended with {own['free_ram_mb']} MB free: the "
                          f"own KOMPAS may page — raise OWN_MB ({OWN_MB}) or RESERVE_MB ({RESERVE_MB})")
        if own.get("gate_waited_s", 0) >= 5:
            _notes.append(f"[live-test hygiene] {node.gateway.id} waited {own['gate_waited_s']:.0f} s at the gate "
                          "(the machine paged or ran out of memory)")


def pytest_runtest_logreport(report):
    wk = getattr(getattr(report, "node", None), "gateway", None)
    if wk is not None:
        _last[wk.id] = report.nodeid
        _hold_worker(wk.id)
    _times.setdefault(report.nodeid, {})[report.when] = round(report.duration, 2)
    for k, v in report.user_properties:       # record_property: a test's own phases (perf bcc5c29)
        if report.when == "call":
            _times[report.nodeid][k] = v
    if report.when == "call" and report.duration > SLOW_TEST_S and "perf" not in report.keywords:
        _slow.append((report.duration, report.nodeid))


def pytest_terminal_summary(terminalreporter):
    for note in _notes:
        terminalreporter.write_line(note, yellow=True)
    if _slow:
        terminalreporter.section(f"live tests over {SLOW_TEST_S:g} s (fold the checks into an existing scenario?)")
        for dur, nodeid in sorted(_slow, reverse=True):
            terminalreporter.write_line(f"{dur:7.1f} s  {nodeid}")
    if os.environ.get("KOMPAS_INTEGRATION") != "1" or not _times or WORKER:
        return                                         # a parallel run: only the controller writes the times file
    import json
    _kompas["end"] = en = _kompas_state(com=not _parallel_controller(terminalreporter.config))
    if _parallel_controller(terminalreporter.config):
        _kompas["parallel_workers"] = terminalreporter.config.option.numprocesses   # type: ignore[assignment]
    started = _kompas_started()
    en["age_h"] = round((time.time() - started[1]) / 3600, 1) if started else None
    sums = {k: round(sum(t.get(k, 0.0) for t in _times.values()), 1) for k in ("setup", "call", "teardown")}
    cpu = cpu_busy(_kompas.get("start", {}).get("cpu_ticks"), en.get("cpu_ticks"))
    if cpu is not None:
        _kompas["cpu_busy_pct"] = cpu                          # type: ignore[assignment]
    try:
        TIMES_DIR.mkdir(parents=True, exist_ok=True)
        f = TIMES_DIR / time.strftime("times-%Y%m%d-%H%M%S.json")
        data = {"sums_s": sums, "kompas": _kompas, "tests": _times}
        f.write_text(json.dumps(data, ensure_ascii=False, indent=0), encoding="utf-8")   # kompas-closed: a new file
        for old in sorted(TIMES_DIR.glob("times-*.json"))[:-KEEP_TIMES]:
            old.unlink()
    except OSError:
        return
    st = _kompas.get("start", {})
    terminalreporter.write_line(f"live times: {f} — setup {sums['setup']} s, call {sums['call']} s, teardown "
                                f"{sums['teardown']} s; KOMPAS private memory {st.get('private_mb')} -> "
                                f"{en.get('private_mb')} MB, documents {st.get('documents')} -> {en.get('documents')}"
                                f", running {st.get('age_h')} -> {en.get('age_h')} h, free RAM "
                                f"{st.get('free_ram_mb')} -> {en.get('free_ram_mb')} MB, CPU busy {cpu} %, KOMPAS "
                                f"visible {st.get('visible')}"
                                + ("; own KOMPAS per worker: " + ", ".join(
                                    f"{w} {o['private_mb']} MB" for w, o in sorted(_kompas['own'].items()))
                                   if _kompas.get("own") else ""))


def cpu_busy(t0: list[int] | None, t1: list[int] | None) -> float | None:
    """The machine's CPU load between two GetSystemTimes readings [idle, kernel, user], in % (kernel counts idle)."""
    if not t0 or not t1:
        return None
    idle, kernel, user = (b - a for a, b in zip(t0, t1, strict=True))
    total = kernel + user
    return round(100.0 * (total - idle) / total, 1) if total > 0 else None
