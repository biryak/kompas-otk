"""The DWG export refuses files that carry the local user / computer name / profile path (s35)."""

from kompas_mcp.identity import local_identity_hits


def test_hits_in_ascii_utf16_and_cp1251(monkeypatch):
    monkeypatch.setenv("USERNAME", "Петров")
    monkeypatch.setenv("COMPUTERNAME", "WS-042")
    monkeypatch.setenv("USERPROFILE", r"C:\Users\Петров")
    assert local_identity_hits(b"AC1032 clean drawing data") == []
    assert local_identity_hits("x Петров y".encode("utf-16-le")) == ["USERNAME"]
    assert local_identity_hits("ws-042".encode()) == ["COMPUTERNAME"]
    assert set(local_identity_hits(r"C:\Users\Петров\d.cdw".encode("cp1251"))) == {"USERNAME", "USERPROFILE"}


def test_short_values_are_ignored(monkeypatch):
    monkeypatch.setenv("USERNAME", "ab")
    monkeypatch.delenv("COMPUTERNAME", raising=False)
    monkeypatch.delenv("USERPROFILE", raising=False)
    assert local_identity_hits(b"ab ab ab") == []
