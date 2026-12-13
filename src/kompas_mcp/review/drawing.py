"""Drawing review findings: title block, sheet, technical requirements, specification, drawing vs itself."""

from __future__ import annotations

import re
from typing import Any

from .dimensions import dimension_findings, dimension_layout_findings, gdt_findings

# --------------------------------------------------------------------------------- drawing vs itself (plan 08, 2.5)
# What a newcomer leaves in a TT template: blanks, brackets, «…», «заполнить», «TODO»
# protocol 58 (lesson 4, A31): «радиусы 2…3 мм» is a range (ГОСТ 2.316), not a blank — an ellipsis between numbers
# r3 cause 5 (lessons 9, 32/11; protocol 57): «по АБВ.XX.XXX ТУ.» is the lesson's own designation with its digits
# masked - X's inside a dotted designation are not a blank; a bare «XXX» / «ХХХ» (Latin or Cyrillic) still is
TT_PLACEHOLDER = re.compile(r"_{3,}|(?<!\d)(?:\.{3,}|…)|(?:\.{3,}|…)(?!\s*(?:[A-ZА-ЯЁ]{1,3})?\d)|"
                            r"<[^>]*>|\[[^\]]*\]|\bTODO\b|(?<![.\w])[XХ]{3,}(?!\w|\.\w)|заполн", re.IGNORECASE)
_GENERAL_TOL = re.compile(r"30893|неуказанн\w* предельн|\bIT\s*1[2-7]\b|\bСТП\b|\bСТО\b", re.IGNORECASE)
_REF_LINE = re.compile(r"\*\s*Размер\w*\s+для\s+справ", re.IGNORECASE)
# ГОСТ Р 2.316-2023 п. 4.3: the line is written «*Размеры для справок» (a star, the plural, the full stop)
_REF_LINE_STRICT = re.compile(r"^\s*(?:\d+\s*[.)]\s*)?\*\s*Размеры\s+для\s+справок\s*\.?\s*$", re.IGNORECASE)
# п. 4.14: the heading «Технические требования» is not written above the TT block
_TT_HEADER = re.compile(r"^\s*Технически\w*\s+требовани\w*", re.IGNORECASE)
# п. 4.12: the groups of the TT go in this order — the patterns are deliberately wide (an info note, not a verdict)
_TT_GROUPS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("material", re.compile(r"материал|заготовк|термообработ|твердост|покрыти", re.IGNORECASE)),
    ("sizes", re.compile(r"размер|отклонени|предельн\w* отклонен|масс[аыу]|шероховат|точност|"
                         r"неуказанн", re.IGNORECASE)),
    ("gaps", re.compile(r"зазор|люфт", re.IGNORECASE)),
    ("adjust", re.compile(r"регулир|настрой|приработ", re.IGNORECASE)),
    ("other", re.compile(r"остальные|прочие|прочност|покрыти\w* не|маркиров", re.IGNORECASE)),
    ("tests", re.compile(r"испытан|обкатк|проверк\w* на", re.IGNORECASE)),
    ("marking", re.compile(r"маркиров|клейм", re.IGNORECASE)),
    ("transport", re.compile(r"транспортир|хранени|упаков", re.IGNORECASE)),
    ("operation", re.compile(r"эксплуатац|обслуживан", re.IGNORECASE)),
    ("references", re.compile(r"см\.|ссыла|стандарт", re.IGNORECASE)),
)
_LETTER = re.compile(r"(?:^|\s)([А-ЯЁ])\s*[-–]\s*\1(?:\s|$|\()|^(?:Вид|Элемент)\s+([А-ЯЁ])\b|^([А-ЯЁ])\s*\(\d")
FORBIDDEN_LETTERS = set("ЙОХЪЫЬ")      # ГОСТ Р 2.316-2023 (designer.md §6: clause to be checked)
ALPHABET = list("АБВГДЕЖЗИКЛМНПРСТУФЦЧШЩЭЮЯ")


_FORMAT_RE = re.compile(r"^\s*([AА]\d)\s*$")


