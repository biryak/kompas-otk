"""kompas://api/{name}: a short description of one KOMPAS API interface or enum, read from the type libraries of the
KOMPAS installed on this machine (no KOMPAS process needed, nothing packaged). Replaces an `api_doc` tool (PLAN §5).

Interfaces: one compact line per member, `Name(p1, p2) [get/put]`; the help string of a member comes from
kompas://api/{name}/{member} (perf 42dd6bd: help strings were ~55 % of a 41 KB answer).
Enums: name -> value. Unknown names: the closest matches.
"""

from __future__ import annotations

import difflib
import threading
from typing import Any

INVKIND = {1: "method", 2: "get", 4: "put", 8: "putref"}
KINDS = {0: "enum", 3: "interface", 4: "dispatch"}
SKIP = {"QueryInterface", "AddRef", "Release", "GetTypeInfoCount", "GetTypeInfo", "GetIDsOfNames", "Invoke"}

_lock = threading.Lock()
_idx: dict[str, tuple[str, Any, int]] | None = None


def _index() -> dict[str, tuple[str, Any, int]]:
    """name -> (lib key, ITypeLib, index); loaded once per server process (locked: concurrent first reads)."""
    global _idx
    with _lock:
        if _idx is None:
            import pythoncom

            from .install import find_install
            out: dict[str, tuple[str, Any, int]] = {}
            for key, path in sorted(find_install().tlbs.items()):
                tl = pythoncom.LoadTypeLib(str(path))
                for i in range(tl.GetTypeInfoCount()):
                    out.setdefault(tl.GetDocumentation(i)[0], (key, tl, i))
            _idx = out
        return _idx


def _lookup(name: str) -> tuple[str, tuple[str, Any, int] | None, dict[str, tuple[str, Any, int]]]:
    idx = _index()
    if name in idx:
        return name, idx[name], idx
    low = {k.lower(): k for k in idx}
    real = low.get(name.lower())
    return (real, idx[real], idx) if real else (name, None, idx)


def _members(ti: Any, ta: Any) -> dict[str, dict[str, Any]]:
    members: dict[str, dict[str, Any]] = {}
    for j in range(ta.cFuncs):
        fd = ti.GetFuncDesc(j)
        names = ti.GetNames(fd.memid)
        if names[0] in SKIP:
            continue
        m = members.setdefault(names[0], {"kinds": [], "memid": fd.memid})
        kind = INVKIND.get(fd.invkind, "?")
        if kind not in m["kinds"]:
            m["kinds"].append(kind)
        if fd.invkind == 1 or (fd.invkind == 2 and len(names) > 1):
            m["params"] = list(names[1:])
    return dict(sorted(members.items()))


def _line(n: str, m: dict[str, Any]) -> str:
    sig = f"{n}({', '.join(m['params'])})" if "params" in m or "method" in m["kinds"] else n
    props = [k for k in m["kinds"] if k != "method"]
    return sig + (f" [{'/'.join(props)}]" if props else "")


def describe(name: str, member: str | None = None) -> dict[str, Any]:
    name, hit, idx = _lookup(name)
    if hit is None:
        return {"name": name, "found": False,
                "similar": difflib.get_close_matches(name, list(idx), n=10, cutoff=0.6)}
    key, tl, i = hit
    ti = tl.GetTypeInfo(i)
    ta = ti.GetTypeAttr()
    res: dict[str, Any] = {"name": name, "found": True, "library": key, "kind": KINDS.get(ta.typekind, "other")}
    if ta.typekind == 0:
        if not member:
            doc = tl.GetDocumentation(i)[1]
            if doc:
                res["doc"] = doc
        vals = {}
        for j in range(ta.cVars):
            vd = ti.GetVarDesc(j)
            vals[ti.GetNames(vd.memid)[0]] = vd.value
        if member:                                      # perf 1a05e42: one value, not the whole enum
            real = member if member in vals else next((k for k in vals if k.lower() == member.lower()), None)
            if real is None:
                return {**res, "member": member, "found": False,
                        "similar": difflib.get_close_matches(member, list(vals), n=10, cutoff=0.5)}
            return {**res, "member": real, "value": vals[real]}
        res["values"] = vals
        return res
    members = _members(ti, ta)
    if member:
        m = members.get(member) or next((v for k, v in members.items() if k.lower() == member.lower()), None)
        if m is None:
            return {**res, "member": member, "found": False,
                    "similar": difflib.get_close_matches(member, list(members), n=10, cutoff=0.5)}
        real = next(k for k, v in members.items() if v is m)
        out = {**res, "member": real, "signature": _line(real, m), "kinds": m["kinds"]}
        doc = ti.GetDocumentation(m["memid"])[1]
        if doc:
            out["doc"] = doc
        return out
    doc = tl.GetDocumentation(i)[1]
    if doc:
        res["doc"] = doc
    res["iid"] = str(ta.iid)
    res["members"] = [_line(n, m) for n, m in members.items()]
    res["note"] = f"help string of one member: kompas://api/{name}/<member>"
    return res
