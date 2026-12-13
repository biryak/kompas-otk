"""Snapshot KOMPAS type libraries into tests/contracts/<tag>.json (no KOMPAS needed).

Usage: python -I tools/tlb_snapshot.py [tag]      (tag defaults to v<major> from exe FileVersion)

The snapshot holds lib attributes (GUID, version, lcid), sha256 of each .tlb and the member
names of every interface/dispatch/enum. Contract tests check that every API name the facade
uses (@uses("IPart7.GetGabarit")) exists in the snapshot for each supported version.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import pythoncom  # noqa: E402
import win32api  # noqa: E402

from kompas_mcp.com.install import find_install  # noqa: E402

KINDS = {0: "enum", 3: "interface", 4: "dispatch", 5: "coclass"}
INVKIND = {1: "method", 2: "get", 4: "put", 8: "putref"}


def file_version(path: Path) -> str:
    info = win32api.GetFileVersionInfo(str(path), "\\")
    ms, ls = info["FileVersionMS"], info["FileVersionLS"]
    return f"{ms >> 16}.{ms & 0xFFFF}.{ls >> 16}.{ls & 0xFFFF}"


def snapshot_tlb(path: Path) -> dict:
    tl = pythoncom.LoadTypeLib(str(path))
    guid, lcid, _sys, major, minor, _flags = tl.GetLibAttr()
    types: dict[str, dict] = {}
    for i in range(tl.GetTypeInfoCount()):
        ti = tl.GetTypeInfo(i)
        ta = ti.GetTypeAttr()
        kind = KINDS.get(ta.typekind)
        if kind is None:
            continue
        name = tl.GetDocumentation(i)[0]
        entry: dict = {"kind": kind, "iid": str(ta.iid)}
        if ta.typekind in (3, 4):
            members: dict[str, list[str]] = {}
            for j in range(ta.cFuncs):
                fd = ti.GetFuncDesc(j)
                names = ti.GetNames(fd.memid)
                members.setdefault(names[0], []).append(INVKIND.get(fd.invkind, "?"))
            entry["members"] = {k: sorted(set(v)) for k, v in sorted(members.items())}
        elif ta.typekind == 0:
            entry["values"] = {ti.GetNames(ti.GetVarDesc(j).memid)[0]: ti.GetVarDesc(j).value
                               for j in range(ta.cVars)}
        types[name] = entry
    return {
        "file": path.name,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "guid": str(guid), "lcid": lcid, "version": f"{major}.{minor}",
        "types": dict(sorted(types.items())),
    }


def main() -> None:
    inst = find_install()
    ver = file_version(inst.exe)
    tag = sys.argv[1] if len(sys.argv) > 1 else f"v{ver.split('.')[0]}"
    snap = {"kompas_exe_version": ver, "tlb_fingerprint": inst.tlb_fingerprint(),
            "libs": {k: snapshot_tlb(p) for k, p in sorted(inst.tlbs.items())}}
    out = ROOT / "tests" / "contracts" / f"{tag}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(snap, ensure_ascii=False, indent=1), encoding="utf-8")
    fps = {p.stem: json.loads(p.read_text(encoding="utf-8"))["tlb_fingerprint"]
           for p in sorted(out.parent.glob("v*.json"))}
    packaged = ROOT / "src" / "kompas_mcp" / "data" / "tested_tlb.json"
    packaged.write_text(json.dumps(fps, indent=1) + "\n", encoding="utf-8")  # what `doctor` checks against
    counts = {k: len(v["types"]) for k, v in snap["libs"].items()}
    print(f"{out} exe={ver} types={counts}", file=sys.stderr)


if __name__ == "__main__":
    main()
