"""Title-block (основная надпись, ГОСТ Р 2.104-2023 form 1) cells in KOMPAS's numbering: graph N, row k ->
cell N*10+k for the multi-row graphs (4 литера 40-42, 11 фамилии 110-115, 12 подписи 120-125, 13 даты
130-135, 14-18 изменения).

Which cells the AI may fill is decided here, before KOMPAS is touched (engineer lifecycle review, item 1): names
of people, signatures, dates, the литера and the change area are the designer's responsibility — written only with
the user's explicit confirmation; signatures never; under the enterprise policy also never «Т.контр.», «Н.контр.»,
«Утв.» and the литера.
"""

from __future__ import annotations

STAMP_ALIASES = {"name": 1, "designation": 2, "material": 3, "mass": 5, "scale": 6, "sheet": 7, "sheets": 8,
                 "organization": 9, "developer": 110, "checker": 111, "tech_control": 112, "norm_control": 114,
                 "approved": 115, "developer_date": 130, "checker_date": 131, "tech_control_date": 132,
                 "norm_control_date": 134, "approved_date": 135,
                 "litera1": 40, "litera2": 41, "litera3": 42,
                 "developer_sign": 120, "checker_sign": 121, "tech_control_sign": 122, "norm_control_sign": 124,
                 "approved_sign": 125,
                 # change area (графы 14-18), first row; further rows are 141…, 151… by number
                 "change_mark": 140, "change_sheet": 150, "change_doc": 160, "change_sign": 170, "change_date": 180,
                 # additional graphs of form 1 (s38: numbers seen on the KOMPAS sheet)
                 "work_kind": 10, "inventory_original": 19, "original_sign": 200, "original_date": 201,
                 "replaced_inventory": 21, "inventory_duplicate": 22, "duplicate_sign": 230, "duplicate_date": 231,
                 "reference_no": 24, "first_use": 25,
                 # the sheet's format as KOMPAS keeps it in the stamp (s334: cell 32 reads «A3» on a fresh A3)
                 "format": 32}
ASSOCIATIVE_CELLS = {1, 2, 3, 5}  # filled from the model when the drawing has associative views

PEOPLE = set(range(110, 116))
SIGNATURES = set(range(120, 126))
DATES = set(range(130, 136))
LITERA = {40, 41, 42}
CHANGES = {c for g in (14, 15, 16, 17, 18) for c in range(g * 10, g * 10 + 10)}
# never by the AI, whatever the policy and the flags: signatures, incl. the change area's (ESKD set review,
# docs/research/07-eskd-set: the three roles agreed a signature is a person's act)
# the archive graphs 19-23 (инв. № подлинника, подпись и дата приёма, взам. инв. №, инв. № дубликата, подпись и
# дата) belong to the archive (ГОСТ 2.501); s38: cells 19, 200/201, 21, 22, 230/231
ARCHIVE = {19, 200, 201, 21, 22, 230, 231}
INVENTORY_ORIGINAL = 19
NEVER = SIGNATURES | {c for c in CHANGES if c // 10 == 17} | ARCHIVE
# the user's word is needed for all of these
CONFIRM_CELLS = PEOPLE | DATES | LITERA | CHANGES | {10, 24, 25}
# additionally refused under the enterprise policy: т.контр., н.контр., утв. (names and dates) and the литера
ENTERPRISE_FORBIDDEN = {112, 114, 115, 132, 134, 135} | LITERA


def cell_id(key: str | int) -> int | None:
    """Cell number for an alias or a number; None when unknown."""
    if isinstance(key, int) or str(key).isdigit():
        return int(key)
    return STAMP_ALIASES.get(str(key))


def guard(cells: dict[str, str], confirmed_by_user: bool, enterprise: bool,
          human_confirm: bool = False) -> tuple[list[str], list[str]]:
    """(forbidden, need_confirmation) among the keys of `cells`. human_confirm (policy require_human_confirm):
    the model's own confirmed_by_user flag is not enough — such cells are left to the user."""
    forbidden, confirm = [], []
    for k in cells:
        c = cell_id(k)
        if c is None:
            continue
        if c in NEVER or (enterprise and c in ENTERPRISE_FORBIDDEN):
            forbidden.append(k)
        elif c in CONFIRM_CELLS and (not confirmed_by_user or human_confirm):
            confirm.append(k)
    return forbidden, confirm
