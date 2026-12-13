"""KOMPAS_MCP_LAUNCH=own: this process starts and drives its OWN KOMPAS instance (spike s76) — for parallel live
tests, one instance per pytest-xdist worker, the user's KOMPAS untouched. Never the default: the server attaches to
the user's KOMPAS (PLAN §2; a launched instance takes a licence seat).

s76: DispatchEx("KOMPAS.Application.5") starts a new process; KompasObject.ksGetApplication7 gives its API7; the
instance is not in the ROT, so GetActiveObject keeps returning the user's one. Every instance started here is noted
in <base>/own-instances/<pid>.json with the starting process: attach mode ignores those processes (no
MULTIPLE_INSTANCES for the user's server while tests run), and an instance whose starter died is ended by the next
own-mode process (an orphan holds only test documents) — never by the user's server. A note counts only while its pid
is the very process noted (creation time, KOMPAS.exe): Windows reuses pids (perf 7eb28b5 P1)."""

from __future__ import annotations

import atexit
import json
import os
import time
from pathlib import Path
from typing import Any

from ..com.genpath import default_base

OWN_DIR_NAME = "own-instances"
_OWN: list[Any] = []                                   # [(IApplication raw, KompasObject raw, pid)] per process


def own_dir() -> Path:
    return default_base() / OWN_DIR_NAME


def launch_mode() -> str:
    return "own" if os.environ.get("KOMPAS_MCP_LAUNCH", "").strip().lower() == "own" else "attach"


def _alive(pid: int) -> bool:
    return _created(pid) is not None


def _created(pid: int) -> float | None:
    """Creation time of a running process (epoch s), None when it is not running."""
    import win32api
    import win32process
    try:
        h = win32api.OpenProcess(0x1000, False, int(pid))         # PROCESS_QUERY_LIMITED_INFORMATION
    except Exception:  # noqa: BLE001
        return None
    try:
        if win32process.GetExitCodeProcess(h) != 259:              # STILL_ACTIVE
            return None
        return win32process.GetProcessTimes(h)["CreationTime"].timestamp()
    except Exception:  # noqa: BLE001
        return None
    finally:
        win32api.CloseHandle(h)


GONE, OURS, UNKNOWN = "gone", "ours", "unknown"


def _probe(pid: int) -> tuple[str | None, float | None]:
    """(None, creation time) of a running process; (GONE, None) when Windows says there is none (OpenProcess:
    ERROR_INVALID_PARAMETER, or it exited); (UNKNOWN, None) when it could not be read (access denied, an error)."""
    import pywintypes
    import win32api
    import win32process
    try:
        h = win32api.OpenProcess(0x1000, False, int(pid))         # PROCESS_QUERY_LIMITED_INFORMATION
    except pywintypes.error as e:
        return (GONE if e.winerror == 87 else UNKNOWN), None      # 87: no such process; 5: access denied
    except Exception:  # noqa: BLE001
        return UNKNOWN, None
    try:
        if win32process.GetExitCodeProcess(h) != 259:              # STILL_ACTIVE
            return GONE, None
        return None, win32process.GetProcessTimes(h)["CreationTime"].timestamp()
    except Exception:  # noqa: BLE001
        return UNKNOWN, None
    finally:
        win32api.CloseHandle(h)


def _status(pid: int, created: Any, image: str | None = "kompas.exe") -> str:
    """perf 7269e32 P3: «gone» only when Windows says so — no such process, it exited, or the pid now belongs to
    a younger process / another image; a failed read is «unknown», never taken for gone (a reader in another
    process would drop a live instance's note: MULTIPLE_INSTANCES, and no orphan cleanup)."""
    st, t = _probe(pid)
    if st is not None:
        return st
    if created is None or t is None or abs(t - float(created)) >= 1.0:
        return GONE                                                # Windows gave the pid to another process
    img = _image(pid) if image else ""
    if img and img.lower() != image:
        return GONE
    return OURS


