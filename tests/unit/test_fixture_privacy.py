"""Security audit 691975f / 18ba805: KOMPAS documents are ZIP containers; `MetaProductInfo` (UTF-16 XML) and `Preview`
keep the Windows account name and the path of the folder the document was saved in, and `Contents` (zlib-packed chunks)
the full path of every source model. Every tracked document must be free of both — in the open streams AND in the
zlib chunks (ascii / utf-16le / utf-16be)."""

from __future__ import annotations

import os
import re
import subprocess
import zipfile
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOC_EXT = (".cdw", ".m3d", ".a3d", ".spw", ".frw")
ALLOWED_ACCOUNTS = {"guest", "public", "default", "иванов"}
BS = "\\"
ZLIB_SECOND = (0x01, 0x5E, 0x9C, 0xDA)
PATH_RE = re.compile(r"[A-Za-z]:" + re.escape(BS) + r"Users" + re.escape(BS) + r"([^" + re.escape(BS) + r"\"<\s]+)")


def _tracked_documents() -> list[Path]:
    """Documents git tracks; without git (git archive, sdist, CI without .git) every document under tests/fixtures."""
    try:
        out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True,
                             encoding="utf-8").stdout.splitlines()
        found = [ROOT / p for p in out if p.lower().endswith(DOC_EXT) and (ROOT / p).is_file()]
    except (OSError, subprocess.CalledProcessError):
        found = [p for p in (ROOT / "tests" / "fixtures").rglob("*") if p.suffix.lower() in DOC_EXT and p.is_file()]
    return found


def _pieces(data: bytes) -> list[bytes]:
    """The stream itself and every zlib chunk found inside it, unpacked."""
    out = [data]
    for i in range(len(data) - 2):
        if data[i] == 0x78 and data[i + 1] in ZLIB_SECOND:
            try:
                d = zlib.decompressobj().decompress(data[i:])
            except zlib.error:
                continue
            if len(d) > 16:
                out.append(d)
    return out


def _texts(data: bytes) -> list[str]:
    return [data.decode("latin-1"), data.decode("utf-16-le", errors="ignore"),
            data.decode("utf-16-be", errors="ignore"), data[1:].decode("utf-16-le", errors="ignore"),
            data[1:].decode("utf-16-be", errors="ignore")]


def scan_document(f: Path, account: str | None = None) -> list[str]:
    """What in a KOMPAS document names a profile folder or the account."""
    if account is None:
        account = (os.environ.get("USERNAME") or os.environ.get("USER") or "").lower()
    bad: list[str] = []
    try:
        z = zipfile.ZipFile(f)
    except zipfile.BadZipFile:
        return bad
    for name in z.namelist():
        for piece in _pieces(z.read(name)):
            for text in _texts(piece):
                for m in PATH_RE.finditer(text):
                    if m.group(1).lower() not in ALLOWED_ACCOUNTS:
                        bad.append(f"{f.name}:{name}: a profile folder in a path")
                if account and account not in ALLOWED_ACCOUNTS and len(account) >= 4 and account in text.lower():
                    bad.append(f"{f.name}:{name}: the Windows account name")
    return bad


def test_tracked_kompas_documents_hold_no_account_name_or_project_path():
    bad: list[str] = []
    for f in _tracked_documents():
        bad += scan_document(f)
    assert not bad, sorted(set(bad))


def test_the_scan_sees_into_zlib_chunks(tmp_path):
    """The scan of a document whose only trace is inside a zlib chunk (what 18ba805's scrub missed)."""
    path = "C:" + BS + "Users" + BS + "someone" + BS + "Projects" + BS + "x.m3d"
    chunk = zlib.compress(path.encode("utf-16-le"))
    f = tmp_path / "t.m3d"
    with zipfile.ZipFile(f, "w") as z:
        z.writestr("Contents", b"KF" + chunk)
    found = scan_document(f, account="someone")
    assert "t.m3d:Contents: a profile folder in a path" in found and "t.m3d:Contents: the Windows account name" in found


def test_without_git_the_fixture_folder_is_scanned(monkeypatch):
    def no_git(*a, **k):
        raise FileNotFoundError("git")

    monkeypatch.setattr(subprocess, "run", no_git)
    found = _tracked_documents()
    assert found and all(p.suffix.lower() in DOC_EXT for p in found)