def sheet_format_findings(rep: dict[str, Any], cells: dict[str, str]) -> list[dict[str, Any]]:
    """Plan 11 G-8: the stamp keeps the sheet's format in its own cell (KOMPAS writes «A3» there) — a format that
    disagrees with the sheet's real format is named (info: KOMPAS itself keeps them in step when the layout is
    changed by the form, a hand-edited cell can fall behind)."""
    raw = (cells.get("format") or "").strip()
    sheets = rep.get("sheets") or []
    if not raw or not sheets:
        return []
    m = _FORMAT_RE.match(raw.upper().replace("А", "A"))
    if m is None:
        return [{"severity": "info", "code": "SHEET_FORMAT",
                 "message": f"the stamp's format cell reads «{raw}» — not a format designation", "stamp": raw}]
    want = (sheets[0].get("format") or "").strip().upper().replace("А", "A")
    if want and m.group(1) != want:
        return [{"severity": "info", "code": "SHEET_FORMAT",
                 "message": f"the stamp says the format is {raw}, the sheet is {sheets[0].get('format')}",
                 "stamp": raw, "sheet": sheets[0].get("format")}]
    return []


def assembly_doc_code_findings(designation: str, is_assembly: bool) -> list[dict[str, Any]]:
    """ГОСТ Р 2.201 / 2.104, form 1: the designation of an ASSEMBLY drawing carries its document code — «АБВ.040 СБ».
    Pass 85 (lesson 25/30) left it out of the assembly drawing and nothing said so."""
    des = (designation or "").strip()
    if not is_assembly or not des:
        return []
    if re.search(r"\sСБ$", des):
        return []
    return [{"severity": "warning", "code": "ASSEMBLY_DOC_CODE",
             "message": f"the assembly drawing's designation is {des!r}: it ends with the document code «СБ» "
                        "(«… СБ», ГОСТ Р 2.201/2.104)", "designation": des,
             "fix": "drw_set_stamp(cells={doc_code: 'СБ'})"}]


def sheet_form_findings(rep: dict[str, Any]) -> list[dict[str, Any]]:
    """Plan 11 G-8 / ГОСТ Р 2.104-2023: the stamp's form follows the sheet: the first sheet takes form 1 (style 1 of
    GRAPHIC_2023.LYT / Graphic.lyt), the FOLLOWING ones form 2а (style 2). A second sheet drawn with form 1 or a first
    sheet with 2а is named (warning — the frame differs, and the sheet is what a customer sees)."""
    out: list[dict[str, Any]] = []
    sheets = rep.get("sheets") or []
    for k, sh in enumerate(sheets):
        style = sh.get("layout_style")
        if style is None:
            continue
        lib = (sh.get("layout_library") or "").lower()
        if lib and lib not in ("graphic.lyt", "graphic_2023.lyt"):
            continue                                   # the enterprise's own layout: its forms are its business
        if k == 0 and style == 2:
            out.append({"severity": "warning", "code": "SHEET_FORM",
                        "message": "the first sheet uses form 2а — the first sheet takes form 1 (ГОСТ Р 2.104-2023)",
                        "sheet": 1})
        elif k > 0 and style == 1:
            out.append({"severity": "warning", "code": "SHEET_FORM",
                        "message": f"sheet {k + 1} uses form 1 — the following sheets take form 2а (ГОСТ Р 2.104-2023)",
                        "sheet": k + 1})
    return out


def tt_findings(rep: dict[str, Any]) -> list[dict[str, Any]]:
    """Plan 11 G-5 / ГОСТ Р 2.316-2023: the technical requirements themselves. The heading is not written (4.14), the
    groups go in the order of 4.12 (info — the author may have a reason) and the reference-dimension line is worded
    exactly «*Размеры для справок» (4.3). Levels: warning where the sheet contradicts the standard, info where it
    is a matter of taste."""
    out: list[dict[str, Any]] = []
    tt = [ln.strip() for ln in rep.get("technical_requirements") or [] if ln.strip()]
    if not tt:
        return out
    head = [ln for ln in tt if _TT_HEADER.match(ln)]
    if head:
        out.append({"severity": "warning", "code": "TT_HEADER",
                    "message": "the TT block starts with the heading «Технические требования» — the heading is not "
                               "written (ГОСТ Р 2.316-2023 п. 4.14)", "text": head[0][:80]})
    ref = [ln for ln in tt if _REF_LINE.search(ln)]
    wrong = [ln for ln in ref if not _REF_LINE_STRICT.match(ln)]
    if wrong:
        out.append({"severity": "warning", "code": "TT_REF_DIM_WORDING",
                    "message": "the reference-dimension line must read «*Размеры для справок» exactly (ГОСТ Р "
                               f"2.316-2023 п. 4.3), not «{wrong[0][:60]}»", "text": wrong[0][:80]})
    order: list[tuple[int, str]] = []
    for k, ln in enumerate(tt):
        for name, pat in _TT_GROUPS:
            if pat.search(ln):
                order.append((k, name))
                break
    idx = [next(i for i, (n, _) in enumerate(_TT_GROUPS) if n == name) for _, name in order]
    if idx != sorted(idx):
        first = next(((a, b) for a, b in zip(order, order[1:], strict=False)
                      if _TT_GROUPS.index(next(g for g in _TT_GROUPS if g[0] == a[1])) >
                      _TT_GROUPS.index(next(g for g in _TT_GROUPS if g[0] == b[1]))), None)
        out.append({"severity": "info", "code": "TT_ORDER",
                    "message": "the TT groups do not follow ГОСТ Р 2.316-2023 п. 4.12 (material → sizes → gaps → "
                               "adjust → other → tests → marking → transport → operation → references)"
                               + (f"; «{first[1][1]}» stands after «{first[0][1]}»" if first else ""),
                    "groups": [name for _, name in order]})
    return out


