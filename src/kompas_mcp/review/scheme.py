"""ПЭ3 read-back and scheme review findings (plan 10-И П7, plan 11 G-9)."""

from __future__ import annotations

from typing import Any


def pe3_findings(rows: list[Any]) -> list[dict[str, Any]]:
    """A ПЭ3 read back from its tables (pass 66 F-B5; ecad.pe3.Pe3Row): a designator in two rows, rows out of the
    ГОСТ 2.710 order (by letter code, then by number), «Кол.» unlike the number of designators of its row, a cell of
    «Поз. обозначение» that is no designators (a group heading has no quantity and is not one)."""
    from kompas_mcp.ecad.refdes import _key, duplicates

    def key(r: str) -> tuple[str, int]:
        try:
            return _key(r.rstrip("*"))
        except ValueError:
            return ("", 0)
    out: list[dict[str, Any]] = []
    refs_all = [r for row in rows for r in row.refs]
    dup = duplicates(refs_all)
    if dup:
        out.append({"severity": "error", "code": "PE3_DUPLICATE", "message": f"{len(dup)} designator(s) in more "
                    "than one row", "refs": dup[:20]})
    firsts = [row.refs[0] for row in rows if row.refs]
    bad_order = [b for a, b in zip(firsts, firsts[1:], strict=False) if key(b) < key(a)]
    if bad_order:
        out.append({"severity": "warning", "code": "PE3_ORDER", "message": "rows out of the ГОСТ 2.710 order (letter "
                    "code, then number)", "refs": bad_order[:20]})
    qty = [row.text for row in rows if row.refs and row.qty is not None and row.qty != len(row.refs)]
    if qty:
        out.append({"severity": "warning", "code": "PE3_QTY", "message": "«Кол.» is not the number of the row's "
                    "designators", "rows": qty[:20]})
    odd = [row.text for row in rows if not row.refs and row.text]
    if odd:
        out.append({"severity": "warning", "code": "PE3_BAD_DESIGNATOR", "message": "«Поз. обозначение» cells that "
                    "are not designators («letter code + number», runs «R1…R3»)", "rows": odd[:20]})
    return out


def scheme_vs_pe3_findings(scheme: dict[str, Any], rows: list[Any]) -> list[dict[str, Any]]:
    """Plan 11 G-9 / ГОСТ 2.702-2011 (перечень элементов): the scheme's designators against the ПЭ3 read back from the
    sheet's own tables — an element drawn but not listed is a warning (the перечень is the scheme's document), a row
    for an element not on the scheme is info, and a name written differently is info (the wording is the author's)."""
    out: list[dict[str, Any]] = []
    refs = [str(e.get("ref") or "").strip() for row in scheme.get("views") or []
            for e in row.get("elements") or []]
    drawn = {r for r in refs if r}
    listed: set[str] = set()
    by_ref: dict[str, str] = {}
    for r in rows:
        row_refs = getattr(r, "refs", None) or (r.get("refs") if isinstance(r, dict) else None) or []
        name = str(getattr(r, "name", None) or (r.get("name") if isinstance(r, dict) else "") or "").strip()
        for ref in row_refs:
            listed.add(str(ref).strip())
            by_ref[str(ref).strip()] = name
    missing = sorted(drawn - listed)
    if missing:
        out.append({"severity": "warning", "code": "SCHEME_PE3_MISSING",
                    "message": f"element(s) {', '.join(missing)} are on the scheme but not in the ПЭ3 (ГОСТ 2.702: "
                               "every element goes into the перечень)", "refs": missing})
    extra = sorted(listed - drawn)
    if extra:
        out.append({"severity": "info", "code": "SCHEME_PE3_EXTRA",
                    "message": f"the ПЭ3 lists element(s) {', '.join(extra)} that are not drawn on the scheme",
                    "refs": extra})
    names = {str(e.get("ref") or "").strip(): str(e.get("name") or "").strip()
             for row in scheme.get("views") or [] for e in row.get("elements") or []}
    diff = sorted(r for r in drawn & listed
                  if names.get(r) and by_ref.get(r) and names[r].lower() != by_ref[r].lower())
    if diff:
        out.append({"severity": "info", "code": "SCHEME_PE3_NAME",
                    "message": f"the name of {', '.join(diff[:4])} differs between the scheme and the ПЭ3: "
                               + "; ".join(f"{r}: «{names[r]}» / «{by_ref[r]}»" for r in diff[:3]),
                    "refs": diff})
    return out


