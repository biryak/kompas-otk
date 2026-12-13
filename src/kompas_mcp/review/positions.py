"""Assembly-drawing positions vs the specification (plan 09 П.12, lifecycle review item 4)."""

from __future__ import annotations

import re
from typing import Any


def position_findings(on_drawing: list[str], in_spec: list[str]) -> list[dict[str, Any]]:
    """Assembly drawing positions vs the specification (engineer lifecycle review, item 4): every specification
    position appears on the drawing once, and the drawing shows no number the specification does not have."""
    import re
    out: list[dict[str, Any]] = []

    def nums(texts: list[str]) -> list[str]:
        return [n for t in texts for n in re.findall(r"\d+", t or "")]
    drawn, spec = nums(on_drawing), set(nums(in_spec))
    dup = sorted({n for n in drawn if drawn.count(n) > 1}, key=int)
    missing = sorted(spec - set(drawn), key=int)
    extra = sorted(set(drawn) - spec, key=int)
    # protocol 55 (lesson 7, A13): «5 missing, 3 extra» with the hint drw_add_positions — the leader was LINKED to
    # its specification object and took the new number once the specification was saved; a second leader would
    # have doubled the nut
    renumbered = (" — a linked leader (drw_add_positions answered linked) takes the new number when the "
                  "specification is saved and the drawing rebuilt: doc_save the .spw, drw_rebuild, then review again"
                  if missing and extra else "")
    if missing:
        out.append({"severity": "error", "code": "POSITION_MISSING", "message": f"positions {', '.join(missing)} "
                    "are in the specification but not on the drawing" + (renumbered or " (drw_add_positions)"),
                    "positions": missing})
    if extra:
        out.append({"severity": "error", "code": "POSITION_EXTRA", "message": f"positions {', '.join(extra)} are "
                    "on the drawing but not in the specification" + renumbered, "positions": extra})
    if dup:
        out.append({"severity": "warning", "code": "POSITION_DUPLICATE", "message": f"positions {', '.join(dup)} "
                    "are shown more than once on the drawing", "positions": dup})
    return out


def _norm(s: str | None) -> str:
    return " ".join((s or "").split()).casefold()


def is_refdes(s: str | None) -> bool:
    """«XS1», «VD12»: a component's designator on a scheme (asm_add_component refdes), not a ЕСКД designation.
    Such a component is a «Прочие изделия» row by its name, the designators in its note (plan 10-И П1, s265)."""
    from kompas_mcp.ecad.refdes import split_refdes
    try:
        split_refdes((s or "").strip().rstrip("*"))
    except ValueError:
        return False
    return bool((s or "").strip())


def position_spec_unnumbered_findings(leaders: list[str], rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Pass 89: a drawing's own specification held rows WITHOUT a position (the standard items) while its leaders
    carried numbers 13-28 from a separate .spw — every comparison then named a wrong part. One finding says what is
    really wrong instead of N misleading ones."""
    unnumbered = [r for r in rows if not str(r.get("position") or "").strip()]
    if not unnumbered or not leaders:
        return []
    named = sorted({str(r.get("name") or r.get("designation") or "?") for r in unnumbered[:6]})
    return [{"severity": "warning", "code": "POSITION_SPEC_UNNUMBERED",
             "message": f"{len(unnumbered)} row(s) of the specification have no position ({'; '.join(named)}"
                        f"{'…' if len(unnumbered) > 6 else ''}): the drawing's numbers came from another "
                        "specification or the table has not counted them (spec_edit(on_sheet=true) with the rows "
                        "attached counts the positions) — the part-under-arrow check cannot pair them",
             "rows": len(unnumbered)}]


def position_part_findings(leaders: list[dict[str, Any]], rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Which part each leader points at vs the part of its number in the specification (plan 09 П.12 / gap Ж4):
    numbers alone were compared, so swapping «1» and «2» between two parts passed the review, project_check and
    the release check. `points_at` (drw_read) is the part under the arrow and the assemblies it is in; a row
    matches by designation and name (name alone for a row without a designation, e.g. a standard item)."""
    out: list[dict[str, Any]] = []

    def matches(row: dict[str, Any], who: dict[str, str]) -> bool:
        rd, rn = _norm(row.get("designation")), _norm(row.get("name"))
        wd, wn = _norm(who.get("designation")), _norm(who.get("name"))
        if not rd and is_refdes(who.get("designation")):          # pass 67 F-C5: a connector «XS1» of a row
            return bool(rn) and rn == wn                            # «Прочие изделия» by its name
        if rd or wd:
            return rd == wd and (not rn or not wn or rn == wn or rn in wn or wn in rn)
        return bool(rn) and rn == wn
    by_pos: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        for n in re.findall(r"\d+", str(r.get("position") or "")):
            by_pos.setdefault(n, []).append(r)
    off: list[str] = []
    for ld in leaders:
        if "points_at" not in ld:
            continue
        nums = re.findall(r"\d+", ld.get("text") or "")
        chain = ld["points_at"]
        if not nums:
            continue
        if chain is None:
            off.append(ld["text"])
            continue
        want = [r for n in nums for r in by_pos.get(n, [])]
        if not want or any(matches(r, w) for r in want for w in chain):
            continue
        hit = next((w for w in chain if any(matches(r, w) for r in rows)), None)
        if hit is None:
            out.append({"severity": "info", "code": "POSITION_TARGET_UNKNOWN", "message": f"leader «{ld['text']}» "
                        f"points at «{chain[0]['name']}» {chain[0]['designation']}, which no row of the specification "
                        "names", "position": ld["text"], "view": ld.get("view"), "points_at": chain[0]})
            continue
        theirs = sorted({str(r.get("position")) for r in rows if r.get("position") and matches(r, hit)})
        mine = want[0]
        out.append({"severity": "error", "code": "POSITION_WRONG_PART", "message": f"leader «{ld['text']}» points at "
                    f"«{hit['name']}» {hit['designation']} — position {', '.join(theirs)} in the specification; "
                    f"position {ld['text']} is «{mine.get('name')}» {mine.get('designation') or ''}".rstrip(),
                    "position": ld["text"], "view": ld.get("view"), "points_at": hit, "its_position": theirs,
                    "arrow": ld.get("arrow")})
    if off:
        out.append({"severity": "info", "code": "POSITION_ARROW_OFF_PART", "message": f"the arrow of leader(s) "
                    f"{', '.join(off)} is on no part or on a border between two: which part is meant is not checked",
                    "positions": off})
    return out
