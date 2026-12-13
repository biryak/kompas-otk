"""Reference designators (ГОСТ 2.710 style «буквенный код + номер»): order, runs, duplicates. No KOMPAS."""

from __future__ import annotations

import re
from collections import Counter

_REF = re.compile(r"^([A-ZА-ЯЁ]+)(\d+)?$")


def split_refdes(ref: str) -> tuple[str, int | None]:
    """«VD12» -> ("VD", 12); «XS» -> ("XS", None). Any other shape is refused, never guessed."""
    m = _REF.match(ref.strip().upper())
    if not m:
        raise ValueError(f"not a reference designator «letter code + number»: {ref!r}")
    return m.group(1), int(m.group(2)) if m.group(2) else None


def _key(ref: str) -> tuple[str, int]:
    code, no = split_refdes(ref)
    return code, -1 if no is None else no


def sort_refdes(refs: list[str]) -> list[str]:
    """By letter code, then by number: C2 < C10 < R1 < VD1; a designator without a number goes first in its code."""
    return sorted(refs, key=_key)


def group_runs(refs: list[str], sep: str = "…", min_run: int = 3) -> list[str]:
    """Consecutive numbers of one code as one entry: R1, R2, R3, R5 -> ["R1…R3", "R5"] (a ПЭ3 row).

    Runs shorter than `min_run` stay separate; `sep` is the form's range sign (set by the form, Ф0.1)."""
    out: list[str] = []
    run: list[tuple[str, int, str]] = []

    def flush() -> None:
        if len(run) >= min_run:
            out.append(f"{run[0][2]}{sep}{run[-1][2]}")
        else:
            out.extend(r[2] for r in run)
        run.clear()

    for ref in sort_refdes(refs):
        code, no = split_refdes(ref)
        if no is None:
            flush()
            out.append(ref)
            continue
        if run and (run[-1][0] != code or run[-1][1] + 1 != no):
            flush()
        run.append((code, no, ref))
    flush()
    return out


def duplicates(refs: list[str]) -> list[str]:
    """Designators met more than once, in designator order."""
    return sort_refdes([r for r, n in Counter(refs).items() if n > 1])


def expand_runs(text: str) -> list[str]:
    """The reverse of group_runs: «R1…R3, R5» -> [R1, R2, R3, R5] (a ПЭ3 line, a specification note). A «*» (chosen
    at adjustment) is dropped; «...» reads as «…». Anything that is not a designator or a run of one code is a
    ValueError naming it."""
    out: list[str] = []
    for piece in text.replace("...", "…").split(","):
        p = piece.strip().upper()
        if not p:
            continue
        if "…" in p:
            a, _, b = p.partition("…")
            (ca, na), (cb, nb) = split_refdes(a.strip().rstrip("*")), split_refdes(b.strip().rstrip("*"))
            if ca != cb or na is None or nb is None or nb < na:
                raise ValueError(f"not a run of one letter code: {piece.strip()!r}")
            out += [f"{ca}{k}" for k in range(na, nb + 1)]
        else:
            split_refdes(p.rstrip("*"))
            out.append(p.rstrip("*"))
    return out
