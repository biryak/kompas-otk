"""Plan 11 G-11: every finding code the server can EMIT has its Russian text (and a ГОСТ reference) — the coverage
check the plan asks for, in CI. The code literals are scanned from the sources, so a new finding without its text
fails here instead of reaching a user in English-only form.

`INTERNAL` is a job error (an unexpected exception in a batch item), not a review finding — it is listed apart.
"""
import pathlib
import re

from kompas_mcp.findings_ru import COVERAGE_CODES, TEXTS

SRC = pathlib.Path(__file__).resolve().parents[2] / "src" / "kompas_mcp"
NOT_FINDINGS = {"INTERNAL"}          # jobs.py: a batch item's unexpected exception
PATTERNS = (
    re.compile(r'"code":\s*"([A-Z][A-Z0-9_]+)"'),
    re.compile(r'"code"\s*:\s*"([A-Z][A-Z0-9_]+)"'),
    re.compile(r'add\(\s*"(?:info|warning|error)",\s*"([A-Z][A-Z0-9_]+)"'),
    re.compile(r'code\s*=\s*"([A-Z][A-Z0-9_]+)"'),
)


def emitted_codes() -> dict[str, set[str]]:
    """code -> the files that can emit it."""
    out: dict[str, set[str]] = {}
    for path in SRC.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        for pat in PATTERNS:
            for m in pat.finditer(text):
                out.setdefault(m.group(1), set()).add(path.name)
    return out


def test_every_emitted_code_has_a_russian_text():
    codes = emitted_codes()
    assert len(codes) > 100, f"the scan found only {len(codes)} codes — the patterns are wrong"
    missing = {c: sorted(f) for c, f in codes.items() if c not in TEXTS and c not in COVERAGE_CODES
               and c not in NOT_FINDINGS}
    assert not missing, "finding codes without a Russian text: " + "; ".join(f"{c} ({', '.join(f[:2])})"
                                                                              for c, f in sorted(missing.items()))


# findings that cite a standard always carry its designation; VIEW_INVALID is a structural defect (a broken view),
# not a wording rule, so it has no clause to cite
STD_GROUPS = ("DIM_", "TT_", "GDT_", "SHEET_", "SPEC_", "STAMP_", "REF_")
NO_STANDARD = {"VIEW_INVALID"}


def test_a_standard_finding_cites_its_clause():
    bad = sorted(c for c in TEXTS if c.startswith(STD_GROUPS) and c not in NO_STANDARD
                 and not (TEXTS[c][1] or "").strip())
    assert not bad, f"findings citing a standard without its clause: {bad[:20]}"


def test_the_short_forms_are_not_internal_jargon():
    """The coverage block's codes say what could not be checked — they are read by a person."""
    bad = sorted(c for c, s in COVERAGE_CODES.items() if s and len(s) < 10)
    assert not bad, f"coverage codes with no readable explanation: {bad}"
