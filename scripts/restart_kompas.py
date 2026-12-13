"""Restart the ATTACHED KOMPAS before a full live run, without KOMPAS opening the files of earlier runs
(backlog-next A2, perf 691975f / 78eb17e / 30172b4).

    python scripts/restart_kompas.py              # quit it normally, clean the recent list, start it again
    python scripts/restart_kompas.py --no-start   # quit and clean only
    python scripts/restart_kompas.py --discard-unsaved   # also drop NEW unsaved documents (probes of an agent): only
                                                          # after reading doc_list — it holds nothing of the user's

What goes wrong without it: KOMPAS keeps its recent list in memory, writes %APPDATA%/ASCON/KOMPAS-3D/<ver>/
recent_files.xml at a normal exit and reads it at the next start; the start page then looks for the models of the
listed drawings and asks «Не найден файл модели» for every test file that is gone (a modal window that blocks the
run). So between the exit and the start the entries of the live-test folders (and of vanished files under %TEMP%) are
taken out of that file. Paths of the user's own documents are never touched.

The script never closes a document that is not the tests' own: a document outside the temp folder, or with
unsaved changes, stops it (the user's work)."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

LIVE_ROOT = Path(tempfile.gettempdir()) / "kompas-mcp-live-tests"
KOMPAS_EXE = Path(r"C:\Program Files\ASCON\KOMPAS-3D v25\Bin\KOMPAS.exe")


def recent_files_paths() -> list[Path]:
    base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / "ASCON" / "KOMPAS-3D"
    return sorted(base.glob("*/recent_files.xml"))


def prune_recent(text: str, live_root: Path = LIVE_ROOT, temp_root: Path | None = None) -> tuple[str, list[str]]:
    """`recent_files.xml` text without the entries of the live-test folders and the vanished files under the temp
    folder; returns (new text, dropped paths). Other entries and the rest of the file are kept byte for byte."""
    live = os.path.normcase(str(live_root)) + os.sep
    temp = os.path.normcase(str(temp_root or tempfile.gettempdir())) + os.sep
    dropped: list[str] = []

    def keep(m: re.Match[str]) -> str:
        path = m.group(1)
        norm = os.path.normcase(os.path.normpath(path))
        if norm.startswith(live) or (norm.startswith(temp) and not os.path.exists(path)):
            dropped.append(path)
            return ""
        return m.group(0)

    # an entry is a whole line: «\t<file>path</file>\n» (the file is UTF-16 with a BOM; read as text)
    new = re.sub(r"[ \t]*<file>(.*?)</file>[ \t]*\r?\n?", keep, text)
    return new, dropped


def prune_files(paths: list[Path] | None = None, live_root: Path = LIVE_ROOT,
                temp_root: Path | None = None) -> list[str]:
    dropped: list[str] = []
    for f in paths if paths is not None else recent_files_paths():
        raw = f.read_bytes()
        enc = "utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8"
        text = raw.decode(enc)
        new, gone = prune_recent(text, live_root, temp_root)
        if gone:
            # keep the BOM and the line ends the file had: encode with the same codec («utf-16» writes a BOM)
            tmp = f.with_suffix(".tmp")
            tmp.write_bytes(new.encode(enc))
            os.replace(tmp, f)
            dropped += gone
    return dropped


SETTLE_S = 20.0


def _ours(path: str) -> bool:
    """A document of the tests or a spike: under the live-test folder or the temp folder (never the user's own)."""
    p = os.path.normcase(os.path.normpath(path))
    return any(p.startswith(os.path.normcase(str(r)) + os.sep) for r in (LIVE_ROOT, Path(tempfile.gettempdir())))


def _main_enabled(app) -> bool:
    import win32gui
    return bool(win32gui.IsWindowEnabled(app.MainWindowHandle))


def prune_recovery_files(temp_root: Path | None = None) -> list[str]:
    """KOMPAS keeps a working copy of every open document in %TEMP% (`<random>.m3$`, `.a3$`, `.cd$` …). One left by
    an instance that was killed brings the document back (with its «file not found» window) in the NEXT KOMPAS —
    live: a document of a killed own instance came back in the attached one (s125 → restart 27.11.2026). With KOMPAS
    not running, the copies of documents that lived under the temp folder are deleted: the tests' and spikes' own,
    never one of a document elsewhere. The path is looked for as UTF-16 (any alignment) and as ANSI."""
    root = Path(temp_root or tempfile.gettempdir())
    needles = [str(root).encode("utf-16-le"), str(root).encode("cp1251", "ignore")]
    gone: list[str] = []
    for f in root.glob("*$"):
        if not f.is_file() or len(f.suffix) != 4:           # `name.m3$`: dot, two letters or a letter and a digit, «$»
            continue
        try:
            data = f.read_bytes()
        except OSError:
            continue
        if any(n and (n in data or n in data[1:]) for n in needles):
            try:
                f.unlink()
                gone.append(f.name)
            except OSError:
                pass
    return gone


def _attached():
    import win32com.client
    try:
        return win32com.client.GetActiveObject("KOMPAS.Application.7")
    except Exception:  # noqa: BLE001
        return None


def _kompas_pids() -> list[int]:
    out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq KOMPAS.exe", "/FO", "CSV", "/NH"],  # noqa: S607
                         capture_output=True, encoding="cp866", errors="replace", timeout=15, check=False).stdout
    return [int(p) for p in re.findall(r'^"[^"]*","(\d+)"', out, re.M)]