def _image(pid: int) -> str:
    """The executable's file name of a process ('' when it cannot be read)."""
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.windll.kernel32
    h = k32.OpenProcess(0x1000, False, int(pid))
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        n = wintypes.DWORD(len(buf))
        return os.path.basename(buf.value) if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)) else ""
    finally:
        k32.CloseHandle(h)


def _same(pid: int, created: Any) -> bool:
    """perf 7eb28b5 P1: a pid is only ours while it is the very process we noted (Windows reuses pids)."""
    t = _created(pid)
    return t is not None and created is not None and abs(t - float(created)) < 1.0


def launching_since() -> float | None:
    """The earliest start of an own instance still being launched by a live process (its pid not yet noted)."""
    d = own_dir()
    out = None
    for f in d.glob("launching-*.json") if d.is_dir() else ():
        try:
            rec = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        st = _status(int(rec.get("owner", 0)), rec.get("owner_created"), image=None)
        if st == GONE or time.time() - rec["since"] > 120:
            # its launcher died or it hangs: not a launch any more; only its own kind (own mode) tidies the mark,
            # a failed read keeps it (perf 7269e32 P3)
            if st == GONE and launch_mode() == "own":
                f.unlink(missing_ok=True)
            continue
        out = rec["since"] if out is None else min(out, rec["since"])
    return out


def own_pids(end_orphans: bool = False) -> set[int]:
    """KOMPAS processes started by own mode that are still running — checked by creation time and image, so a pid
    Windows gave to another process (the user's KOMPAS included) is never taken for ours: its note is dropped and
    nothing is ended. An instance whose starter died is ended only with end_orphans (own mode); the user's server
    (attach) just leaves it out."""
    out: set[int] = set()
    d = own_dir()
    if not d.is_dir():
        return out
    for f in d.glob("*.json"):
        try:
            pid = int(f.stem)
        except ValueError:
            continue                                   # a launching-<pid>.json mark
        try:
            rec = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            # perf 3f1a9b8: a note that cannot be read (held, half written) still names its pid — a live process
            # whose image is KOMPAS.exe or cannot be read is counted ours, never a second user KOMPAS
            st, _ = _probe(pid)
            img = _image(pid).lower() if st is None else ""
            if st == UNKNOWN or (st is None and img in ("", "kompas.exe")):
                out.add(pid)
            continue
        st = _status(pid, rec.get("created"))
        if st == GONE:
            if end_orphans:                    # perf 7269e32 P3: only the own mode tidies; the others only read
                f.unlink(missing_ok=True)
            continue
        owner_gone = _status(int(rec.get("owner", 0)), rec.get("owner_created"), image=None) == GONE
        if owner_gone and end_orphans and st == OURS:
            _end(pid)
            f.unlink(missing_ok=True)
            continue
        out.add(pid)
    return out


def _end(pid: int) -> None:
    import win32api
    try:
        h = win32api.OpenProcess(0x0001, False, pid)                # PROCESS_TERMINATE
        try:
            win32api.TerminateProcess(h, 1)
        finally:
            win32api.CloseHandle(h)
    except Exception:  # noqa: BLE001
        pass


def own_instance() -> tuple[Any, Any, int]:
    """(API7 IApplication, API5 KompasObject, pid) of this process's own KOMPAS, started on first use."""
    if _OWN:
        return _OWN[0][:3]
    import win32com.client
    import win32process
    d = own_dir()
    d.mkdir(parents=True, exist_ok=True)
    with _lifecycle(d):                                # perf 602834d P1: one KOMPAS starts or quits at a time
        own_pids(end_orphans=True)                     # end orphans first: their memory is this run's
        return _launch(d, win32com.client, win32process)