SPEC_SECTIONS_ORDER = ("Документация", "Комплексы", "Сборочные единицы", "Детали", "Стандартные изделия",
                        "Прочие изделия", "Материалы", "Комплекты")


def spec_findings(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Plan 11 G-10 / ГОСТ Р 2.106-2019: the specification's sections and their order (Документация first, then
    Комплексы, Сборочные единицы, Детали, Стандартные изделия, Прочие изделия, Материалы, Комплекты) and the
    quantity of each row (a row without «Кол.» is incomplete). Warnings — the sections are what a reader looks for."""
    out: list[dict[str, Any]] = []
    seen: list[str] = []
    for r in rows:
        sec = (r.get("section") or "").strip()
        if sec and sec in SPEC_SECTIONS_ORDER and sec not in seen:
            seen.append(sec)
    ranks = [SPEC_SECTIONS_ORDER.index(s) for s in seen]
    if ranks != sorted(ranks):
        out.append({"severity": "warning", "code": "SPEC_SECTION_ORDER",
                    "message": "the specification's sections do not follow ГОСТ Р 2.106-2019: "
                               + " → ".join(SPEC_SECTIONS_ORDER) + f"; here: {' → '.join(seen)}",
                    "sections": seen})
    # ГОСТ Р 2.106-2019: a «Документация» row carries the document's FORMAT (A4, A3 …) — the graph is filled for
    # documents only, so its absence there means the sheet of that document is unknown to the specification
    no_format = [r for r in rows if (r.get("section") or "") == "Документация" and not (r.get("format") or "").strip()]
    if no_format:
        names = ", ".join(f"«{r.get('designation') or r.get('name') or '?'}»" for r in no_format[:4])
        out.append({"severity": "info", "code": "SPEC_NO_FORMAT",
                    "message": f"{len(no_format)} «Документация» row(s) without a format: {names} "
                               "(ГОСТ Р 2.106-2019)", "rows": len(no_format)})
    zero = [r for r in rows if (r.get("section") or "") in SPEC_SECTIONS_ORDER[2:]
            and not (isinstance(r.get("quantity"), (int, float)) and r["quantity"] > 0)]
    if zero:
        names = ", ".join(f"«{r.get('name') or r.get('designation') or '?'}»" for r in zero[:4])
        out.append({"severity": "warning", "code": "SPEC_NO_QUANTITY",
                    "message": f"{len(zero)} row(s) without a positive «Кол.»: {names}", "rows": len(zero)})
    return out


def drawing_text_findings(rep: dict[str, Any], cells: dict[str, str], *, assembly: bool, part: bool = True,
                          layout_library: str = "", original: bool = False) -> list[dict[str, Any]]:
    """Checks of a drawing against itself straight from ГОСТ (customer's decision 2: in the server, not waiting
    for KOMPAS-Expert; wording, the tolerance class and the designation format stay with the Expert). Level
    «check it yourself»: info, warning only where the sheet contradicts itself."""
    out: list[dict[str, Any]] = []

    def add(sev: str, code: str, msg: str, **kw: Any) -> None:
        out.append({"severity": sev, "code": code, "message": msg, **kw})
    tt = [ln.strip() for ln in rep.get("technical_requirements") or [] if ln.strip()]
    tt_text = "\n".join(tt)
    dims = [dm for row in rep.get("views") or [] if not row.get("system") for dm in row.get("dimensions") or []]
    # general tolerances: a size without its own tolerance needs the general record in the TT (ГОСТ 30893.1)
    plain = [dm for dm in dims if dm.get("kind") in ("linear", "diameter", "radius") and "upper_mm" not in dm
             and not dm.get("tolerance") and (dm.get("prefix") or "").strip().upper() not in ("M", "М")
             and not dm.get("thread_sign")]
    if plain and not assembly and part and not _GENERAL_TOL.search(tt_text):
        add("info", "GENERAL_TOLERANCE_MISSING", f"{len(plain)} dimension(s) without a tolerance and no general "
            "tolerance record in the TT (ГОСТ 30893.1 or the enterprise standard): ask the designer", count=len(plain))
    # reference dimensions «*» and the TT line «* Размеры для справок»
    starred = [dm for dm in dims if "*" in (dm.get("prefix") or "") + (dm.get("suffix") or "")
               + (dm.get("typed_by_hand") if isinstance(dm.get("typed_by_hand"), str) else "")]
    has_ref_line = bool(_REF_LINE.search(tt_text))
    if starred and not has_ref_line:
        add("warning", "REF_DIM_NO_TT", f"{len(starred)} reference dimension(s) «*» but no TT line «* Размеры для "
            "справок»", count=len(starred))
    elif has_ref_line and not starred:
        add("info", "REF_DIM_NO_TT", "the TT says «* Размеры для справок» but no dimension carries «*»")
    # TT numbering 1, 2, 3 … without gaps or repeats (one item — not numbered)
    nums = [int(m[1]) for ln in tt if (m := re.match(r"(\d+)\s*[.)]\s", ln))]
    if nums and nums != list(range(1, len(nums) + 1)):
        add("warning", "TT_NUMBERING", f"TT items numbered {', '.join(map(str, nums))}: expected 1…{len(nums)} "
            "in order", numbers=nums)
    holes = [ln for ln in tt if TT_PLACEHOLDER.search(ln)]
    if holes:
        add("warning", "TT_PLACEHOLDER", f"{len(holes)} TT line(s) still look like a template blank: "
            f"«{holes[0][:60]}»", lines=holes[:5])
    # letters of views, sections, details
    letters: dict[str, list[str]] = {}
    for row in rep.get("views") or []:
        name = (row.get("name") or "").strip()
        m = _LETTER.search(name)
        if m:
            letters.setdefault(next(g for g in m.groups() if g), []).append(name)
    dup = sorted(k for k, v in letters.items() if len(v) > 1)
    if dup:
        add("warning", "VIEW_LETTER_DUPLICATE", f"letter(s) {', '.join(dup)} used by more than one view or "
            "section", letters=dup)
    bad = sorted(set(letters) & FORBIDDEN_LETTERS)
    if bad:
        add("info", "VIEW_LETTER_FORBIDDEN", f"letter(s) {', '.join(bad)} are not used for designations",
            letters=bad)
    used = [c for c in ALPHABET if c in letters]
    if used and used != ALPHABET[:len(used)]:
        add("info", "VIEW_LETTER_ORDER", f"letters {', '.join(used)} skip some of the alphabet (fine after a "
            "change notice)", letters=used)
    # title block
    for key, what in (("name", "наименование"), ("designation", "обозначение")):
        if key in cells and not (cells[key] or "").strip():
            add("warning", "STAMP_EMPTY", f"title block: {what} is empty", field=key)
    if "material" in cells and part and not assembly and not (cells["material"] or "").strip():
        add("warning", "STAMP_EMPTY", "title block: material is empty (a part drawing)", field="material")
    out += sheet_format_findings(rep, cells)
    out += sheet_form_findings(rep)
    out += tt_findings(rep)
    out += dimension_findings(rep)
    out += dimension_layout_findings(rep)
    out += gdt_findings(rep)
    if layout_library and not original and layout_library.lower().endswith("graphic.lyt"):
        add("info", "STAMP_FORM_OUTDATED", "the sheet uses the title block forms of ГОСТ 2.104-2006 (Graphic.lyt); "
            "ГОСТ Р 2.104-2023 is in force since 01.03.2024 — re-forming an existing document goes by a change "
            "notice", library=layout_library)
    return out