def scheme_findings(scheme: dict[str, Any]) -> list[dict[str, Any]]:
    """A scheme against itself (plan 10-И П7; scheme_read's report): one designator on one element (ГОСТ 2.710),
    a wire from a pin that reaches no other pin, a wire end on nothing, pins no wire reaches (info: a pin may be
    left free on purpose), a pin list the attribute does not hold readably."""
    out: list[dict[str, Any]] = []

    def add(sev: str, code: str, msg: str, **kw: Any) -> None:
        out.append({"severity": sev, "code": code, "message": msg, **kw})
    names: dict[str, set[str]] = {}
    for row in scheme.get("views") or []:
        for e in row.get("elements") or []:
            names.setdefault(e["ref"], set()).update({str(e.get("name") or "").strip()} - {""})
    # one designator on several УГО of ONE element (its name) is the element drawn apart — a relay's coil and
    # contacts (ГОСТ 2.702 разнесённый способ); on elements of different names it is a duplicate
    dup = sorted(r for r, n in names.items() if len(n) > 1)
    if dup:
        add("error", "SCHEME_REFDES_DUPLICATE", f"designator(s) {', '.join(dup)} stand on elements of different "
            "names (one element drawn apart keeps one name on every part)",
            refs=dup)
    for row in scheme.get("views") or []:
        v = row.get("view")
        if row.get("wire_to_nothing"):
            add("warning", "SCHEME_WIRE_TO_NOTHING", f"a wire from pin(s) {', '.join(row['wire_to_nothing'])} "
                "reaches no other pin", pins=row["wire_to_nothing"], view=v)
        if row.get("open_wire_ends"):
            add("warning", "SCHEME_WIRE_OPEN_END", f"{len(row['open_wire_ends'])} wire end(s) on no pin and no "
                "other wire (first 20 in view coordinates)", points=row["open_wire_ends"], view=v)
        if row.get("unconnected_pins"):
            add("info", "SCHEME_PIN_UNCONNECTED", f"pin(s) no wire reaches: {', '.join(row['unconnected_pins'])} — "
                "fine if left free on purpose", pins=row["unconnected_pins"], view=v)
    # ГОСТ 2.710: every element carries its designator; an УГО without one is unnamed on the scheme
    unnamed = [e for row in scheme.get("views") or [] for e in row.get("elements") or []
               if not str(e.get("ref") or "").strip()]
    if unnamed:
        add("warning", "SCHEME_NO_DESIGNATOR", f"{len(unnamed)} element(s) without a designator (ГОСТ 2.710)",
            symbols=sorted({str(e.get("symbol") or e.get("name") or "?") for e in unnamed})[:10])
    for row in scheme.get("views") or []:
        hits = row.get("wire_through") or []
        if hits:
            add("warning", "SCHEME_WIRE_THROUGH_UGO", f"{len(hits)} line(s) of connection pass through the body of "
                f"{', '.join(sorted({h['ref'] for h in hits}))} (ГОСТ 2.702: the symbol's outline stays clear)",
                refs=sorted({h["ref"] for h in hits}), view=row.get("view"))
    for row in scheme.get("pins_duplicated") or []:
        add("warning", "SCHEME_PIN_DUPLICATE", f"the element {row.get('ref')} lists pin(s) "
            f"{', '.join(row.get('pins') or [])} twice — one pin has one number", refs=[row.get("ref")])
    if scheme.get("pins_unreadable"):
        add("warning", "SCHEME_PINS_UNREADABLE", f"the pin list of {', '.join(scheme['pins_unreadable'])} is not "
            "readable: insert the element again with pins", refs=scheme["pins_unreadable"])
    return out
