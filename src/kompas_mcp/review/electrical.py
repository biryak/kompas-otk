"""Electrical cross-check findings (plan 10-И П6): designators against the ПЭ3 / specification / the source IDF,
connectors' mating parts, harness wires against the scheme's nets."""

from __future__ import annotations

from typing import Any


# ------------------------------------------------------------------ electrical cross-check (plan 10-И П6)
def _name_key(s: str) -> str:
    """A name for comparing: case and all spaces aside (a ПЭ3 name wrapped over lines lost its spaces or got
    new ones)."""
    return "".join((s or "").lower().split())


def _same_name(a: str, b: str) -> bool:
    """One name holds the other: a ПЭ3 made from a BOM says the value after the name («…-0,1мкФ±10%»)."""
    x, y = _name_key(a), _name_key(b)
    return bool(x) and bool(y) and (x == y or x in y or y in x)


def electrical_findings(asm: list[dict[str, Any]], pe3: list[Any] | None, spec: list[dict[str, Any]] | None,
                        idf: set[str] | None = None, no_mate: list[str] | None = None) -> list[dict[str, Any]]:
    """The designators of an assembly against its ПЭ3, its specification's board rows and the source IDF.

    asm: {"ref", "name", "footprint": bool | None} per component instance (ref "" = no designator; footprint None =
    not known); pe3: ecad.pe3.Pe3Row list or None (not found); spec: rows {"name", "quantity", "note"} of «Прочие
    изделия» whose note is designators, or None; idf: designators of the source IDF or None; no_mate: connectors
    whose mating part was looked for and not found."""
    from collections import Counter

    from kompas_mcp.ecad.refdes import expand_runs, sort_refdes, split_refdes
    out: list[dict[str, Any]] = []

    def add(sev: str, code: str, msg: str, refs: list[str] | None = None, **kw: Any) -> None:
        f: dict[str, Any] = {"severity": sev, "code": code, "message": msg, **kw}
        if refs is not None:
            refs = sort_refdes(refs) if all(_ok(r) for r in refs) else sorted(refs)
            f["designators"] = refs[:40]
            if len(refs) > 40:
                f["more"] = len(refs) - 40
        out.append(f)

    def _ok(r: str) -> bool:
        try:
            split_refdes(r)
            return True
        except ValueError:
            return False

    names: dict[str, str] = {}
    refs_all = []
    bad = []
    for c in asm:
        r = (c.get("ref") or "").strip().upper().rstrip("*")
        if not r:
            continue
        if not _ok(r):
            bad.append(c["ref"])
            continue
        refs_all.append(r)
        names.setdefault(r, c.get("name") or "")
    have = set(refs_all)
    dup = [r for r, n in Counter(refs_all).items() if n > 1]
    if dup:
        add("error", "ERI_DUPLICATE", f"{len(dup)} designator(s) on more than one component", dup)
    if bad:
        add("warning", "ERI_BAD_DESIGNATOR", "designators that are not «letter code + number»", bad)
    nofp = [c.get("name") or "?" for c in asm if not (c.get("ref") or "").strip() and c.get("footprint")]
    if nofp:
        add("warning", "ERI_NO_DESIGNATOR", f"{len(nofp)} component(s) with a FOOTPRINT and no designator",
            names=sorted(set(nofp))[:20])

    def against(where: str, listed: dict[str, str], twice: list[str], qty_rows: list[str]) -> None:
        missing = sorted(have - set(listed))
        extra = sorted(set(listed) - have)
        if missing:
            add("error", "ERI_NOT_LISTED", f"in the assembly, not in the {where}", missing, where=where)
        if extra:
            add("error", "ERI_NOT_IN_ASSEMBLY", f"in the {where}, not in the assembly", extra, where=where)
        if twice:
            add("error", "ERI_LISTED_TWICE", f"listed more than once in the {where}", twice, where=where)
        if qty_rows:
            add("error", "ERI_QTY_DIFFERS", f"the quantity of a {where} row is not the count of its designators",
                where=where, rows=qty_rows[:20])
        diff = [r for r in sorted(have & set(listed)) if names.get(r) and listed[r]
                and not _same_name(names[r], listed[r])]
        if diff:
            add("warning", "ERI_NAME_DIFFERS", f"the name in the {where} is not the component's", diff, where=where,
                examples=[{"designator": r, "assembly": names[r], where: listed[r]} for r in diff[:5]])

    if pe3 is not None:
        listed: dict[str, str] = {}
        seen: list[str] = []
        qty_rows, unread = [], []
        for row in pe3:
            if not row.refs:
                unread.append(row.text)
                continue
            seen += row.refs
            for r in row.refs:
                listed.setdefault(r, row.name)
            if row.qty != len(row.refs):
                qty_rows.append(f"{row.text}: {row.qty if row.qty is not None else '—'} ≠ {len(row.refs)}")
        if unread:
            add("warning", "ERI_PE3_UNREADABLE", "ПЭ3 lines whose «Поз. обозначение» is not designators",
                lines=unread[:20])
        against("ПЭ3", listed, [r for r, n in Counter(seen).items() if n > 1], qty_rows)
    if spec is not None:
        listed, seen, qty_rows = {}, [], []
        for row in spec:
            try:
                refs = expand_runs(str(row.get("note", "")))
            except ValueError:
                continue
            seen += refs
            for r in refs:
                listed.setdefault(r, str(row.get("name", "")))
            q = row.get("quantity")
            if q is None or float(q) != len(refs):
                qty_rows.append(f"{row.get('name', '?')}: {q if q is not None else '—'} ≠ {len(refs)}")
        against("specification", listed, [r for r, n in Counter(seen).items() if n > 1], qty_rows)
    if idf is not None:
        lost = sorted(set(idf) - have)
        added = sorted(have - set(idf))
        if lost:
            add("warning", "ERI_NOT_PLACED", "in the source IDF, not in the assembly", lost)
        if added:
            add("info", "ERI_NOT_FROM_IDF", "in the assembly, not in the source IDF (placed in KOMPAS)", added)
    if no_mate:
        add("info", "CONNECTOR_NO_MATE", "connectors with no mating part touching them in this assembly", no_mate)
    return out


