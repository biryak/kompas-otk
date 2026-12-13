"""Local identity in exported files (s35): a binary DWG cannot be cleaned, so a hit fails the export.

Scope (security audit 0.6.0): the raw bytes are searched. In an AutoCAD 2018 DWG that covers the uncompressed
SummaryInfo (author, "last saved by"), AppInfo and Preview sections; Header/Objects/Classes/Handles are LZ77-compressed
and not seen here. The audit unpacked every section of KOMPAS's DWG: SummaryInfo is empty and no section carries
the user, computer or profile path."""

from __future__ import annotations

import os


def local_identity_hits(data: bytes) -> list[str]:
    """Which of the Windows user name, computer name and profile path occur in the bytes (ASCII, UTF-16, cp1251).
    Names only, never the values (s35: a binary DWG cannot be cleaned, so a hit fails the export)."""
    hits = []
    for key in ("USERNAME", "COMPUTERNAME", "USERPROFILE"):
        v = os.environ.get(key, "")
        if len(v) < 3:
            continue
        found = False
        for form in {v, v.lower(), v.upper(), v.title()}:   # bytes.lower() would not fold Cyrillic
            for enc in ("utf-8", "utf-16-le", "cp1251"):
                try:
                    if form.encode(enc) in data:
                        found = True
                except UnicodeEncodeError:
                    continue
        if found:
            hits.append(key)
    return hits
