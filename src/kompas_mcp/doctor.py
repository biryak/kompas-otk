"""kompas-mcp doctor [--live] [--json]  — environment check (PLAN §10). Never starts KOMPAS."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import platform
import struct
import sys
from typing import Any

OK, WARN, FAIL = "OK", "WARN", "FAIL"


def _check(name: str, fn) -> dict[str, Any]:
    try:
        status, detail = fn()
    except Exception as e:  # noqa: BLE001
        status, detail = FAIL, f"{type(e).__name__}: {e}"
    return {"check": name, "status": status, "detail": detail}


def c_os():
    ver = platform.version()
    return (OK if sys.platform == "win32" else FAIL), f"{platform.system()} {platform.release()} ({ver})"


def c_bitness():
    bits = struct.calcsize("P") * 8
    return (OK if bits == 64 else FAIL), f"Python {platform.python_version()} {bits}-bit"


def c_kompas_registration():
    from .com.install import find_install
    inst = find_install()
    import win32api
    info = win32api.GetFileVersionInfo(str(inst.exe), "\\")
    ms, ls = info["FileVersionMS"], info["FileVersionLS"]
    ver = f"{ms >> 16}.{ms & 0xFFFF}.{ls >> 16}.{ls & 0xFFFF}"
    major = ms >> 16
    st = OK if major == 25 else (WARN if major in (23, 24) else FAIL)
    return st, f"{inst.exe} v{ver}" + ("" if st == OK else " (untested version)")


def c_typelibs():
    import pythoncom

    from .com.install import find_install
    out = []
    for key, path in find_install().tlbs.items():
        guid, lcid, _s, major, minor, _f = pythoncom.LoadTypeLib(str(path)).GetLibAttr()
        pythoncom.LoadRegTypeLib(guid, major, minor, lcid)  # raises if not registered
        out.append(f"{key}={guid} {major}.{minor}")
    return OK, "; ".join(out)


def c_contract():
    import json as _j
    from pathlib import Path

    from .com.install import find_install
    fp = find_install().tlb_fingerprint()
    # fingerprints of the KOMPAS versions the release was tested against (packaged; generated from
    # tests/contracts/*.json — tests/unit/test_phase4.py keeps them in sync)
    data = Path(__file__).resolve().parent / "data" / "tested_tlb.json"
    known = {v: k for k, v in _j.loads(data.read_text(encoding="utf-8")).items()} if data.is_file() else {}
    if fp in known:
        return OK, f"type libraries match tested snapshot {known[fp]}"
    return WARN, f"type libraries ({fp[:12]}) differ from tested snapshots {sorted(known.values())}"


def c_gen_py():
    from .com.genpath import default_base
    from .com.install import find_install
    base = default_base() / "gen_py" / find_install().tlb_fingerprint()[:12]
    base.mkdir(parents=True, exist_ok=True)
    probe = base / ".write_test"
    probe.write_text("x")
    probe.unlink()
    return OK, str(base)


def c_integrity():
    import win32api
    import win32security
    tok = win32security.OpenProcessToken(win32api.GetCurrentProcess(), win32security.TOKEN_QUERY)
    sid, _ = win32security.GetTokenInformation(tok, win32security.TokenIntegrityLevel)
    rid = int(win32security.ConvertSidToStringSid(sid).split("-")[-1])
    if rid >= 0x3000:
        return FAIL, "process is elevated (High integrity): run the client WITHOUT 'Run as administrator'"
    return OK, "Medium integrity (not elevated)"


def c_session():
    import win32ts
    sid = win32ts.ProcessIdToSessionId(os.getpid())
    return (FAIL if sid == 0 else OK), f"session {sid}" + (" (service session: KOMPAS needs a desktop)"
                                                            if sid == 0 else "")


def c_processes():
    import win32com.client
    wmi = win32com.client.GetObject("winmgmts:")
    rows = list(wmi.ExecQuery("SELECT ProcessId, ParentProcessId FROM Win32_Process WHERE Name='KOMPAS.exe'"))
    pids = {int(r.ProcessId) for r in rows}
    # KOMPAS's own helper children (crash reporters/converters, phase 3) are not separate instances
    n = sum(1 for r in rows if int(r.ParentProcessId) not in pids)
    if n == 1:
        return OK, "1 KOMPAS-3D process running"
    if n == 0:
        return WARN, "KOMPAS-3D is not running (start it before using the server)"
    return FAIL, f"{n} KOMPAS-3D processes: close extras (attach would be ambiguous)"


def c_policy():
    from .policy import load_policy
    p = load_policy()
    st = OK if p.managed else WARN
    return st, json.dumps(p.summary(), ensure_ascii=False)


def c_live():
    from .supervisor import Supervisor

    async def go():
        sup = Supervisor(backend="com")
        try:
            return await sup.call("status", timeout=60)
        finally:
            await sup.close()
    s = asyncio.run(go())
    k = s["kompas"]
    detail = f"attached: v{k['version']} build {k['build']} pid {k['pid']} variant {k['variant']}"
    if s.get("modal_dialog"):
        return WARN, detail + "; a modal dialog is open"
    return OK, detail


CHECKS = [("os", c_os), ("python", c_bitness), ("kompas", c_kompas_registration), ("typelibs", c_typelibs),
          ("contract", c_contract), ("gen_py", c_gen_py), ("integrity", c_integrity), ("session", c_session),
          ("processes", c_processes), ("policy", c_policy)]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="kompas-mcp doctor")
    ap.add_argument("--live", action="store_true", help="also attach to the running KOMPAS")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    checks = list(CHECKS) + ([("live", c_live)] if a.live else [])
    results = [_check(n, f) for n, f in checks]
    if a.json:
        print(json.dumps(results, ensure_ascii=False, indent=1))
    else:
        for r in results:
            print(f"[{r['status']:4}] {r['check']:10} {r['detail']}")
    return 1 if any(r["status"] == FAIL for r in results) else 0
