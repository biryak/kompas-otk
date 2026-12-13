"""Isolated, versioned gen_py cache for pywin32 early binding.

pywin32 decides where generated wrappers live when `win32com` is first imported
(registry GenPath, site-packages\\win32com\\gen_py, or %TEMP%\\gen_py). The shared
location is wiped by cleanup tools and shared across KOMPAS versions whose type
libraries may carry identical GUID/version. We therefore pin gen_py to
%LOCALAPPDATA%\\kompas-mcp\\gen_py\\<sha256(TLBs)[:12]>\\py<maj><min> *before*
win32com is imported (see docs/plan/PLAN.md §2).
"""

from __future__ import annotations

import os
import sys
import types
from pathlib import Path


def default_base() -> Path:
    return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "kompas-mcp"


def isolate_gen_py(fingerprint: str, base: Path | None = None) -> Path:
    """Must be called before the first `import win32com` in the process (idempotent for the same path)."""
    base = base or default_base()
    path = base / "gen_py" / fingerprint[:12] / f"py{sys.version_info.major}{sys.version_info.minor}"
    if "win32com" in sys.modules:
        current = getattr(sys.modules.get("win32com.gen_py"), "__path__", [""])[0]
        if os.path.normcase(current) == os.path.normcase(str(path)):
            return path
        raise RuntimeError(f"isolate_gen_py() must run before win32com is imported (gen_py is at {current})")
    path.mkdir(parents=True, exist_ok=True)

    mod = types.ModuleType("win32com.gen_py")
    mod.__path__ = [str(path)]
    sys.modules["win32com.gen_py"] = mod

    import win32com  # noqa: E402  (deliberately after the sys.modules patch)

    # Registry GenPath (HKLM) may have set __gen_path__ to something else; override.
    win32com.__gen_path__ = str(path)

    # the import reads <gen_py>/dicts.dat; load_modules of another process (a server, a live run, an xdist worker)
    # may be writing it under the lock at that moment: an unlocked read got a cut file (EOFError «Ran out of input»)
    # and left win32com.client half-imported — the rare «3 errors» of the unit run (found 23.11.2026)
    with _Lock(path):
        from win32com.client import gencache

    gencache.is_readonly = False
    actual = os.path.normcase(os.path.abspath(gencache.GetGeneratePath()))
    if actual != os.path.normcase(str(path)):
        raise RuntimeError(f"gen_py isolation failed: pywin32 uses {actual}, expected {path}")
    return path


class _Lock:
    """Cross-process lock on <gen_py>/.lock (msvcrt byte lock): several servers (one per AI session), tests and
    spikes share the gen_py cache; without the lock two processes generated the same wrappers at once and left
    API7 in on-demand form without IApplication — KOMPAS could not be attached by anyone (live, 0.7.1)."""

    def __init__(self, path: Path, timeout_s: float = 120.0, poll_s: float = 0.2) -> None:
        self.path, self.timeout_s, self.poll_s, self.fh = path / ".lock", timeout_s, poll_s, None

    def __enter__(self) -> _Lock:
        import msvcrt
        import time
        self.fh = open(self.path, "a+b")                     # noqa: SIM115 - released in __exit__
        deadline = time.monotonic() + self.timeout_s
        while True:
            try:
                self.fh.seek(0)
                msvcrt.locking(self.fh.fileno(), msvcrt.LK_NBLCK, 1)
                return self
            except OSError:
                if time.monotonic() > deadline:
                    self.fh.close()                          # __exit__ does not run after a failed __enter__
                    raise TimeoutError(f"locked by another process: {self.path}") from None
                time.sleep(self.poll_s)  # perf-ok: polls the gen_py lock held by another process

    def __exit__(self, *exc: object) -> None:
        import msvcrt
        try:
            self.fh.seek(0)
            msvcrt.locking(self.fh.fileno(), msvcrt.LK_UNLCK, 1)
        finally:
            self.fh.close()


# a class every generated library must have; a module without it is broken (on-demand form, cut file)
_PROBE = {"api7": "IApplication", "api5": "KompasObject"}


def _usable(mod: object, key: str) -> bool:
    file = getattr(mod, "__file__", "") or ""
    if file.endswith("__init__.py"):                          # on-demand package: classes appear only lazily
        return False
    probe = _PROBE.get(key)
    return probe is None or hasattr(mod, probe)


BROKEN_KEEP_S = 7 * 24 * 3600     # a broken module set aside is kept a week for diagnosis, then removed


def _drop_old_broken(gen_path: Path) -> None:
    """Remove .broken-* copies older than BROKEN_KEEP_S (perf e9e2676 P3: a broken API7 copy is ~11 MB)."""
    import shutil
    import time
    now = time.time()
    for p in gen_path.glob("*.broken-*"):
        try:                                                  # age from the name: a move keeps the old mtime
            when = int(p.name.rsplit("-", 1)[-1])             # (perf ebd1fc3)
        except ValueError:
            continue
        try:
            if now - when > BROKEN_KEEP_S:
                shutil.rmtree(p) if p.is_dir() else p.unlink()
        except OSError:
            pass                                              # in use / no rights: next start


def load_modules(tlbs: dict[str, Path], gen_path: Path) -> dict[str, object]:
    """Early-binding wrappers for KOMPAS type libraries, generated ONCE, in full (not on demand), under a lock;
    a broken module found in the cache is moved aside (.broken-<pid>-<time>) and generated again."""
    import shutil
    import time

    import pythoncom
    from win32com.client import gencache
    gencache.bForDemandDefault = 0
    mods: dict[str, object] = {}
    with _Lock(gen_path):
        _drop_old_broken(gen_path)
        for key, path in tlbs.items():
            a = pythoncom.LoadTypeLib(str(path)).GetLibAttr()
            mod = gencache.EnsureModule(str(a[0]), a[1], a[3], a[4], bForDemand=0)
            if mod is None or not _usable(mod, key):
                name = gencache.GetGeneratedFileName(a[0], a[1], a[3], a[4])
                stamp = f".broken-{os.getpid()}-{int(time.time())}"
                for p in (gen_path / name, gen_path / f"{name}.py"):
                    if p.exists():
                        shutil.move(str(p), str(gen_path / (p.name + stamp)))
                for m in [m for m in sys.modules if m.startswith(f"win32com.gen_py.{name}")]:
                    del sys.modules[m]
                gencache.MakeModuleForTypelib(a[0], a[1], a[3], a[4], bForDemand=0)
                mod = gencache.EnsureModule(str(a[0]), a[1], a[3], a[4], bForDemand=0)
                if mod is None or not _usable(mod, key):
                    raise RuntimeError(f"could not generate KOMPAS wrappers for {key} in {gen_path}")
            mods[key] = mod
    return mods