def _attached_pids() -> set[int]:
    """KOMPAS.exe processes that are not the tests' own instances (noted in own-instances)."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
    from kompas_mcp.backends import com_own
    return set(_kompas_pids()) - set(com_own.own_pids())


def quit_attached(discard_unsaved: bool = False) -> str | None:
    """Closes the tests' own documents and quits the attached KOMPAS. Returns a reason it did NOT, or None."""
    app = _attached()
    if app is None:
        return None
    if not _attached_pids():
        return "the KOMPAS in the ROT is one of the tests' own instances: not touching it"
    docs = app.Documents
    mine = []
    for i in range(docs.Count):
        d = docs.Item(i)
        path = str(d.PathName or "")
        changed = bool(d.Changed)
        if path and _ours(path):
            mine.append(d)
        elif discard_unsaved and not path:
            mine.append(d)                                  # --discard-unsaved: a new unsaved document (a probe)
        elif path or changed:
            return f"a document that is not the tests' own is open: {path or d.Name!r} (changed={changed})"
        else:
            mine.append(d)                                  # a new empty unsaved document: nothing to lose
    for d in reversed(mine):
        d.Close(0)
    left = app.Documents.Count
    if left:                  # a document KOMPAS did not close would be restored with the session after the restart
        return f"{left} document(s) did not close: not quitting (KOMPAS would restore them at the next start)"
    app.Quit()
    return None


def main(argv: list[str]) -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    before = _attached_pids()
    if _attached() is not None:
        why = quit_attached("--discard-unsaved" in argv)
        if why:
            print("NOT restarted:", why)
            return 2
    for _ in range(240):                                    # KOMPAS writes recent_files.xml while it exits
        if not (_attached_pids() & before):
            break
        time.sleep(0.5)  # perf-ok: waits for KOMPAS to exit
    else:
        print("KOMPAS did not exit in 120 s (or runs but cannot be attached): not touching its files")
        return 3
    gone = prune_recovery_files()
    if gone:
        print(f"recovery copies of earlier runs removed: {gone}")
    dropped = prune_files()
    print(f"recent list: {len(dropped)} entries of earlier runs taken out" + "".join(f"\n  {p}" for p in dropped))
    if "--no-start" in argv:
        return 0
    subprocess.Popen([str(KOMPAS_EXE)], close_fds=True)  # noqa: S603
    app = None
    for _ in range(240):
        app = _attached()
        if app is not None:
            try:
                app.Documents.Count
                break
            except Exception:  # noqa: BLE001
                app = None
        time.sleep(0.5)  # perf-ok: waits for KOMPAS to start
    if app is None:
        print("KOMPAS did not come up in 120 s")
        return 3
    # COM answers before KOMPAS has finished starting: a restored session and the progress window come later, so
    # it is watched until nothing changes for SETTLE_S (an earlier version reported «0 documents» too soon, and the
    # attach-only tests found two documents of old runs and a window)
    quiet_since = time.monotonic()
    seen = -1
    while time.monotonic() - quiet_since < SETTLE_S:
        try:
            n = app.Documents.Count
            enabled = _main_enabled(app)
        except Exception:  # noqa: BLE001
            n, enabled = -2, False
        if (n, enabled) != (seen, True) or not enabled:
            quiet_since, seen = time.monotonic(), n
        time.sleep(1)  # perf-ok: watches KOMPAS finish its start
    docs = app.Documents
    foreign = []
    for i in reversed(range(docs.Count)):
        d = docs.Item(i)
        path = str(d.PathName or "")
        if path and _ours(path):
            print(f"closing a document of an earlier run that KOMPAS restored: {path}")
            d.Close(0)
        else:
            foreign.append(path or str(d.Name))
    print(f"KOMPAS started, {docs.Count} documents open" + (f" ({foreign})" if foreign else ""))
    return 0 if not foreign else 4

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
