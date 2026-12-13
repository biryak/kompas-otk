"""Plan 11 G-11: the findings' coverage, printable for a review (the CI check lives in
tests/unit/test_findings_coverage.py). Run: uv run python scripts/findings_coverage.py

Reports: how many finding codes the server can emit, how many have a Russian text / a ГОСТ clause / a fix, and the
codes with no text at all (must be none outside the job-error codes).
"""
# ruff: noqa: T201  (a developer script: it prints the coverage for a person)

from __future__ import annotations

import pathlib
import re
import sys

from kompas_mcp.findings_ru import COVERAGE_CODES, FIX, TEXTS

SRC = pathlib.Path(__file__).resolve().parents[1] / "src" / "kompas_mcp"
NOT_FINDINGS = {"INTERNAL"}
PATTERNS = (
    re.compile(r'"code":\s*"([A-Z][A-Z0-9_]+)"'),
    re.compile(r'add\(\s*"(?:info|warning|error)",\s*"([A-Z][A-Z0-9_]+)"'),
    re.compile(r'code\s*=\s*"([A-Z][A-Z0-9_]+)"'),
)
STD_GROUPS = ("DIM_", "TT_", "GDT_", "SHEET_", "SPEC_", "STAMP_", "REF_")


def emitted_codes() -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for path in SRC.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        for pat in PATTERNS:
            for m in pat.finditer(text):
                out.setdefault(m.group(1), set()).add(path.name)
    return out


def main() -> int:
    codes = emitted_codes()
    findings = {c: f for c, f in codes.items() if c not in NOT_FINDINGS}
    covered = [c for c in findings if c in TEXTS or c in COVERAGE_CODES]
    missing = sorted(c for c in findings if c not in TEXTS and c not in COVERAGE_CODES)
    no_fix = sorted(c for c in findings if c in TEXTS and c not in FIX)
    no_clause = sorted(c for c in findings if c.startswith(STD_GROUPS) and c in TEXTS
                       and not (TEXTS[c][1] or "").strip())
    print(f"finding codes emitted: {len(findings)} (files scanned: {sum(1 for _ in SRC.rglob('*.py'))})")
    print(f"with a Russian text or a coverage entry: {len(covered)} "
          f"({100.0 * len(covered) / max(1, len(findings)):.1f} %)")
    print(f"texts in findings_ru: {len(TEXTS)}; fix entries: {len(FIX)}; coverage codes: {len(COVERAGE_CODES)}")
    print(f"codes with no text: {missing or 'none'}")
    print(f"codes of a standard without its clause: {no_clause or 'none'}")
    print(f"codes without a fix (info/advice ones are expected here): {len(no_fix)}")
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