def connectors_without_mate(conns: list[tuple[str, list[float]]], others: list[tuple[str, list[float]]],
                            units: list[list[float]], gap: float = 0.05) -> list[str]:
    """Connectors (designator, box in the assembly's axes) no other top component's box comes within `gap` of. A
    component whose box holds a whole board unit (a housing, a lid over it) is not a mating part."""
    def holds(o: list[float], u: list[float]) -> bool:
        return all(o[k] <= u[k] + gap and o[k + 3] >= u[k + 3] - gap for k in range(3))

    def near(a: list[float], b: list[float]) -> bool:
        return all(a[k] <= b[k + 3] + gap and b[k] <= a[k + 3] + gap for k in range(3))
    mates = [b for _, b in others if not any(holds(b, u) for u in units)]
    return [ref for ref, box in conns if not any(near(box, b) for b in mates)]


def connectors_unmated(groups: dict[int, list[tuple[str, list[float]]]], gap: float = 0.05) -> list[str]:
    """pass 67 F-C2 (МПС: devices and a harness, each a subassembly): the connectors of each top subassembly
    (designator, box in the assembly's axes) that no connector of ANOTHER subassembly comes within `gap` of."""
    def near(a: list[float], b: list[float]) -> bool:
        return all(a[k] <= b[k + 3] + gap and b[k] <= a[k + 3] + gap for k in range(3))
    return [ref for g, cs in groups.items() for ref, box in cs
            if not any(near(box, b) for h, ds in groups.items() if h != g for _, b in ds)]


def harness_vs_scheme(wires: list[dict[str, Any]], nets: list[list[str]], points: set[str],
                      pins: set[str] | frozenset[str] = frozenset()) -> list[dict[str, Any]]:
    """The wires of a harness against the nets of its scheme (plan 10-И П8; ГОСТ 2.414 п. 10: a wire's designation
    and ends come from the scheme). `points`: the addresses of the connection points in the assembly — a net is
    checked only on its pins that are there (the rest are inside boards and units). A wire joining two nets (error),
    a wire to a pin the scheme does not have, a net whose pins in the harness the wires do not join (warnings), a
    wire end on no connection point (warning). `pins`: every pin drawn on the scheme — a wire to one that no net
    joins is told apart from a pin the scheme does not have."""
    out: list[dict[str, Any]] = []

    def add(sev: str, code: str, msg: str, **kw: Any) -> None:
        out.append({"severity": sev, "code": code, "message": msg, **kw})
    net_of = {p: k for k, n in enumerate(nets) for p in n}
    parent: dict[str, str] = {}

    def find(x: str) -> str:
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for w in wires:
        a, b = w.get("from"), w.get("to")
        if not a or not b:
            add("warning", "HARNESS_WIRE_END_FREE", f"wire {w['name']}: an end on no connection point", wire=w["name"])
            continue
        parent[find(a)] = find(b)
        missing = [p for p in (a, b) if p not in net_of and p not in pins]
        free = [p for p in (a, b) if p not in net_of and p in pins]
        if free:
            add("warning", "HARNESS_WIRE_PIN_NOT_CONNECTED", f"wire {w['name']}: {', '.join(free)} on the scheme "
                "but joined to nothing there", wire=w["name"], pins=free)
        if missing:
            add("warning", "HARNESS_WIRE_NOT_IN_SCHEME", f"wire {w['name']}: {', '.join(missing)} not on the scheme",
                wire=w["name"], pins=missing)
        elif not free and net_of[a] != net_of[b]:
            add("error", "HARNESS_WIRE_JOINS_NETS", f"wire {w['name']} joins {a} and {b} of different nets of the "
                "scheme", wire=w["name"], pins=[a, b])
    for n in nets:
        here = sorted(p for p in n if p in points)
        if len(here) > 1 and len({find(p) for p in here}) > 1:
            add("warning", "HARNESS_NET_NOT_WIRED", f"the scheme joins {', '.join(here)}; the harness wires do not",
                pins=here)
    return out