def _lifecycle(d: Path, timeout_s: float = 180.0) -> Any:
    """Crash E (docs/perf/CRASHES.md, 23.11): every KOMPAS rewrites the shared %APPDATA%/ASCON/KOMPAS-3D/25/
    UI_AppPaths.config when it starts and quits; two own instances quitting in the same second crashed one
    (IOException in File.InternalDelete <- GuiResources.AppPaths.Save, unhandled). Own instances start and quit one
    at a time under a cross-process lock (the gen_py lock class)."""
    from ..com.genpath import _Lock
    return _Lock(d, timeout_s=timeout_s)


def _write_json(path: Path, obj: dict[str, Any]) -> None:
    """Atomic: a reader in another process (the attach-only pass beside the workers, 24.11) never sees the note
    half written — own_pids skips an unreadable note, and by its next look the «launching» mark may be gone, so
    that instance read as a second user KOMPAS (MULTIPLE_INSTANCES)."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(obj), encoding="utf-8")
    for i in range(5):                 # perf 3f1a9b8: a reader holding the target (no FILE_SHARE_DELETE) blocks it
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if i == 4:
                raise
            time.sleep(0.05)   # perf-ok: lets the reader in another process close the note


def complete_windows_env(env: Any = None) -> list[str]:
    """Crash J (docs/perf/CRASHES.md, 30.11 14:05 and 14:06): an own KOMPAS started by a server whose environment was
    the MCP Python SDK's 12 default variables (stdio client without env) died in the WPF font cache
    (UriFormatException in MS.Internal.FontCache.Util..cctor): WINDIR, ProgramData, ALLUSERSPROFILE, PUBLIC and the
    rest were missing. The user's own environment block is added to what the process has — nothing set is
    overwritten. Returns the names added; never raises (without pywin32 the few well-known ones are made up from
    SystemRoot)."""
    env = os.environ if env is None else env
    added: list[str] = []

    def put(k: str, v: str) -> None:
        if k and v and k.upper() not in {x.upper() for x in env}:
            env[k] = v
            added.append(k)
    try:
        import win32api
        import win32con
        import win32profile
        import win32security
        tok = win32security.OpenProcessToken(win32api.GetCurrentProcess(), win32con.TOKEN_QUERY)
        for k, v in dict(win32profile.CreateEnvironmentBlock(tok, False)).items():
            put(str(k), str(v))
    except Exception:  # noqa: BLE001 - no pywin32 / no token: the minimum that WPF looks for
        root = env.get("SYSTEMROOT") or env.get("WINDIR") or r"C:\Windows"
        drive = os.path.splitdrive(root)[0] or "C:"
        put("WINDIR", root)
        put("ProgramData", drive + r"\ProgramData")
        put("ALLUSERSPROFILE", drive + r"\ProgramData")
        put("PUBLIC", drive + r"\Users\Public")
        put("ProgramFiles", drive + r"\Program Files")
        put("ProgramFiles(x86)", drive + r"\Program Files (x86)")
        put("CommonProgramFiles", drive + r"\Program Files\Common Files")
        put("OS", "Windows_NT")
    return added


def _launch(d: Path, win32com_client: Any, win32process: Any) -> tuple[Any, Any, int]:
    me = {"owner": os.getpid(), "owner_created": _created(os.getpid())}
    complete_windows_env()                             # crash J: DispatchEx hands this environment to KOMPAS.exe
    # perf cbf3c1d P3: DispatchEx takes ≈8 s before the pid is known; meanwhile the user's server would see two
    # KOMPAS.exe — a «launching» note tells it to leave out the ones created since
    mark = d / f"launching-{os.getpid()}.json"
    _write_json(mark, {**me, "since": time.time()})
    try:
        k5 = win32com_client.DispatchEx("KOMPAS.Application.5")
        app = k5.ksGetApplication7
        app.Visible = True                             # its windows (and modal boxes) can be seen and probed
        pid = win32process.GetWindowThreadProcessId(app.MainWindowHandle)[1]
        created = _created(pid)
        _write_json(d / f"{pid}.json", {**me, "created": created})
    finally:
        mark.unlink(missing_ok=True)
    _OWN.append((app, k5, pid, created))
    mark_window()
    atexit.register(_quit_own)
    return _OWN[0][:3]


OWN_CAPTION = "[ТЕСТ kompas-mcp — закроется сам] КОМПАС-3D"


def mark_window() -> None:
    """perf 03f9c4d P2: the test's own KOMPAS must not look like the user's (24.11: the user closed his own one as
    «the extra one») — its caption says so and the window stays minimised without taking the focus (s83: KOMPAS
    keeps the caption through documents and sketches; modal_dialog still sees a box of a minimised instance).
    Cheap: one GetWindowText when nothing changed."""
    if not _OWN:
        return
    try:
        import win32con
        import win32gui
        hwnd = _OWN[0][0].MainWindowHandle
        if win32gui.GetWindowText(hwnd) != OWN_CAPTION:
            win32gui.SetWindowText(hwnd, OWN_CAPTION)
        if not win32gui.IsIconic(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_SHOWMINNOACTIVE)
    except Exception:  # noqa: BLE001  (a caption only)
        pass


def _quit_own() -> None:
    """At the process end: close its documents without saving (test documents) and quit it."""
    if not _OWN:
        return
    app, _k5, pid, created = _OWN.pop()
    try:
        with _lifecycle(own_dir()):
            _quit(app, pid, created)
    except TimeoutError:
        _quit(app, pid, created)                       # the lock stayed taken: quit anyway, alone it is no worse


def quit_own_fast() -> None:
    """First thing the worker does when its stdin closes (crash-J follow-up, CRASHES.md item 15): the MCP SDK client
    waits 2 s after closing the server's stdin and then kills the whole process tree through a Job Object — an own
    KOMPAS started through COM is not in that tree and lived on with 1.5-2 GB. So: its documents closed without
    saving (test documents), Quit, no waiting for the process to go (its note is left; the next own start ends what
    is gone or orphaned). The lifecycle lock (two own KOMPAS quitting in the same second crash one: crash E) is
    taken for at most 0.8 s; without it only when it stays taken — a late instance beats a living one."""
    if not _OWN:
        return
    app, _k5, pid, created = _OWN.pop()

    def close_and_quit() -> None:
        if _modal_up(pid):
            return                    # a box open: Close / Quit would wait on it — ended below
        try:
            try:
                app.HideMessage = 2   # ksHideMessageNo: no question of its own while closing (test documents)
            except Exception:  # noqa: BLE001
                pass
            # pass 61 (group A): 12 documents (drawings of changed parts) took 14.6 s to close one by one — the
            # in-process --serve waits 10 s for the worker, killed it before Quit, and the own KOMPAS lived on.
            # Closed within CLOSE_BUDGET_S; what is left makes Quit ask «Сохранить?» — ended below
            docs = app.Documents
            end = time.monotonic() + CLOSE_BUDGET_S
            for i in reversed(range(docs.Count)):
                if time.monotonic() > end:
                    break
                try:
                    docs.Item(i).Close(0)
                except Exception:  # noqa: BLE001
                    pass
            import faulthandler
            faulthandler.disable()                      # KOMPAS leaves during Quit(): see _quit
            app.Quit()
        except Exception:  # noqa: BLE001
            pass
    try:
        with _lifecycle(own_dir(), timeout_s=0.8):
            close_and_quit()
    except TimeoutError:
        close_and_quit()
    _end_if_held(pid, created, QUIT_HOLD_S)


QUIT_HOLD_S = 2.0     # after Quit: how long a box that comes up still counts as holding the own KOMPAS
CLOSE_BUDGET_S = 3.0  # closing documents one by one before Quit: at most this (budget: --serve waits 10 s)


def _modal_up(pid: int) -> bool:
    """A box of KOMPAS open (pass 59: «Перестроить чертеж?» of a probe drawing): the main window — a visible top-level
    window of that process with no owner — is disabled. Plain win32, no COM (a COM call would wait on the box)."""
    try:
        import win32con
        import win32gui
        import win32process
    except ImportError:
        return False
    found: list[bool] = []

    def look(h: int, _: Any) -> bool:
        try:
            if (win32gui.IsWindowVisible(h) and not win32gui.IsWindowEnabled(h)
                    and win32gui.GetWindow(h, win32con.GW_OWNER) == 0
                    and win32process.GetWindowThreadProcessId(h)[1] == pid):
                found.append(True)
                return False
        except Exception:  # noqa: BLE001
            pass
        return True
    try:
        win32gui.EnumWindows(look, None)
    except Exception:  # noqa: BLE001  (EnumWindows raises when the callback stops it)
        pass
    return bool(found)


def _end_if_held(pid: int, created: Any, wait_s: float = 1.0) -> None:
    """perf (pass 59, group B): after --stop the own KOMPAS (PID 5016) stayed 60 s on «Перестроить чертеж?» — Close
    and Quit wait on a box, and nobody is there to answer it (taskkill by hand). Held by a box now, or a box came up
    within `wait_s` of the Quit: that very process is ended (its documents are test ones; never while WER writes its
    crash dump). Still leaving with no box: left to go on its own, as before."""
    end = time.monotonic() + wait_s
    while True:
        if not _same(pid, created):
            return
        if _modal_up(pid):
            break
        if time.monotonic() >= end:
            return
        time.sleep(0.2)   # perf-ok: at most wait_s, only while its own KOMPAS is still there after Quit
    if _wer_on(pid):
        return
    _end(pid)
    if _gone(pid, created, 2.0):
        try:
            (own_dir() / f"{pid}.json").unlink(missing_ok=True)
        except OSError:
            pass


def _quit(app: Any, pid: int, created: Any) -> None:
    try:
        docs = app.Documents
        for i in reversed(range(docs.Count)):
            try:
                docs.Item(i).Close(0)
            except Exception:  # noqa: BLE001
                pass
        import faulthandler
        # perf 7269e32: KOMPAS leaves during its own Quit(), COM turns that into RPC_S_CALL_FAILED (0x800706be) —
        # caught, but faulthandler prints it first as «Windows fatal exception», a false lead in a crash's logs
        faulthandler.disable()
        app.Quit()
    except Exception:  # noqa: BLE001
        pass
    # perf cbf3c1d P3: that very process, not its pid; its note goes only when it is gone. Perf 602834d P1: up to
    # 60 s, and never ended while Windows Error Reporting writes its dump (WerFault -p <pid>) — the crash E dump was
    # lost that way. Still there after a terminate: the note stays, the user's server leaves it out.
    if _gone(pid, created, 60.0):
        (own_dir() / f"{pid}.json").unlink(missing_ok=True)
        return
    end = time.monotonic() + 120.0
    while _wer_on(pid) and time.monotonic() < end:
        time.sleep(1.0)   # perf-ok: lets WER finish the crash dump of its own KOMPAS
    if not _same(pid, created):
        (own_dir() / f"{pid}.json").unlink(missing_ok=True)
        return
    _end(pid)
    if _gone(pid, created, 5.0):
        (own_dir() / f"{pid}.json").unlink(missing_ok=True)


def _wer_on(pid: int) -> bool:
    """WerFault.exe writing a report of this process (its command line has -p <pid>)."""
    try:
        import win32com.client
        rows = win32com.client.GetObject("winmgmts:").ExecQuery(
            "SELECT CommandLine FROM Win32_Process WHERE Name='WerFault.exe'")
        return any(f"-p {pid} " in f"{r.CommandLine or ''} " for r in rows)
    except Exception:  # noqa: BLE001
        return False


def _gone(pid: int, created: Any, wait_s: float) -> bool:
    end = time.monotonic() + wait_s
    while time.monotonic() < end:
        if not _same(pid, created):
            return True
        time.sleep(0.25)   # perf-ok: waits for its own KOMPAS to exit at the process end
    return not _same(pid, created)
