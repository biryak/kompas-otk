"""ПОЛИНОМ «Материалы и сортаменты» handbook through its materials integrator (spike s44).

KOMPAS's IApplicationDialogs.ChoiceMaterial opens the plain density table (graphic.dsn); the handbook behind the
second button of a part's «Материал» field is the .NET COM class Ascon.Polynom.Materials.Integrator.
IMaterials.SelectObject(location, options, hwnd, paramType) opens it for the USER: `options` are the classes that
may be picked (ObjectClass.Material = 1; 0 refuses every pick), `location` is where it opens (the part's current
material, like KOMPAS does). The picked object gives its name, the «Плотность» property in kg/m3 and its id — the
location KOMPAS keeps in IMassInertiaParam7.MaterialLocation.

It runs in a short-lived helper process (`python -m kompas_mcp.com.polynom`): the integrator throws in its
finalizer when a process exits (live), and its window belongs to the calling process, which must be able to bring
it in front of KOMPAS. The helper prints one JSON line and ends with TerminateProcess, before any finalizer."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from typing import Any

PROGID = "Ascon.Polynom.Materials.Integrator"
CLASS_MATERIAL = 1               # ObjectClass flags of what may be picked
DENSITY_PROP = "Плотность"       # kg/m3


def pick(hwnd: int, start: str = "", timeout_s: float = 570.0) -> dict[str, Any]:
    """Open the handbook window over `hwnd` and wait for the user. Returns
    {"available": True, "cancelled": bool, "material", "density_g_cm3", "location"} or
    {"available": False, "reason": …} when the integrator cannot be used (then the caller falls back)."""
    cmd = [sys.executable, "-I", "-m", "kompas_mcp.com.polynom", "--hwnd", str(int(hwnd)), "--start", start or ""]
    try:
        # stdin=DEVNULL: the worker's own stdin is a synchronous pipe its reader thread is blocked on; a child that
        # inherits it hangs in interpreter start-up (querying the handle waits for that read) — live, no window
        p = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout_s,
                           creationflags=subprocess.CREATE_NO_WINDOW, encoding="utf-8", errors="replace",
                           check=False)
    except subprocess.TimeoutExpired:                  # the window closes with the killed helper
        return {"available": True, "cancelled": True, "timed_out": True}
    except OSError as e:
        return {"available": False, "reason": f"helper did not start: {e}"}
    for line in reversed((p.stdout or "").splitlines()):
        if line.startswith("{"):
            try:
                return json.loads(line)
            except ValueError:
                break
    return {"available": False, "reason": f"helper exit code {p.returncode}",
            "stderr": (p.stderr or "").strip()[-300:]}


def _raise_window(stop: Any) -> None:
    """The window is ours but this process is not in the foreground, so it opens behind KOMPAS: attach to the
    foreground thread's input to be allowed to bring it up; if Windows still refuses, flash it in the taskbar."""
    import ctypes
    import time
    from ctypes import wintypes
    u32, k32, pid = ctypes.windll.user32, ctypes.windll.kernel32, os.getpid()
    proto = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    deadline = time.monotonic() + 60
    while not stop.is_set() and time.monotonic() < deadline:
        found: list[int] = []

        def cb(h: int, _l: int, found: list[int] = found) -> bool:
            p = wintypes.DWORD()
            u32.GetWindowThreadProcessId(h, ctypes.byref(p))
            if p.value == pid and u32.IsWindowVisible(h) and u32.GetWindowTextLengthW(h) > 0:
                found.append(h)
            return True
        u32.EnumWindows(proto(cb), 0)
        if found:
            h = found[0]
            fg_thread = u32.GetWindowThreadProcessId(u32.GetForegroundWindow(), None)
            me = k32.GetCurrentThreadId()
            u32.AttachThreadInput(me, fg_thread, True)
            u32.ShowWindow(h, 9)                                    # SW_RESTORE
            u32.BringWindowToTop(h)
            u32.SetForegroundWindow(h)
            u32.AttachThreadInput(me, fg_thread, False)
            if u32.GetForegroundWindow() != h:
                class FLASHWINFO(ctypes.Structure):
                    _fields_ = [("cbSize", wintypes.UINT), ("hwnd", wintypes.HWND), ("dwFlags", wintypes.DWORD),
                                ("uCount", wintypes.UINT), ("dwTimeout", wintypes.DWORD)]
                u32.FlashWindowEx(ctypes.byref(FLASHWINFO(ctypes.sizeof(FLASHWINFO), h, 3 | 12, 0, 0)))
            return
        time.sleep(0.2)  # perf-ok: lets the ПОЛИНОМ window come to the front


def _density_g_cm3(obj: Any) -> float | None:
    try:
        v = obj.GetProperty(DENSITY_PROP).Value
        return float(str(v).replace(",", ".").strip()) / 1000.0
    except Exception:  # noqa: BLE001 - a handbook entry without a density
        return None


def _helper(hwnd: int, start: str) -> dict[str, Any]:
    import threading

    import pythoncom
    import win32com.client
    pythoncom.CoInitialize()
    try:
        mats = win32com.client.Dispatch(PROGID).Materials
    except pythoncom.com_error as e:
        return {"available": False, "reason": f"{PROGID} is not available: {e.strerror or e}"}
    stop = threading.Event()
    threading.Thread(target=_raise_window, args=(stop,), daemon=True).start()
    try:
        picked = mats.SelectObject(start or "", CLASS_MATERIAL, int(hwnd), 0)
    except pythoncom.com_error as e:
        return {"available": False, "reason": f"the handbook failed: {e.strerror or e}"}
    finally:
        stop.set()
    if picked is None:
        return {"available": True, "cancelled": True}
    out: dict[str, Any] = {"available": True, "cancelled": False, "material": str(picked.Name),
                           "density_g_cm3": _density_g_cm3(picked), "location": ""}
    try:
        out["location"] = str(picked.AsSimpleObject().Id)
    except Exception:  # noqa: BLE001 - the material is still usable without its link
        pass
    return out


def main(argv: list[str]) -> None:
    import ctypes
    args = dict(zip(argv[::2], argv[1::2], strict=False))
    try:
        res = _helper(int(args.get("--hwnd", "0")), args.get("--start", ""))
    except Exception as e:  # noqa: BLE001 - always answer with one JSON line
        res = {"available": False, "reason": f"{type(e).__name__}: {e}"}
    sys.stdout.write(json.dumps(res) + "\n")        # ASCII: under -I the pipe is in the ANSI code page
    sys.stdout.flush()
    k32 = ctypes.windll.kernel32                   # end before the integrator's finalizer throws on exit
    k32.TerminateProcess(k32.GetCurrentProcess(), 0)


if __name__ == "__main__":
    main(sys.argv[1:])
